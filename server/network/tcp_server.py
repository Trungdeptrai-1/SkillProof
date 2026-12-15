"""
server.network.tcp_server
=========================
TCP Server độc lập cho SkillProof.

Chạy:
    python -m server.network.tcp_server
    python -m server.network.tcp_server --host 0.0.0.0 --port 5055

Biến môi trường (tùy chọn — bị ghi đè bởi tham số dòng lệnh):
    SKILLPROOF_TCP_HOST   (mặc định: 127.0.0.1)
    SKILLPROOF_TCP_PORT   (mặc định: 5055)

Kiến trúc:
    - Main thread: bind, listen, accept vòng lặp.
    - Mỗi kết nối client: một thread riêng từ ThreadPoolExecutor (giới hạn).
    - Lớp giao thức (đóng/mở khung) tách biệt hoàn toàn khỏi lớp nghiệp vụ.
    - Chỉ server truy vấn SQLite — client không bao giờ mở DB.
"""

from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

# Đảm bảo project root trong sys.path khi chạy trực tiếp
_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.network.protocol import (
    ConnectionClosedError,
    FrameError,
    FrameTooLargeError,
    build_error_response,
    build_response,
    recv_frame,
    send_frame,
)
from server.network.handlers import dispatch
from server.network.activity_log import ActivityLog
from server.network.session_manager import tcp_session_manager

logger = logging.getLogger(__name__)

# ── Cấu hình mặc định ────────────────────────────────────────────────────────
DEFAULT_HOST        = "127.0.0.1"
DEFAULT_PORT        = 5055
MAX_WORKERS         = 20          # số client đồng thời tối đa
CLIENT_TIMEOUT_SEC  = 60.0        # timeout mỗi lần recv trên client socket
ACCEPT_TIMEOUT_SEC  = 1.0         # timeout trên server socket để kiểm tra _stop


# ── Tiện ích mạng ─────────────────────────────────────────────────────────────

def _get_lan_addresses() -> list[str]:
    """Liệt kê các địa chỉ IPv4 LAN thực sự của máy (loại trừ 127.x và 0.0.0.0)."""
    addrs: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            try:
                parsed = ipaddress.IPv4Address(ip)
                if not parsed.is_loopback:
                    addrs.append(ip)
            except ValueError:
                pass
    except OSError:
        pass
    return list(dict.fromkeys(addrs))   # dedup, giữ thứ tự


def _display_host(bind_host: str, actual_port: int) -> None:
    """In địa chỉ kết nối rõ ràng — không hiển thị 0.0.0.0 cho client."""
    print("=" * 60)
    print("  SkillProof TCP Server đang chạy")
    print("=" * 60)

    if bind_host == "0.0.0.0":
        # Liệt kê các địa chỉ LAN mà client có thể dùng
        lan_addrs = _get_lan_addresses()
        print(f"  Bind      : 0.0.0.0:{actual_port}  (tất cả giao diện)")
        print(f"  Localhost : 127.0.0.1:{actual_port}")
        if lan_addrs:
            for addr in lan_addrs:
                print(f"  LAN       : {addr}:{actual_port}")
        else:
            print("  LAN       : (không tìm thấy địa chỉ LAN)")
    else:
        print(f"  Địa chỉ   : {bind_host}:{actual_port}")

    print(f"  Workers   : tối đa {MAX_WORKERS} client đồng thời")
    print("=" * 60)
    print("  Nhấn Ctrl+C để dừng server")
    print("=" * 60)
    sys.stdout.flush()


# ── Xử lý từng client ────────────────────────────────────────────────────────

class ClientHandler:
    """Xử lý toàn bộ vòng đời của một kết nối client."""

    def __init__(
        self,
        conn: socket.socket,
        addr: tuple[str, int],
        db_connection: Any,
        bind_host: str,
        bind_port: int,
        activity_log: ActivityLog | None = None,
    ) -> None:
        self._conn       = conn
        self._addr       = addr
        self._db_conn    = db_connection
        self._bind_host  = bind_host
        self._bind_port  = bind_port
        self._activity = activity_log if activity_log is not None else ActivityLog()

    def run(self) -> None:
        peer = f"{self._addr[0]}:{self._addr[1]}"
        self._activity.connect(peer)
        logger.info("[%s] Kết nối mới.", peer)
        try:
            self._conn.settimeout(CLIENT_TIMEOUT_SEC)
            while True:
                self._handle_one_request(peer)
        except (ConnectionClosedError, ConnectionResetError, BrokenPipeError):
            logger.info("[%s] Client ngắt kết nối.", peer)
        except TimeoutError:
            logger.info("[%s] Timeout — đóng kết nối.", peer)
        except FrameTooLargeError as exc:
            logger.warning("[%s] Gói tin quá lớn: %s", peer, exc)
            self._try_send_error("__unknown__", str(exc))
        except FrameError as exc:
            logger.warning("[%s] Lỗi giao thức: %s", peer, exc)
            self._try_send_error("__unknown__", str(exc))
        except OSError as exc:
            logger.warning("[%s] Lỗi socket: %s", peer, exc)
        except Exception as exc:
            logger.exception("[%s] Lỗi không xử lý được: %s", peer, exc)
        finally:
            try:
                self._conn.close()
            except OSError:
                pass
            self._activity.disconnect(peer)
            logger.info("[%s] Đóng kết nối.", peer)

    def _handle_one_request(self, peer: str) -> None:
        request = recv_frame(self._conn)

        request_id = request.get("request_id", "__missing__")
        action     = request.get("action", "")
        payload    = request.get("payload", {})

        # Kiểm tra cấu trúc request tối thiểu
        if not isinstance(request_id, str) or not request_id:
            raise FrameError("request_id bị thiếu hoặc không hợp lệ")
        if not isinstance(action, str) or not action:
            response = build_error_response(request_id, "action bị thiếu hoặc không hợp lệ")
            send_frame(self._conn, response)
            return
        if not isinstance(payload, dict):
            response = build_error_response(request_id, "payload phải là JSON object")
            send_frame(self._conn, response)
            return

        if action.upper() != "TCP_ACTIVITY_LIST":
            logger.info("[%s] REQUEST  action=%r  id=%s", peer, action, request_id)

        started = time.monotonic()
        actor = tcp_session_manager.get_session(payload.get("session_token", ""))
        if action.upper() == "TCP_ACTIVITY_LIST":
            data, error = self._activity.snapshot(actor)
        else:
            data, error = dispatch(
                action,
                payload,
                bind_host=self._bind_host,
                bind_port=self._bind_port,
                connection=self._db_conn,
            )
        if action.upper() == "LOGIN":
            # Attribute login only after successful authentication; never trust
            # the email or role submitted by the caller.
            actor = (tcp_session_manager.get_session(data.get("session_token", ""))
                     if error is None and isinstance(data, dict) else None)

        if error is not None:
            response = build_error_response(request_id, error)
            if action.upper() != "TCP_ACTIVITY_LIST":
                logger.info("[%s] RESPONSE error=%r  id=%s", peer, error, request_id)
        else:
            response = build_response(request_id, data)
            if action.upper() != "TCP_ACTIVITY_LIST":
                logger.info("[%s] RESPONSE success id=%s", peer, request_id)

        delivered = False
        try:
            send_frame(self._conn, response)
            delivered = True
        finally:
            self._activity.record(peer, action, request_id, actor, payload, data,
                                  error is None and delivered,
                                  (time.monotonic() - started) * 1000, delivered)
            if action.upper() != "TCP_ACTIVITY_LIST":
                logger.info("[%s] ACTIVITY user_id=%s role=%s action=%r success=%s id=%s",
                            peer, actor.user_id if actor else "-",
                            actor.role if actor else "-", action,
                            error is None and delivered, request_id)

    def _try_send_error(self, request_id: str, message: str) -> None:
        """Cố gắng gửi error response — bỏ qua nếu kết nối đã đóng."""
        try:
            send_frame(self._conn, build_error_response(request_id, message))
        except OSError:
            pass


# ── TCP Server ────────────────────────────────────────────────────────────────

class SkillProofTCPServer:
    """TCP server lắng nghe kết nối và phân phối cho thread pool."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
        self._host    = host
        self._port    = port
        self._stop    = threading.Event()
        self._server_sock: socket.socket | None = None
        self._activity = ActivityLog()

        # Kết nối SQLite — chỉ mở một lần trên server thread
        self._db_conn = self._open_db()

    # ── DB ───────────────────────────────────────────────────────────────────

    def _open_db(self):
        """Mở kết nối SQLite riêng cho TCP server (không dùng singleton UI)."""
        try:
            from app.database.schema import create_all_tables
            from server.database.connection import db as _db
            create_all_tables()
            conn = _db.get_connection()
            logger.info("TCP Server: đã mở CSDL SQLite.")
            return conn
        except Exception as exc:
            logger.error(
                "TCP Server: không thể mở CSDL: %s — LIST_JOBS sẽ không khả dụng.",
                exc,
            )
            return None

    # ── Vòng lặp chính ───────────────────────────────────────────────────────

    def serve_forever(self) -> None:
        """Khởi động server và chạy cho đến khi stop() được gọi."""
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self._host, self._port))
        self._server_sock.listen(50)
        self._server_sock.settimeout(ACCEPT_TIMEOUT_SEC)

        # Lấy port thực (hữu ích khi truyền port=0)
        actual_port: int = self._server_sock.getsockname()[1]

        _display_host(self._host, actual_port)
        logger.info(
            "TCP Server lắng nghe tại %s:%d", self._host, actual_port
        )

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            while not self._stop.is_set():
                try:
                    client_sock, client_addr = self._server_sock.accept()
                except TimeoutError:
                    # Timeout ngắn để kiểm tra _stop — không phải lỗi
                    continue
                except OSError:
                    if self._stop.is_set():
                        break
                    raise

                # db_connection an toàn với check_same_thread=False
                handler = ClientHandler(
                    client_sock,
                    client_addr,
                    self._db_conn,
                    self._host,
                    actual_port,
                    self._activity,
                )
                pool.submit(handler.run)

        logger.info("TCP Server đã dừng.")

    def stop(self) -> None:
        """Gửi tín hiệu dừng server."""
        self._stop.set()
        if self._server_sock:
            try:
                self._server_sock.close()
            except OSError:
                pass


# ── Điểm vào ─────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="SkillProof TCP Server",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("SKILLPROOF_TCP_HOST", DEFAULT_HOST),
        help="Địa chỉ bind (127.0.0.1 cho local, 0.0.0.0 cho LAN)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("SKILLPROOF_TCP_PORT", DEFAULT_PORT)),
        help="Cổng lắng nghe",
    )
    return parser.parse_args()


def main() -> None:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    args = _parse_args()
    server = SkillProofTCPServer(host=args.host, port=args.port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nNhận Ctrl+C — đang dừng server...")
        server.stop()


if __name__ == "__main__":
    main()
