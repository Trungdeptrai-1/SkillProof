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
                obj._host   = DEFAULT_TCP_HOST
                obj._port   = DEFAULT_TCP_PORT
                obj._connecting = False
                obj._conn_lock  = threading.Lock()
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

                logger.info(
                    "DesktopTcpSession: connected to %s:%d token[0:8]=%s",
                    target_host, target_port, token[:8],
                )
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

    def disconnect(self) -> None:
        """Đăng xuất TCP và đóng kết nối."""
        with self._conn_lock:
            client = self._client
            token  = self._token
            self._client = None
            self._token  = ""

        if client and token:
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

    @property
    def is_connected(self) -> bool:
        with self._conn_lock:
            return bool(self._client and self._token)

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port
