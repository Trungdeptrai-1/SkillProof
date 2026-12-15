"""
app.utils.ui_kit
================
Bộ component giao diện dùng chung cho SkillProof — Đợt 1 (Design System).

Mục đích: một nơi duy nhất cho các pattern UI lặp lại, để Đợt 2
chuẩn hóa toàn bộ màn hình nghiệp vụ theo cùng một bộ token.

Component:
  - PageHeader:   tiêu đề trang + mô tả + (tùy chọn) nút hành động
  - StatCard:     thẻ số liệu (số lớn, mô tả nhỏ)
  - EmptyState:   trạng thái không có dữ liệu, chuyên nghiệp, không giả dữ liệu

Nguyên tắc:
  - Chỉ dùng QSS token từ app/utils/styles.py — không tự chế màu mới.
  - Không nhận dữ liệu giả. EmptyState hiển thị mô tả thật, gợi ý thao tác thật.
  - Mọi component là QWidget thuần, drop-in vào bất kỳ layout nào.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.utils.constants import COLOR_LIGHT_GRAY, COLOR_TEXT_MUTED
from app.utils.styles import (
    EMPTY_STATE_STYLE,
    PAGE_HEADER_STYLE,
    STAT_CARD_STYLE,
    primary_button_style,
    secondary_button_style,
    outline_button_style,
    danger_button_style,
)


# ═════════════════════════════════════════════════════════════════════════════
# PageHeader
# ═════════════════════════════════════════════════════════════════════════════

def page_header(
    title: str,
    subtitle: str = "",
    action_text: str = "",
    action_callback: Callable[[], None] | None = None,
) -> QFrame:
    """Header trang chuẩn: tiêu đề lớn, mô tả nhỏ, nút hành động (tùy chọn).

    Usage:
        header = page_header("Quản lý hợp đồng", "Tổng 12 hợp đồng đang mở")
        layout.addWidget(header)
    """
    header = QFrame()
    header.setObjectName("PageHeader")
    header.setStyleSheet(PAGE_HEADER_STYLE)

    lay = QHBoxLayout(header)
    lay.setContentsMargins(24, 18, 24, 18)
    lay.setSpacing(16)

    text_col = QVBoxLayout()
    text_col.setSpacing(2)

    title_lbl = QLabel(title)
    title_lbl.setObjectName("PageHeaderTitle")
    text_col.addWidget(title_lbl)

    if subtitle:
        sub_lbl = QLabel(subtitle)
        sub_lbl.setObjectName("PageHeaderSubtitle")
        sub_lbl.setWordWrap(True)
        text_col.addWidget(sub_lbl)

    lay.addLayout(text_col, 1)

    if action_text and action_callback is not None:
        btn = QPushButton(action_text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(primary_button_style(font_size=13, padding="9px 16px"))
        btn.clicked.connect(action_callback)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignTop)

    return header


# ═════════════════════════════════════════════════════════════════════════════
# StatCard
# ═════════════════════════════════════════════════════════════════════════════

class StatCard(QFrame):
    """Thẻ số liệu: label viết hoa nhỏ + số lớn + mô tả chi tiết.

    Usage:
        card = StatCard("HỢP ĐỒNG", "12", "Hoạt động: 9\nĐóng: 3")
        layout.addWidget(card)
    """

    def __init__(
        self,
        title: str,
        value: str = "—",
        detail: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.setStyleSheet(STAT_CARD_STYLE)
        self.setMinimumHeight(140)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(6)

        self._title_lbl = QLabel(title)
        self._title_lbl.setObjectName("StatCardTitle")
        lay.addWidget(self._title_lbl)

        self._value_lbl = QLabel(value)
        self._value_lbl.setObjectName("StatCardValue")
        lay.addWidget(self._value_lbl)

        self._detail_lbl = QLabel(detail)
        self._detail_lbl.setObjectName("StatCardDetail")
        self._detail_lbl.setWordWrap(True)
        lay.addWidget(self._detail_lbl, 1)

    def set_value(self, value: str) -> None:
        self._value_lbl.setText(value)

    def set_detail(self, detail: str) -> None:
        self._detail_lbl.setText(detail)


# ═════════════════════════════════════════════════════════════════════════════
# EmptyState
# ═════════════════════════════════════════════════════════════════════════════

def empty_state(
    title: str,
    description: str = "",
    icon: str = "○",
    action_text: str = "",
    action_callback: Callable[[], None] | None = None,
    parent: QWidget | None = None,
) -> QFrame:
    """Trạng thái rỗng chuyên nghiệp.

    KHÔNG giả dữ liệu. Chỉ hiển thị:
      - icon đơn giản (mặc định ○, không emoji ồn ào)
      - tiêu đề ngắn gọn
      - mô tả lý do rỗng / hướng dẫn thao tác
      - (tùy chọn) một nút hành động hợp lệ

    Usage:
        empty = empty_state(
            "Chưa có hợp đồng nào",
            "Hợp đồng được tạo sau khi doanh nghiệp mời chuyên gia thành công.",
            action_text="Tìm chuyên gia",
            action_callback=self._open_expert_search,
        )
        layout.addWidget(empty, stretch=1)
    """
    frame = QFrame(parent)
    frame.setObjectName("EmptyState")
    frame.setStyleSheet(EMPTY_STATE_STYLE)

    lay = QVBoxLayout(frame)
    lay.setContentsMargins(40, 48, 40, 48)
    lay.setSpacing(12)
    lay.addStretch(1)

    icon_lbl = QLabel(icon)
    icon_lbl.setObjectName("EmptyStateIcon")
    icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(icon_lbl)

    title_lbl = QLabel(title)
    title_lbl.setObjectName("EmptyStateTitle")
    title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    title_lbl.setWordWrap(True)
    lay.addWidget(title_lbl)

    if description:
        desc_lbl = QLabel(description)
        desc_lbl.setObjectName("EmptyStateDescription")
        desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc_lbl.setWordWrap(True)
        lay.addWidget(desc_lbl)

    if action_text and action_callback is not None:
        btn = QPushButton(action_text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            "QPushButton{background:transparent;color:#2E86DE;"
            "border:1px solid #2E86DE;border-radius:6px;"
            "padding:8px 20px;font-size:13px;font-weight:600;}"
            "QPushButton:hover{background:#EEF6FF;}"
        )
        btn.clicked.connect(action_callback)
        lay.addSpacing(8)
        lay.addWidget(
            btn, 0, Qt.AlignmentFlag.AlignHCenter
        )

    lay.addStretch(2)
    return frame


class StatusBadge(QLabel):
    """Nhãn trạng thái chuẩn Enterprise Blue."""

    def __init__(
        self,
        text: str = "",
        kind: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName("StatusBadge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(26)
        self.set_status(text, kind)

    def set_status(self, text: str, kind: str = "neutral") -> None:
        palette = {
            "success": ("#DCFCE7", "#166534"),
            "warning": ("#FEF3C7", "#92400E"),
            "error": ("#FEE2E2", "#991B1B"),
            "info": ("#DBEAFE", "#1E40AF"),
            "neutral": ("#F1F5F9", "#475569"),
        }
        background, foreground = palette.get(kind, palette["neutral"])
        self.setText(text)
        self.setStyleSheet(
            f"background:{background};color:{foreground};"
            "border:none;border-radius:13px;"
            "padding:4px 10px;font-size:12px;font-weight:600;"
        )
