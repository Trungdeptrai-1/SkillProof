"""
client.network.tcp_client
=========================
TCP Client cho SkillProof — kết nối tới SkillProofTCPServer.

Quy tắc:
- Không mở SQLite ở phía client (đã chuyển sang giao tiếp qua mạng).
- Mỗi request có request_id duy nhất (uuid4).
- Kiểm tra request_id phản hồi khớp với request đã gửi.
- Hỗ trợ timeout cấu hình được.
- Xử lý server chưa chạy, mất kết nối, response lỗi.

Sử dụng:
    client = TCPClient("127.0.0.1", 5055)
    client.connect()
    response = client.send("PING")
    client.disconnect()

    # Hoặc dùng context manager:
    with TCPClient("127.0.0.1", 5055) as client:
        response = client.send("PING")
"""

from __future__ import annotations

import logging
import socket
import uuid
import threading
import time
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any

from shared.network.protocol import (
    ConnectionClosedError,
    FrameError,
    FrameTooLargeError,
    build_request,
    recv_frame,
    send_frame,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SEC = 10.0


# ── Kiểu dữ liệu kết quả ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class ClientResponse:
    """Kết quả trả về từ một lần gọi send()."""
    request_id: str
    success: bool
    data: dict[str, Any]       = field(default_factory=dict)
    error: str | None          = None

    @classmethod
    def from_frame(cls, frame: dict[str, Any]) -> "ClientResponse":
        return cls(
            request_id = str(frame.get("request_id", "")),
            success    = bool(frame.get("success", False)),
            data       = frame.get("data", {}) or {},
            error      = frame.get("error"),
        )


# ── Ngoại lệ client ───────────────────────────────────────────────────────────

class TCPClientError(OSError):
    """Lỗi cơ sở của TCPClient."""


class NotConnectedError(TCPClientError):
    """Gọi send() khi chưa kết nối."""
    def __init__(self) -> None:
        super().__init__("Client chưa kết nối — gọi connect() trước.")


class RequestIdMismatchError(TCPClientError):
    """request_id trong response không khớp request đã gửi."""
    def __init__(self, sent: str, received: str) -> None:
        super().__init__(
            f"request_id không khớp: gửi {sent!r}, nhận {received!r}"
        )
        self.sent     = sent
        self.received = received


# ── TCP Client ────────────────────────────────────────────────────────────────

class TCPClient:
    """Client TCP đồng bộ cho SkillProof.

    Thread-safety: không thread-safe — dùng một instance per thread hoặc
    bảo vệ bằng lock bên ngoài.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 5055,
        timeout: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self._host    = host
        self._port    = port
        self._timeout = timeout
        self._sock: socket.socket | None = None
        self._history_lock = threading.Lock()
        self._history: list[dict[str, Any]] = []

    # ── Trạng thái ───────────────────────────────────────────────────────────

    @property
    def is_connected(self) -> bool:
        return self._sock is not None

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    # ── Kết nối / Ngắt kết nối ───────────────────────────────────────────────

    def connect(self) -> None:
        """Mở kết nối TCP tới server.

        Raises
        ------
        TCPClientError
            Nếu server chưa chạy hoặc từ chối kết nối.
        OSError / TimeoutError
            Lỗi mạng khác.
        """
        if self._sock is not None:
            return  # Đã kết nối — idempotent

        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self._timeout)
            sock.connect((self._host, self._port))
            self._sock = sock
            logger.info(
                "Đã kết nối tới %s:%d (timeout=%.1fs)",
                self._host, self._port, self._timeout,
            )
        except ConnectionRefusedError as exc:
            raise TCPClientError(
                f"Server {self._host}:{self._port} chưa chạy hoặc từ chối kết nối."
            ) from exc
        except TimeoutError as exc:
            raise TCPClientError(
                f"Timeout khi kết nối tới {self._host}:{self._port}."
            ) from exc
        except OSError as exc:
            raise TCPClientError(
                f"Lỗi kết nối tới {self._host}:{self._port}: {exc}"
            ) from exc

    def disconnect(self) -> None:
        """Đóng kết nối an toàn — idempotent."""
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
            logger.info("Đã ngắt kết nối khỏi %s:%d", self._host, self._port)

    # ── Gửi request ──────────────────────────────────────────────────────────

    def send(
        self,
        action: str,
        payload: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
    ) -> ClientResponse:
        """Gửi một request và chờ response.

        Parameters
        ----------
        action:
            Tên action (ví dụ: "PING", "SERVER_INFO", "LIST_JOBS").
        payload:
            Dữ liệu gửi kèm (mặc định rỗng).
        request_id:
            ID tự đặt — nếu None sẽ tự sinh uuid4.

        Returns
        -------
        ClientResponse
            Luôn trả về, kể cả khi server báo lỗi (success=False).

        Raises
        ------
        NotConnectedError
            Nếu chưa gọi connect().
        RequestIdMismatchError
            Nếu request_id trong response không khớp.
        FrameError / FrameTooLargeError / ConnectionClosedError
            Lỗi giao thức.
        TCPClientError
            Các lỗi mạng khác.
        """
        # Record metadata only, never credentials, tokens, CVs, exam answers
        # or other payload/response values. Each connection owns its history.
        req_id = request_id or str(uuid.uuid4())
        started = time.monotonic()
        timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
        response = None
        failure = None
        try:
            response = self._send_request(action, payload, request_id=req_id)
            return response
        except Exception as exc:
            failure = type(exc).__name__
            raise
        finally:
            entry = {
                "timestamp": timestamp,
                "request_id": req_id,
                "action": action,
                "success": bool(response and response.success),
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
                "response_received": response is not None,
                "payload": {str(key): "***" for key in (payload or {})}
                           if isinstance(payload, dict) else {},
                "response_fields": sorted(str(key) for key in response.data)
                                   if response and isinstance(response.data, dict) else [],
                "error": failure or ("SERVER_ERROR" if response is not None and not response.success else None),
            }
            if action.upper() != "TCP_ACTIVITY_LIST":
                with self._history_lock:
                    self._history.append(entry)
                    self._history[:] = self._history[-100:]

    def get_request_log(self) -> list[dict[str, Any]]:
        """Return newest first; callers cannot mutate stored metadata."""
        with self._history_lock:
            return [
                {**entry, "payload": dict(entry["payload"]),
                 "response_fields": list(entry["response_fields"])}
                for entry in reversed(self._history)
            ]

    def _send_request(
        self, action: str, payload: dict[str, Any] | None = None,
        *, request_id: str | None = None,
    ) -> ClientResponse:
        if self._sock is None:
            raise NotConnectedError()

        req_id  = request_id or str(uuid.uuid4())
        request = build_request(action, payload, req_id)

        logger.debug("SEND  action=%r id=%s", action, req_id)

        try:
            send_frame(self._sock, request)
            frame = recv_frame(self._sock)
        except (ConnectionClosedError, ConnectionResetError, BrokenPipeError) as exc:
            self._sock = None          # kết nối đã mất
            raise TCPClientError(f"Mất kết nối trong khi giao tiếp: {exc}") from exc
        except TimeoutError as exc:
            raise TCPClientError(
                f"Timeout khi chờ response từ server (>{self._timeout}s)."
            ) from exc
        except (FrameError, FrameTooLargeError):
            raise
        except OSError as exc:
            self._sock = None
            raise TCPClientError(f"Lỗi mạng: {exc}") from exc

        resp = ClientResponse.from_frame(frame)

        # Kiểm tra request_id khớp
        if resp.request_id != req_id:
            raise RequestIdMismatchError(req_id, resp.request_id)

        logger.debug(
            "RECV  success=%s id=%s error=%r",
            resp.success, resp.request_id, resp.error,
        )
        return resp

    # ── Các phương thức tiện ích ──────────────────────────────────────────────

    def ping(self) -> ClientResponse:
        """Gửi PING — dùng để kiểm tra kết nối."""
        return self.send("PING")

    def server_info(self) -> ClientResponse:
        """Lấy thông tin server."""
        return self.send("SERVER_INFO")

    def list_jobs(self) -> ClientResponse:
        """Lấy danh sách tin tuyển dụng đã công bố."""
        return self.send("LIST_JOBS")

    # ── Context manager ───────────────────────────────────────────────────────

    def __enter__(self) -> "TCPClient":
        self.connect()
        return self

    def __exit__(self, *_: Any) -> None:
        self.disconnect()

    def __repr__(self) -> str:
        status = "connected" if self.is_connected else "disconnected"
        return f"TCPClient({self._host}:{self._port}, {status})"

