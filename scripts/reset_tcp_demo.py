"""
scripts/reset_tcp_demo.py
=========================
Reset dữ liệu demo TCP về trạng thái ban đầu để có thể lặp lại demo.

Chạy từ thư mục gốc dự án:
    py -3.13 scripts/reset_tcp_demo.py

PHẠM VI (chỉ xóa những gì script này tạo ra):
    - Xóa TẤT CẢ bản ghi trong job_applications
      có candidate_id = id của tcp_candidate@demo.test
    - Không xóa user accounts.
    - Không xóa job_postings.
    - Không xóa bất kỳ dữ liệu nào của người dùng khác.
    - Không thay đổi schema hay migrations.
    - Không xóa tài khoản demo.

Sau khi reset:
    tcp_candidate@demo.test  → 0 đơn ứng tuyển
    tcp_company@demo.test    → 0 đơn nhận được

Idempotent: chạy lại nhiều lần không lỗi.
"""

from __future__ import annotations

import os
import sys
import sqlite3
import logging

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DEMO_CANDIDATE_EMAIL = "tcp_candidate@demo.test"
DEMO_COMPANY_EMAIL   = "tcp_company@demo.test"


def main() -> None:
    from app.utils.constants import DB_PATH
    from server.database.schema import create_all_tables
    from server.database.connection import db as _db

    logger.info("=" * 56)
    logger.info("SkillProof — Reset TCP Demo Data")
    logger.info("Database: %s", DB_PATH)
    logger.info("=" * 56)

    # Đảm bảo schema tồn tại
    create_all_tables()
    conn = _db.get_connection()
    conn.row_factory = sqlite3.Row

    # Tìm candidate_id demo
    cand_row = conn.execute(
        "SELECT id, email FROM users WHERE email = ?",
        (DEMO_CANDIDATE_EMAIL,),
    ).fetchone()

    if cand_row is None:
        logger.warning(
            "Không tìm thấy tài khoản demo '%s'.\n"
            "Chạy 'py -3.13 scripts/seed_tcp_demo.py' trước.",
            DEMO_CANDIDATE_EMAIL,
        )
        sys.exit(1)

    candidate_id = int(cand_row["id"])
    logger.info("[CANDIDATE] Tìm thấy: id=%d  email=%s", candidate_id, cand_row["email"])

    # Đếm đơn hiện tại trước khi xóa
    count_before = conn.execute(
        "SELECT COUNT(*) FROM job_applications WHERE candidate_id = ?",
        (candidate_id,),
    ).fetchone()[0]

    logger.info("[BEFORE]    %d đơn ứng tuyển của candidate này.", count_before)

    if count_before == 0:
        logger.info("[SKIP]      Không có đơn nào để reset. Demo đã sạch.")
        _report_state(conn, candidate_id)
        return

    # Xóa chỉ đơn của tcp_candidate
    conn.execute(
        "DELETE FROM job_applications WHERE candidate_id = ?",
        (candidate_id,),
    )
    conn.commit()

    count_after = conn.execute(
        "SELECT COUNT(*) FROM job_applications WHERE candidate_id = ?",
        (candidate_id,),
    ).fetchone()[0]

    logger.info("[AFTER]     %d đơn còn lại (kỳ vọng: 0).", count_after)
    _report_state(conn, candidate_id)
    logger.info("=" * 56)
    logger.info("Reset hoàn thành. Có thể chạy demo lại.")
    logger.info("=" * 56)


def _report_state(conn: sqlite3.Connection, candidate_id: int) -> None:
    """In trạng thái hiện tại để xác nhận."""
    # Tin tuyển dụng vẫn còn
    jobs = conn.execute(
        "SELECT COUNT(*) FROM job_postings WHERE status='published'"
    ).fetchone()[0]
    logger.info("[JOBS]      %d tin published còn trong DB.", jobs)

    # Người dùng vẫn còn
    users = conn.execute(
        "SELECT email, role FROM users WHERE email IN (?, ?)",
        (DEMO_CANDIDATE_EMAIL, DEMO_COMPANY_EMAIL),
    ).fetchall()
    for u in users:
        logger.info("[USER]      %s (%s) — còn nguyên.", u["email"], u["role"])


if __name__ == "__main__":
    main()
