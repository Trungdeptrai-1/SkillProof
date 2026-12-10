"""
tests.network.test_auth_actions
================================
Kiểm thử đơn vị cho LOGIN, LOGOUT và TCPSessionManager.

Bao phủ:
  - LOGIN thành công (candidate / company)
  - LOGIN sai mật khẩu — không tiết lộ email tồn tại
  - LOGIN email không tồn tại — cùng thông báo lỗi
  - LOGIN tài khoản bị khoá
  - LOGIN email trống / mật khẩu trống
  - LOGIN trả token và user dict
  - LOGOUT hủy token
  - LOGOUT token đã hết hạn / không tồn tại vẫn trả thành công
  - TCPSessionManager: create/get/require_role/destroy
  - TCPSessionManager: token không lộ trong response log (handlers không log pw/token)
  - Dispatch route LOGIN / LOGOUT
"""

from __future__ import annotations

import sqlite3
import time

import pytest

from app.utils.helpers import hash_password
from server.network.handlers import handle_login, handle_logout, dispatch
from server.network.session_manager import TCPSessionManager


# ══════════════════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════════════════

@pytest.fixture()
def clean_sessions():
    """Reset session store between tests."""
    mgr = TCPSessionManager.instance()
    # Clear all sessions
    with mgr._store_lock:
        mgr._sessions.clear()
    yield mgr
    with mgr._store_lock:
        mgr._sessions.clear()


@pytest.fixture()
def auth_db():
    """In-memory SQLite with users table + marketplace migration tables."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'candidate'
                CHECK(role IN ('admin','instructor','student',
                               'candidate','company','expert')),
            avatar_path TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE job_postings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            requirements TEXT,
            location TEXT,
            status TEXT NOT NULL DEFAULT 'draft',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE company_profiles (
            user_id INTEGER PRIMARY KEY,
            company_name TEXT,
            industry TEXT,
            address TEXT,
            is_verified INTEGER NOT NULL DEFAULT 0,
            description TEXT
        );
    """)
    conn.commit()
    return conn


def _add_user(conn, email, password, role, full_name="Test User",
              is_active=1, is_deleted=0):
    h = hash_password(password)
    username = email.split("@")[0].replace(".", "_")
    conn.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active,is_deleted)"
        " VALUES(?,?,?,?,?,?,?)",
        (username, email, h, full_name, role, is_active, is_deleted),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    return row["id"]


# ══════════════════════════════════════════════════════════════════════════════
# TCPSessionManager unit tests
# ══════════════════════════════════════════════════════════════════════════════

class TestTCPSessionManager:
    def test_create_and_get_session(self, clean_sessions):
        mgr = clean_sessions
        token = mgr.create_session(42, "a@b.com", "Alice", "candidate")
        assert len(token) == 64
        session = mgr.get_session(token)
        assert session is not None
        assert session.user_id == 42
        assert session.role == "candidate"
        assert session.email == "a@b.com"

    def test_get_invalid_token_returns_none(self, clean_sessions):
        mgr = clean_sessions
        assert mgr.get_session("nonexistent") is None
        assert mgr.get_session("") is None
        assert mgr.get_session(None) is None  # type: ignore[arg-type]

    def test_require_role_correct(self, clean_sessions):
        mgr = clean_sessions
        token = mgr.create_session(1, "x@y.com", "X", "company")
        result = mgr.require_role(token, "company")
        assert result is not None
        assert result.user_id == 1

    def test_require_role_wrong_role_returns_none(self, clean_sessions):
        mgr = clean_sessions
        token = mgr.create_session(1, "x@y.com", "X", "candidate")
        assert mgr.require_role(token, "company") is None

    def test_destroy_session(self, clean_sessions):
        mgr = clean_sessions
        token = mgr.create_session(5, "d@e.com", "D", "candidate")
        assert mgr.get_session(token) is not None
        destroyed = mgr.destroy_session(token)
        assert destroyed is True
        assert mgr.get_session(token) is None

    def test_destroy_nonexistent_returns_false(self, clean_sessions):
        mgr = clean_sessions
        assert mgr.destroy_session("bad_token") is False

    def test_expired_session_returns_none(self, clean_sessions):
        mgr = clean_sessions
        token = mgr.create_session(99, "z@z.com", "Z", "admin")
        # Manually back-date the creation time past TTL
        from server.network.session_manager import SESSION_TTL_SECONDS
        with mgr._store_lock:
            mgr._sessions[token].created_at = (
                time.monotonic() - SESSION_TTL_SECONDS - 1
            )
        assert mgr.get_session(token) is None

    def test_active_count(self, clean_sessions):
        mgr = clean_sessions
        assert mgr.active_count() == 0
        t1 = mgr.create_session(1, "a@a.com", "A", "candidate")
        t2 = mgr.create_session(2, "b@b.com", "B", "company")
        assert mgr.active_count() == 2
        mgr.destroy_session(t1)
        assert mgr.active_count() == 1

    def test_tokens_are_unique(self, clean_sessions):
        mgr = clean_sessions
        tokens = {mgr.create_session(i, f"u{i}@t.com", "U", "candidate")
                  for i in range(50)}
        assert len(tokens) == 50

    def test_to_public_dict_no_token(self, clean_sessions):
        mgr = clean_sessions
        token = mgr.create_session(7, "pub@test.com", "Pub", "expert")
        session = mgr.get_session(token)
        public = session.to_public_dict()
        assert "token" not in public
        assert public["user_id"] == 7
        assert public["role"] == "expert"


# ══════════════════════════════════════════════════════════════════════════════
# handle_login
# ══════════════════════════════════════════════════════════════════════════════

class TestHandleLogin:
    def test_success_candidate(self, auth_db, clean_sessions):
        uid = _add_user(auth_db, "cand@test.com", "Password1!", "candidate",
                        "Candidate User")
        data, error = handle_login(
            {"email": "cand@test.com", "password": "Password1!"},
            connection=auth_db,
        )
        assert error is None
        assert "session_token" in data
        assert len(data["session_token"]) == 64
        assert data["user"]["role"] == "candidate"
        assert data["user"]["user_id"] == uid
        # Token must be valid in session store
        token = data["session_token"]
        session = clean_sessions.get_session(token)
        assert session is not None
        assert session.user_id == uid

    def test_success_company(self, auth_db, clean_sessions):
        _add_user(auth_db, "comp@test.com", "Password1!", "company", "Company")
        data, error = handle_login(
            {"email": "comp@test.com", "password": "Password1!"},
            connection=auth_db,
        )
        assert error is None
        assert data["user"]["role"] == "company"

    def test_wrong_password_returns_error(self, auth_db, clean_sessions):
        _add_user(auth_db, "pw@test.com", "CorrectPass1!", "candidate")
        data, error = handle_login(
            {"email": "pw@test.com", "password": "WrongPass1!"},
            connection=auth_db,
        )
        assert error is not None
        assert data == {}
        # Must NOT reveal whether email exists
        assert "không chính xác" in error or "incorrect" in error.lower()

    def test_nonexistent_email_same_error_message(self, auth_db, clean_sessions):
        """Email không tồn tại phải có cùng thông báo lỗi với sai mật khẩu."""
        _add_user(auth_db, "real@test.com", "RealPass1!", "candidate")
        _, error_wrong_pw = handle_login(
            {"email": "real@test.com", "password": "Bad1!"},
            connection=auth_db,
        )
        _, error_no_user = handle_login(
            {"email": "ghost@test.com", "password": "Bad1!"},
            connection=auth_db,
        )
        assert error_wrong_pw == error_no_user

    def test_inactive_account(self, auth_db, clean_sessions):
        _add_user(auth_db, "inactive@test.com", "Password1!", "candidate",
                  is_active=0)
        data, error = handle_login(
            {"email": "inactive@test.com", "password": "Password1!"},
            connection=auth_db,
        )
        assert error is not None
        assert "vô hiệu hoá" in error or "disabled" in error.lower()

    def test_deleted_account(self, auth_db, clean_sessions):
        _add_user(auth_db, "deleted@test.com", "Password1!", "candidate",
                  is_active=1, is_deleted=1)
        data, error = handle_login(
            {"email": "deleted@test.com", "password": "Password1!"},
            connection=auth_db,
        )
        assert error is not None

    def test_empty_email(self, auth_db, clean_sessions):
        _, error = handle_login({"email": "", "password": "X"}, connection=auth_db)
        assert error is not None
        assert "email" in error.lower()

    def test_missing_password(self, auth_db, clean_sessions):
        _, error = handle_login({"email": "a@b.com", "password": ""},
                                 connection=auth_db)
        assert error is not None
        assert "mật khẩu" in error.lower() or "password" in error.lower()

    def test_response_does_not_contain_password_hash(self, auth_db, clean_sessions):
        """Mật khẩu hash không được lộ trong response."""
        _add_user(auth_db, "safe@test.com", "Password1!", "candidate")
        data, error = handle_login(
            {"email": "safe@test.com", "password": "Password1!"},
            connection=auth_db,
        )
        import json
        serialized = json.dumps(data)
        assert "pbkdf2" not in serialized
        assert "password" not in serialized


# ══════════════════════════════════════════════════════════════════════════════
# handle_logout
# ══════════════════════════════════════════════════════════════════════════════

class TestHandleLogout:
    def test_logout_valid_token(self, clean_sessions):
        token = clean_sessions.create_session(1, "a@b.com", "A", "candidate")
        data, error = handle_logout({"session_token": token})
        assert error is None
        assert "thành công" in data.get("message", "").lower() or \
               "success" in data.get("message", "").lower()
        # Token must be gone
        assert clean_sessions.get_session(token) is None

    def test_logout_nonexistent_token_still_succeeds(self, clean_sessions):
        """Logout with unknown token must not error — idempotent."""
        data, error = handle_logout({"session_token": "not_a_real_token_xyz"})
        assert error is None

    def test_logout_empty_token(self, clean_sessions):
        _, error = handle_logout({"session_token": ""})
        assert error is not None

    def test_logout_missing_token(self, clean_sessions):
        _, error = handle_logout({})
        assert error is not None


# ══════════════════════════════════════════════════════════════════════════════
# Dispatch routing
# ══════════════════════════════════════════════════════════════════════════════

class TestDispatchAuth:
    def test_dispatch_login(self, auth_db, clean_sessions):
        _add_user(auth_db, "disp@test.com", "Password1!", "candidate")
        data, error = dispatch(
            "LOGIN",
            {"email": "disp@test.com", "password": "Password1!"},
            bind_host="127.0.0.1", bind_port=5055, connection=auth_db,
        )
        assert error is None
        assert "session_token" in data

    def test_dispatch_logout(self, auth_db, clean_sessions):
        token = clean_sessions.create_session(1, "x@y.com", "X", "candidate")
        data, error = dispatch(
            "LOGOUT",
            {"session_token": token},
            bind_host="127.0.0.1", bind_port=5055, connection=auth_db,
        )
        assert error is None

    def test_dispatch_login_case_insensitive(self, auth_db, clean_sessions):
        _add_user(auth_db, "case@test.com", "Password1!", "candidate")
        data, error = dispatch(
            "login",   # lowercase
            {"email": "case@test.com", "password": "Password1!"},
            bind_host="127.0.0.1", bind_port=5055, connection=auth_db,
        )
        assert error is None
