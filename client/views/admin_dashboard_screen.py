"""Administrative landing page with explicit status for unavailable features."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QProgressBar,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.models.user_model import UserModel
from server.controllers.auth_controller import auth_controller
from app.utils.constants import (
    APP_NAME,
    COLOR_LIGHT_GRAY,
    COLOR_NAVY_DARK,
    COLOR_NAVY_MID,
    COLOR_OFF_WHITE,
    COLOR_TEXT_DARK,
    COLOR_TEXT_MUTED,
    COLOR_WHITE,
    WINDOW_MIN_HEIGHT,
    WINDOW_MIN_WIDTH,
)
from app.utils.styles import primary_button_style


class AdminStatisticsData(Protocol):
    total_users: int
    active_users: int
    inactive_users: int
    deleted_users: int
    candidate_profiles: int
    company_profiles: int
    expert_profiles: int
    total_skills: int
    active_skills: int
    inactive_skills: int


class AdminStatisticsResult(Protocol):
    success: bool
    message: str
    statistics: AdminStatisticsData | None


class AdminDashboardController(Protocol):
    def get_statistics(self) -> AdminStatisticsResult: ...


class AdminDashboardScreen(QWidget):
    """Admin dashboard backed by the administrator Controller."""

    def __init__(
        self,
        user: UserModel,
        parent: QWidget | None = None,
        controller: AdminDashboardController | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumSize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self._user = user
        self._controller = controller
        self.on_open_tcp_demo = None
        self._on_logout_cb: Callable[[], None] | None = None
        self._on_open_users_cb: Callable[[], None] | None = None
        self._on_open_skills_cb: Callable[[], None] | None = None
        self._on_open_certificates_cb: Callable[[], None] | None = None
        self._setup_ui()

    @property
    def on_logout(self) -> Callable[[], None] | None:
        return self._on_logout_cb

    @on_logout.setter
    def on_logout(self, callback: Callable[[], None] | None) -> None:
        self._on_logout_cb = callback

    @property
    def on_open_users(self) -> Callable[[], None] | None:
        return self._on_open_users_cb

    @on_open_users.setter
    def on_open_users(self, callback: Callable[[], None] | None) -> None:
        self._on_open_users_cb = callback

    @property
    def on_open_skills(self) -> Callable[[], None] | None:
        return self._on_open_skills_cb

    @on_open_skills.setter
    def on_open_skills(self, callback: Callable[[], None] | None) -> None:
        self._on_open_skills_cb = callback

    @property
    def on_open_certificates(self) -> Callable[[], None] | None:
        return self._on_open_certificates_cb

    @on_open_certificates.setter
    def on_open_certificates(
        self, callback: Callable[[], None] | None
    ) -> None:
        self._on_open_certificates_cb = callback

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())

        # ── Scroll area bao ngoài content ─────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(f"QScrollArea{{background:{COLOR_OFF_WHITE};}}")

        content = QWidget()
        content.setObjectName("AdminContent")
        content.setStyleSheet(
            f"QWidget#AdminContent{{background:{COLOR_OFF_WHITE};}}"
        )
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(32, 28, 32, 28)
        content_layout.setSpacing(16)

        hero = QFrame()
        hero.setObjectName("AdminHero")
        hero.setStyleSheet("QFrame#AdminHero {background:#102A43;border:0;border-radius:14px;}")
        header = QHBoxLayout(hero)
        header.setContentsMargins(24, 22, 24, 22)
        heading = QVBoxLayout()
        heading.setSpacing(7)
        greeting = QLabel(f"Xin chào, {self._user.display_name}")
        greeting.setStyleSheet("color:#BAD7F0;font-size:13px;font-weight:600;background:transparent;border:none;")
        heading.addWidget(greeting)
        title = QLabel("Tổng quan quản trị")
        title.setStyleSheet("QLabel {color:white;font-size:28px;font-weight:700;background:transparent;border:none;}")
        subtitle = QLabel("Quản lý tài khoản, danh mục kỹ năng và chứng chỉ.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("QLabel {color:#D3E3F3;font-size:13px;background:transparent;border:none;}")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)
        self._refresh_statistics_button = QPushButton("Làm mới thống kê")
        self._refresh_statistics_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_statistics_button.setStyleSheet(primary_button_style(font_size=13, padding="8px 14px"))
        self._refresh_statistics_button.setFixedHeight(44)
        self._refresh_statistics_button.clicked.connect(self.refresh_statistics)
        header.addWidget(self._refresh_statistics_button)
        content_layout.addWidget(hero)
        self._statistics_status = QLabel("")
        self._statistics_status.setWordWrap(True)
        content_layout.addWidget(self._statistics_status)

        statistics = QHBoxLayout()
        statistics.setSpacing(16)
        users_statistics, self._users_value, self._users_detail = (
            self._statistics_card("TÀI KHOẢN", "Tổng chưa xóa")
        )
        profiles_statistics, self._profiles_value, self._profiles_detail = (
            self._statistics_card("HỒ SƠ", "Tổng hồ sơ")
        )
        skills_statistics, self._skills_value, self._skills_detail = (
            self._statistics_card("KỸ NĂNG", "Tổng kỹ năng")
        )
        statistics.addWidget(users_statistics)
        statistics.addWidget(profiles_statistics)
        statistics.addWidget(skills_statistics)
        content_layout.addLayout(statistics)

        section = QLabel("Quản lý hệ thống")
        section.setStyleSheet("color:#102A43;font-size:19px;font-weight:700;")
        content_layout.addWidget(section)
        workspace = QHBoxLayout()
        workspace.setSpacing(14)
        distribution = QFrame()
        distribution.setObjectName("AdminDistribution")
        distribution.setStyleSheet("QFrame#AdminDistribution {background:white;border:1px solid #DDE6EF;border-radius:12px;}")
        d = QVBoxLayout(distribution)
        d.setContentsMargins(20, 18, 20, 18)
        d.setSpacing(12)
        title = QLabel("Phân bố hồ sơ")
        title.setStyleSheet("color:#102A43;font-size:16px;font-weight:700;")
        d.addWidget(title)
        self._profile_bars = []
        for name, color in (("Ứng viên", "#2563EB"), ("Doanh nghiệp", "#0D9488"), ("Chuyên gia", "#7C3AED")):
            row = QHBoxLayout()
            label = QLabel(name)
            label.setStyleSheet("color:#475569;font-weight:600;")
            value = QLabel("—")
            value.setStyleSheet("color:#102A43;font-weight:700;")
            row.addWidget(label)
            row.addStretch()
            row.addWidget(value)
            d.addLayout(row)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(10)
            bar.setStyleSheet("QProgressBar {background:#EAF0F6;border:0;border-radius:5px;}"
                              f"QProgressBar::chunk {{background:{color};border-radius:5px;}}")
            d.addWidget(bar)
            self._profile_bars.append((value, bar))
        d.addStretch()
        workspace.addWidget(distribution, 2)
        cards = QVBoxLayout()
        cards.setSpacing(10)
        users_card, self._users_card_button = self._action_card(
            "Quản lý người dùng", "Tìm, lọc và cập nhật trạng thái tài khoản.",
            "Quản lý tài khoản", self._open_users)
        skills_card, self._skills_card_button = self._action_card(
            "Quản lý kỹ năng", "Tạo, chỉnh sửa và quản lý danh mục kỹ năng.",
            "Quản lý kỹ năng", self._open_skills)
        certificates_card, self._certificates_card_button = self._action_card(
            "Chứng chỉ", "Cấp, xác minh và thu hồi chứng chỉ.",
            "Quản lý chứng chỉ", self._open_certificates)
        for card in (users_card, skills_card, certificates_card):
            cards.addWidget(card)
        workspace.addLayout(cards, 3)
        content_layout.addLayout(workspace)

        content_layout.addStretch()

        scroll.setWidget(content)
        layout.addWidget(scroll, stretch=1)
        self.refresh_statistics()

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setFixedWidth(242)
        sidebar.setObjectName("AdminSidebar")
        sidebar.setStyleSheet(
            "QWidget#AdminSidebar { background: #102A43; }"
        )
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(20, 28, 20, 20)
        title = QLabel(f"✓  {APP_NAME}")
        title.setStyleSheet(
            f"color:{COLOR_WHITE};font-size:16px;font-weight:700;"
        )
        layout.addWidget(title)
        layout.addSpacing(28)

        identity = QLabel(
            f"{self._user.display_name}\n"
            f"{self._user.email}\nQuản trị viên"
        )
        identity.setWordWrap(True)
        identity.setStyleSheet(
            f"color:{COLOR_WHITE};background:rgba(255,255,255,0.08);"
            "border-radius:8px;padding:12px;"
        )
        layout.addWidget(identity)
        layout.addSpacing(20)
        overview = QLabel("Tổng quan")
        overview.setStyleSheet("background:#1E4569;color:white;border:1px solid #315B80;"
                               "border-radius:8px;padding:10px;font-weight:700;")
        layout.addWidget(overview)
        layout.addSpacing(12)

        self._users_nav_button = QPushButton("  Người dùng")
        self._users_nav_button.clicked.connect(self._open_users)
        self._skills_nav_button = QPushButton("  Danh mục kỹ năng")
        self._skills_nav_button.clicked.connect(self._open_skills)
        self._certificates_nav_button = QPushButton("  Chứng chỉ")
        self._certificates_nav_button.clicked.connect(self._open_certificates)
        self._tcp_nav_button = QPushButton("  Giám sát TCP")
        self._tcp_nav_button.clicked.connect(self._open_tcp_monitor)
        for button in (
            self._tcp_nav_button,
            self._users_nav_button,
            self._skills_nav_button,
            self._certificates_nav_button,
        ):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                "QPushButton{background:transparent;color:rgba(255,255,255,0.85);"
                "border:0;text-align:left;padding:10px;border-radius:8px;}"
                "QPushButton:hover{background:rgba(255,255,255,0.12);}"
            )
            layout.addWidget(button)
        layout.addStretch()

        self._logout_button = QPushButton("  Đăng xuất")
        self._logout_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._logout_button.setStyleSheet(
            "QPushButton{background:rgba(231,76,60,0.15);color:#FF8888;"
            "border:1px solid rgba(231,76,60,0.4);border-radius:8px;"
            "text-align:left;padding:10px;}"
            "QPushButton:hover{background:rgba(231,76,60,0.3);}"
        )
        self._logout_button.clicked.connect(self._logout)
        layout.addWidget(self._logout_button)
        return sidebar

    def _action_card(
        self,
        title: str,
        description: str,
        button_text: str,
        callback: Callable[[], None],
    ) -> tuple[QFrame, QPushButton]:
        card = QFrame()
        card.setObjectName("AdminActionCard")
        card.setMinimumHeight(92)
        card.setStyleSheet(
            f"QFrame#AdminActionCard {{ background:{COLOR_WHITE};border:1px solid {COLOR_LIGHT_GRAY};"
            "border-radius:9px; }"
        )
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        title_label = QLabel(title)
        title_label.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:16px;font-weight:700;"
        )
        description_label = QLabel(description)
        description_label.setWordWrap(True)
        description_label.setStyleSheet(
            f"color:{COLOR_TEXT_MUTED};font-size:12px;"
        )
        button = QPushButton(button_text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(primary_button_style(font_size=12, padding="8px 14px"))
        button.setFixedHeight(42)
        button.clicked.connect(callback)
        labels = QVBoxLayout()
        labels.setSpacing(4)
        labels.addWidget(title_label)
        labels.addWidget(description_label)
        card_layout.addLayout(labels, 1)
        card_layout.addWidget(button)
        return card, button

    @staticmethod
    def _statistics_card(
        title: str,
        primary_label: str = "Tổng",
    ) -> tuple[QFrame, QLabel, QLabel]:
        """Metric card chuẩn: số lớn ở trên, mô tả chi tiết ở dưới.

        Returns (card, primary_value_label, detail_label).
        primary_value_label hiển thị con số lớn — 28px, đậm.
        detail_label hiển thị các con số phụ — 12px, muted.
        """
        card = QFrame()
        card.setObjectName("AdminMetricCard")
        card.setMinimumHeight(128)
        card.setStyleSheet(
            f"QFrame#AdminMetricCard {{ background:{COLOR_WHITE};"
            f"border:1px solid {COLOR_LIGHT_GRAY};border-radius:9px; }}"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(6)

        title_label = QLabel(title)
        title_label.setStyleSheet(
            "color:#2563A6;background:transparent;"
            "font-size:11px;font-weight:700;letter-spacing:1px;"
        )
        layout.addWidget(title_label)

        primary_value_label = QLabel("—")
        primary_value_label.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};background:transparent;"
            "font-size:32px;font-weight:700;"
        )
        layout.addWidget(primary_value_label)

        # Hàng label tổng ở dưới số
        primary_caption = QLabel(primary_label)
        primary_caption.setStyleSheet(
            f"color:{COLOR_TEXT_MUTED};background:transparent;font-size:11px;"
        )
        layout.addWidget(primary_caption)

        layout.addSpacing(4)

        detail_label = QLabel("")
        detail_label.setWordWrap(True)
        detail_label.setStyleSheet(
            "color:#66768B;background:transparent;font-size:11px;"
        )
        layout.addWidget(detail_label, stretch=1)
        return card, primary_value_label, detail_label

    def refresh_statistics(self) -> None:
        if self._controller is None:
            self._show_statistics_error(
                "Chưa có Admin Controller để tải thống kê."
            )
            return

        result = self._controller.get_statistics()
        if not result.success or result.statistics is None:
            self._show_statistics_error(
                result.message or "Không thể tải thống kê quản trị."
            )
            return

        statistics = result.statistics
        self._users_value.setText(str(statistics.total_users))
        self._users_detail.setText(
            f"Đang hoạt động: {statistics.active_users}\n"
            f"Đã khóa: {statistics.inactive_users}\n"
            f"Đã xóa: {statistics.deleted_users}"
        )
        total_profiles = (
            statistics.candidate_profiles
            + statistics.company_profiles
            + statistics.expert_profiles
        )
        self._profiles_value.setText(str(total_profiles))
        for (label, bar), count in zip(self._profile_bars, (
            statistics.candidate_profiles, statistics.company_profiles, statistics.expert_profiles
        )):
            label.setText(str(count))
            bar.setRange(0, max(1, total_profiles))
            bar.setValue(count)
        self._profiles_detail.setText(
            f"Ứng viên: {statistics.candidate_profiles}\n"
            f"Doanh nghiệp: {statistics.company_profiles}\n"
            f"Chuyên gia: {statistics.expert_profiles}"
        )
        self._skills_value.setText(str(statistics.total_skills))
        self._skills_detail.setText(
            f"Đang dùng: {statistics.active_skills}\n"
            f"Ngừng dùng: {statistics.inactive_skills}"
        )
        self._statistics_status.setStyleSheet(
            f"color:{COLOR_TEXT_MUTED};font-size:12px;"
        )
        self._statistics_status.setText("Thống kê đã được cập nhật.")

    def _show_statistics_error(self, message: str) -> None:
        for value, detail in ((self._users_value, self._users_detail),
                              (self._profiles_value, self._profiles_detail),
                              (self._skills_value, self._skills_detail)):
            value.setText("—")
            detail.clear()
        for label, bar in self._profile_bars:
            label.setText("—")
            bar.setValue(0)
        self._statistics_status.setStyleSheet(
            "color:#B42318;font-size:12px;font-weight:600;"
        )
        self._statistics_status.setText(message)

    def _open_tcp_monitor(self) -> None:
        if callable(self.on_open_tcp_demo):
            self.on_open_tcp_demo()

    def _open_users(self) -> None:
        if self._on_open_users_cb is not None:
            self._on_open_users_cb()

    def _open_skills(self) -> None:
        if self._on_open_skills_cb is not None:
            self._on_open_skills_cb()

    def _open_certificates(self) -> None:
        if self._on_open_certificates_cb is not None:
            self._on_open_certificates_cb()

    def _logout(self) -> None:
        auth_controller.logout()
        if self._on_logout_cb is not None:
            self._on_logout_cb()


