"""
tests.network.test_video_call_signaling
========================================
Kiểm thử đơn vị cho video call signaling: JOIN_CALL, LEAVE_CALL
và CallManager (call room management).

Bao phủ:
  - JOIN_CALL thành công (candidate/company/expert)
  - Phân quyền: chỉ participant được join
  - Chặn người ngoài đoán interview_id
  - Room status: waiting → active
  - peers trả về đúng địa chỉ
  - LEAVE_CALL: room cleanup, trả remaining
  - LEAVE_CALL room ended khi hết người
  - CallManager: create/join/leave/evict/limit
  - Dispatch routing cho JOIN_CALL/LEAVE_CALL
  - Không ảnh hưởng các actions Phase 1-3
"""

from __future__ import annotations

import sqlite3
import time

import pytest

from app.utils.helpers import hash_password
from server.network.call_manager import CallManager, PARTICIPANT_LIMIT
from server.network.handlers import handle_join_call, handle_leave_call, dispatch
from server.network.session_manager import TCPSessionManager


# ══════════════════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def clean_sessions():
    mgr = TCPSessionManager.instance()
    with mgr._store_lock:
        mgr._sessions.clear()
    yield mgr
    with mgr._store_lock:
        mgr._sessions.clear()


@pytest.fixture(autouse=True)
def clean_call_rooms():
    """Reset CallManager singleton between tests."""
    cm = CallManager.instance()
    with cm._lock:
        cm._rooms.clear()
    yield cm
    with cm._lock:
        cm._rooms.clear()


@pytest.fixture()
def call_db():
    """In-memory DB với users + interviews + interview_participants."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'candidate',
            is_active INTEGER NOT NULL DEFAULT 1,
            is_deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE interviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER NOT NULL,
            company_id INTEGER,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'scheduled',
            scheduled_at TEXT NOT NULL DEFAULT '2026-12-25 10:00:00',
            duration_min INTEGER NOT NULL DEFAULT 60
        );
        CREATE TABLE interview_participants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            interview_id INTEGER NOT NULL,
            expert_id INTEGER NOT NULL,
            role TEXT NOT NULL DEFAULT 'interviewer',
            UNIQUE(interview_id, expert_id)
        );
    """)
    conn.commit()
    return conn


def _add_user(conn, email, role, full_name="Test"):
    h = hash_password("Test1!")
    un = email.replace("@", "_").replace(".", "_")
    conn.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active) "
        "VALUES(?,?,?,?,?,1)", (un, email, h, full_name, role)
    )
    conn.commit()
    return conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]


def _add_interview(conn, candidate_id, company_id, status="scheduled"):
    conn.execute(
        "INSERT INTO interviews(candidate_id,company_id,title,status) VALUES(?,?,?,?)",
        (candidate_id, company_id, "Test Interview", status),
    )
    conn.commit()
    return conn.execute(
        "SELECT id FROM interviews WHERE candidate_id=? AND company_id=?",
        (candidate_id, company_id),
    ).fetchone()["id"]


def _make_token(user_id, email, role, full_name="Test"):
    return TCPSessionManager.instance().create_session(
        user_id, email, full_name, role
    )


def _join(conn, user_id, email, role, iv_id, host="127.0.0.1",
          vport=7001, aport=7002):
    token = _make_token(user_id, email, role)
    return handle_join_call({
        "session_token": token,
        "interview_id":  iv_id,
        "video_port":    vport,
        "audio_port":    aport,
        "host":          host,
    }, connection=conn), token


# ══════════════════════════════════════════════════════════════════════════════
# CallManager unit tests
# ══════════════════════════════════════════════════════════════════════════════

class TestCallManager:
    def test_create_room(self, clean_call_rooms):
        cm = clean_call_rooms
        room = cm.get_or_create_room(1)
        assert room.interview_id == 1
        assert room.status == "waiting"
        assert len(room.participants) == 0

    def test_join_adds_participant(self, clean_call_rooms):
        cm = clean_call_rooms
        room = cm.join(1, 10, "candidate", "Alice",
                       "127.0.0.1", 7001, 7002)
        assert room is not None
        assert 10 in room.participants
        assert room.status == "waiting"  # only 1 person

    def test_two_participants_activates_room(self, clean_call_rooms):
        cm = clean_call_rooms
        cm.join(1, 10, "candidate", "Alice", "127.0.0.1", 7001, 7002)
        room = cm.join(1, 20, "company",   "Bob",   "127.0.0.1", 7003, 7004)
        assert room.status == "active"

    def test_peers_of_excludes_self(self, clean_call_rooms):
        cm = clean_call_rooms
        cm.join(1, 10, "candidate", "Alice", "127.0.0.1", 7001, 7002)
        cm.join(1, 20, "company",   "Bob",   "192.168.1.5", 7003, 7004)
        room = cm.get_room(1)
        peers = room.peers_of(10)
        assert len(peers) == 1
        assert peers[0]["user_id"] == 20
        assert peers[0]["host"] == "192.168.1.5"

    def test_leave_removes_participant(self, clean_call_rooms):
        cm = clean_call_rooms
        cm.join(1, 10, "candidate", "Alice", "127.0.0.1", 7001, 7002)
        cm.join(1, 20, "company",   "Bob",   "127.0.0.1", 7003, 7004)
        room = cm.leave(1, 10)
        assert room is not None
        assert 10 not in room.participants
        assert room.status == "waiting"  # only 1 left

    def test_leave_last_person_ends_room(self, clean_call_rooms):
        cm = clean_call_rooms
        cm.join(1, 10, "candidate", "Alice", "127.0.0.1", 7001, 7002)
        result = cm.leave(1, 10)
        assert result is None
        assert cm.get_room(1) is None

    def test_room_participant_limit(self, clean_call_rooms):
        cm = clean_call_rooms
        for i in range(PARTICIPANT_LIMIT):
            room = cm.join(42, i + 1, "expert", f"User{i}",
                           "127.0.0.1", 7001 + i * 2, 7002 + i * 2)
            assert room is not None
        # One more should fail
        result = cm.join(42, 999, "expert", "Extra",
                         "127.0.0.1", 8001, 8002)
        assert result is None

    def test_expired_room_evicted(self, clean_call_rooms):
        from server.network.call_manager import CALL_TTL_SECONDS
        cm = clean_call_rooms
        cm.join(99, 1, "candidate", "X", "127.0.0.1", 7001, 7002)
        room = cm.get_room(99)
        # Backdate creation
        with cm._lock:
            room.created_at = time.monotonic() - CALL_TTL_SECONDS - 1
        # Trigger eviction by creating another room
        cm.get_or_create_room(100)
        assert cm.get_room(99) is None


# ══════════════════════════════════════════════════════════════════════════════
# JOIN_CALL handler
# ══════════════════════════════════════════════════════════════════════════════

class TestJoinCall:
    def test_candidate_can_join_own_interview(self, call_db):
        cid  = _add_user(call_db, "c@vc.com", "candidate", "Candidate")
        comp = _add_user(call_db, "co@vc.com", "company",   "Company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        (data, err), _ = _join(call_db, cid, "c@vc.com", "candidate", iv)
        assert err is None
        assert data["interview_id"] == iv

    def test_company_can_join_own_interview(self, call_db):
        cid  = _add_user(call_db, "c2@vc.com", "candidate")
        comp = _add_user(call_db, "co2@vc.com", "company")
        iv   = _add_interview(call_db, cid, comp, "in_progress")
        (data, err), _ = _join(call_db, comp, "co2@vc.com", "company", iv)
        assert err is None

    def test_expert_can_join_assigned_interview(self, call_db):
        cid  = _add_user(call_db, "c3@vc.com",  "candidate")
        comp = _add_user(call_db, "co3@vc.com",  "company")
        exp  = _add_user(call_db, "ex3@vc.com",  "expert")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        call_db.execute(
            "INSERT INTO interview_participants(interview_id,expert_id) VALUES(?,?)",
            (iv, exp),
        )
        call_db.commit()
        (data, err), _ = _join(call_db, exp, "ex3@vc.com", "expert", iv)
        assert err is None

    def test_outsider_candidate_blocked(self, call_db):
        """Candidate không liên quan không được join."""
        cid   = _add_user(call_db, "c4@vc.com",  "candidate")
        other = _add_user(call_db, "c5@vc.com",  "candidate")
        comp  = _add_user(call_db, "co4@vc.com",  "company")
        iv    = _add_interview(call_db, cid, comp, "scheduled")
        (data, err), _ = _join(call_db, other, "c5@vc.com", "candidate", iv)
        assert err is not None

    def test_wrong_interview_id_blocked(self, call_db):
        cid  = _add_user(call_db, "c6@vc.com",  "candidate")
        comp = _add_user(call_db, "co5@vc.com",  "company")
        _add_interview(call_db, cid, comp)
        (data, err), _ = _join(call_db, cid, "c6@vc.com", "candidate", 9999)
        assert err is not None

    def test_cannot_join_completed_interview(self, call_db):
        cid  = _add_user(call_db, "c7@vc.com",  "candidate")
        comp = _add_user(call_db, "co6@vc.com",  "company")
        iv   = _add_interview(call_db, cid, comp, "completed")
        (data, err), _ = _join(call_db, cid, "c7@vc.com", "candidate", iv)
        assert err is not None
        assert "trạng thái" in err.lower() or "scheduled" in err.lower() or "in_progress" in err.lower()

    def test_no_token_blocked(self, call_db):
        _, err = handle_join_call(
            {"session_token": "", "interview_id": 1,
             "video_port": 7001, "audio_port": 7002, "host": "127.0.0.1"},
            connection=call_db,
        )
        assert err is not None

    def test_bad_port_blocked(self, call_db):
        cid  = _add_user(call_db, "c8@vc.com",  "candidate")
        comp = _add_user(call_db, "co7@vc.com",  "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        token = _make_token(cid, "c8@vc.com", "candidate")
        _, err = handle_join_call({
            "session_token": token,
            "interview_id":  iv,
            "video_port":    80,   # < 1024 — invalid
            "audio_port":    7002,
            "host":          "127.0.0.1",
        }, connection=call_db)
        assert err is not None

    def test_same_port_video_audio_blocked(self, call_db):
        cid  = _add_user(call_db, "c9@vc.com",  "candidate")
        comp = _add_user(call_db, "co8@vc.com",  "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        token = _make_token(cid, "c9@vc.com", "candidate")
        _, err = handle_join_call({
            "session_token": token, "interview_id": iv,
            "video_port": 7001, "audio_port": 7001,  # same!
            "host": "127.0.0.1",
        }, connection=call_db)
        assert err is not None

    def test_two_participants_see_peers(self, call_db):
        cid  = _add_user(call_db, "ca@vc.com", "candidate", "Alice")
        comp = _add_user(call_db, "cb@vc.com", "company",   "Bob")
        iv   = _add_interview(call_db, cid, comp, "scheduled")

        (d1, e1), _ = _join(call_db, cid,  "ca@vc.com", "candidate", iv,
                             "192.168.1.1", 7001, 7002)
        assert e1 is None
        assert d1["room_status"] == "waiting"
        assert d1["peers"] == []  # alone

        (d2, e2), _ = _join(call_db, comp, "cb@vc.com", "company", iv,
                             "192.168.1.2", 7003, 7004)
        assert e2 is None
        assert d2["room_status"] == "active"
        assert len(d2["peers"]) == 1
        peer = d2["peers"][0]
        assert peer["host"] == "192.168.1.1"
        assert peer["video_port"] == 7001


# ══════════════════════════════════════════════════════════════════════════════
# LEAVE_CALL handler
# ══════════════════════════════════════════════════════════════════════════════

class TestLeaveCall:
    def test_leave_success(self, call_db):
        cid  = _add_user(call_db, "lc@vc.com",  "candidate")
        comp = _add_user(call_db, "lco@vc.com",  "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")

        (_, _), tok = _join(call_db, cid, "lc@vc.com", "candidate", iv)
        (_, _), tok2 = _join(call_db, comp, "lco@vc.com", "company", iv,
                              vport=7003, aport=7004)

        data, err = handle_leave_call(
            {"session_token": tok, "interview_id": iv},
            connection=call_db,
        )
        assert err is None
        assert data["remaining"] == 1
        assert data["room_status"] == "waiting"

    def test_leave_last_person_ends_room(self, call_db):
        cid  = _add_user(call_db, "ll@vc.com",  "candidate")
        comp = _add_user(call_db, "lco2@vc.com", "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")

        (_, _), tok = _join(call_db, cid, "ll@vc.com", "candidate", iv)
        data, err = handle_leave_call(
            {"session_token": tok, "interview_id": iv},
            connection=call_db,
        )
        assert err is None
        assert data["room_status"] == "ended"
        assert data["remaining"] == 0

    def test_leave_nonexistent_room_ok(self, call_db):
        cid = _add_user(call_db, "ln@vc.com", "candidate")
        tok = _make_token(cid, "ln@vc.com", "candidate")
        # Room 9999 never created — should return gracefully
        data, err = handle_leave_call(
            {"session_token": tok, "interview_id": 9999},
            connection=call_db,
        )
        assert err is None

    def test_leave_no_token_blocked(self, call_db):
        _, err = handle_leave_call(
            {"session_token": "", "interview_id": 1},
            connection=call_db,
        )
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# Dispatch routing
# ══════════════════════════════════════════════════════════════════════════════

class TestDispatchVideoCall:
    def _d(self, action, payload, call_db):
        return dispatch(action, payload,
                        bind_host="127.0.0.1", bind_port=5055,
                        connection=call_db)

    def test_join_call_route(self, call_db):
        cid  = _add_user(call_db, "dr@vc.com", "candidate")
        comp = _add_user(call_db, "drc@vc.com", "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        token = _make_token(cid, "dr@vc.com", "candidate")
        data, err = self._d("JOIN_CALL", {
            "session_token": token, "interview_id": iv,
            "video_port": 7001, "audio_port": 7002, "host": "127.0.0.1",
        }, call_db)
        assert err is None

    def test_leave_call_route(self, call_db):
        cid  = _add_user(call_db, "dr2@vc.com", "candidate")
        comp = _add_user(call_db, "drc2@vc.com", "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        token = _make_token(cid, "dr2@vc.com", "candidate")
        # Join first
        self._d("JOIN_CALL", {
            "session_token": token, "interview_id": iv,
            "video_port": 7001, "audio_port": 7002, "host": "127.0.0.1",
        }, call_db)
        data, err = self._d("LEAVE_CALL", {
            "session_token": token, "interview_id": iv,
        }, call_db)
        assert err is None

    def test_case_insensitive(self, call_db):
        cid  = _add_user(call_db, "ci@vc.com", "candidate")
        comp = _add_user(call_db, "cic@vc.com", "company")
        iv   = _add_interview(call_db, cid, comp, "scheduled")
        token = _make_token(cid, "ci@vc.com", "candidate")
        for action in ("join_call", "JOIN_CALL", "Join_Call"):
            data, err = self._d(action, {
                "session_token": token, "interview_id": iv,
                "video_port": 7001, "audio_port": 7002, "host": "127.0.0.1",
            }, call_db)
            assert err is None, f"Failed for action={action!r}: {err}"
            # Leave to allow re-join in next iteration
            self._d("LEAVE_CALL", {
                "session_token": token, "interview_id": iv,
            }, call_db)

    def test_existing_actions_unaffected(self, call_db):
        """JOIN_CALL/LEAVE_CALL không ảnh hưởng các actions Phase 1-3."""
        # PING vẫn hoạt động
        data, err = self._d("PING", {}, call_db)
        assert err is None
        assert data["message"] == "PONG"
