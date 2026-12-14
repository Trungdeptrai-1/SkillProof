"""
Stylesheet tập trung cho ứng dụng SkillProof.
Dùng QSS (Qt Style Sheets) – tương tự CSS.
"""

from app.utils.constants import (
    COLOR_NAVY_DARK, COLOR_NAVY, COLOR_NAVY_MID, COLOR_NAVY_LIGHT,
    COLOR_ACCENT, COLOR_ACCENT_HOVER,
    COLOR_WHITE, COLOR_OFF_WHITE, COLOR_LIGHT_GRAY,
    COLOR_TEXT_DARK, COLOR_TEXT_MUTED,
    COLOR_SUCCESS, COLOR_WARNING, COLOR_ERROR,
    FONT_FAMILY,
)


# ── Stylesheet toàn cục ───────────────────────────────────────────────────────
GLOBAL_STYLE = f"""
* {{
    font-family: "{FONT_FAMILY}", "Arial", sans-serif;
    outline: none;
}}

QMainWindow, QDialog {{
    background-color: {COLOR_OFF_WHITE};
}}

QWidget {{
    color: {COLOR_TEXT_DARK};
    font-size: 13px;
}}

/* Neutral baseline: labels do not inherit a panel's border/background.
   Explicit per-label badges and notices still override this default. */
QLabel {{
    background: transparent;
    border: none;
    color: {COLOR_TEXT_DARK};
}}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDateTimeEdit, QSpinBox {{
    background-color: {COLOR_WHITE};
    color: {COLOR_TEXT_DARK};
    border: 1px solid {COLOR_LIGHT_GRAY};
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 32px;
    selection-background-color: #DBEAFE;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QComboBox:focus, QDateTimeEdit:focus, QSpinBox:focus {{
    border: 1px solid {COLOR_ACCENT};
}}
QLineEdit:disabled, QTextEdit:disabled, QComboBox:disabled {{
    background-color: #F2F5F9;
    color: {COLOR_TEXT_MUTED};
}}
QPushButton {{
    border-radius: 8px;
    padding: 7px 14px;
    min-height: 34px;
}}
QPushButton:focus {{
    border: 1px solid {COLOR_ACCENT};
}}
QTableWidget, QTableView {{
    background: {COLOR_WHITE};
    alternate-background-color: #F7F9FC;
    border: 1px solid #DAE3EE;
    border-radius: 10px;
    gridline-color: #EDF1F7;
    selection-background-color: #E4F0FF;
    selection-color: {COLOR_NAVY_DARK};
}}
QHeaderView::section {{
    background: #EEF3FA;
    color: {COLOR_NAVY_MID};
    border: none;
    border-bottom: 1px solid #DAE3EE;
    padding: 10px;
    font-weight: 600;
}}
QScrollArea {{
    border: none;
}}
QGroupBox {{
    border: 1px solid #DAE3EE;
    border-radius: 10px;
    margin-top: 12px;
    padding-top: 12px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
}}

/* ── Scrollbar ── */
QScrollBar:vertical {{
    background: {COLOR_LIGHT_GRAY};
    width: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical {{
    background: {COLOR_NAVY_MID};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

/* ── Tooltip ── */
QToolTip {{
    background-color: {COLOR_NAVY_DARK};
    color: {COLOR_WHITE};
    border: 1px solid {COLOR_NAVY_MID};
    padding: 4px 8px;
    border-radius: 4px;
    font-size: 12px;
}}
"""


# ── Button styles ─────────────────────────────────────────────────────────────
def primary_button_style(
    font_size: int = 14,
    padding: str = "12px 40px",
    border_radius: int = 8,
) -> str:
    return f"""
        QPushButton {{
            background-color: {COLOR_ACCENT};
            color: {COLOR_WHITE};
            border: none;
            border-radius: {border_radius}px;
            padding: {padding};
            font-size: {font_size}px;
            font-weight: 600;
            letter-spacing: 0.5px;
        }}
        QPushButton:hover {{
            background-color: {COLOR_ACCENT_HOVER};
        }}
        QPushButton:pressed {{
            background-color: {COLOR_NAVY_LIGHT};
        }}
        QPushButton:disabled {{
            background-color: {COLOR_LIGHT_GRAY};
            color: {COLOR_TEXT_MUTED};
        }}
    """


def secondary_button_style(
    font_size: int = 13,
    padding: str = "10px 28px",
    border_radius: int = 8,
) -> str:
    return f"""
        QPushButton {{
            background-color: transparent;
            color: {COLOR_ACCENT};
            border: 2px solid {COLOR_ACCENT};
            border-radius: {border_radius}px;
            padding: {padding};
            font-size: {font_size}px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background-color: {COLOR_ACCENT};
            color: {COLOR_WHITE};
        }}
        QPushButton:pressed {{
            background-color: {COLOR_ACCENT_HOVER};
            color: {COLOR_WHITE};
        }}
    """


def ghost_button_style(font_size: int = 13) -> str:
    return f"""
        QPushButton {{
            background-color: transparent;
            color: {COLOR_WHITE};
            border: 2px solid rgba(255,255,255,0.6);
            border-radius: 8px;
            padding: 10px 28px;
            font-size: {font_size}px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            border-color: {COLOR_WHITE};
            background-color: rgba(255,255,255,0.1);
        }}
        QPushButton:pressed {{
            background-color: rgba(255,255,255,0.2);
        }}
    """


def outline_button_style(
    font_size: int = 13,
    padding: str = "9px 16px",
) -> str:
    return f"""
        QPushButton {{
            background-color: {COLOR_WHITE};
            color: {COLOR_ACCENT};
            border: 1px solid {COLOR_ACCENT};
            border-radius: 8px;
            padding: {padding};
            min-height: 38px;
            font-size: {font_size}px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background-color: #EFF6FF;
        }}
        QPushButton:disabled {{
            background-color: #F8FAFC;
            color: {COLOR_TEXT_MUTED};
            border-color: {COLOR_LIGHT_GRAY};
        }}
    """


def danger_button_style(
    font_size: int = 13,
    padding: str = "9px 16px",
) -> str:
    return f"""
        QPushButton {{
            background-color: {COLOR_ERROR};
            color: {COLOR_WHITE};
            border: none;
            border-radius: 8px;
            padding: {padding};
            min-height: 38px;
            font-size: {font_size}px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background-color: #B91C1C;
        }}
        QPushButton:disabled {{
            background-color: {COLOR_LIGHT_GRAY};
            color: {COLOR_TEXT_MUTED};
        }}
    """


# ── Input styles ──────────────────────────────────────────────────────────────
INPUT_STYLE = f"""
    QLineEdit, QTextEdit, QComboBox {{
        background-color: {COLOR_WHITE};
        color: {COLOR_TEXT_DARK};
        border: 1.5px solid {COLOR_LIGHT_GRAY};
        border-radius: 6px;
        padding: 8px 12px;
        font-size: 13px;
        selection-background-color: {COLOR_ACCENT};
    }}
    QLineEdit:focus, QTextEdit:focus, QComboBox:focus {{
        border-color: {COLOR_ACCENT};
    }}
    QLineEdit:hover, QTextEdit:hover, QComboBox:hover {{
        border-color: {COLOR_NAVY_LIGHT};
    }}
"""

# ── Card / Panel ──────────────────────────────────────────────────────────────
CARD_STYLE = f"""
    QFrame {{
        background-color: {COLOR_WHITE};
        border-radius: 12px;
        border: 1px solid {COLOR_LIGHT_GRAY};
    }}
"""

# ── Status label ──────────────────────────────────────────────────────────────
STATUS_SUCCESS_STYLE = f"color: {COLOR_SUCCESS}; font-size: 12px;"
STATUS_ERROR_STYLE   = f"color: {COLOR_ERROR};   font-size: 12px;"
STATUS_WARNING_STYLE = f"color: {COLOR_WARNING}; font-size: 12px;"


# ── Empty state (trang không có dữ liệu) ─────────────────────────────────────
# Chuẩn Enterprise: tiêu đề + mô tả + gợi ý thao tác, KHÔNG có dữ liệu giả.
EMPTY_STATE_STYLE = f"""
    QFrame#EmptyState {{
        background: {COLOR_WHITE};
        border: 1px solid {COLOR_LIGHT_GRAY};
        border-radius: 14px;
    }}
    QLabel#EmptyStateIcon {{
        background: transparent;
        border: none;
        font-size: 42px;
        color: {COLOR_TEXT_MUTED};
    }}
    QLabel#EmptyStateTitle {{
        background: transparent;
        border: none;
        color: {COLOR_NAVY_DARK};
        font-size: 16px;
        font-weight: 700;
    }}
    QLabel#EmptyStateDescription {{
        background: transparent;
        border: none;
        color: {COLOR_TEXT_MUTED};
        font-size: 13px;
    }}
"""


def empty_state_style() -> str:
    """QSS cho empty-state container. Dùng cùng objectName ở trên."""
    return EMPTY_STATE_STYLE


# ── Page header (tiêu đề trang chuẩn) ─────────────────────────────────────────
PAGE_HEADER_STYLE = f"""
    QFrame#PageHeader {{
        background: {COLOR_WHITE};
        border: 1px solid {COLOR_LIGHT_GRAY};
        border-radius: 12px;
    }}
    QLabel#PageHeaderTitle {{
        background: transparent;
        border: none;
        color: {COLOR_NAVY_DARK};
        font-size: 20px;
        font-weight: 700;
    }}
    QLabel#PageHeaderSubtitle {{
        background: transparent;
        border: none;
        color: {COLOR_TEXT_MUTED};
        font-size: 13px;
    }}
"""


# ── Metric / Stat card (thẻ số liệu) ─────────────────────────────────────────
STAT_CARD_STYLE = f"""
    QFrame#StatCard {{
        background: {COLOR_WHITE};
        border: 1px solid {COLOR_LIGHT_GRAY};
        border-radius: 12px;
    }}
    QLabel#StatCardTitle {{
        background: transparent;
        border: none;
        color: {COLOR_TEXT_MUTED};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    QLabel#StatCardValue {{
        background: transparent;
        border: none;
        color: {COLOR_NAVY_DARK};
        font-size: 32px;
        font-weight: 700;
    }}
    QLabel#StatCardDetail {{
        background: transparent;
        border: none;
        color: {COLOR_TEXT_MUTED};
        font-size: 11px;
    }}
"""
