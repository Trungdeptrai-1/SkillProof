"""
scripts/seed_tcp_demo.py
========================
Nạp dữ liệu demo cho TCP demo vào skillproof.db (database chính).

Chạy từ thư mục gốc dự án:
    py -3.13 scripts/seed_tcp_demo.py

Đặc điểm:
- AN TOÀN khi chạy lại nhiều lần (idempotent) — dùng INSERT OR IGNORE.
- Không xóa dữ liệu hiện có.
- Không thay đổi schema / migrations.
- Không sửa seed_skillproof_demo.py gốc.
- Không lưu mật khẩu dạng plaintext.
- Tạo tối thiểu: 1 ứng viên, 1 doanh nghiệp, 3 tin tuyển dụng published.

Tài khoản demo được tạo:
    candidate:  tcp_candidate@demo.test  / password xem cuối file
    company:    tcp_company@demo.test    / password xem cuối file

Mật khẩu demo (cả hai tài khoản): SkillProof2026!
"""

from __future__ import annotations

import os
import sys
import sqlite3
import logging

# ── Project root vào sys.path ─────────────────────────────────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DEMO_PASSWORD = "SkillProof2026!"

# ── Tài khoản demo ────────────────────────────────────────────────────────
DEMO_CANDIDATE = {
    "username":  "tcp_candidate",
    "email":     "tcp_candidate@demo.test",
    "full_name": "Nguyễn Demo Ứng Viên",
    "role":      "candidate",
}
DEMO_COMPANY = {
    "username":  "tcp_company",
    "email":     "tcp_company@demo.test",
    "full_name": "Công ty Demo SkillProof",
    "role":      "company",
}

# ── 3 tin tuyển dụng published ────────────────────────────────────────────
DEMO_JOBS = [
    {
        "title":        "Lập trình viên Python Backend",
        "description":  "Phát triển API backend với Python và FastAPI. Dữ liệu demo TCP.",
        "requirements": "Python, REST API, SQL, Git",
        "location":     "Hà Nội",
        "status":       "published",
    },
    {
        "title":        "Kỹ sư QA Automation",
        "description":  "Xây dựng framework kiểm thử tự động. Dữ liệu demo TCP.",
        "requirements": "Selenium, Pytest, CI/CD",
        "location":     "TP. Hồ Chí Minh",
        "status":       "published",
    },
    {
        "title":        "Nhà khoa học dữ liệu",
        "description":  "Phân tích dữ liệu và xây dựng mô hình ML. Dữ liệu demo TCP.",
        "requirements": "Python, Machine Learning, SQL, Pandas",
        "location":     "Đà Nẵng",
        "status":       "published",
    },
]


def _get_connection() -> sqlite3.Connection:
    """Lấy kết nối SQLite tới skillproof.db đã qua create_all_tables()."""
    from server.database.schema import create_all_tables
    from server.database.connection import db as _db

    create_all_tables()
    conn = _db.get_connection()
    conn.row_factory = sqlite3.Row
    return conn


def _user_exists(conn: sqlite3.Connection, email: str) -> int | None:
    row = conn.execute(
        "SELECT id FROM users WHERE email=?", (email,)
    ).fetchone()
    return int(row["id"]) if row else None


def _ensure_user(
    conn: sqlite3.Connection,
    username: str,
    email: str,
    full_name: str,
    role: str,
    password_hash: str,
) -> int:
    """INSERT OR IGNORE user, trả user_id dù đã tồn tại hay mới tạo."""
    conn.execute(
        """
        INSERT OR IGNORE INTO users
            (username, email, password, full_name, role, is_active)
        VALUES (?, ?, ?, ?, ?, 1)
        """,
        (username, email, password_hash, full_name, role),
    )
    conn.commit()
    return _user_exists(conn, email)  # type: ignore[return-value]


def _ensure_company_profile(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO company_profiles
            (user_id, company_name, industry, address,
             is_verified, description)
        VALUES (?, ?, ?, ?, 1, ?)
        """,
        (
            user_id,
            "Công ty Demo SkillProof",
            "Công nghệ thông tin",
            "123 Đường Demo, Hà Nội",
            "Doanh nghiệp demo cho trình diễn TCP.",
        ),
    )
    conn.commit()


def _ensure_candidate_profile(conn: sqlite3.Connection, user_id: int) -> None:
    # is_discoverable column được thêm bởi MIG-011
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO candidate_profiles
                (user_id, headline, years_experience,
                 is_discoverable, bio)
            VALUES (?, ?, ?, 1, ?)
            """,
            (
                user_id,
                "Demo Candidate — TCP SkillProof",
                2,
                "Hồ sơ demo cho trình diễn kết nối TCP.",
            ),
        )
        conn.commit()
    except sqlite3.OperationalError:
        # Nếu cột is_discoverable chưa có (migration chưa chạy)
        conn.execute(
            """
            INSERT OR IGNORE INTO candidate_profiles
                (user_id, headline, years_experience, bio)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, "Demo Candidate — TCP SkillProof", 2,
             "Hồ sơ demo cho trình diễn kết nối TCP."),
        )
        conn.commit()


def _ensure_jobs(
    conn: sqlite3.Connection, company_id: int
) -> list[int]:
    """Tạo 3 tin tuyển dụng demo nếu chưa có (kiểm tra theo title+company_id)."""
    job_ids: list[int] = []
    for job in DEMO_JOBS:
        row = conn.execute(
            "SELECT id FROM job_postings WHERE company_id=? AND title=?",
            (company_id, job["title"]),
        ).fetchone()
        if row:
            job_ids.append(int(row["id"]))
            logger.info("  Tin đã tồn tại: %s (id=%d)", job["title"], row["id"])
            continue

        cursor = conn.execute(
            """
            INSERT INTO job_postings
                (company_id, title, description, requirements,
                 location, status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                company_id,
                job["title"],
                job["description"],
                job["requirements"],
                job["location"],
                job["status"],
            ),
        )
        conn.commit()
        job_ids.append(int(cursor.lastrowid))
        logger.info("  Đã tạo tin: %s (id=%d)", job["title"], cursor.lastrowid)

    return job_ids


def _mark_setup_done(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO app_settings(key,value) VALUES('setup_done','1')"
    )
    conn.commit()


def main() -> None:
    from app.utils.helpers import hash_password
    from app.utils.constants import DB_PATH

    logger.info("=" * 56)
    logger.info("SkillProof — TCP Demo Data Seed")
    logger.info("Database: %s", DB_PATH)
    logger.info("=" * 56)

    conn = _get_connection()
    pw_hash = hash_password(DEMO_PASSWORD)

    # ── Tài khoản ứng viên demo ───────────────────────────────────────────
    cand_id = _ensure_user(
        conn,
        username=DEMO_CANDIDATE["username"],
        email=DEMO_CANDIDATE["email"],
        full_name=DEMO_CANDIDATE["full_name"],
        role="candidate",
        password_hash=pw_hash,
    )
    logger.info("[CANDIDATE] %s  id=%d", DEMO_CANDIDATE["email"], cand_id)
    _ensure_candidate_profile(conn, cand_id)

    # ── Tài khoản doanh nghiệp demo ───────────────────────────────────────
    comp_id = _ensure_user(
        conn,
        username=DEMO_COMPANY["username"],
        email=DEMO_COMPANY["email"],
        full_name=DEMO_COMPANY["full_name"],
        role="company",
        password_hash=pw_hash,
    )
    logger.info("[COMPANY]   %s  id=%d", DEMO_COMPANY["email"], comp_id)
    _ensure_company_profile(conn, comp_id)

    # ── Tin tuyển dụng ────────────────────────────────────────────────────
    logger.info("[JOBS] Đảm bảo 3 tin tuyển dụng published...")
    job_ids = _ensure_jobs(conn, comp_id)

    # ── Đảm bảo setup_done=1 ─────────────────────────────────────────────
    _mark_setup_done(conn)

    # ── Kiểm tra kết quả ─────────────────────────────────────────────────
    published = conn.execute(
        "SELECT COUNT(*) FROM job_postings WHERE status='published'"
    ).fetchone()[0]
    logger.info("=" * 56)
    logger.info("HOÀN THÀNH — Tổng tin published trong DB: %d", published)
    logger.info("")
    logger.info("Tài khoản demo:")
    logger.info("  ỨNGVIÊN : %s  /  %s", DEMO_CANDIDATE["email"], DEMO_PASSWORD)
    logger.info("  DOANH NGHIỆP : %s  /  %s", DEMO_COMPANY["email"], DEMO_PASSWORD)
    logger.info("")
    logger.info("ID tin tuyển dụng demo: %s", job_ids)
    logger.info("=" * 56)


if __name__ == "__main__":
    main()
