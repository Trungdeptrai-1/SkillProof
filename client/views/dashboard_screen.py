"""Role-specific dashboards for authenticated non-admin users."""

from __future__ import annotations

from PySide6.QtCore    import Qt, QPropertyAnimation, QEasingCurve, QTimer
from PySide6.QtGui     import QColor, QLinearGradient, QPainter, QPainterPath, QBrush
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QFrame, QSizePolicy, QGraphicsOpacityEffect,
    QScrollArea,
)

from app.utils.constants import (
    APP_NAME,
    COLOR_NAVY_DARK, COLOR_NAVY, COLOR_NAVY_MID, COLOR_NAVY_LIGHT,
    COLOR_ACCENT, COLOR_WHITE, COLOR_OFF_WHITE, COLOR_LIGHT_GRAY,
    COLOR_TEXT_DARK, COLOR_TEXT_MUTED, COLOR_SUCCESS,
    WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT,
)
from app.utils.styles import primary_button_style, secondary_button_style
from app.models.user_model import UserModel, ROLE_LABELS, ROLE_ICONS
from server.controllers.auth_controller import auth_controller


# ── Cấu hình dashboard theo role ──────────────────────────────────────────────

ROLE_CONFIG: dict[str, dict] = {
    "admin": {
        "title":       "Tổng quan hệ thống",
        "description": "Quản lý toàn bộ người dùng, kỹ năng, khoá học và chứng chỉ.",
        "features": [
            ("01", "Quản lý người dùng",    "Xem, thêm, sửa, khoá tài khoản"),
            ("02", "Quản lý kỹ năng",       "Tạo và phân loại danh mục kỹ năng"),
            ("03", "Thống kê hệ thống",     "Báo cáo tổng quan hoạt động"),
            ("04", "Cài đặt ứng dụng",      "Cấu hình và tuỳ chỉnh hệ thống"),
        ],
        "accent": COLOR_NAVY_MID,
    },
    "instructor": {
        "title":       "Không gian giảng dạy",
        "description": "Tạo và quản lý khoá học, theo dõi tiến độ học viên.",
        "features": [
            ("📚", "Khoá học của tôi",      "Tạo và quản lý nội dung khoá học"),
            ("👩‍🎓", "Học viên",             "Danh sách và tiến độ học viên"),
            ("📝", "Bài đánh giá",          "Tạo và chấm điểm bài kiểm tra"),
            ("📈", "Thống kê khoá học",     "Hiệu quả và phản hồi từ học viên"),
        ],
        "accent": "#1565C0",
    },
    "student": {
        "title":       "Không gian học tập",
        "description": "Khám phá khoá học, theo dõi tiến độ và nhận chứng chỉ.",
        "features": [
            ("📖", "Khoá học đã đăng ký",   "Tiếp tục học các khoá đang học"),
            ("🔍", "Khám phá khoá học",     "Tìm kiếm và đăng ký khoá học mới"),
            ("📜", "Chứng chỉ của tôi",     "Xem và tải chứng chỉ đã nhận"),
            ("🎯", "Mục tiêu học tập",      "Đặt và theo dõi mục tiêu cá nhân"),
        ],
        "accent": "#00695C",
    },
    "candidate": {
        "title":       "Không gian ứng viên",
        "description": "Khám phá công việc, theo dõi ứng tuyển và phát triển năng lực.",
        "features": [
            ("01", "Hồ sơ cá nhân",         "Cập nhật thông tin và kỹ năng"),
            ("02", "Kỹ năng của tôi",       "Danh sách và mức độ thành thạo"),
            ("03", "Chứng chỉ",             "Chứng nhận kỹ năng đã đạt được"),
            ("04", "Khám phá cơ hội",       "Tìm kiếm và ứng tuyển vị trí phù hợp"),
            ("05", "Lời mời làm bài",       "Nhận lời mời, làm bài thi và xem kết quả"),
            ("06", "Phỏng vấn",             "Lịch và trạng thái phỏng vấn"),
        ],
        "accent": "#2E7D32",
    },
    "company": {
        "title":       "Tổng quan tuyển dụng",
        "description": "Quản lý toàn bộ quy trình tuyển dụng và đánh giá ứng viên trên một nền tảng.",
        "features": [
            ("01", "Tìm chuyên gia",         "Tìm kiếm và gửi lời mời hợp tác"),
            ("02", "Hợp đồng của tôi",       "Theo dõi hợp đồng với chuyên gia"),
            ("03", "Nhiệm vụ của tôi",       "Tạo và theo dõi nhiệm vụ"),
            ("04", "Hồ sơ doanh nghiệp",     "Cập nhật thông tin doanh nghiệp"),
            ("05", "Tuyển dụng & đánh giá",  "Vị trí, bài thi, lời mời và kết quả"),
            ("06", "Hồ sơ ứng tuyển",        "Xem đơn ứng tuyển và khám phá nhân tài"),
            ("07", "Kết quả đánh giá", "Theo dõi điểm và công bố kết quả"),
            ("08", "Lịch phỏng vấn",         "Lịch và ghi chú đánh giá"),
            ("09", "Chứng chỉ",              "Cấp hoặc xác minh theo quyền Controller"),
        ],
        "accent": "#4527A0",
    },
    "expert": {
        "title":       "Không gian chuyên gia",
        "description": "Đánh giá năng lực ứng viên và cấp chứng nhận chuyên môn.",
        "features": [
            ("01", "Hồ sơ chuyên gia",      "Cập nhật thông tin chuyên môn"),
            ("02", "Hợp đồng của tôi",       "Xem và xử lý lời mời hợp tác"),
            ("03", "Nhiệm vụ của tôi",       "Theo dõi nhiệm vụ được giao"),
            ("04", "Ngân hàng câu hỏi", "Soạn và công bố câu hỏi theo kỹ năng"),
            ("05", "Chấm bài tự luận/Coding", "Chấm thủ công khi backend hỗ trợ"),
            ("06", "Lịch phỏng vấn",          "Lịch và ghi chú đánh giá"),
            ("07", "Chứng chỉ",               "Cấp hoặc xác minh theo quyền Controller"),
        ],
        "accent": "#E65100",
    },
}

EXTENDED_WORKFLOW_ROUTES = {
    "Ngân hàng câu hỏi": "question_bank",
    "Chấm bài tự luận/Coding": "manual_grading",
    "Phỏng vấn": "interviews",
    "Lịch phỏng vấn": "interviews",
    "Chứng chỉ": "certificates",
}


# ══════════════════════════════════════════════════════════════════════════════
# Sidebar
# ══════════════════════════════════════════════════════════════════════════════

class _Sidebar(QWidget):
    """Sidebar navy — thông tin user và menu điều hướng."""

    def __init__(self, user: UserModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(242)
        self._user = user
        self._on_logout_cb = None
        self._on_open_candidate_profile_cb = None
        self._on_open_company_profile_cb = None
        self._on_open_expert_profile_cb = None
        self._on_open_expert_search_cb = None
        self._on_open_contracts_cb = None
        self._on_open_tasks_cb = None
        self._on_open_company_recruitment_cb = None
        self._on_open_candidate_assessments_cb = None
        self._on_open_extended_workflow_cb = None
        self._on_open_marketplace_cb = None
        self._on_open_tcp_demo_cb = None
        self._setup_ui()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(COLOR_NAVY_DARK))

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: #102A43; border: 0; }")
        inner = QWidget()
        inner.setObjectName("SidebarInner")
        inner.setStyleSheet("QWidget#SidebarInner { background: #102A43; }")
        scroll.setWidget(inner)
        layout.addWidget(scroll)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(14, 20, 14, 16)
        layout.setSpacing(0)

        # Logo & App name
        logo_row = QHBoxLayout()
        logo_box = QWidget()
        logo_box.setFixedSize(36, 36)
        logo_box.setObjectName("BrandIcon")
        logo_box.setStyleSheet(f"QWidget#BrandIcon {{ background:{COLOR_ACCENT}; border-radius:10px; }}")
        ll = QVBoxLayout(logo_box)
        ll.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("✓")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(f"color:{COLOR_WHITE}; font-size:18px; font-weight:700; background:transparent;")
        ll.addWidget(lbl)
        logo_row.addWidget(logo_box)
        logo_row.addSpacing(8)
        app_lbl = QLabel(APP_NAME)
        app_lbl.setStyleSheet(f"color:{COLOR_WHITE}; font-size:16px; font-weight:700; background:transparent;")
        logo_row.addWidget(app_lbl)
        logo_row.addStretch()
        layout.addLayout(logo_row)

        layout.addSpacing(20)

        # Divider
        div1 = QFrame()
        div1.setFrameShape(QFrame.Shape.HLine)
        div1.setStyleSheet("color: rgba(255,255,255,0.15);")
        layout.addWidget(div1)

        layout.addSpacing(20)

        # Avatar placeholder
        avatar_row = QHBoxLayout()
        av_box = QWidget()
        av_box.setFixedSize(44, 44)
        av_box.setObjectName("SidebarAvatar")
        av_box.setStyleSheet(f"QWidget#SidebarAvatar {{ background:{COLOR_NAVY_LIGHT}; border-radius:22px; }}")
        av_l = QVBoxLayout(av_box)
        av_l.setContentsMargins(0, 0, 0, 0)
        av_icon = QLabel("".join(part[0].upper() for part in self._user.display_name.split()[:2]) or "SP")
        av_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        av_icon.setStyleSheet("color: white; font-size:14px; font-weight:700; background:transparent; border:none;")
        av_l.addWidget(av_icon)
        avatar_row.addWidget(av_box)
        avatar_row.addSpacing(10)

        user_info = QVBoxLayout()
        user_info.setSpacing(2)
        name_lbl = QLabel(self._user.display_name)
        name_lbl.setStyleSheet(f"color:{COLOR_WHITE}; font-size:13px; font-weight:600; background:transparent;")
        name_lbl.setWordWrap(True)
        role_lbl = QLabel(ROLE_LABELS.get(self._user.role, self._user.role))
        role_lbl.setStyleSheet(f"color:rgba(255,255,255,0.6); font-size:11px; background:transparent;")
        user_info.addWidget(name_lbl)
        user_info.addWidget(role_lbl)
        avatar_row.addLayout(user_info)
        avatar_row.addStretch()
        layout.addLayout(avatar_row)

        layout.addSpacing(16)


        overview = QLabel("Tổng quan")
        overview.setStyleSheet("QLabel {background:#1E4569;color:#FFFFFF;border:1px solid #315B80;"
                               "border-radius:8px;padding:10px 12px;font-weight:700;}")
        layout.addWidget(overview)
        layout.addSpacing(16)

        # Company navigation is grouped around the actual recruitment journey.
        # Every entry below already has a MainWindow handler.
        if self._user.role == "company":
            groups = [
                ("TUYỂN DỤNG", [
                    ("▣", "Tuyển dụng & đánh giá", self._handle_open_company_recruitment),
                    ("◉", "Hồ sơ ứng tuyển", self._handle_open_marketplace),
                    ("◷", "Phỏng vấn", lambda: self._handle_open_extended_workflow("interviews")),
                    ("▤", "Kết quả đánh giá", lambda: self._handle_open_extended_workflow("manual_grading")),
                ]),
                ("HỒ SƠ", [
                    ("▦", "Hồ sơ doanh nghiệp", self._handle_open_company_profile),
                    ("▧", "Xác minh chứng chỉ", lambda: self._handle_open_extended_workflow("certificates")),
                ]),
                ("HỢP TÁC CHUYÊN MÔN", [
                    ("⌕", "Tìm chuyên gia", self._handle_open_expert_search),
                    ("▣", "Hợp đồng của tôi", self._handle_open_contracts),
                    ("✓", "Nhiệm vụ của tôi", self._handle_open_tasks),
                ]),
            ]
            for section, items in groups:
                caption = QLabel(section)
                caption.setStyleSheet(
                    "QLabel { background: transparent; border: none; color: #AFC2D8;"
                    " font-size: 10px; font-weight: 700; padding-left: 8px; }"
                )
                layout.addWidget(caption)
                layout.addSpacing(7)
                for icon, label, handler in items:
                    btn = self._make_menu_item(icon, label)
                    btn.clicked.connect(handler)
                    layout.addWidget(btn)
                    layout.addSpacing(3)
                layout.addSpacing(12)
        else:
            groups = {
                "candidate": [
                    ("TÌM VIỆC", ["Khám phá cơ hội", "Hồ sơ cá nhân"]),
                    ("ĐÁNH GIÁ NĂNG LỰC", [
                        "Lời mời làm bài",
                        "Phỏng vấn", "Chứng chỉ",
                    ]),
                ],
                "expert": [
                    ("CHUYÊN MÔN", ["Hồ sơ chuyên gia", "Ngân hàng câu hỏi",
                                     "Chấm bài tự luận/Coding", "Lịch phỏng vấn"]),
                    ("HỢP TÁC", ["Hợp đồng của tôi", "Nhiệm vụ của tôi", "Chứng chỉ"]),
                ],
            }
            available = {
                label: icon for icon, label, _ in
                ROLE_CONFIG.get(self._user.role, ROLE_CONFIG["candidate"])["features"]
            }
            for section, labels in groups.get(self._user.role, []):
                caption = QLabel(section)
                caption.setStyleSheet(
                    "QLabel { color: #AFC2D8; background: transparent; border: none;"
                    " font-size: 10px; font-weight: 700; padding-left: 8px; }"
                )
                layout.addWidget(caption)
                layout.addSpacing(7)
                for label in labels:
                    if label not in available:
                        continue
                    btn = self._make_menu_item(available[label], label)
                    if self._user.role == "candidate" and label == "Hồ sơ cá nhân":
                        btn.clicked.connect(self._handle_open_candidate_profile)
                    elif self._user.role == "candidate" and label == "Lời mời làm bài":
                        btn.clicked.connect(self._handle_open_candidate_assessments)
                    elif self._user.role == "candidate" and label == "Khám phá cơ hội":
                        btn.clicked.connect(self._handle_open_marketplace)
                    elif self._user.role == "expert" and label == "Hồ sơ chuyên gia":
                        btn.clicked.connect(self._handle_open_expert_profile)
                    elif self._user.role == "expert" and label == "Hợp đồng của tôi":
                        btn.clicked.connect(self._handle_open_contracts)
                    elif self._user.role == "expert" and label == "Nhiệm vụ của tôi":
                        btn.clicked.connect(self._handle_open_tasks)
                    elif label in EXTENDED_WORKFLOW_ROUTES:
                        btn.clicked.connect(
                            lambda checked=False, route=EXTENDED_WORKFLOW_ROUTES[label]:
                            self._handle_open_extended_workflow(route)
                        )
                    else:
                        continue
                    layout.addWidget(btn)
                    layout.addSpacing(3)
                layout.addSpacing(12)

        layout.addStretch()

        div2 = QFrame()
        div2.setFrameShape(QFrame.Shape.HLine)
        div2.setStyleSheet("color: rgba(255,255,255,0.15);")
        layout.addWidget(div2)

        layout.addSpacing(12)

        # Trạng thái kết nối TCP
        tcp_btn = self._make_menu_item("●", "Trạng thái kết nối")
        tcp_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(46,134,222,0.18);
                color: #7EC8F7;
                border: 1px solid rgba(46,134,222,0.4);
                border-radius: 8px;
                font-size: 12px;
                font-weight: 700;
                text-align: left;
                padding-left: 12px;
            }}
            QPushButton:hover {{
                background: rgba(46,134,222,0.32);
                color: #AADDFF;
            }}
        """)
        tcp_btn.setFixedHeight(38)
        tcp_btn.clicked.connect(self._handle_open_tcp_demo)
        layout.addWidget(tcp_btn)

        layout.addSpacing(8)

        # Nút đăng xuất
        logout_btn = QPushButton("Đăng xuất")
        logout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        logout_btn.setFixedHeight(40)
        logout_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(231,76,60,0.15);
                color: #FF6B6B;
                border: 1px solid rgba(231,76,60,0.4);
                border-radius: 8px;
                font-size: 13px;
                font-weight: 600;
                text-align: left;
                padding-left: 12px;
            }}
            QPushButton:hover {{
                background: rgba(231,76,60,0.3);
                color: #FF8888;
            }}
        """)
        logout_btn.clicked.connect(self._on_logout)
        layout.addWidget(logout_btn)

    def _make_menu_item(self, icon: str, label: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedHeight(32)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: rgba(255,255,255,0.75);
                border: none;
                border-radius: 8px;
                font-size: 12px;
                text-align: left;
                padding-left: 8px;
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,0.1);
                color: {COLOR_WHITE};
            }}
        """)
        return btn

    @property
    def on_logout(self):
        return self._on_logout_cb

    @on_logout.setter
    def on_logout(self, cb):
        self._on_logout_cb = cb

    def _on_logout(self) -> None:
        if callable(self._on_logout_cb):
            self._on_logout_cb()

    @property
    def on_open_candidate_profile(self):
        return self._on_open_candidate_profile_cb

    @on_open_candidate_profile.setter
    def on_open_candidate_profile(self, cb):
        self._on_open_candidate_profile_cb = cb

    def _handle_open_candidate_profile(self) -> None:
        if callable(self._on_open_candidate_profile_cb):
            self._on_open_candidate_profile_cb()

    @property
    def on_open_company_profile(self):
        return self._on_open_company_profile_cb

    @on_open_company_profile.setter
    def on_open_company_profile(self, cb):
        self._on_open_company_profile_cb = cb

    def _handle_open_company_profile(self) -> None:
        if callable(self._on_open_company_profile_cb):
            self._on_open_company_profile_cb()

    @property
    def on_open_expert_profile(self):
        return self._on_open_expert_profile_cb

    @on_open_expert_profile.setter
    def on_open_expert_profile(self, cb):
        self._on_open_expert_profile_cb = cb

    def _handle_open_expert_profile(self) -> None:
        if callable(self._on_open_expert_profile_cb):
            self._on_open_expert_profile_cb()

    @property
    def on_open_expert_search(self):
        return self._on_open_expert_search_cb

    @on_open_expert_search.setter
    def on_open_expert_search(self, cb):
        self._on_open_expert_search_cb = cb

    def _handle_open_expert_search(self) -> None:
        if callable(self._on_open_expert_search_cb):
            self._on_open_expert_search_cb()

    @property
    def on_open_contracts(self):
        return self._on_open_contracts_cb

    @on_open_contracts.setter
    def on_open_contracts(self, cb):
        self._on_open_contracts_cb = cb

    def _handle_open_contracts(self) -> None:
        if callable(self._on_open_contracts_cb):
            self._on_open_contracts_cb()

    @property
    def on_open_tasks(self):
        return self._on_open_tasks_cb

    @on_open_tasks.setter
    def on_open_tasks(self, cb):
        self._on_open_tasks_cb = cb

    def _handle_open_tasks(self) -> None:
        if callable(self._on_open_tasks_cb):
            self._on_open_tasks_cb()

    @property
    def on_open_company_recruitment(self):
        return self._on_open_company_recruitment_cb

    @on_open_company_recruitment.setter
    def on_open_company_recruitment(self, cb):
        self._on_open_company_recruitment_cb = cb

    def _handle_open_company_recruitment(self) -> None:
        if callable(self._on_open_company_recruitment_cb):
            self._on_open_company_recruitment_cb()

    @property
    def on_open_candidate_assessments(self):
        return self._on_open_candidate_assessments_cb

    @on_open_candidate_assessments.setter
    def on_open_candidate_assessments(self, cb):
        self._on_open_candidate_assessments_cb = cb

    def _handle_open_candidate_assessments(self) -> None:
        if callable(self._on_open_candidate_assessments_cb):
            self._on_open_candidate_assessments_cb()

    @property
    def on_open_marketplace(self):
        return getattr(self, "_on_open_marketplace_cb", None)

    @on_open_marketplace.setter
    def on_open_marketplace(self, cb):
        self._on_open_marketplace_cb = cb

    def _handle_open_marketplace(self) -> None:
        cb = getattr(self, "_on_open_marketplace_cb", None)
        if callable(cb):
            cb()

    @property
    def on_open_tcp_demo(self):
        return self._on_open_tcp_demo_cb

    @on_open_tcp_demo.setter
    def on_open_tcp_demo(self, cb):
        self._on_open_tcp_demo_cb = cb

    def _handle_open_tcp_demo(self) -> None:
        cb = getattr(self, "_on_open_tcp_demo_cb", None)
        if callable(cb):
            cb()

    @property
    def on_open_extended_workflow(self):
        return self._on_open_extended_workflow_cb

    @on_open_extended_workflow.setter
    def on_open_extended_workflow(self, callback):
        self._on_open_extended_workflow_cb = callback

    def _handle_open_extended_workflow(self, route: str) -> None:
        if callable(self._on_open_extended_workflow_cb):
            self._on_open_extended_workflow_cb(route)


# ══════════════════════════════════════════════════════════════════════════════
# Content area
# ══════════════════════════════════════════════════════════════════════════════

class _ContentArea(QWidget):
    """Vùng nội dung chính, phân biệt tính năng đã nối và chưa tích hợp."""

    def __init__(self, user: UserModel, parent: QWidget | None = None, on_action=None) -> None:
        super().__init__(parent)
        self._on_action = on_action
        self.setObjectName("DashboardContent")
        self.setStyleSheet(f"QWidget#DashboardContent {{ background-color: {COLOR_OFF_WHITE}; }}")
        self._user = user
        self._setup_ui()

    def _setup_ui(self) -> None:
        if self._user.role in ("company", "candidate", "expert"):
            self._setup_company_ui()
            return
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(0)

        cfg = ROLE_CONFIG.get(self._user.role, ROLE_CONFIG["candidate"])
        accent = cfg["accent"]

        # ── Header ────────────────────────────────────────────────────────────
        header = QWidget()
        header.setObjectName("DashboardHeader")
        header.setStyleSheet(f"""
            QWidget#DashboardHeader {{
                background-color: {COLOR_WHITE};
                border-radius: 14px;
                border: 1px solid {COLOR_LIGHT_GRAY};
            }}
        """)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(24, 20, 24, 20)

        left_info = QVBoxLayout()
        greeting = QLabel(f"Xin chào, {self._user.display_name}! {ROLE_ICONS.get(self._user.role,'')}")
        greeting.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:13px; font-weight:500;")
        title_lbl = QLabel(cfg["title"])
        title_lbl.setStyleSheet(f"color:{COLOR_NAVY_DARK}; font-size:22px; font-weight:700; margin-top:2px;")
        desc_lbl = QLabel(cfg["description"])
        desc_lbl.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:13px; margin-top:4px;")
        desc_lbl.setWordWrap(True)
        left_info.addWidget(greeting)
        left_info.addWidget(title_lbl)
        left_info.addWidget(desc_lbl)
        left_info.setSpacing(0)

        hl.addLayout(left_info)
        hl.addStretch()

        # Role badge
        badge = QLabel(f"{ROLE_ICONS.get(self._user.role,'')}  {ROLE_LABELS.get(self._user.role,'')}")
        badge.setStyleSheet(f"""
            background-color: {accent};
            color: {COLOR_WHITE};
            border-radius: 12px;
            padding: 6px 16px;
            font-size: 12px;
            font-weight: 600;
        """)
        hl.addWidget(badge)

        layout.addWidget(header)
        layout.addSpacing(24)

        # ── Feature cards ──────────────────────────────────────────────────────
        features_title = QLabel("Các tính năng đang sử dụng")
        features_title.setStyleSheet(f"color:{COLOR_NAVY_DARK}; font-size:15px; font-weight:700; margin-bottom:12px;")
        layout.addWidget(features_title)
        layout.addSpacing(8)

        # Grid 2x2
        grid_widget = QWidget()
        grid_widget.setObjectName("DashboardFeatureGrid")
        grid_widget.setStyleSheet("QWidget#DashboardFeatureGrid { background: transparent; }")
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(grid_widget)
        grid.setSpacing(16)
        grid.setContentsMargins(0, 0, 0, 0)

        active_features = {
            "candidate": {
                "Hồ sơ cá nhân",
                "Khám phá cơ hội",
                "Lời mời làm bài",
                "Phỏng vấn",
                "Chứng chỉ",
            },
            "company": {
                "Tìm chuyên gia",
                "Hợp đồng của tôi",
                "Nhiệm vụ của tôi",
                "Hồ sơ doanh nghiệp",
                "Tuyển dụng & đánh giá",
                "Hồ sơ ứng tuyển",
                "Kết quả đánh giá",
                "Lịch phỏng vấn",
                "Chứng chỉ",
            },
            "expert": {
                "Hồ sơ chuyên gia",
                "Ngân hàng câu hỏi",
                "Hợp đồng của tôi",
                "Nhiệm vụ của tôi",
                "Chấm bài tự luận/Coding",
                "Lịch phỏng vấn",
                "Chứng chỉ",
            },
        }
        available_items = [
            item for item in cfg["features"]
            if item[1] in active_features.get(self._user.role, set())
        ]
        for i, (icon, label, desc) in enumerate(available_items):
            card = self._make_feature_card(
                icon,
                label,
                desc,
                accent,
                available=label in active_features.get(self._user.role, set()),
            )
            grid.addWidget(card, i // 2, i % 2)

        layout.addWidget(grid_widget)
        layout.addSpacing(24)

        # Keep the overview focused on available features; unfinished modules
        # must not look like clickable product functionality.

        layout.addStretch()

    def _setup_company_ui(self) -> None:
        """Role-specific workspaces with real server metrics and direct routes."""
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: #F1F5F9; border: 0; }")
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.addWidget(scroll)
        body = QWidget()
        body.setObjectName("WorkspaceBody")
        body.setStyleSheet("QWidget#WorkspaceBody { background: #F1F5F9; }")
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        role = self._user.role
        config = {
            "company": (
                "Tổng quan tuyển dụng", "Quản lý vị trí, hồ sơ và kết quả tuyển dụng.",
                "Quản lý vị trí", "positions",
                (("Vị trí đang tuyển", "POSITION_LIST", "positions", "published"),
                 ("Bài đánh giá", "EXAM_LIST_COMPANY", "exams", None),
                 ("Lịch phỏng vấn", "LIST_MY_INTERVIEWS", "interviews", "scheduled")),
                (("Hồ sơ ứng tuyển", "Sàng lọc hồ sơ, gửi lời mời thi và đưa ra quyết định.", "applicants", "Xem hồ sơ"),
                 ("Kết quả đánh giá", "Theo dõi điểm và công bố kết quả.", "grading", "Xem kết quả"),
                 ("Phỏng vấn", "Quản lý lịch và đánh giá phỏng vấn.", "interviews", "Xem lịch")),
                (("Tìm chuyên gia", "expert_search"), ("Hợp đồng", "contracts"), ("Nhiệm vụ", "tasks"),
                 ("Xác minh chứng chỉ", "certificates"), ("Hồ sơ doanh nghiệp", "company_profile")),
            ),
            "candidate": (
                "Tổng quan ứng tuyển", "Theo dõi cơ hội nghề nghiệp và tiến độ tuyển dụng.",
                "Khám phá việc làm", "jobs",
                (("Đơn ứng tuyển", "MARKETPLACE_MY_APPLICATIONS", "applications", None),
                 ("Lời mời thi", "EXAM_LIST_INVITATIONS", "invitations", None),
                 ("Lịch phỏng vấn", "LIST_MY_INTERVIEWS", "interviews", "scheduled")),
                (("Cơ hội việc làm", "Tìm kiếm, lưu việc làm và quản lý đơn của bạn.", "jobs", "Xem việc làm"),
                 ("Đánh giá năng lực", "Làm bài thi và theo dõi kết quả.", "candidate_assessment", "Xem lời mời"),
                 ("Phỏng vấn", "Theo dõi lịch hẹn với doanh nghiệp.", "interviews", "Xem lịch")),
                (("Hồ sơ cá nhân", "candidate_profile"), ("Chứng chỉ của tôi", "certificates")),
            ),
            "expert": (
                "Tổng quan chuyên môn", "Quản lý câu hỏi, đánh giá ứng viên và hợp tác doanh nghiệp.",
                "Chấm bài", "grading",
                (("Câu trả lời chờ chấm", "MANUAL_LIST_GRADING", "submissions", "grading"),
                 ("Nhiệm vụ", "TASK_LIST", "tasks", None),
                 ("Lịch phỏng vấn", "LIST_MY_INTERVIEWS", "interviews", "scheduled")),
                (("Ngân hàng câu hỏi", "Soạn và quản lý câu hỏi theo kỹ năng.", "question_bank", "Mở ngân hàng"),
                 ("Chấm bài chuyên môn", "Chấm tự luận, Coding và ghi nhận phản hồi.", "grading", "Xem bài nộp"),
                 ("Phỏng vấn", "Tham gia các buổi phỏng vấn được phân công.", "interviews", "Xem lịch")),
                (("Hợp đồng hợp tác", "contracts"), ("Nhiệm vụ của tôi", "tasks"),
                 ("Hồ sơ chuyên gia", "expert_profile"), ("Xác minh chứng chỉ", "certificates")),
            ),
        }[role]
        title, description, primary, primary_route, self._metric_specs, items, links = config
        hero = QFrame()
        hero.setObjectName("WorkspaceHero")
        hero.setStyleSheet("QFrame#WorkspaceHero {background:#102A43;border:0;border-radius:14px;}")
        header = QHBoxLayout(hero)
        header.setContentsMargins(24, 22, 24, 22)
        header.setSpacing(20)
        heading = QVBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(self._workspace_label(
            f"Xin chào, {self._user.display_name}", 13, "#B8D5F1", True))
        heading.addWidget(self._workspace_label(title, 28, "#FFFFFF", True))
        heading.addWidget(self._workspace_label(description, 13, "#D3E3F3"))
        header.addLayout(heading, 1)
        hero_button = self._workspace_button(primary, primary_route, primary=True)
        hero_button.setFixedHeight(44)
        header.addWidget(hero_button)
        layout.addWidget(hero)

        metric_heading = QHBoxLayout()
        metric_heading.addWidget(self._workspace_label("Hoạt động của bạn", 16, "#102A43", True))
        metric_heading.addStretch()
        self._metric_status = self._workspace_label("Chưa tải số liệu", 11, "#64748B")
        metric_heading.addWidget(self._metric_status)
        self._refresh_metrics_button = QPushButton("Làm mới")
        self._refresh_metrics_button.setStyleSheet(self._workspace_button_style(False))
        self._refresh_metrics_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_metrics_button.clicked.connect(self._refresh_metrics)
        metric_heading.addWidget(self._refresh_metrics_button)
        layout.addLayout(metric_heading)

        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        self._metric_values = []
        for label, *_ in self._metric_specs:
            card, panel = self._workspace_panel()
            card.setMinimumHeight(110)
            panel.addWidget(self._workspace_label(label, 13, "#475569", True))
            value = self._workspace_label("—", 34, "#1D4ED8", True)
            self._metric_values.append(value)
            panel.addWidget(value)
            panel.addStretch()
            metrics.addWidget(card, 1)
        layout.addLayout(metrics)

        work = QHBoxLayout()
        work.setSpacing(14)
        card, panel = self._workspace_panel()
        panel.addWidget(self._workspace_label("Công việc", 19, "#102A43", True))
        for index, (name, explanation, route, button_text) in enumerate(items):
            if index:
                panel.addWidget(self._workspace_divider())
            row = QHBoxLayout()
            labels = QVBoxLayout()
            labels.setSpacing(4)
            labels.addWidget(self._workspace_label(name, 14, "#102A43", True))
            labels.addWidget(self._workspace_label(explanation, 12, "#64748B"))
            row.addLayout(labels, 1)
            row.addWidget(self._workspace_button(button_text, route))
            panel.addLayout(row)
        panel.addStretch()
        work.addWidget(card, 3)
        quick, quick_panel = self._workspace_panel()
        quick_panel.addWidget(self._workspace_label("Truy cập nhanh", 19, "#102A43", True))
        for label, route in links:
            button = self._workspace_button(label, route)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setStyleSheet("QPushButton { background: #F8FAFC; color: #23476D; border: 1px solid #E2E8F0; border-radius: 6px; text-align: left; padding: 8px 10px; font-weight: 600; } QPushButton:hover { background: #EAF2FF; border-color: #B4CDF7; }")
            quick_panel.addWidget(button)
        quick_panel.addStretch()
        work.addWidget(quick, 2)
        layout.addLayout(work)
        layout.addStretch()
        self._metric_queue = None
        self._metric_timer = QTimer(self)
        self._metric_timer.setInterval(100)
        self._metric_timer.timeout.connect(self._collect_metrics)

    @staticmethod
    def _workspace_label(text, size, color, strong=False):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(f"QLabel {{ background: transparent; border: none; color: {color}; font-size: {size}px; font-weight: {'700' if strong else '400'}; }}")
        return label

    @staticmethod
    def _workspace_panel():
        card = QFrame()
        card.setObjectName("WorkspacePanel")
        card.setStyleSheet("QFrame#WorkspacePanel { background: white; border: 1px solid #DDE6EF; border-radius: 12px; }")
        panel = QVBoxLayout(card)
        panel.setContentsMargins(19, 18, 19, 18)
        panel.setSpacing(12)
        return card, panel

    @staticmethod
    def _workspace_divider():
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #E2E8F0; border: none;")
        return line

    @staticmethod
    def _workspace_button_style(primary):
        return ("QPushButton { background: #2563EB; color: white; border: 1px solid #2563EB; border-radius: 6px; padding: 8px 13px; font-size: 12px; font-weight: 600; } QPushButton:hover { background: #1D4ED8; }" if primary else
                "QPushButton { background: white; color: #2457A0; border: 1px solid #CBD5E1; border-radius: 6px; padding: 8px 12px; font-size: 12px; font-weight: 600; } QPushButton:hover { background: #EFF6FF; border-color: #93B5E6; } QPushButton:disabled { color: #94A3B8; }")

    def _workspace_button(self, label, route, primary=False):
        button = QPushButton(label)
        button.setProperty("workspaceRoute", route)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(self._workspace_button_style(primary))
        button.setFixedHeight(36)
        button.clicked.connect(lambda checked=False, target=route: self._open_company_action(target))
        return button

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "_metric_timer"):
            self._refresh_metrics()

    def _refresh_metrics(self):
        if self._metric_queue is not None:
            return
        from client.network.desktop_tcp_session import DesktopTcpSession
        from queue import Queue
        from threading import Thread
        session = DesktopTcpSession.instance()
        token = session.get_token()
        current = session.get_user() or {}
        if not token or not session.is_connected or current.get("id", current.get("user_id")) != self._user.id:
            self._metric_status.setText("Chưa kết nối máy chủ")
            for label in self._metric_values:
                label.setText("—")
            return
        queue = Queue()
        self._metric_queue = queue
        specs = self._metric_specs
        self._metric_status.setText("Đang tải…")
        self._refresh_metrics_button.setEnabled(False)

        def fetch():
            # The worker owns no QWidget; a Qt timer collects the result on the UI thread.
            values = []
            for _, action, key, status in specs:
                try:
                    response = session.send(action, expected_token=token)
                    rows = (response.data or {}).get(key) if response.success else None
                    values.append(sum(1 for row in rows if status is None or row.get("status") == status)
                                  if isinstance(rows, list) else None)
                except Exception:
                    values.append(None)
            queue.put((token, values))

        Thread(target=fetch, daemon=True).start()
        self._metric_timer.start()

    def _collect_metrics(self):
        from queue import Empty
        from client.network.desktop_tcp_session import DesktopTcpSession
        try:
            token, values = self._metric_queue.get_nowait()
        except Empty:
            return
        self._metric_timer.stop()
        self._metric_queue = None
        self._refresh_metrics_button.setEnabled(True)
        if token != DesktopTcpSession.instance().get_token():
            values = [None] * len(self._metric_values)
        for label, value in zip(self._metric_values, values):
            label.setText(str(value) if value is not None else "—")
        self._metric_status.setText("Đã cập nhật" if all(value is not None for value in values)
                                    else "Không tải đủ số liệu")

    def _open_company_action(self, route: str) -> None:
        if callable(self._on_action):
            self._on_action(route)

    def _make_feature_card(
        self,
        icon: str,
        label: str,
        desc: str,
        accent: str,
        available: bool = False,
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("DashboardFeatureCard")
        card.setStyleSheet(f"""
            QFrame#DashboardFeatureCard {{
                background-color: {COLOR_WHITE};
                border-radius: 12px;
                border: 1px solid {COLOR_LIGHT_GRAY};
            }}
        """)
        card.setMinimumHeight(104)
        cl = QHBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.setSpacing(16)

        icon_box = QWidget()
        icon_box.setFixedSize(44, 44)
        icon_box.setObjectName("FeatureIconBox")
        icon_box.setStyleSheet("QWidget#FeatureIconBox { background: #EAF2FD; border-radius: 12px; }")
        ib_l = QVBoxLayout(icon_box)
        ib_l.setContentsMargins(0, 0, 0, 0)
        ic_lbl = QLabel(icon)
        ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic_lbl.setStyleSheet("font-size:20px; background:transparent;")
        ib_l.addWidget(ic_lbl)
        cl.addWidget(icon_box)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        lbl = QLabel(label)
        lbl.setStyleSheet(f"color:{COLOR_NAVY_DARK}; font-size:13px; font-weight:600;")
        desc_lbl = QLabel(desc)
        desc_lbl.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:11px;")
        desc_lbl.setWordWrap(True)
        text_col.addWidget(lbl)
        text_col.addWidget(desc_lbl)
        cl.addLayout(text_col)
        cl.addStretch()

        status = QLabel("Trong menu" if available else "")
        status.setStyleSheet(f"""
            color: {COLOR_TEXT_MUTED};
            font-size: 10px;
            background: {COLOR_LIGHT_GRAY};
            border-radius: 6px;
            padding: 2px 8px;
        """)
        cl.addWidget(status)

        return card


# ══════════════════════════════════════════════════════════════════════════════
# DashboardScreen
# ══════════════════════════════════════════════════════════════════════════════

class DashboardScreen(QWidget):
    """Dashboard for non-admin roles with callbacks for supported routes."""

    def __init__(self, user: UserModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self._user = user
        self._on_logout_cb = None
        self._on_open_candidate_profile_cb = None
        self._on_open_company_profile_cb = None
        self._on_open_expert_profile_cb = None
        self._on_open_expert_search_cb = None
        self._on_open_contracts_cb = None
        self._on_open_tasks_cb = None
        self._on_open_company_recruitment_cb = None
        self._on_open_candidate_assessments_cb = None
        self._on_open_marketplace_cb = None
        self._on_open_extended_workflow_cb = None
        self._on_open_tcp_demo_cb = None
        self._setup_ui()
        QTimer.singleShot(80, self._animate_in)

    @property
    def on_logout(self):
        return self._on_logout_cb

    @on_logout.setter
    def on_logout(self, cb):
        self._on_logout_cb = cb

    @property
    def on_open_candidate_profile(self):
        return self._on_open_candidate_profile_cb

    @on_open_candidate_profile.setter
    def on_open_candidate_profile(self, cb):
        self._on_open_candidate_profile_cb = cb
        if self._sidebar:
            self._sidebar.on_open_candidate_profile = cb

    @property
    def on_open_company_profile(self):
        return self._on_open_company_profile_cb

    @on_open_company_profile.setter
    def on_open_company_profile(self, cb):
        self._on_open_company_profile_cb = cb
        if self._sidebar:
            self._sidebar.on_open_company_profile = cb

    @property
    def on_open_expert_profile(self):
        return self._on_open_expert_profile_cb

    @on_open_expert_profile.setter
    def on_open_expert_profile(self, cb):
        self._on_open_expert_profile_cb = cb
        if self._sidebar:
            self._sidebar.on_open_expert_profile = cb

    @property
    def on_open_expert_search(self):
        return self._on_open_expert_search_cb

    @on_open_expert_search.setter
    def on_open_expert_search(self, cb):
        self._on_open_expert_search_cb = cb
        if self._sidebar:
            self._sidebar.on_open_expert_search = cb

    @property
    def on_open_contracts(self):
        return self._on_open_contracts_cb

    @on_open_contracts.setter
    def on_open_contracts(self, cb):
        self._on_open_contracts_cb = cb
        if self._sidebar:
            self._sidebar.on_open_contracts = cb

    @property
    def on_open_tasks(self):
        return self._on_open_tasks_cb

    @on_open_tasks.setter
    def on_open_tasks(self, cb):
        self._on_open_tasks_cb = cb
        if self._sidebar:
            self._sidebar.on_open_tasks = cb

    @property
    def on_open_company_recruitment(self):
        return self._on_open_company_recruitment_cb

    @on_open_company_recruitment.setter
    def on_open_company_recruitment(self, cb):
        self._on_open_company_recruitment_cb = cb
        if self._sidebar:
            self._sidebar.on_open_company_recruitment = cb

    @property
    def on_open_candidate_assessments(self):
        return self._on_open_candidate_assessments_cb

    @on_open_candidate_assessments.setter
    def on_open_candidate_assessments(self, cb):
        self._on_open_candidate_assessments_cb = cb
        if self._sidebar:
            self._sidebar.on_open_candidate_assessments = cb

    @property
    def on_open_marketplace(self):
        return self._on_open_marketplace_cb

    @on_open_marketplace.setter
    def on_open_marketplace(self, callback):
        self._on_open_marketplace_cb = callback
        if self._sidebar:
            self._sidebar.on_open_marketplace = self._handle_open_marketplace

    @property
    def on_open_extended_workflow(self):
        return self._on_open_extended_workflow_cb

    @on_open_extended_workflow.setter
    def on_open_extended_workflow(self, callback):
        self._on_open_extended_workflow_cb = callback
        if self._sidebar:
            self._sidebar.on_open_extended_workflow = self._handle_open_extended_workflow

    @property
    def on_open_tcp_demo(self):
        return self._on_open_tcp_demo_cb

    @on_open_tcp_demo.setter
    def on_open_tcp_demo(self, callback):
        self._on_open_tcp_demo_cb = callback
        if self._sidebar:
            self._sidebar.on_open_tcp_demo = self._handle_open_tcp_demo

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._sidebar = _Sidebar(self._user)
        self._sidebar.on_logout = self._handle_logout
        self._sidebar.on_open_candidate_profile = self._handle_open_candidate_profile
        self._sidebar.on_open_company_profile = self._handle_open_company_profile
        self._sidebar.on_open_expert_profile = self._handle_open_expert_profile
        self._sidebar.on_open_expert_search = self._handle_open_expert_search
        self._sidebar.on_open_contracts = self._handle_open_contracts
        self._sidebar.on_open_tasks = self._handle_open_tasks
        self._sidebar.on_open_company_recruitment = self._handle_open_company_recruitment
        self._sidebar.on_open_candidate_assessments = self._handle_open_candidate_assessments
        self._sidebar.on_open_marketplace = self._handle_open_marketplace
        self._sidebar.on_open_extended_workflow = self._handle_open_extended_workflow
        self._sidebar.on_open_tcp_demo = self._handle_open_tcp_demo

        self._content = _ContentArea(self._user, on_action=self._open_company_action)

        layout.addWidget(self._sidebar)
        layout.addWidget(self._content, stretch=1)

    def _animate_in(self) -> None:
        self._opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity_effect)
        self._opacity_effect.setOpacity(0.0)
        self._anim = QPropertyAnimation(self._opacity_effect, b"opacity")
        self._anim.setDuration(400)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    def _open_company_action(self, route: str) -> None:
        actions = {
            "positions": self._handle_open_company_recruitment,
            "applicants": self._handle_open_marketplace,
            "interviews": lambda: self._handle_open_extended_workflow("interviews"),
            "grading": lambda: self._handle_open_extended_workflow("manual_grading"),
            "question_bank": lambda: self._handle_open_extended_workflow("question_bank"),
            "jobs": self._handle_open_marketplace,
            "candidate_profile": self._handle_open_candidate_profile,
            "candidate_assessment": self._handle_open_candidate_assessments,
            "expert_profile": self._handle_open_expert_profile,
            "contracts": self._handle_open_contracts,
            "tasks": self._handle_open_tasks,
            "expert_search": self._handle_open_expert_search,
            "company_profile": self._handle_open_company_profile,
            "certificates": lambda: self._handle_open_extended_workflow("certificates"),
        }
        action = actions.get(route)
        if action is not None:
            action()

    def _handle_logout(self) -> None:
        auth_controller.logout()
        if callable(self._on_logout_cb):
            self._on_logout_cb()

    def _handle_open_candidate_profile(self) -> None:
        if callable(self._on_open_candidate_profile_cb):
            self._on_open_candidate_profile_cb()

    def _handle_open_company_profile(self) -> None:
        if callable(self._on_open_company_profile_cb):
            self._on_open_company_profile_cb()

    def _handle_open_expert_profile(self) -> None:
        if callable(self._on_open_expert_profile_cb):
            self._on_open_expert_profile_cb()

    def _handle_open_expert_search(self) -> None:
        if callable(self._on_open_expert_search_cb):
            self._on_open_expert_search_cb()

    def _handle_open_contracts(self) -> None:
        if callable(self._on_open_contracts_cb):
            self._on_open_contracts_cb()

    def _handle_open_tasks(self) -> None:
        if callable(self._on_open_tasks_cb):
            self._on_open_tasks_cb()

    def _handle_open_company_recruitment(self) -> None:
        if callable(self._on_open_company_recruitment_cb):
            self._on_open_company_recruitment_cb()

    def _handle_open_candidate_assessments(self) -> None:
        if callable(self._on_open_candidate_assessments_cb):
            self._on_open_candidate_assessments_cb()

    def _handle_open_marketplace(self) -> None:
        if callable(self._on_open_marketplace_cb):
            self._on_open_marketplace_cb()

    def _handle_open_extended_workflow(self, route: str) -> None:
        if callable(self._on_open_extended_workflow_cb):
            self._on_open_extended_workflow_cb(route)

    def _handle_open_tcp_demo(self) -> None:
        if callable(self._on_open_tcp_demo_cb):
            self._on_open_tcp_demo_cb()


