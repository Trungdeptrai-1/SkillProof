"""
server.network.call_manager
============================
Quản lý phiên gọi video cho SkillProof.

Mỗi phòng gọi (CallRoom) gắn với một interview_id và chỉ chứa
những người có quyền truy cập hợp lệ (candidate/company/expert).

Server không xử lý media — chỉ làm signaling:
  - Xác thực người dùng (từ session token)
  - Phân bổ UDP ports cho từng client
  - Thông báo địa chỉ peer
  - Theo dõi trạng thái phòng

Media (video JPEG + audio PCM) truyền trực tiếp P2P qua UDP
giữa các client, không đi qua server.

Thread-safe: tất cả thao tác bọc trong RLock.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# ── Cấu hình ─────────────────────────────────────────────────────────────────
CALL_TTL_SECONDS   = 7200   # 2 giờ — tự dọn phòng cũ
MAX_ROOMS          = 100    # giới hạn phòng đồng thời
PARTICIPANT_LIMIT  = 4      # 1 company + 1 candidate + ≤2 expert


@dataclass
class Participant:
    """Thông tin một người trong phòng gọi."""
    user_id:     int
    role:        str
    full_name:   str
    # Địa chỉ UDP mà peer kia sẽ gửi media đến
    # (host lấy từ TCP connection; video_port và audio_port client tự báo)
    host:        str = ""
    video_port:  int = 0
    audio_port:  int = 0
    joined_at:   float = field(default_factory=time.monotonic)

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id":    self.user_id,
            "role":       self.role,
            "full_name":  self.full_name,
            "host":       self.host,
            "video_port": self.video_port,
            "audio_port": self.audio_port,
        }


@dataclass
class CallRoom:
    """Phòng gọi video gắn với một interview_id."""
    interview_id:   int
    created_at:     float = field(default_factory=time.monotonic)
    participants:   dict[int, Participant] = field(default_factory=dict)
    # Trạng thái: waiting | active | ended
    status:         str = "waiting"

    def is_expired(self) -> bool:
        return (time.monotonic() - self.created_at) > CALL_TTL_SECONDS

    def participant_list(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self.participants.values()]

    def peers_of(self, user_id: int) -> list[dict[str, Any]]:
        """Trả danh sách participant khác (để client biết gửi media đến đâu)."""
        return [
            p.to_dict()
            for uid, p in self.participants.items()
            if uid != user_id and p.host and p.video_port
        ]


class CallManager:
    """Singleton quản lý tất cả phòng gọi.

    Usage:
        cm = CallManager.instance()
        room = cm.get_or_create_room(interview_id)
    """

    _instance: "CallManager | None" = None
    _class_lock = threading.Lock()

    def __new__(cls) -> "CallManager":
        with cls._class_lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._rooms: dict[int, CallRoom] = {}
                obj._lock  = threading.RLock()
                cls._instance = obj
        return cls._instance

    @classmethod
    def instance(cls) -> "CallManager":
        return cls()

    # ── Room lifecycle ────────────────────────────────────────────────────

    def get_or_create_room(self, interview_id: int) -> CallRoom:
        with self._lock:
            self._evict_expired()
            if interview_id not in self._rooms:
                if len(self._rooms) >= MAX_ROOMS:
                    logger.warning("CallManager: MAX_ROOMS reached, evicting oldest")
                    oldest = min(self._rooms.values(), key=lambda r: r.created_at)
                    del self._rooms[oldest.interview_id]
                self._rooms[interview_id] = CallRoom(interview_id=interview_id)
                logger.info("CallManager: created room for interview_id=%d", interview_id)
            return self._rooms[interview_id]

    def get_room(self, interview_id: int) -> CallRoom | None:
        with self._lock:
            return self._rooms.get(interview_id)

    def close_room(self, interview_id: int) -> None:
        with self._lock:
            room = self._rooms.pop(interview_id, None)
            if room:
                logger.info(
                    "CallManager: closed room interview_id=%d (had %d participants)",
                    interview_id, len(room.participants),
                )

    # ── Participant management ────────────────────────────────────────────

    def join(
        self,
        interview_id: int,
        user_id:      int,
        role:         str,
        full_name:    str,
        host:         str,
        video_port:   int,
        audio_port:   int,
    ) -> CallRoom | None:
        """Thêm participant vào phòng. Trả None nếu phòng đầy."""
        with self._lock:
            room = self.get_or_create_room(interview_id)
            if (
                user_id not in room.participants
                and len(room.participants) >= PARTICIPANT_LIMIT
            ):
                logger.warning(
                    "CallManager: room %d full (%d/%d)",
                    interview_id, len(room.participants), PARTICIPANT_LIMIT,
                )
                return None
            room.participants[user_id] = Participant(
                user_id=user_id, role=role, full_name=full_name,
                host=host, video_port=video_port, audio_port=audio_port,
            )
            if len(room.participants) >= 2:
                room.status = "active"
            logger.info(
                "CallManager: user_id=%d joined room %d (total=%d)",
                user_id, interview_id, len(room.participants),
            )
            return room

    def leave(self, interview_id: int, user_id: int) -> CallRoom | None:
        """Xóa participant khỏi phòng. Trả room còn lại (hoặc None)."""
        with self._lock:
            room = self._rooms.get(interview_id)
            if room is None:
                return None
            room.participants.pop(user_id, None)
            logger.info(
                "CallManager: user_id=%d left room %d (remaining=%d)",
                user_id, interview_id, len(room.participants),
            )
            if not room.participants:
                room.status = "ended"
                del self._rooms[interview_id]
                return None
            if len(room.participants) < 2:
                room.status = "waiting"
            return room

    # ── Housekeeping ──────────────────────────────────────────────────────

    def _evict_expired(self) -> None:
        """Phải gọi trong _lock."""
        expired = [iid for iid, r in self._rooms.items() if r.is_expired()]
        for iid in expired:
            del self._rooms[iid]
            logger.debug("CallManager: evicted expired room interview_id=%d", iid)

    def active_count(self) -> int:
        with self._lock:
            return len(self._rooms)


# Module-level singleton
call_manager = CallManager.instance()
