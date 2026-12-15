"""Bounded, metadata-only activity history for one TCP server instance."""
from collections import deque
from datetime import datetime
from threading import RLock
import re

_LIMIT = 500
# Only numeric business identifiers; never retain free text, answers, documents,
# credentials, tokens or raw response/error messages.
_ID_FIELDS = frozenset(("id", "job_id", "position_id", "job_posting_id",
    "application_id", "candidate_id", "expert_id", "exam_id", "exam_paper_id",
    "session_id", "interview_id", "invitation_id", "question_id",
    "answer_id", "contract_id", "task_id", "skill_id", "result_id"))

def _ids(data):
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items()
            if key in _ID_FIELDS and type(value) is int and 0 < value < 2**63}

def _fields(data):
    return sorted(key for key in data if isinstance(key, str) and
                  re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,47}", key))[:30] if isinstance(data, dict) else []

class ActivityLog:
    def __init__(self):
        self._lock = RLock()
        self._entries = deque(maxlen=_LIMIT)
        self._peers = {}

    def connect(self, peer):
        with self._lock:
            self._peers[peer] = None

    def disconnect(self, peer):
        with self._lock:
            self._peers.pop(peer, None)

    def record(self, peer, action, request_id, actor, payload, data, success, latency_ms, delivered=True):
        if action.upper() == "TCP_ACTIVITY_LIST":
            return
        entry = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "action": action[:100], "request_id": request_id[:128],
            "peer": peer, "user_id": actor.user_id if actor else None,
            "account": actor.full_name[:160] if actor else "Chưa xác thực",
            "email": actor.email[:160] if actor else "",
            "role": actor.role if actor else "",
            "success": bool(success), "response_received": bool(delivered),
            "latency_ms": round(latency_ms, 1),
            "error": None if success else ("SERVER_ERROR" if delivered else "SEND_ERROR"),
            "payload": {key: "***" for key in _fields(payload)},
            "response_fields": _fields(data),
            "object_ids": {**_ids(payload), **_ids(data)},
        }
        with self._lock:
            if peer in self._peers:
                if actor:
                    self._peers[peer] = actor.user_id
                if action.upper() == "LOGOUT" and success:
                    self._peers[peer] = None
            self._entries.append(entry)

    def snapshot(self, actor):
        if actor is None:
            return {}, "Phiên TCP không hợp lệ hoặc đã hết hạn."
        with self._lock:
            admin = actor.role == "admin"
            entries = [dict(e, payload=dict(e["payload"]),
                            response_fields=list(e["response_fields"]),
                            object_ids=dict(e["object_ids"]))
                       for e in reversed(self._entries)
                       if admin or e["user_id"] == actor.user_id]
            count = len(self._peers) if admin else sum(
                uid == actor.user_id for uid in self._peers.values())
            return {"entries": entries, "active_connections": count,
                    "scope": "all" if admin else "own", "limit": _LIMIT}, None
