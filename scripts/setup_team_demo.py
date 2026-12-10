"""
scripts/setup_team_demo.py
==========================
Lệnh một bước thiết lập database demo nhóm SkillProof.

Chạy từ thư mục gốc dự án:
    py -3.13 scripts/setup_team_demo.py

Kết quả:
    - Tạo file: demo/team/skillproof_team.db
    - Tạo schema đầy đủ (create_all_tables + tất cả migrations)
    - Nạp dữ liệu demo nhóm (seed_full_team_demo)
    - Xuất thông tin tài khoản

Lưu ý:
    - Database demo CÁch BIỆT hoàn toàn với data/skillproof.db thật
    - Có thể chạy lại để kiểm tra idempotency
    - Không xóa database nếu đã tồn tại (chỉ cập nhật dữ liệu)
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def main() -> None:
    # ── Đường dẫn database demo ───────────────────────────────────────────
    demo_dir = _ROOT / "demo" / "team"
    demo_dir.mkdir(parents=True, exist_ok=True)
    db_path = demo_dir / "skillproof_team.db"

    # Trỏ SKILLPROOF_DB_PATH tới demo DB TRƯỚC khi import bất kỳ module nào
    os.environ["SKILLPROOF_DB_PATH"] = str(db_path)
    logger.info("=" * 64)
    logger.info("SkillProof — Team Demo Setup")
    logger.info("Database: %s", db_path)
    logger.info("=" * 64)

    # Reset singleton để dùng đúng DB path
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

    # Seed dữ liệu
    from scripts.seed_full_team_demo import main as seed_main
    seed_main()

    # ── In tài khoản demo ─────────────────────────────────────────────────
    logger.info("")
    logger.info("╔══════════════════════════════════════════════════════════╗")
    logger.info("║          TÀI KHOẢN DEMO NHÓM SKILLPROOF                 ║")
    logger.info("╠══════════════════════════════════════════════════════════╣")
    logger.info("║  Mật khẩu tất cả: SkillProof2026!                       ║")
    logger.info("╠══════════╦═══════════════════════════════════════════════╣")
    logger.info("║  ROLE    ║  EMAIL                                        ║")
    logger.info("╠══════════╬═══════════════════════════════════════════════╣")
    accounts = [
        ("admin",     "admin_team@skillproof.test"),
        ("company",   "fpt_team@skillproof.test"),
        ("company",   "vng_team@skillproof.test"),
        ("company",   "viettel_team@skillproof.test"),
        ("candidate", "an_team@skillproof.test"),
        ("candidate", "binh_team@skillproof.test"),
        ("candidate", "chi_team@skillproof.test"),
        ("candidate", "dung_team@skillproof.test"),
        ("candidate", "hoa_team@skillproof.test"),
        ("candidate", "khanh_team@skillproof.test"),
        ("expert",    "java_expert@skillproof.test"),
        ("expert",    "qa_expert@skillproof.test"),
        ("expert",    "ai_expert@skillproof.test"),
    ]
    for role, email in accounts:
        logger.info("║  %-8s║  %-43s║", role, email)
    logger.info("╚══════════╩═══════════════════════════════════════════════╝")
    logger.info("")
    logger.info("Lệnh chạy TCP Server (trỏ về demo DB):")
    logger.info("  SKILLPROOF_DB_PATH=%s py -3.13 -m server.network.tcp_server", db_path)
    logger.info("")
    logger.info("Lệnh chạy Desktop App (trỏ về demo DB):")
    logger.info("  SKILLPROOF_DB_PATH=%s py -3.13 main.py", db_path)
    logger.info("=" * 64)


if __name__ == "__main__":
    main()
