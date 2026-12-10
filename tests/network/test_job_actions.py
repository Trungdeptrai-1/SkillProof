"""
tests.network.test_job_actions
================================
Kiểm thử đơn vị cho JOB_DETAIL, APPLY_JOB, MY_APPLICATIONS, COMPANY_APPLICATIONS.

Bao phủ:
  - JOB_DETAIL: tin published, tin không tồn tại, tin draft bị ẩn
  - APPLY_JOB: thành công, trùng đơn, job_id không hợp lệ, job đóng
  - APPLY_JOB: candidate_id phải lấy từ token không phải payload
  - APPLY_JOB: yêu cầu role=candidate
  - MY_APPLICATIONS: trả đúng đơn theo candidate, yêu cầu role=candidate
  - COMPANY_APPLICATIONS: trả đơn theo company, yêu cầu role=company
  - COMPANY_APPLICATIONS: lọc theo job_id, kiểm tra ownership
  - Dispatch routing cho tất cả actions mới
"""

from __future__ import annotations

import sqlite3

import pytest

from app.utils.helpers import hash_password
from server.network.handlers import (
    handle_apply_job,
    handle_company_applications,
    handle_job_detail,
    handle_my_applications,
    dispatch,
)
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


@pytest.fixture()
def full_db():
    """In-memory SQLite with users, company_profiles, candidate_profiles,
    job_postings, job_applications — mirrors the marketplace migration DDL."""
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
            avatar_path TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE company_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            company_name TEXT,
            industry TEXT,
            address TEXT,
            is_verified INTEGER NOT NULL DEFAULT 0,
            description TEXT
        );

        CREATE TABLE candidate_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            headline TEXT,
            years_experience INTEGER DEFAULT 0,
            is_discoverable INTEGER NOT NULL DEFAULT 0,
            bio TEXT
        );

        CREATE TABLE job_postings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES users(id),
            title TEXT NOT NULL,
            description TEXT,
            requirements TEXT,
            location TEXT,
            status TEXT NOT NULL DEFAULT 'draft',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE job_applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_posting_id INTEGER NOT NULL REFERENCES job_postings(id),
            candidate_id INTEGER NOT NULL REFERENCES users(id),
            status TEXT NOT NULL DEFAULT 'submitted',
            cover_letter TEXT NOT NULL DEFAULT '',
            applied_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE(job_posting_id, candidate_id)
        );
    """)
    conn.commit()
    return conn


def _user(conn, email, role, full_name="Test User"):
    h = hash_password("TestPass1!")
    un = email.replace("@", "_").replace(".", "_")
    conn.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active)"
        " VALUES(?,?,?,?,?,1)",
        (un, email, h, full_name, role),
    )
    conn.commit()
    return conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()["id"]


def _job(conn, company_id, title, status="published", location="HN"):
    conn.execute(
        "INSERT INTO job_postings(company_id,title,description,requirements,"
        "location,status) VALUES(?,?,?,?,?,?)",
        (company_id, title, "Desc", "Req", location, status),
    )
    conn.commit()
    return conn.execute(
        "SELECT id FROM job_postings WHERE company_id=? AND title=?",
        (company_id, title),
    ).fetchone()["id"]


def _make_token(user_id, email, role):
    return TCPSessionManager.instance().create_session(user_id, email, "Name", role)


# ══════════════════════════════════════════════════════════════════════════════
# JOB_DETAIL
# ══════════════════════════════════════════════════════════════════════════════

class TestHandleJobDetail:
    def test_published_job_returned(self, full_db):
        comp_id = _user(full_db, "comp@d.com", "company")
        jid = _job(full_db, comp_id, "Python Dev", "published")
        data, error = handle_job_detail({"job_id": jid}, connection=full_db)
        assert error is None
        assert data["job"]["id"] == jid
        assert data["job"]["title"] == "Python Dev"

    def test_draft_job_not_found(self, full_db):
        comp_id = _user(full_db, "comp2@d.com", "company")
        jid = _job(full_db, comp_id, "Secret Job", "draft")
        data, error = handle_job_detail({"job_id": jid}, connection=full_db)
        assert error is not None
        assert data == {}

    def test_nonexistent_job(self, full_db):
        data, error = handle_job_detail({"job_id": 9999}, connection=full_db)
        assert error is not None

    def test_invalid_job_id_type(self, full_db):
        for bad in ("abc", 0, -1, True, None):
            data, error = handle_job_detail({"job_id": bad}, connection=full_db)
            assert error is not None, f"Expected error for job_id={bad!r}"

    def test_no_login_required(self, full_db):
        """JOB_DETAIL is public — no session token needed."""
        comp_id = _user(full_db, "pub@d.com", "company")
        jid = _job(full_db, comp_id, "Public Job", "published")
        data, error = handle_job_detail({"job_id": jid}, connection=full_db)
        assert error is None


# ══════════════════════════════════════════════════════════════════════════════
# APPLY_JOB
# ══════════════════════════════════════════════════════════════════════════════

class TestHandleApplyJob:
    def test_success(self, full_db):
        comp_id = _user(full_db, "c@apply.com", "company")
        cand_id = _user(full_db, "a@apply.com", "candidate")
        jid = _job(full_db, comp_id, "Job A", "published")
        token = _make_token(cand_id, "a@apply.com", "candidate")

        data, error = handle_apply_job(
            {"session_token": token, "job_id": jid, "cover_letter": "Hello"},
            connection=full_db,
        )
        assert error is None
        assert "thành công" in data.get("message", "").lower() or \
               "success" in data.get("message", "").lower()
        # Verify in DB
        row = full_db.execute(
            "SELECT * FROM job_applications WHERE job_posting_id=? AND candidate_id=?",
            (jid, cand_id),
        ).fetchone()
        assert row is not None
        assert row["status"] == "submitted"

    def test_duplicate_application_rejected(self, full_db):
        comp_id = _user(full_db, "c@dup.com", "company")
        cand_id = _user(full_db, "a@dup.com", "candidate")
        jid = _job(full_db, comp_id, "Job Dup", "published")
        token = _make_token(cand_id, "a@dup.com", "candidate")

        # First apply
        _, err1 = handle_apply_job(
            {"session_token": token, "job_id": jid, "cover_letter": ""},
            connection=full_db,
        )
        assert err1 is None

        # Second apply — same job/candidate
        _, err2 = handle_apply_job(
            {"session_token": token, "job_id": jid, "cover_letter": ""},
            connection=full_db,
        )
        assert err2 is not None
        assert "rồi" in err2 or "duplicate" in err2.lower() or "already" in err2.lower()

    def test_requires_candidate_role(self, full_db):
        comp_id = _user(full_db, "c@role.com", "company")
        jid = _job(full_db, comp_id, "Job R", "published")
        # Company tries to apply — wrong role
        comp_token = _make_token(comp_id, "c@role.com", "company")
        _, error = handle_apply_job(
            {"session_token": comp_token, "job_id": jid, "cover_letter": ""},
            connection=full_db,
        )
        assert error is not None
        assert "ứng viên" in error or "candidate" in error.lower()

    def test_no_token_rejected(self, full_db):
        _, error = handle_apply_job(
            {"session_token": "", "job_id": 1, "cover_letter": ""},
            connection=full_db,
        )
        assert error is not None

    def test_closed_job_rejected(self, full_db):
        comp_id = _user(full_db, "c@closed.com", "company")
        cand_id = _user(full_db, "a@closed.com", "candidate")
        jid = _job(full_db, comp_id, "Closed Job", "closed")
        token = _make_token(cand_id, "a@closed.com", "candidate")
        _, error = handle_apply_job(
            {"session_token": token, "job_id": jid, "cover_letter": ""},
            connection=full_db,
        )
        assert error is not None

    def test_candidate_id_from_token_not_payload(self, full_db):
        """Server must use candidate_id from token, ignoring any in payload."""
        comp_id  = _user(full_db, "c@sec.com", "company")
        real_id  = _user(full_db, "real@sec.com", "candidate")
        other_id = _user(full_db, "other@sec.com", "candidate")
        jid = _job(full_db, comp_id, "Secure Job", "published")
        token = _make_token(real_id, "real@sec.com", "candidate")

        # Payload contains "candidate_id" for other user — must be ignored
        payload = {
            "session_token": token,
            "job_id": jid,
            "cover_letter": "Hi",
            "candidate_id": other_id,  # attacker tries to spoof
        }
        data, error = handle_apply_job(payload, connection=full_db)
        assert error is None

        # Must have created application for real_id, NOT other_id
        row_real  = full_db.execute(
            "SELECT id FROM job_applications WHERE job_posting_id=? AND candidate_id=?",
            (jid, real_id),
        ).fetchone()
        row_other = full_db.execute(
            "SELECT id FROM job_applications WHERE job_posting_id=? AND candidate_id=?",
            (jid, other_id),
        ).fetchone()
        assert row_real is not None
        assert row_other is None

    def test_cover_letter_too_long(self, full_db):
        comp_id = _user(full_db, "c@long.com", "company")
        cand_id = _user(full_db, "a@long.com", "candidate")
        jid = _job(full_db, comp_id, "Long Job", "published")
        token = _make_token(cand_id, "a@long.com", "candidate")
        _, error = handle_apply_job(
            {"session_token": token, "job_id": jid, "cover_letter": "x" * 4001},
            connection=full_db,
        )
        assert error is not None
        assert "4000" in error or "cover" in error.lower()

    def test_invalid_job_id(self, full_db):
        cand_id = _user(full_db, "a@inv.com", "candidate")
        token = _make_token(cand_id, "a@inv.com", "candidate")
        for bad in (0, -5, "abc", None, True):
            _, error = handle_apply_job(
                {"session_token": token, "job_id": bad, "cover_letter": ""},
                connection=full_db,
            )
            assert error is not None, f"Expected error for job_id={bad!r}"


# ══════════════════════════════════════════════════════════════════════════════
# MY_APPLICATIONS
# ══════════════════════════════════════════════════════════════════════════════

class TestHandleMyApplications:
    def test_returns_own_applications(self, full_db):
        comp_id  = _user(full_db, "c@myapp.com", "company")
        cand_id  = _user(full_db, "a@myapp.com", "candidate")
        cand2_id = _user(full_db, "b@myapp.com", "candidate")
        jid1 = _job(full_db, comp_id, "Job 1", "published")
        jid2 = _job(full_db, comp_id, "Job 2", "published")

        # Both candidates apply
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid1, cand_id),
        )
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid2, cand2_id),
        )
        full_db.commit()

        token = _make_token(cand_id, "a@myapp.com", "candidate")
        data, error = handle_my_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is None
        apps = data["applications"]
        assert len(apps) == 1
        assert all(a["candidate_id"] == cand_id for a in apps)

    def test_empty_when_no_applications(self, full_db):
        cand_id = _user(full_db, "empty@myapp.com", "candidate")
        token = _make_token(cand_id, "empty@myapp.com", "candidate")
        data, error = handle_my_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is None
        assert data["applications"] == []
        assert data["total"] == 0

    def test_requires_candidate_role(self, full_db):
        comp_id = _user(full_db, "c@myrole.com", "company")
        token = _make_token(comp_id, "c@myrole.com", "company")
        _, error = handle_my_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is not None

    def test_no_token_rejected(self, full_db):
        _, error = handle_my_applications(
            {"session_token": ""}, connection=full_db
        )
        assert error is not None


# ══════════════════════════════════════════════════════════════════════════════
# COMPANY_APPLICATIONS
# ══════════════════════════════════════════════════════════════════════════════

class TestHandleCompanyApplications:
    def _setup(self, full_db):
        comp1  = _user(full_db, "co1@ca.com", "company", "Company One")
        comp2  = _user(full_db, "co2@ca.com", "company", "Company Two")
        cand   = _user(full_db, "cv@ca.com",  "candidate", "Candidate")
        jid1   = _job(full_db, comp1, "Job Comp1", "published")
        jid2   = _job(full_db, comp2, "Job Comp2", "published")
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid1, cand),
        )
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid2, cand),
        )
        full_db.commit()
        return comp1, comp2, cand, jid1, jid2

    def test_company_sees_own_applications(self, full_db):
        comp1, comp2, cand, jid1, jid2 = self._setup(full_db)
        token = _make_token(comp1, "co1@ca.com", "company")
        data, error = handle_company_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is None
        jobs_seen = {a["job_posting_id"] for a in data["applications"]}
        assert jid1 in jobs_seen
        assert jid2 not in jobs_seen

    def test_company_cannot_see_other_company_applications(self, full_db):
        comp1, comp2, cand, jid1, jid2 = self._setup(full_db)
        token2 = _make_token(comp2, "co2@ca.com", "company")
        data, error = handle_company_applications(
            {"session_token": token2}, connection=full_db
        )
        assert error is None
        jobs_seen = {a["job_posting_id"] for a in data["applications"]}
        assert jid2 in jobs_seen
        assert jid1 not in jobs_seen  # must NOT see comp1's jobs

    def test_filter_by_job_id(self, full_db):
        comp1  = _user(full_db, "co3@ca.com", "company")
        cand1  = _user(full_db, "cv1@ca.com", "candidate")
        cand2  = _user(full_db, "cv2@ca.com", "candidate")
        jid_a  = _job(full_db, comp1, "Job A filter", "published")
        jid_b  = _job(full_db, comp1, "Job B filter", "published")
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid_a, cand1),
        )
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid_b, cand2),
        )
        full_db.commit()
        token = _make_token(comp1, "co3@ca.com", "company")
        data, error = handle_company_applications(
            {"session_token": token, "job_id": jid_a}, connection=full_db
        )
        assert error is None
        assert len(data["applications"]) == 1
        assert data["applications"][0]["job_posting_id"] == jid_a

    def test_filter_by_other_companys_job_rejected(self, full_db):
        comp1 = _user(full_db, "co4@ca.com", "company")
        comp2 = _user(full_db, "co5@ca.com", "company")
        jid_comp2 = _job(full_db, comp2, "Job of Comp2", "published")
        token1 = _make_token(comp1, "co4@ca.com", "company")
        _, error = handle_company_applications(
            {"session_token": token1, "job_id": jid_comp2}, connection=full_db
        )
        assert error is not None  # job doesn't belong to comp1

    def test_requires_company_role(self, full_db):
        cand_id = _user(full_db, "cv3@ca.com", "candidate")
        token = _make_token(cand_id, "cv3@ca.com", "candidate")
        _, error = handle_company_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is not None

    def test_no_token_rejected(self, full_db):
        _, error = handle_company_applications(
            {"session_token": ""}, connection=full_db
        )
        assert error is not None

    def test_empty_when_no_applications(self, full_db):
        comp_id = _user(full_db, "empty@comp.com", "company")
        _job(full_db, comp_id, "Empty Job", "published")
        token = _make_token(comp_id, "empty@comp.com", "company")
        data, error = handle_company_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is None
        assert data["applications"] == []

    def test_total_matches_list_length(self, full_db):
        comp_id = _user(full_db, "total@comp.com", "company")
        cand_id = _user(full_db, "total@cand.com", "candidate")
        jid = _job(full_db, comp_id, "Total Job", "published")
        full_db.execute(
            "INSERT INTO job_applications(job_posting_id,candidate_id) VALUES(?,?)",
            (jid, cand_id),
        )
        full_db.commit()
        token = _make_token(comp_id, "total@comp.com", "company")
        data, error = handle_company_applications(
            {"session_token": token}, connection=full_db
        )
        assert error is None
        assert data["total"] == len(data["applications"])


# ══════════════════════════════════════════════════════════════════════════════
# Dispatch routing — Phase 2 actions
# ══════════════════════════════════════════════════════════════════════════════

class TestDispatchPhase2:
    def _d(self, action, payload, full_db):
        return dispatch(
            action, payload,
            bind_host="127.0.0.1", bind_port=5055,
            connection=full_db,
        )

    def test_job_detail_route(self, full_db):
        comp_id = _user(full_db, "dr@jd.com", "company")
        jid = _job(full_db, comp_id, "Route Job", "published")
        data, error = self._d("JOB_DETAIL", {"job_id": jid}, full_db)
        assert error is None
        assert data["job"]["id"] == jid

    def test_apply_job_route(self, full_db):
        comp_id = _user(full_db, "dr@aj.com", "company")
        cand_id = _user(full_db, "dr@cand.com", "candidate")
        jid = _job(full_db, comp_id, "Apply Route", "published")
        token = _make_token(cand_id, "dr@cand.com", "candidate")
        data, error = self._d(
            "APPLY_JOB",
            {"session_token": token, "job_id": jid, "cover_letter": ""},
            full_db,
        )
        assert error is None

    def test_my_applications_route(self, full_db):
        cand_id = _user(full_db, "dr@ma.com", "candidate")
        token = _make_token(cand_id, "dr@ma.com", "candidate")
        data, error = self._d("MY_APPLICATIONS", {"session_token": token}, full_db)
        assert error is None
        assert "applications" in data

    def test_company_applications_route(self, full_db):
        comp_id = _user(full_db, "dr@ca.com", "company")
        token = _make_token(comp_id, "dr@ca.com", "company")
        data, error = self._d("COMPANY_APPLICATIONS", {"session_token": token}, full_db)
        assert error is None
        assert "applications" in data

    def test_all_new_actions_case_insensitive(self, full_db):
        comp_id = _user(full_db, "ci@test.com", "company")
        jid = _job(full_db, comp_id, "CI Job", "published")
        for action in ("job_detail", "Job_Detail", "JOB_DETAIL"):
            data, error = self._d(action, {"job_id": jid}, full_db)
            assert error is None, f"Failed for action={action!r}"

    def test_no_http_in_handlers(self):
        """Confirm handlers.py imports no web framework."""
        import server.network.handlers as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        for forbidden in ("flask", "fastapi", "django", "requests",
                          "http.server", "aiohttp", "pickle"):
            assert forbidden not in src.lower(), \
                f"Found forbidden import {forbidden!r} in handlers.py"

    def test_no_sqlite_in_client(self):
        """TCP client must not open SQLite directly."""
        import client.network.tcp_client as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        assert "sqlite3.connect" not in src
