"""
Hằng số toàn cục của ứng dụng SkillProof.
"""

# ── Thông tin ứng dụng ────────────────────────────────────────────────────────
APP_NAME = "SkillProof"
APP_VERSION = "1.0.0"
APP_DESCRIPTION = (
    "Hệ thống quản lý và chứng nhận kỹ năng chuyên nghiệp.\n"
    "Theo dõi lộ trình học tập, đánh giá năng lực và cấp chứng chỉ."
)
APP_AUTHOR = "SkillProof Team"

# ── Kích thước cửa sổ ────────────────────────────────────────────────────────
WINDOW_MIN_WIDTH = 1024
WINDOW_MIN_HEIGHT = 680
WINDOW_DEFAULT_WIDTH = 1280
WINDOW_DEFAULT_HEIGHT = 720

WELCOME_WIDTH = 960
WELCOME_HEIGHT = 620

# ── Màu sắc chủ đạo (Navy & White) ───────────────────────────────────────────
COLOR_NAVY_DARK   = "#102A43"
COLOR_NAVY        = "#102A43"
COLOR_NAVY_MID    = "#1A3A5C"
COLOR_NAVY_LIGHT  = "#2563EB"
COLOR_ACCENT      = "#2563EB"
COLOR_ACCENT_HOVER = "#1D4ED8"
COLOR_WHITE       = "#FFFFFF"
COLOR_OFF_WHITE   = "#F1F5F9"
COLOR_LIGHT_GRAY  = "#E2E8F0"
COLOR_TEXT_DARK   = "#0F172A"
COLOR_TEXT_MUTED  = "#64748B"
COLOR_SUCCESS     = "#16A34A"
COLOR_WARNING     = "#D97706"
COLOR_ERROR       = "#DC2626"

# ── Phông chữ ────────────────────────────────────────────────────────────────
FONT_FAMILY = "Segoe UI"
FONT_SIZE_TITLE   = 32
FONT_SIZE_HEADING = 22
FONT_SIZE_SUBHEAD = 16
FONT_SIZE_BODY    = 13
FONT_SIZE_SMALL   = 11

# ── Cơ sở dữ liệu ────────────────────────────────────────────────────────────
import os
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH  = os.environ.get(
    "SKILLPROOF_DB_PATH",
    os.path.join(DATA_DIR, "skillproof.db"),
)
