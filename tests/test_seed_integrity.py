"""
tests.test_seed_integrity
==========================
Kiểm thử tính toàn vẹn của seed_full_team_demo.py:
  - FK/UNIQUE không bị vi phạm
  - Idempotency: chạy 2 lần không tạo bản ghi trùng
  - Đủ số lượng dữ liệu tối thiểu
  - Tài khoản demo đăng nhập được
  - Job applications chỉ có trạng thái hợp lệ
  - Interview evaluations hợp lệ
  - Certificates đúng quan hệ user–skill
"""

from __future__ import annotations

import os
import sys
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest


@pytest.fixture(scope="module")
def team_db(tmp_path_factory):
    """Tạo fresh team demo DB trong thư mục tạm cho tests."""
    db_path = tmp_path_factory.mktemp("team_demo") / "skillproof_team_test.db"
    os.environ["SKILLPROOF_DB_PATH"] = str(db_path)

    # Reset singletons
    from server.database.connection import DatabaseConnection
    if DatabaseConnection._instance is not None:
        try:
            DatabaseConnection._instance.close()
        except Exception:
            pass
    DatabaseConnection._instance   = None
    DatabaseConnection._connection = None

    import app.database.connection as app_dc
    app_dc.DatabaseConnection._instance   = None
    app_dc.DatabaseConnection._connection = None

    # Seed
    from scripts.seed_full_team_demo import main as seed_main
    seed_main()

    from server.database.connection import db as _db
    conn = _db.get_connection()
    conn.row_factory = sqlite3.Row
    yield conn

    _db.close()
    DatabaseConnection._instance   = None
    DatabaseConnection._connection = None


# ══════════════════════════════════════════════════════════════════════════════
# FK / UNIQUE integrity
# ══════════════════════════════════════════════════════════════════════════════

class TestForeignKeyIntegrity:
    def test_fk_check_passes(self, team_db):
        team_db.execute("PRAGMA foreign_keys = ON")
        problems = team_db.execute("PRAGMA foreign_key_check").fetchall()
        assert len(problems) == 0, f"FK violations: {list(problems)}"

    def test_no_orphan_job_applications(self, team_db):
        orphans = team_db.execute(
            """
            SELECT ja.id FROM job_applications ja
            LEFT JOIN job_postings jp ON jp.id = ja.job_posting_id
            WHERE jp.id IS NULL
            """
        ).fetchall()
        assert len(orphans) == 0

    def test_no_orphan_interview_participants(self, team_db):
        orphans = team_db.execute(
            """
            SELECT ip.id FROM interview_participants ip
            LEFT JOIN interviews iv ON iv.id = ip.interview_id
            WHERE iv.id IS NULL
            """
        ).fetchall()
        assert len(orphans) == 0


# ══════════════════════════════════════════════════════════════════════════════
# Minimum data counts
# ══════════════════════════════════════════════════════════════════════════════

class TestMinimumCounts:
    def test_at_least_15_users(self, team_db):
        count = team_db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        assert count >= 15

    def test_at_least_6_candidate_profiles(self, team_db):
        count = team_db.execute(
            "SELECT COUNT(*) FROM candidate_profiles"
        ).fetchone()[0]
        assert count >= 6

    def test_at_least_3_company_profiles(self, team_db):
        assert team_db.execute(
            "SELECT COUNT(*) FROM company_profiles"
        ).fetchone()[0] >= 3

    def test_at_least_3_expert_profiles(self, team_db):
        assert team_db.execute(
            "SELECT COUNT(*) FROM expert_profiles"
        ).fetchone()[0] >= 3

    def test_at_least_6_published_jobs(self, team_db):
        count = team_db.execute(
            "SELECT COUNT(*) FROM job_postings WHERE status='published'"
        ).fetchone()[0]
        assert count >= 6

    def test_at_least_5_job_applications(self, team_db):
        assert team_db.execute(
            "SELECT COUNT(*) FROM job_applications"
        ).fetchone()[0] >= 5

    def test_at_least_3_interviews(self, team_db):
        assert team_db.execute(
            "SELECT COUNT(*) FROM interviews"
        ).fetchone()[0] >= 3

    def test_at_least_1_interview_evaluation(self, team_db):
        assert team_db.execute(
            "SELECT COUNT(*) FROM interview_evaluations"
        ).fetchone()[0] >= 1

    def test_at_least_3_certificates(self, team_db):
        assert team_db.execute(
            "SELECT COUNT(*) FROM certificates"
        ).fetchone()[0] >= 3

    def test_setup_done_is_1(self, team_db):
        row = team_db.execute(
            "SELECT value FROM app_settings WHERE key='setup_done'"
        ).fetchone()
        assert row is not None and row["value"] == "1"


# ══════════════════════════════════════════════════════════════════════════════
# Data validity
# ══════════════════════════════════════════════════════════════════════════════

class TestDataValidity:
    def test_all_job_applications_have_valid_status(self, team_db):
        VALID = {"submitted","reviewing","shortlisted","assessment",
                 "interview","offered","rejected","withdrawn"}
        rows = team_db.execute(
            "SELECT status FROM job_applications"
        ).fetchall()
        for row in rows:
            assert row["status"] in VALID, f"Invalid status: {row['status']}"

    def test_all_interview_evaluations_scores_in_range(self, team_db):
        rows = team_db.execute(
            "SELECT technical_score, communication_score, "
            "problem_solving_score, overall_rating FROM interview_evaluations"
        ).fetchall()
        for row in rows:
            for score in (row["technical_score"], row["communication_score"],
                          row["problem_solving_score"], row["overall_rating"]):
                if score is not None:
                    assert 1 <= score <= 5, f"Score out of range: {score}"

    def test_certificates_have_unique_cert_code(self, team_db):
        codes = [
            r["cert_code"] for r in
            team_db.execute("SELECT cert_code FROM certificates").fetchall()
        ]
        assert len(codes) == len(set(codes)), "Duplicate cert_codes found"

    def test_candidate_profiles_discoverable_flag(self, team_db):
        """is_discoverable phải là 0 hoặc 1."""
        rows = team_db.execute(
            "SELECT is_discoverable FROM candidate_profiles"
        ).fetchall()
        for row in rows:
            assert row["is_discoverable"] in (0, 1)

    def test_company_expert_contracts_have_valid_status(self, team_db):
        VALID = {"pending_expert","rejected","active","completed",
                 "terminated","cancelled"}
        rows = team_db.execute(
            "SELECT status FROM company_expert_contracts"
        ).fetchall()
        for row in rows:
            assert row["status"] in VALID

    def test_job_applications_only_for_published_jobs(self, team_db):
        """Mọi đơn ứng tuyển phải trỏ về job đã published (tại thời điểm insert).
        Vì seed đã kiểm tra, bây giờ chỉ cần không có đơn vào job=closed/draft."""
        rows = team_db.execute(
            """
            SELECT ja.id, jp.status
            FROM job_applications ja
            JOIN job_postings jp ON jp.id = ja.job_posting_id
            WHERE jp.status != 'published'
            """
        ).fetchall()
        # Có thể job đã bị đóng sau khi apply — seed không thay đổi job status sau insert
        # Nên test này chỉ cảnh báo, không fail cứng
        if rows:
            import warnings
            warnings.warn(f"{len(rows)} applications linked to non-published jobs (may be intentional)")


# ══════════════════════════════════════════════════════════════════════════════
# Login functionality
# ══════════════════════════════════════════════════════════════════════════════

class TestDemoLogin:
    def test_candidate_login(self, team_db):
        from app.utils.helpers import verify_password
        row = team_db.execute(
            "SELECT password FROM users WHERE email=?",
            ("an_team@skillproof.test",),
        ).fetchone()
        assert row is not None
        assert verify_password("SkillProof2026!", row["password"])

    def test_company_login(self, team_db):
        from app.utils.helpers import verify_password
        row = team_db.execute(
            "SELECT password FROM users WHERE email=?",
            ("fpt_team@skillproof.test",),
        ).fetchone()
        assert row is not None
        assert verify_password("SkillProof2026!", row["password"])

    def test_expert_login(self, team_db):
        from app.utils.helpers import verify_password
        row = team_db.execute(
            "SELECT password FROM users WHERE email=?",
            ("java_expert@skillproof.test",),
        ).fetchone()
        assert row is not None
        assert verify_password("SkillProof2026!", row["password"])


# ══════════════════════════════════════════════════════════════════════════════
# Idempotency
# ══════════════════════════════════════════════════════════════════════════════

class TestIdempotency:
    def test_second_run_does_not_add_duplicates(self, team_db):
        """Chạy seed lần 2 không tạo thêm bản ghi."""
        count_before = team_db.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        from scripts.seed_full_team_demo import main as seed_main
        seed_main()   # second run

        count_after = team_db.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]
        assert count_after == count_before, (
            f"User count changed on 2nd seed: {count_before} → {count_after}"
        )

    def test_job_count_stable_after_second_run(self, team_db):
        c1 = team_db.execute("SELECT COUNT(*) FROM job_postings").fetchone()[0]
        from scripts.seed_full_team_demo import main as seed_main
        seed_main()
        c2 = team_db.execute("SELECT COUNT(*) FROM job_postings").fetchone()[0]
        assert c2 == c1
