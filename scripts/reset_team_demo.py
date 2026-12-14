"""
scripts/reset_team_demo.py
==========================
Reset an toàn dữ liệu demo nhóm về trạng thái ban đầu.

Chạy từ thư mục gốc:
    py -3.13 scripts/reset_team_demo.py

Phạm vi reset (chỉ xóa dữ liệu sinh ra khi sử dụng demo):
    - job_applications của các tài khoản demo nhóm
    - saved_job_postings của các tài khoản demo nhóm
    - direct_recruitment_invitations của các tài khoản demo nhóm
    - interview_evaluations, interview_participants của các interviews demo
    - application_interviews của các applications demo
    - Phiên làm bài (exam_sessions, exam_answers) của demo candidates
    - recruitment_invitations chưa được accept

Không xóa:
    - User accounts, profiles
    - Job postings
    - Skills, certificates, assessments
    - Company-expert contracts
    - Core interview records

Sau khi reset:
    - Tái seed các dữ liệu cơ bản bằng seed_full_team_demo
"""

from __future__ import annotations

import logging
import os
import sys
import sqlite3
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DEMO_EMAILS = [
    "an_team@skillproof.test",
    "binh_team@skillproof.test",
    "chi_team@skillproof.test",
    "dung_team@skillproof.test",
    "hoa_team@skillproof.test",
    "khanh_team@skillproof.test",
]


def main() -> None:
    demo_db = _ROOT / "demo" / "team" / "skillproof_team.db"
    if not demo_db.exists():
        logger.error("Demo database không tồn tại: %s", demo_db)
        logger.error("Chạy setup_team_demo.py trước.")
        sys.exit(1)

    os.environ["SKILLPROOF_DB_PATH"] = str(demo_db)

    # Reset DB singleton
    from server.database.connection import DatabaseConnection
    if DatabaseConnection._instance is not None:
        try:
            DatabaseConnection._instance.close()
        except Exception:
            pass
    DatabaseConnection._instance   = None
    DatabaseConnection._connection = None

    from server.database.schema import create_all_tables
    from server.database.connection import db as _db

    create_all_tables()
    conn = _db.get_connection()
    conn.row_factory = sqlite3.Row

    logger.info("=" * 60)
    logger.info("SkillProof — Reset Team Demo")
    logger.info("Database: %s", demo_db)
    logger.info("=" * 60)

    # Lấy candidate IDs
    placeholders = ",".join("?" for _ in DEMO_EMAILS)
    cand_rows = conn.execute(
        f"SELECT id FROM users WHERE email IN ({placeholders})",
        DEMO_EMAILS,
    ).fetchall()
    cand_ids = [r["id"] for r in cand_rows]

    if not cand_ids:
        logger.warning("Không tìm thấy tài khoản demo — đã reset?")
        return

    logger.info("Tìm thấy %d candidate demo.", len(cand_ids))

    # Đếm trước
    for tbl in ["job_applications", "saved_job_postings",
                "direct_recruitment_invitations"]:
        try:
            ph = ",".join("?" for _ in cand_ids)
            count = conn.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE candidate_id IN ({ph})",
                cand_ids,
            ).fetchone()[0]
            logger.info("  Trước reset — %s: %d dòng", tbl, count)
        except Exception:
            pass

    # Xóa exam_answers và exam_sessions (cascade từ candidate)
    ph = ",".join("?" for _ in cand_ids)
    conn.execute(
        f"DELETE FROM exam_sessions WHERE candidate_id IN ({ph})", cand_ids
    )
    conn.commit()
    logger.info("exam_sessions reset.")

    # Xóa application_interviews (cascade sẽ xóa khi job_applications bị xóa)
    # nhưng ta cần giữ interview records — chỉ xóa link
    app_ids = [
        r["id"] for r in conn.execute(
            f"SELECT id FROM job_applications WHERE candidate_id IN ({ph})",
            cand_ids,
        ).fetchall()
    ]
    if app_ids:
        aph = ",".join("?" for _ in app_ids)
        conn.execute(
            f"DELETE FROM application_interviews WHERE application_id IN ({aph})",
            app_ids,
        )
        conn.commit()
    logger.info("application_interviews reset.")

    # Xóa job_applications
    conn.execute(
        f"DELETE FROM job_applications WHERE candidate_id IN ({ph})", cand_ids
    )
    conn.commit()
    logger.info("job_applications reset.")

    # Xóa saved_job_postings
    conn.execute(
        f"DELETE FROM saved_job_postings WHERE candidate_id IN ({ph})", cand_ids
    )
    conn.commit()
    logger.info("saved_job_postings reset.")

    # Xóa direct_recruitment_invitations
    conn.execute(
        f"DELETE FROM direct_recruitment_invitations WHERE candidate_id IN ({ph})",
        cand_ids,
    )
    conn.commit()
    logger.info("direct_recruitment_invitations reset.")

    # Xóa recruitment_invitations pending
    conn.execute(
        f"DELETE FROM recruitment_invitations "
        f"WHERE candidate_id IN ({ph}) AND status='pending'",
        cand_ids,
    )
    conn.commit()
    logger.info("recruitment_invitations (pending) reset.")

    # Tái seed dữ liệu cơ bản
    logger.info("Tái seed dữ liệu cơ bản...")
    from scripts.seed_full_team_demo import main as seed_main
    seed_main()

    logger.info("=" * 60)
    logger.info("Reset hoàn thành. Demo sẵn sàng chạy lại.")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
