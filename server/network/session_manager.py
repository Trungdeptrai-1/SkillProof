"""
server.network.session_manager
===============================
Quản lý phiên đăng nhập phía Server cho TCP connections.

Mỗi kết nối TCP có thể đăng nhập và nhận một session_token ngẫu nhiên
(32 bytes hex = 64 ký tự). Token này được Client gửi kèm mọi request
yêu cầu xác thực.

Thiết kế:
- Token được lưu trong dict trong bộ nhớ — không ghi vào DB, không ghi vào log.
- Server là bên duy nhất tạo và xác thực token.
- Client không được tự khai báo user_id hay role — chỉ dùng token.
- Không có cross-connection session sharing trong Phase 2.
- Thread-safe thông qua RLock.

Giới hạn:
- Token hết hạn sau SESSION_TTL_SECONDS (mặc định 3600s = 1h).
- Tối đa MAX_SESSIONS phiên đồng thời — tránh memory exhaustion.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

SESSION_TTL_SECONDS: int = 3600   # 1 giờ
MAX_SESSIONS: int = 500           # giới hạn tổng số phiên đồng thời


@dataclass
class SessionInfo:
    """Thông tin một phiên đăng nhập server-side."""
    token: str
    user_id: int
    email: str
    full_name: str
    role: str
    created_at: float = field(default_factory=time.monotonic)

    def is_expired(self) -> bool:
        return (time.monotonic() - self.created_at) > SESSION_TTL_SECONDS

    def to_public_dict(self) -> dict[str, Any]:
        """Trả thông tin an toàn để gửi về client — không gồm token."""
        return {
            "user_id":   self.user_id,
            "email":     self.email,
            "full_name": self.full_name,
            "role":      self.role,
        }


class TCPSessionManager:
    """Thread-safe in-memory session store cho TCP server.

    Singleton — dùng TCPSessionManager.instance().
    """

    _instance: "TCPSessionManager | None" = None
    _lock: threading.RLock = threading.RLock()

    def __new__(cls) -> "TCPSessionManager":
        with cls._lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._sessions: dict[str, SessionInfo] = {}
                obj._store_lock = threading.RLock()
                cls._instance = obj
        return cls._instance

    @classmethod
    def instance(cls) -> "TCPSessionManager":
        return cls()

    # ── Token generation ──────────────────────────────────────────────────────

    @staticmethod
    def _new_token() -> str:
        """Tạo token ngẫu nhiên 32 bytes (64 ký tự hex)."""
        return os.urandom(32).hex()

    # ── Tạo phiên ────────────────────────────────────────────────────────────

    def create_session(
        self,
        user_id: int,
        email: str,
        full_name: str,
        role: str,
    ) -> str:
        """Tạo phiên mới, trả về token.

        Nếu đã đạt giới hạn MAX_SESSIONS, dọn hết phiên hết hạn trước.
        Nếu vẫn còn vượt giới hạn, xóa phiên cũ nhất.
        """
        with self._store_lock:
            self._evict_expired()
            if len(self._sessions) >= MAX_SESSIONS:
                # Xóa phiên cũ nhất
                oldest = min(self._sessions.values(), key=lambda s: s.created_at)
                del self._sessions[oldest.token]
                logger.warning(
                    "Session store full — evicted oldest session for user_id=%d",
                    oldest.user_id,
                )

            token = self._new_token()
            # Tránh collision (xác suất cực thấp nhưng vẫn kiểm tra)
            while token in self._sessions:
                token = self._new_token()

            self._sessions[token] = SessionInfo(
                token=token,
                user_id=user_id,
                email=email,
                full_name=full_name,
                role=role,
            )
            logger.info(
                "TCP session created: user_id=%d role=%s", user_id, role
            )
            return token

    # ── Xác thực token ────────────────────────────────────────────────────────

    def get_session(self, token: str) -> SessionInfo | None:
        """Trả SessionInfo nếu token hợp lệ và chưa hết hạn, None nếu không."""
        if not isinstance(token, str) or not token:
            return None
        with self._store_lock:
            session = self._sessions.get(token)
            if session is None:
                return None
            if session.is_expired():
                del self._sessions[token]
                logger.info(
                    "TCP session expired: user_id=%d", session.user_id
                )
                return None
            return session

    def require_role(
        self, token: str, role: str
    ) -> SessionInfo | None:
        """Trả SessionInfo nếu token hợp lệ VÀ user có đúng role.

        Trả None nếu không xác thực được hoặc role không khớp.
        Server không tin role do client tự khai báo.
        """
        session = self.get_session(token)
        if session is None:
            return None
        if session.role != role:
            return None
        return session

    # ── Hủy phiên ────────────────────────────────────────────────────────────

    def destroy_session(self, token: str) -> bool:
        """Hủy một phiên theo token. Trả True nếu tồn tại và đã xóa."""
        with self._store_lock:
            session = self._sessions.pop(token, None)
            if session:
                logger.info(
                    "TCP session destroyed: user_id=%d role=%s",
                    session.user_id, session.role,
                )
                return True
            return False

    # ── Dọn dẹp ──────────────────────────────────────────────────────────────

    def _evict_expired(self) -> None:
        """Xóa tất cả phiên hết hạn — phải gọi trong _store_lock."""
        expired = [t for t, s in self._sessions.items() if s.is_expired()]
        for token in expired:
            user_id = self._sessions[token].user_id
            del self._sessions[token]
            logger.debug("Evicted expired session for user_id=%d", user_id)

    # ── Debug/stats ───────────────────────────────────────────────────────────

    def active_count(self) -> int:
        """Số phiên hiện đang hoạt động (chưa hết hạn)."""
        with self._store_lock:
            return sum(1 for s in self._sessions.values() if not s.is_expired())


# Module-level singleton
tcp_session_manager = TCPSessionManager.instance()
