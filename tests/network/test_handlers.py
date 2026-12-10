"""
tests.network.test_handlers
============================
Kiểm thử đơn vị cho server.network.handlers.

Bao phủ:
  - PING → PONG
  - SERVER_INFO → trả đúng các trường
  - LIST_JOBS với bảng có dữ liệu
  - LIST_JOBS với bảng rỗng
  - LIST_JOBS khi bảng chưa tồn tại (OperationalError)
  - dispatch() với action không xác định
  - dispatch() với action không phải string
"""

from __future__ import annotations

import sqlite3

import pytest

from server.network.handlers import (
    dispatch,
    handle_list_jobs,
    handle_ping,
    handle_server_info,
)


# ── Fixtures ──────────────────────────────────────────────────────────────

@pytest.fixture()
def mem_db() -> sqlite3.Connection:
    """SQLite in-memory với đủ bảng mà LIST_JOBS Phase 2 cần JOIN."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    # LIST_JOBS bây giờ JOIN users + company_profiles
    conn.executescript("""
        CREATE TABLE users (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT    NOT NULL DEFAULT 'Company',
            role      TEXT    NOT NULL DEFAULT 'company',
            is_active INTEGER NOT NULL DEFAULT 1,
            is_deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE company_profiles (
            user_id      INTEGER PRIMARY KEY,
            company_name TEXT,
            industry     TEXT,
            address      TEXT
        );
        CREATE TABLE job_postings (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id   INTEGER NOT NULL DEFAULT 1,
            title        TEXT    NOT NULL,
            description  TEXT,
            requirements TEXT,
            location     TEXT,
            status       TEXT    NOT NULL DEFAULT 'draft',
            created_at   TEXT    NOT NULL DEFAULT '2026-01-01 00:00:00',
            updated_at   TEXT    NOT NULL DEFAULT '2026-01-01 00:00:00'
        );
    """)
    # Tạo một user company mặc định (id=1) để JOIN không thất bại
    conn.execute(
        "INSERT INTO users(id, full_name, role, is_active) VALUES(1,'Demo Corp','company',1)"
    )
    conn.commit()
    return conn


@pytest.fixture()
def db_with_jobs(mem_db) -> sqlite3.Connection:
    """DB có 3 job: 2 published, 1 draft — dùng company_id=1."""
    mem_db.execute(
        "INSERT INTO job_postings (company_id, title, description, requirements, location, status)"
        " VALUES (1, ?, ?, ?, ?, ?)",
        ("Kỹ sư Python", "Mô tả A", "Yêu cầu A", "Hà Nội", "published"),
    )
    mem_db.execute(
        "INSERT INTO job_postings (company_id, title, description, requirements, location, status)"
        " VALUES (1, ?, ?, ?, ?, ?)",
        ("Kỹ sư React", "Mô tả B", "Yêu cầu B", "TP.HCM", "published"),
    )
    mem_db.execute(
        "INSERT INTO job_postings (company_id, title, description, requirements, location, status)"
        " VALUES (1, ?, ?, ?, ?, ?)",
        ("Kỹ sư C++", "Mô tả C", "Yêu cầu C", "Đà Nẵng", "draft"),
    )
    mem_db.commit()
    return mem_db


@pytest.fixture()
def no_table_db() -> sqlite3.Connection:
    """DB không có bảng job_postings."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


# ═══════════════════════════════════════════════════════════════════════════
# PING
# ═══════════════════════════════════════════════════════════════════════════

class TestHandlePing:
    def test_returns_pong(self):
        data, error = handle_ping({})
        assert error is None
        assert data["message"] == "PONG"

    def test_ignores_payload(self):
        data, error = handle_ping({"unexpected": "stuff"})
        assert error is None
        assert data["message"] == "PONG"


# ═══════════════════════════════════════════════════════════════════════════
# SERVER_INFO
# ═══════════════════════════════════════════════════════════════════════════

class TestHandleServerInfo:
    def test_required_fields_present(self):
        data, error = handle_server_info({}, bind_host="127.0.0.1", bind_port=5055)
        assert error is None
        for field in ("app_name", "app_version", "protocol_version",
                      "bind_host", "bind_port"):
            assert field in data, f"Thiếu trường {field!r}"

    def test_bind_host_port_echoed(self):
        data, error = handle_server_info({}, bind_host="192.168.1.10", bind_port=9000)
        assert error is None
        assert data["bind_host"] == "192.168.1.10"
        assert data["bind_port"] == 9000

    def test_does_not_expose_secrets(self):
        data, error = handle_server_info({}, bind_host="127.0.0.1", bind_port=5055)
        assert error is None
        for sensitive in ("password", "token", "secret", "db_path"):
            assert sensitive not in data


# ═══════════════════════════════════════════════════════════════════════════
# LIST_JOBS
# ═══════════════════════════════════════════════════════════════════════════

class TestHandleListJobs:
    def test_returns_only_published(self, db_with_jobs):
        data, error = handle_list_jobs({}, connection=db_with_jobs)
        assert error is None
        jobs = data["jobs"]
        assert len(jobs) == 2
        assert all(j["status"] == "published" for j in jobs)

    def test_total_matches_list_length(self, db_with_jobs):
        data, error = handle_list_jobs({}, connection=db_with_jobs)
        assert data["total"] == len(data["jobs"])

    def test_public_fields_present(self, db_with_jobs):
        data, error = handle_list_jobs({}, connection=db_with_jobs)
        job = data["jobs"][0]
        for col in ("id", "title", "description", "requirements",
                    "location", "status", "created_at"):
            assert col in job, f"Thiếu trường công khai {col!r}"

    def test_no_sensitive_fields(self, db_with_jobs):
        data, error = handle_list_jobs({}, connection=db_with_jobs)
        for job in data["jobs"]:
            assert "company_id" not in job, "company_id không nên lộ ra ngoài"

    def test_empty_table_returns_empty_list(self, mem_db):
        data, error = handle_list_jobs({}, connection=mem_db)
        assert error is None
        assert data["jobs"] == []
        assert data["total"] == 0

    def test_missing_table_returns_error(self, no_table_db):
        data, error = handle_list_jobs({}, connection=no_table_db)
        assert error is not None
        assert "job_postings" in error.lower() or "chưa sẵn sàng" in error.lower()


# ═══════════════════════════════════════════════════════════════════════════
# dispatch()
# ═══════════════════════════════════════════════════════════════════════════

class TestDispatch:
    def _run(self, action, mem_db, payload=None):
        return dispatch(
            action,
            payload or {},
            bind_host="127.0.0.1",
            bind_port=5055,
            connection=mem_db,
        )

    def test_ping(self, mem_db):
        data, error = self._run("PING", mem_db)
        assert error is None
        assert data["message"] == "PONG"

    def test_ping_case_insensitive(self, mem_db):
        data, error = self._run("ping", mem_db)
        assert error is None

    def test_server_info(self, mem_db):
        data, error = self._run("SERVER_INFO", mem_db)
        assert error is None
        assert "app_name" in data

    def test_list_jobs(self, mem_db):
        data, error = self._run("LIST_JOBS", mem_db)
        assert error is None
        assert "jobs" in data

    def test_unknown_action(self, mem_db):
        data, error = self._run("UNKNOWN_ACTION_XYZ", mem_db)
        assert error is not None
        assert "UNKNOWN_ACTION_XYZ" in error or "không xác định" in error.lower()

    def test_non_string_action(self, mem_db):
        data, error = dispatch(
            None,  # type: ignore[arg-type]
            {},
            bind_host="127.0.0.1",
            bind_port=5055,
            connection=mem_db,
        )
        assert error is not None
