"""
client.network.desktop_tcp_session
====================================
Quản lý TCP session cho Desktop app.

Vấn đề: Desktop app dùng SessionManager (in-memory, SQLite local) cho auth.
Video Call cần TCP session token để JOIN_CALL qua TCP Server.

Giải pháp: Singleton DesktopTcpSession tự động kết nối TCP Server
sau khi Desktop login thành công, dùng cùng email/password.

Cấu hình (trong Settings hoặc env):
  SKILLPROOF_TCP_HOST  (mặc định: 127.0.0.1)
  SKILLPROOF_TCP_PORT  (mặc định: 5055)

Thread-safe. Không block UI thread.

Luồng:
  Desktop login (email/password) → LoginScreen
    → MainWindow._on_login_success(user)
      → DesktopTcpSession.connect_async(host, port, email, password)
        → background thread: TCPClient.connect() + LOGIN action
        → lưu tcp_client + session_token
  InterviewScreen._start_video_call()
    → DesktopTcpSession.instance().get_client() → TCPClient
    → DesktopTcpSession.instance().get_token()  → str
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Callable

logger = logging.getLogger(__name__)

DEFAULT_TCP_HOST = os.environ.get("SKILLPROOF_TCP_HOST", "127.0.0.1")
DEFAULT_TCP_PORT = int(os.environ.get("SKILLPROOF_TCP_PORT", "5055"))


class DesktopTcpSession:
    """Singleton TCP session cho Desktop app.

    Kết nối TCP Server tự động sau khi Desktop login.
    InterviewScreen đọc client + token từ đây để gọi video.
    """

    _instance: "DesktopTcpSession | None" = None
    _lock = threading.Lock()

    def __new__(cls) -> "DesktopTcpSession":
        with cls._lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._client = None      # TCPClient
                obj._token  = ""        # session token từ server
                obj._user_id = 0
                obj._role = ""
                obj._user = None
                obj._host   = DEFAULT_TCP_HOST
                obj._port   = DEFAULT_TCP_PORT
                obj._connecting = False
                obj._conn_lock  = threading.Lock()
                obj._heartbeat_stop = threading.Event()
                obj._heartbeat_thread = None
                obj._request_lock = threading.RLock()
                obj._request_log = []
                cls._instance = obj
        return cls._instance

    @classmethod
    def instance(cls) -> "DesktopTcpSession":
        return cls()

    # ── Configuration ─────────────────────────────────────────────────────

    def configure(self, host: str, port: int) -> None:
        """Đặt địa chỉ TCP Server. Gọi trước connect_async()."""
        with self._conn_lock:
            self._host = host
            self._port = port

    # ── Connection ────────────────────────────────────────────────────────

    def connect_async(
        self,
        email:    str,
        password: str,
        host:     str | None = None,
        port:     int | None = None,
        on_success: Callable[[], None] | None = None,
        on_error:   Callable[[str], None] | None = None,
    ) -> None:
        """Kết nối TCP + LOGIN trong background thread.

        Không block UI. Callback on_success/on_error được gọi từ thread riêng
        — nếu update UI từ callback phải dùng QMetaObject.invokeMethod hoặc Signal.
        """
        with self._conn_lock:
            if self._connecting:
                return
            self._connecting = True
            target_host = host or self._host
            target_port = port or self._port

        def _work() -> None:
            try:
                from client.network.tcp_client import TCPClient, TCPClientError
                client = TCPClient(target_host, target_port, timeout=5.0)
                client.connect()

                resp = client.send("LOGIN", {"email": email, "password": password})
                if not resp.success:
                    err = resp.error or "LOGIN thất bại"
                    logger.warning("DesktopTcpSession LOGIN failed: %s", err)
                    client.disconnect()
                    if on_error:
                        on_error(err)
                    return

                token = resp.data.get("session_token", "")
                if not token:
                    client.disconnect()
                    if on_error:
                        on_error("Server không trả session_token")
                    return

                with self._conn_lock:
                    # Đóng client cũ nếu có
                    if self._client:
                        try:
                            self._client.disconnect()
                        except Exception:
                            pass
                    self._client = client
                    self._token  = token
                    self._user_id = int(resp.data.get("user", {}).get("user_id", resp.data.get("user", {}).get("id", 0)))
                    self._role = str(resp.data.get("user", {}).get("role", ""))
                    self._user = resp.data.get("user", {})
                    self._request_log.clear()
                    self._host, self._port = target_host, target_port

                logger.info(
                    "DesktopTcpSession: connected to %s:%d token[0:8]=%s",
                    target_host, target_port, token[:8],
                )
                self._start_heartbeat()
                if on_success:
                    on_success()

            except Exception as exc:
                logger.warning("DesktopTcpSession: connect failed: %s", exc)
                if on_error:
                    on_error(str(exc))
            finally:
                with self._conn_lock:
                    self._connecting = False

        t = threading.Thread(target=_work, daemon=True, name="DesktopTcpConnect")
        t.start()

    def connect_async_register(
        self,
        host: str,
        port: int,
        full_name: str,
        email: str,
        password: str,
        confirm_password: str,
        on_success: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        """Connect and submit named REGISTER action on a background thread."""
        def _work() -> None:
            try:
                from client.network.tcp_client import TCPClient
                client = TCPClient(host, port, timeout=5.0)
                client.connect()
                response = client.send(
                    "REGISTER",
                    {
                        "full_name": full_name,
                        "email": email,
                        "password": password,
                        "confirm_password": confirm_password,
                    },
                )
                if not response.success:
                    client.disconnect()
                    if on_error:
                        on_error(response.error or "Đăng ký thất bại.")
                    return
                with self._conn_lock:
                    self._client = client
                    self._token = ""
                    self._user_id = 0
                    self._role = ""
                    self._user = None
                    self._request_log.clear()
                if on_success:
                    on_success(response.data)
            except Exception as exc:
                logger.warning("DesktopTcpSession REGISTER failed: %s", exc)
                if on_error:
                    on_error(str(exc))
        threading.Thread(
            target=_work,
            daemon=True,
            name="DesktopTcpRegister",
        ).start()

    def disconnect(self) -> None:
        """Đăng xuất TCP và đóng kết nối."""
        self._heartbeat_stop.set()
        heartbeat = getattr(self, "_heartbeat_thread", None)
        if heartbeat is not None:
            heartbeat.join(timeout=1.0)
            self._heartbeat_thread = None
        with self._conn_lock:
            client = self._client
            token  = self._token
            self._client = None
            self._token  = ""
            self._user_id = 0
            self._role = ""
            self._user = None
            self._request_log.clear()

        if client and token:
            with self._request_lock:
                try:
                    client.send("LOGOUT", {"session_token": token})
                except Exception:
                    pass
                try:
                    client.disconnect()
                except Exception:
                    pass
        logger.info("DesktopTcpSession: disconnected")

    # ── Accessors ─────────────────────────────────────────────────────────

    def get_client(self):
        """Trả TCPClient hoặc None."""
        with self._conn_lock:
            return self._client

    def get_token(self) -> str:
        """Trả session token hoặc rỗng nếu chưa kết nối."""
        with self._conn_lock:
            return self._token

    def get_user(self):
        with self._conn_lock:
            return dict(self._user or {})

    def send(self, action: str, payload: dict[str, Any] | None = None, *, expected_token: str | None = None):
        with self._request_lock:
            with self._conn_lock:
                client = self._client
                token = self._token
            if client is None or (expected_token is not None and token != expected_token):
                from client.network.tcp_client import TCPClientError
                raise TCPClientError("TCP session chưa kết nối hoặc đã thay đổi.")
            request_payload = dict(payload or {})
            if token:
                request_payload["session_token"] = token
            # TCPClient records all of its traffic (including login, ping and
            # direct signaling). Keep the existing injected-client contract.
            if callable(getattr(client, "get_request_log", None)):
                return client.send(action, request_payload)

            # Compatibility for injected clients without TCPClient instrumentation.
            import time
            from datetime import datetime
            started = time.monotonic()
            response = client.send(action, request_payload)
            entry = {
                "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "request_id": getattr(response, "request_id", ""),
                "action": action,
                "payload": {key: "***" for key in request_payload},
                "success": response.success,
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
                "response_received": True,
                "response_fields": sorted(str(key) for key in (response.data or {}))
                                   if isinstance(response.data, dict) else [],
                "error": None if response.success else "SERVER_ERROR",
            }
            with self._conn_lock:
                if self._client is client:
                    self._request_log.append(entry)
                    self._request_log[:] = self._request_log[-100:]
            return response

    def get_request_log(self):
        with self._conn_lock:
            client = self._client
            fallback = [{**entry, "payload": dict(entry.get("payload") or {}),
                         "response_fields": list(entry.get("response_fields") or [])}
                        for entry in reversed(self._request_log)]
        get_log = getattr(client, "get_request_log", None)
        return get_log() if callable(get_log) else fallback

    def ping_async(self, on_result: Callable[[bool, float, str], None]) -> None:
        def _work() -> None:
            import time
            with self._request_lock:
                with self._conn_lock:
                    client = self._client
                    token = self._token
                if client is None:
                    on_result(False, 0.0, "Không có phiên TCP đang hoạt động.")
                    return
                started = time.monotonic()
                try:
                    response = client.send(
                        "PING",
                        {"session_token": token} if token else None,
                    )
                    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
                    on_result(
                        bool(response.success),
                        elapsed_ms,
                        "PONG" if response.success else (response.error or "Không phản hồi."),
                    )
                except Exception as exc:
                    on_result(False, 0.0, str(exc))
        threading.Thread(target=_work, daemon=True, name="DesktopTcpPing").start()

    def server_info_async(self, on_result: Callable[[bool, dict[str, Any] | None, str], None]) -> None:
        def _work() -> None:
            try:
                with self._conn_lock:
                    client = self._client
                if client is None or client.__class__.__module__ != "client.network.tcp_client":
                    on_result(False, None, "Phiên TCP chưa được khởi tạo bằng TCPClient.")
                    return
                response = self.send("SERVER_INFO")
                on_result(
                    bool(response.success),
                    response.data if response.success else None,
                    response.error or "",
                )
            except Exception as exc:
                on_result(False, None, str(exc))
        threading.Thread(target=_work, daemon=True, name="DesktopTcpServerInfo").start()

    def _start_heartbeat(self) -> None:
        with self._conn_lock:
            if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
                return
            self._heartbeat_stop.clear()
            client = self._client
            token = self._token

        def _heartbeat() -> None:
            while not self._heartbeat_stop.wait(30.0):
                with self._request_lock:
                    with self._conn_lock:
                        active_client = self._client
                        active_token = self._token
                    if active_client is None:
                        break
                    try:
                        active_client.send(
                            "PING",
                            {"session_token": active_token} if active_token else None,
                        )
                    except Exception:
                        logger.warning("TCP heartbeat mất kết nối.")
                        with self._conn_lock:
                            self._client = None
                            self._token = ""
                            self._user = None
                        break

        heartbeat = threading.Thread(
            target=_heartbeat,
            daemon=True,
            name="DesktopTcpHeartbeat",
        )
        with self._conn_lock:
            self._heartbeat_thread = heartbeat
        heartbeat.start()

    def check_server_async(
        self,
        host: str,
        port: int,
        on_result: Callable[[bool, str], None],
    ) -> None:
        """Pre-login/server probe. Diagnostic page must use ping_async instead."""
        def _work() -> None:
            client = None
            try:
                from client.network.tcp_client import TCPClient
                client = TCPClient(host, port, timeout=3.0)
                client.connect()
                response = client.send("PING")
                on_result(
                    bool(response.success),
                    "Máy chủ phản hồi PONG."
                    if response.success
                    else (response.error or "Máy chủ không phản hồi."),
                )
            except Exception as exc:
                on_result(False, str(exc))
            finally:
                if client is not None:
                    client.disconnect()
        threading.Thread(target=_work, daemon=True, name="DesktopTcpServerCheck").start()

    @property
    def is_connected(self) -> bool:
        with self._conn_lock:
            client = self._client
            return bool(
                client is not None
                and callable(getattr(client, "send", None))
                and callable(getattr(client, "disconnect", None))
                and bool(self._token)
            )

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port


