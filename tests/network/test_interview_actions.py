"""
tests.network.test_interview_actions
======================================
Kiểm thử đơn vị cho 6 interview TCP actions (Phase 3).

Bao phủ:
  - LIST_MY_INTERVIEWS: candidate/company/expert/wrong-role
  - SCHEDULE_INTERVIEW: success, bad candidate_id, missing title, wrong role
  - INTERVIEW_DETAIL: access control per role, participants, evaluations
  - UPDATE_INTERVIEW_STATUS: transitions, role guard, invalid status
  - SUBMIT_INTERVIEW_EVALUATION: expert guard, score validation, upsert
  - COMPANY_INTERVIEW_RESULTS: ownership check, with/without filter
  - Dispatch routing cho tất cả actions mới
"""

from __future__ import annotations

import sqlite3
from app.utils.helpers import hash_password
from server.network.handlers import (
    handle_list_my_interviews,
    handle_schedule_interview,
    handle_interview_detail,
    handle_update_interview_status,
    handle_submit_interview_evaluation,
    handle_company_interview_results,
    dispatch,
)
from server.network.session_manager import TCPSessionManager

import pytest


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


@pytest.fixture()
def iv_db():
    """In-memory DB với đủ bảng cho interview flow."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE, email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL, full_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'candidate',
            is_active INTEGER NOT NULL DEFAULT 1,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE company_expert_contracts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES users(id),
            expert_id INTEGER NOT NULL REFERENCES users(id),
            contract_code TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'active',
            start_date TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE interviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER NOT NULL REFERENCES users(id),
            company_id INTEGER REFERENCES users(id),
            title TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'scheduled'
                CHECK(status IN ('scheduled','in_progress','completed','cancelled','no_show')),
            scheduled_at TEXT NOT NULL,
            duration_min INTEGER NOT NULL DEFAULT 60,
            meeting_url TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE interview_participants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            interview_id INTEGER NOT NULL REFERENCES interviews(id),
            expert_id INTEGER NOT NULL REFERENCES users(id),
            role TEXT NOT NULL DEFAULT 'interviewer',
            joined_at TEXT,
            UNIQUE(interview_id, expert_id)
        );
        CREATE TABLE interview_evaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            interview_id INTEGER NOT NULL REFERENCES interviews(id),
            expert_id INTEGER NOT NULL REFERENCES users(id),
            technical_score INTEGER,
            communication_score INTEGER,
            problem_solving_score INTEGER,
            overall_rating INTEGER,
            feedback TEXT,
            recommendation TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE(interview_id, expert_id)
        );
    """)
    conn.commit()
    return conn


def _add_user(conn, email, role, full_name="Test"):
    h = hash_password("Test1234!")
    un = email.replace("@", "_").replace(".", "_")
    conn.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active) "
        "VALUES(?,?,?,?,?,1)", (un, email, h, full_name, role)
    )
    conn.commit()
    return conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]


def _add_contract(conn, company_id, expert_id, code, status="active"):
    conn.execute(
        "INSERT INTO company_expert_contracts "
        "(company_id,expert_id,contract_code,status) VALUES(?,?,?,?)",
        (company_id, expert_id, code, status),
    )
    conn.commit()
    return conn.execute(
        "SELECT id FROM company_expert_contracts WHERE contract_code=?", (code,)
    ).fetchone()["id"]


def _add_interview(conn, candidate_id, company_id, title="Test Interview",
                   status="scheduled"):
    conn.execute(
        "INSERT INTO interviews(candidate_id,company_id,title,status,scheduled_at) "
        "VALUES(?,?,?,?,?)",
        (candidate_id, company_id, title, status, "2026-12-15 10:00:00"),
    )
    conn.commit()
    return conn.execute(
        "SELECT id FROM interviews WHERE candidate_id=? AND title=?",
        (candidate_id, title),
    ).fetchone()["id"]


def _make_token(user_id, email, role):
    return TCPSessionManager.instance().create_session(user_id, email, "Name", role)


# ══════════════════════════════════════════════════════════════════════════════
# LIST_MY_INTERVIEWS
# ══════════════════════════════════════════════════════════════════════════════

class TestListMyInterviews:
    def test_candidate_sees_own(self, iv_db):
        cid = _add_user(iv_db, "c@iv.com", "candidate")
        comp = _add_user(iv_db, "co@iv.com", "company")
        _add_interview(iv_db, cid, comp, "My Interview")
        token = _make_token(cid, "c@iv.com", "candidate")
        data, err = handle_list_my_interviews({"session_token": token}, connection=iv_db)
        assert err is None
        assert len(data["interviews"]) == 1
        assert data["interviews"][0]["title"] == "My Interview"

    def test_company_sees_own(self, iv_db):
        cid = _add_user(iv_db, "c2@iv.com", "candidate")
        comp = _add_user(iv_db, "co2@iv.com", "company")
        _add_interview(iv_db, cid, comp, "Company Interview")
        token = _make_token(comp, "co2@iv.com", "company")
        data, err = handle_list_my_interviews({"session_token": token}, connection=iv_db)
        assert err is None
        assert len(data["interviews"]) == 1

    def test_expert_sees_assigned(self, iv_db):
        cid  = _add_user(iv_db, "c3@iv.com", "candidate")
        comp = _add_user(iv_db, "co3@iv.com", "company")
        exp  = _add_user(iv_db, "e3@iv.com",  "expert")
        iid  = _add_interview(iv_db, cid, comp, "Expert Interview")
        iv_db.execute(
            "INSERT INTO interview_participants(interview_id,expert_id,role) VALUES(?,?,?)",
            (iid, exp, "interviewer"),
        )
        iv_db.commit()
        token = _make_token(exp, "e3@iv.com", "expert")
        data, err = handle_list_my_interviews({"session_token": token}, connection=iv_db)
        assert err is None
        assert len(data["interviews"]) == 1

    def test_candidate_no_token(self, iv_db):
        _, err = handle_list_my_interviews({"session_token": ""}, connection=iv_db)
        assert err is not None

    def test_wrong_role_returns_error(self, iv_db):
        admin_id = _add_user(iv_db, "a@iv.com", "admin")
        token = _make_token(admin_id, "a@iv.com", "admin")
        _, err = handle_list_my_interviews({"session_token": token}, connection=iv_db)
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# SCHEDULE_INTERVIEW
# ══════════════════════════════════════════════════════════════════════════════

class TestScheduleInterview:
    def test_success(self, iv_db):
        cid  = _add_user(iv_db, "cs@iv.com", "candidate")
        comp = _add_user(iv_db, "cos@iv.com", "company")
        token = _make_token(comp, "cos@iv.com", "company")
        data, err = handle_schedule_interview({
            "session_token": token,
            "candidate_id":  cid,
            "title":         "Phỏng vấn kỹ thuật",
            "scheduled_at":  "2026-12-20 14:00:00",
            "duration_min":  45,
        }, connection=iv_db)
        assert err is None
        assert data["interview"]["candidate_id"] == cid
        # DB has the record
        row = iv_db.execute("SELECT * FROM interviews WHERE title=?",
                            ("Phỏng vấn kỹ thuật",)).fetchone()
        assert row is not None
        assert row["status"] == "scheduled"

    def test_with_expert(self, iv_db):
        cid  = _add_user(iv_db, "cse@iv.com", "candidate")
        comp = _add_user(iv_db, "coe@iv.com", "company")
        exp  = _add_user(iv_db, "exe@iv.com",  "expert")
        _add_contract(iv_db, comp, exp, "C-SE-001")
        token = _make_token(comp, "coe@iv.com", "company")
        data, err = handle_schedule_interview({
            "session_token": token,
            "candidate_id":  cid,
            "title":         "With Expert",
            "scheduled_at":  "2026-12-20 15:00:00",
            "expert_ids":    [exp],
        }, connection=iv_db)
        assert err is None
        assert exp in data["experts_added"]

    def test_candidate_cannot_schedule(self, iv_db):
        cid = _add_user(iv_db, "cc2@iv.com", "candidate")
        token = _make_token(cid, "cc2@iv.com", "candidate")
        _, err = handle_schedule_interview({
            "session_token": token, "candidate_id": 999,
            "title": "X", "scheduled_at": "2026-12-20 10:00:00",
        }, connection=iv_db)
        assert err is not None

    def test_bad_candidate_id(self, iv_db):
        comp = _add_user(iv_db, "co4@iv.com", "company")
        token = _make_token(comp, "co4@iv.com", "company")
        _, err = handle_schedule_interview({
            "session_token": token, "candidate_id": 9999,
            "title": "X", "scheduled_at": "2026-12-20 10:00:00",
        }, connection=iv_db)
        assert err is not None

    def test_empty_title(self, iv_db):
        cid  = _add_user(iv_db, "cet@iv.com", "candidate")
        comp = _add_user(iv_db, "cot@iv.com", "company")
        token = _make_token(comp, "cot@iv.com", "company")
        _, err = handle_schedule_interview({
            "session_token": token, "candidate_id": cid,
            "title": "", "scheduled_at": "2026-12-20 10:00:00",
        }, connection=iv_db)
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# INTERVIEW_DETAIL
# ══════════════════════════════════════════════════════════════════════════════

class TestInterviewDetail:
    def test_candidate_own(self, iv_db):
        cid  = _add_user(iv_db, "cid@iv.com", "candidate")
        comp = _add_user(iv_db, "coid@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp)
        token = _make_token(cid, "cid@iv.com", "candidate")
        data, err = handle_interview_detail({
            "session_token": token, "interview_id": iid,
        }, connection=iv_db)
        assert err is None
        assert data["interview"]["id"] == iid

    def test_candidate_cannot_see_other(self, iv_db):
        cid  = _add_user(iv_db, "cid2@iv.com", "candidate")
        cid2 = _add_user(iv_db, "cid3@iv.com", "candidate")
        comp = _add_user(iv_db, "coid2@iv.com", "company")
        iid  = _add_interview(iv_db, cid2, comp)
        token = _make_token(cid, "cid2@iv.com", "candidate")
        _, err = handle_interview_detail({
            "session_token": token, "interview_id": iid,
        }, connection=iv_db)
        assert err is not None

    def test_bad_interview_id(self, iv_db):
        cid = _add_user(iv_db, "cb@iv.com", "candidate")
        token = _make_token(cid, "cb@iv.com", "candidate")
        _, err = handle_interview_detail({
            "session_token": token, "interview_id": -5,
        }, connection=iv_db)
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# UPDATE_INTERVIEW_STATUS
# ══════════════════════════════════════════════════════════════════════════════

class TestUpdateInterviewStatus:
    def test_company_scheduled_to_in_progress(self, iv_db):
        cid  = _add_user(iv_db, "cu@iv.com", "candidate")
        comp = _add_user(iv_db, "cou@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp, status="scheduled")
        token = _make_token(comp, "cou@iv.com", "company")
        data, err = handle_update_interview_status({
            "session_token": token, "interview_id": iid, "status": "in_progress",
        }, connection=iv_db)
        assert err is None
        assert data["new_status"] == "in_progress"
        row = iv_db.execute("SELECT status FROM interviews WHERE id=?", (iid,)).fetchone()
        assert row["status"] == "in_progress"

    def test_invalid_transition(self, iv_db):
        cid  = _add_user(iv_db, "cu2@iv.com", "candidate")
        comp = _add_user(iv_db, "cou2@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp, status="completed")
        token = _make_token(comp, "cou2@iv.com", "company")
        _, err = handle_update_interview_status({
            "session_token": token, "interview_id": iid, "status": "scheduled",
        }, connection=iv_db)
        assert err is not None

    def test_candidate_cannot_update(self, iv_db):
        cid  = _add_user(iv_db, "cu3@iv.com", "candidate")
        comp = _add_user(iv_db, "cou3@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp)
        token = _make_token(cid, "cu3@iv.com", "candidate")
        _, err = handle_update_interview_status({
            "session_token": token, "interview_id": iid, "status": "in_progress",
        }, connection=iv_db)
        assert err is not None

    def test_invalid_status_string(self, iv_db):
        comp = _add_user(iv_db, "cou4@iv.com", "company")
        cid  = _add_user(iv_db, "cu4@iv.com", "candidate")
        iid  = _add_interview(iv_db, cid, comp)
        token = _make_token(comp, "cou4@iv.com", "company")
        _, err = handle_update_interview_status({
            "session_token": token, "interview_id": iid, "status": "flying",
        }, connection=iv_db)
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# SUBMIT_INTERVIEW_EVALUATION
# ══════════════════════════════════════════════════════════════════════════════

class TestSubmitInterviewEvaluation:
    def _base_payload(self, token, iid):
        return {
            "session_token":        token,
            "interview_id":         iid,
            "technical_score":      4,
            "communication_score":  4,
            "problem_solving_score":4,
            "overall_rating":       4,
            "recommendation":       "hire",
            "feedback":             "Tốt",
        }

    def test_success(self, iv_db):
        cid  = _add_user(iv_db, "ce@iv.com", "candidate")
        comp = _add_user(iv_db, "coe@iv.com", "company")
        exp  = _add_user(iv_db, "ee@iv.com", "expert")
        iid  = _add_interview(iv_db, cid, comp, status="in_progress")
        iv_db.execute(
            "INSERT INTO interview_participants(interview_id,expert_id,role) VALUES(?,?,?)",
            (iid, exp, "interviewer"),
        )
        iv_db.commit()
        token = _make_token(exp, "ee@iv.com", "expert")
        data, err = handle_submit_interview_evaluation(
            self._base_payload(token, iid), connection=iv_db
        )
        assert err is None
        row = iv_db.execute(
            "SELECT * FROM interview_evaluations WHERE interview_id=? AND expert_id=?",
            (iid, exp),
        ).fetchone()
        assert row is not None
        assert row["overall_rating"] == 4

    def test_upsert(self, iv_db):
        """Expert nộp lại phải cập nhật chứ không tạo bản ghi mới."""
        cid  = _add_user(iv_db, "cu5@iv.com", "candidate")
        comp = _add_user(iv_db, "cou5@iv.com", "company")
        exp  = _add_user(iv_db, "eu5@iv.com", "expert")
        iid  = _add_interview(iv_db, cid, comp, status="in_progress")
        iv_db.execute(
            "INSERT INTO interview_participants(interview_id,expert_id,role) VALUES(?,?,?)",
            (iid, exp, "interviewer"),
        )
        iv_db.commit()
        token = _make_token(exp, "eu5@iv.com", "expert")
        payload = self._base_payload(token, iid)
        handle_submit_interview_evaluation(payload, connection=iv_db)
        payload["overall_rating"] = 5
        payload["recommendation"] = "strong_hire"
        data, err = handle_submit_interview_evaluation(payload, connection=iv_db)
        assert err is None
        count = iv_db.execute(
            "SELECT COUNT(*) FROM interview_evaluations WHERE interview_id=? AND expert_id=?",
            (iid, exp),
        ).fetchone()[0]
        assert count == 1  # upsert, không tạo thêm

    def test_non_assigned_expert(self, iv_db):
        cid  = _add_user(iv_db, "cn@iv.com", "candidate")
        comp = _add_user(iv_db, "con@iv.com", "company")
        exp  = _add_user(iv_db, "en@iv.com", "expert")
        iid  = _add_interview(iv_db, cid, comp, status="in_progress")
        # Expert NOT added to participants
        token = _make_token(exp, "en@iv.com", "expert")
        _, err = handle_submit_interview_evaluation(
            self._base_payload(token, iid), connection=iv_db
        )
        assert err is not None

    def test_bad_score(self, iv_db):
        cid  = _add_user(iv_db, "cb2@iv.com", "candidate")
        comp = _add_user(iv_db, "cob2@iv.com", "company")
        exp  = _add_user(iv_db, "eb2@iv.com", "expert")
        iid  = _add_interview(iv_db, cid, comp, status="in_progress")
        iv_db.execute(
            "INSERT INTO interview_participants(interview_id,expert_id,role) VALUES(?,?,?)",
            (iid, exp, "interviewer"),
        )
        iv_db.commit()
        token = _make_token(exp, "eb2@iv.com", "expert")
        payload = self._base_payload(token, iid)
        payload["technical_score"] = 10  # out of range
        _, err = handle_submit_interview_evaluation(payload, connection=iv_db)
        assert err is not None

    def test_company_cannot_submit_evaluation(self, iv_db):
        cid  = _add_user(iv_db, "cc3@iv.com", "candidate")
        comp = _add_user(iv_db, "co3@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp, status="in_progress")
        token = _make_token(comp, "co3@iv.com", "company")
        payload = self._base_payload(token, iid)
        _, err = handle_submit_interview_evaluation(payload, connection=iv_db)
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# COMPANY_INTERVIEW_RESULTS
# ══════════════════════════════════════════════════════════════════════════════

class TestCompanyInterviewResults:
    def test_all_interviews(self, iv_db):
        cid  = _add_user(iv_db, "cr@iv.com", "candidate")
        comp = _add_user(iv_db, "cor@iv.com", "company")
        _add_interview(iv_db, cid, comp, "IV 1")
        _add_interview(iv_db, cid, comp, "IV 2")
        token = _make_token(comp, "cor@iv.com", "company")
        data, err = handle_company_interview_results(
            {"session_token": token}, connection=iv_db
        )
        assert err is None
        assert data["total"] == 2

    def test_filter_by_id(self, iv_db):
        cid  = _add_user(iv_db, "cr2@iv.com", "candidate")
        comp = _add_user(iv_db, "cor2@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp, "IV Filter")
        token = _make_token(comp, "cor2@iv.com", "company")
        data, err = handle_company_interview_results(
            {"session_token": token, "interview_id": iid}, connection=iv_db
        )
        assert err is None
        assert data["total"] == 1

    def test_other_company_interview_rejected(self, iv_db):
        cid  = _add_user(iv_db, "cr3@iv.com", "candidate")
        comp1 = _add_user(iv_db, "cor3@iv.com", "company")
        comp2 = _add_user(iv_db, "cor4@iv.com", "company")
        iid   = _add_interview(iv_db, cid, comp1, "Owned by comp1")
        token = _make_token(comp2, "cor4@iv.com", "company")
        _, err = handle_company_interview_results(
            {"session_token": token, "interview_id": iid}, connection=iv_db
        )
        assert err is not None

    def test_candidate_cannot_access(self, iv_db):
        cid = _add_user(iv_db, "cr5@iv.com", "candidate")
        token = _make_token(cid, "cr5@iv.com", "candidate")
        _, err = handle_company_interview_results(
            {"session_token": token}, connection=iv_db
        )
        assert err is not None


# ══════════════════════════════════════════════════════════════════════════════
# Dispatch routing
# ══════════════════════════════════════════════════════════════════════════════

class TestDispatchInterviews:
    def _d(self, action, payload, iv_db):
        return dispatch(action, payload,
                        bind_host="127.0.0.1", bind_port=5055,
                        connection=iv_db)

    def test_list_my_interviews_route(self, iv_db):
        cid = _add_user(iv_db, "dr@iv.com", "candidate")
        token = _make_token(cid, "dr@iv.com", "candidate")
        data, err = self._d("LIST_MY_INTERVIEWS", {"session_token": token}, iv_db)
        assert err is None
        assert "interviews" in data

    def test_schedule_interview_route(self, iv_db):
        cid  = _add_user(iv_db, "dr2@iv.com", "candidate")
        comp = _add_user(iv_db, "dr3@iv.com", "company")
        token = _make_token(comp, "dr3@iv.com", "company")
        data, err = self._d("SCHEDULE_INTERVIEW", {
            "session_token": token, "candidate_id": cid,
            "title": "Route Test", "scheduled_at": "2026-12-25 09:00:00",
        }, iv_db)
        assert err is None

    def test_update_interview_status_route(self, iv_db):
        cid  = _add_user(iv_db, "dr4@iv.com", "candidate")
        comp = _add_user(iv_db, "dr5@iv.com", "company")
        iid  = _add_interview(iv_db, cid, comp)
        token = _make_token(comp, "dr5@iv.com", "company")
        data, err = self._d("UPDATE_INTERVIEW_STATUS", {
            "session_token": token, "interview_id": iid, "status": "in_progress",
        }, iv_db)
        assert err is None

    def test_company_interview_results_route(self, iv_db):
        comp = _add_user(iv_db, "dr6@iv.com", "company")
        token = _make_token(comp, "dr6@iv.com", "company")
        data, err = self._d("COMPANY_INTERVIEW_RESULTS",
                            {"session_token": token}, iv_db)
        assert err is None

    def test_all_new_actions_case_insensitive(self, iv_db):
        cid = _add_user(iv_db, "dr7@iv.com", "candidate")
        token = _make_token(cid, "dr7@iv.com", "candidate")
        for action in ("list_my_interviews", "List_My_Interviews", "LIST_MY_INTERVIEWS"):
            data, err = self._d(action, {"session_token": token}, iv_db)
            assert err is None, f"Action {action!r} failed: {err}"


# ══════════════════════════════════════════════════════════════════════════════
# Overlap detection (thêm sau khi fix SCHEDULE_INTERVIEW)
# ══════════════════════════════════════════════════════════════════════════════

class TestScheduleInterviewOverlap:
    def test_overlap_same_candidate_same_time(self, iv_db):
        """Không được đặt 2 phỏng vấn trùng thời gian cho cùng candidate."""
        cid  = _add_user(iv_db, "co_a@iv.com", "candidate")
        comp = _add_user(iv_db, "comp_a@iv.com", "company")
        token = _make_token(comp, "comp_a@iv.com", "company")

        # First interview: 10:00 → 11:00 (60 phút)
        d1, e1 = handle_schedule_interview({
            "session_token": token,
            "candidate_id":  cid,
            "title":         "Interview 1",
            "scheduled_at":  "2026-12-25 10:00:00",
            "duration_min":  60,
        }, connection=iv_db)
        assert e1 is None, f"First schedule failed: {e1}"

        # Second: 10:30 → 11:30 → overlap!
        d2, e2 = handle_schedule_interview({
            "session_token": token,
            "candidate_id":  cid,
            "title":         "Overlap Interview",
            "scheduled_at":  "2026-12-25 10:30:00",
            "duration_min":  60,
        }, connection=iv_db)
        assert e2 is not None, "Expected error for overlapping interview"
        assert "trùng" in e2 or "overlap" in e2.lower() or "trùng" in e2

    def test_non_overlap_different_times(self, iv_db):
        """Lịch không trùng thời gian nên được phép."""
        cid  = _add_user(iv_db, "co_b@iv.com", "candidate")
        comp = _add_user(iv_db, "comp_b@iv.com", "company")
        token = _make_token(comp, "comp_b@iv.com", "company")

        # 10:00 → 11:00
        d1, e1 = handle_schedule_interview({
            "session_token": token, "candidate_id": cid,
            "title": "Morning", "scheduled_at": "2026-12-26 10:00:00",
            "duration_min": 60,
        }, connection=iv_db)
        assert e1 is None

        # 11:00 → 12:00 (bắt đầu ngay sau khi kết thúc — không trùng)
        d2, e2 = handle_schedule_interview({
            "session_token": token, "candidate_id": cid,
            "title": "Afternoon", "scheduled_at": "2026-12-26 11:00:00",
            "duration_min": 60,
        }, connection=iv_db)
        assert e2 is None, f"Non-overlapping should succeed: {e2}"

    def test_cancelled_interview_does_not_block(self, iv_db):
        """Lịch đã cancelled không gây trùng."""
        cid  = _add_user(iv_db, "co_c@iv.com", "candidate")
        comp = _add_user(iv_db, "comp_c@iv.com", "company")

        # Thêm thẳng vào DB với status=cancelled
        iv_db.execute(
            "INSERT INTO interviews(candidate_id,company_id,title,status,scheduled_at,duration_min)"
            " VALUES(?,?,?,?,?,?)",
            (cid, comp, "Cancelled IV", "cancelled", "2026-12-27 10:00:00", 60),
        )
        iv_db.commit()

        token = _make_token(comp, "comp_c@iv.com", "company")
        # Same time as cancelled — should be allowed
        d, e = handle_schedule_interview({
            "session_token": token, "candidate_id": cid,
            "title": "New IV same time", "scheduled_at": "2026-12-27 10:00:00",
            "duration_min": 60,
        }, connection=iv_db)
        assert e is None, f"Cancelled interview should not block: {e}"
