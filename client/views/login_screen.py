"""
LoginScreen — Màn hình đăng nhập SkillProof.
Thiết kế 2 panel thống nhất với WelcomeScreen:
  - Trái: Brand panel navy gradient
  - Phải: Form đăng nhập trên nền trắng
"""

from __future__ import annotations

from PySide6.QtCore    import Qt, QPropertyAnimation, QEasingCurve, QTimer, Signal
from PySide6.QtGui     import (
    QColor, QLinearGradient, QPainter, QPainterPath, QBrush,
)
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QLineEdit, QFrame, QSizePolicy,
    QGraphicsOpacityEffect, QCheckBox, QComboBox,
)

from client.components.password_field import PasswordField
from client.network.saved_logins import SavedLogins
from app.utils.constants import (
    APP_NAME, APP_VERSION,
    COLOR_NAVY_DARK, COLOR_NAVY, COLOR_NAVY_MID, COLOR_NAVY_LIGHT,
    COLOR_ACCENT, COLOR_ACCENT_HOVER,
    COLOR_WHITE, COLOR_OFF_WHITE, COLOR_LIGHT_GRAY,
    COLOR_TEXT_DARK, COLOR_TEXT_MUTED,
    COLOR_SUCCESS, COLOR_ERROR,
    WELCOME_WIDTH, WELCOME_HEIGHT,
)
from app.utils.styles import primary_button_style, secondary_button_style
from client.network.desktop_tcp_session import DesktopTcpSession
from app.models.user_model import UserModel
from server.services.auth_service import LoginResult


# ══════════════════════════════════════════════════════════════════════════════
# Brand panel (bên trái) — tái sử dụng phong cách từ WelcomeScreen
# ══════════════════════════════════════════════════════════════════════════════

class _LoginBrandPanel(QWidget):
    """Panel navy bên trái — thương hiệu và slogan đăng nhập."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(360)
        self._setup_ui()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRect(0, 0, self.width(), self.height())
        painter.fillPath(path, QBrush(QColor(COLOR_NAVY_DARK)))

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 50, 40, 40)
        layout.setSpacing(0)

        # Logo
        logo_box = QWidget()
        logo_box.setFixedSize(64, 64)
        logo_box.setStyleSheet(f"background-color: {COLOR_ACCENT}; border-radius: 18px;")
        logo_inner = QVBoxLayout(logo_box)
        logo_inner.setContentsMargins(0, 0, 0, 0)
        logo_lbl = QLabel("✓")
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_lbl.setStyleSheet(f"color:{COLOR_WHITE}; font-size:30px; font-weight:700; background:transparent;")
        logo_inner.addWidget(logo_lbl)
        layout.addWidget(logo_box)

        layout.addSpacing(24)

        title = QLabel(APP_NAME)
        title.setStyleSheet(f"color:{COLOR_WHITE}; font-size:34px; font-weight:700; letter-spacing:1px; background:transparent;")
        layout.addWidget(title)

        ver = QLabel(f"v{APP_VERSION}")
        ver.setStyleSheet(f"color:rgba(255,255,255,0.5); font-size:12px; background:transparent; margin-top:2px;")
        layout.addWidget(ver)

        layout.addSpacing(32)

        tagline = QLabel("Chào mừng trở lại!")
        tagline.setStyleSheet(f"color:rgba(255,255,255,0.95); font-size:20px; font-weight:600; background:transparent;")
        layout.addWidget(tagline)

        layout.addSpacing(12)

        sub = QLabel(
            "Đăng nhập để tiếp tục\nquản lý và chứng nhận\nkỹ năng của bạn."
        )
        sub.setStyleSheet(f"color:rgba(255,255,255,0.65); font-size:13px; line-height:1.6; background:transparent;")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        layout.addSpacing(32)

        # Gạch ngang trang trí
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("color: rgba(255,255,255,0.2);")
        layout.addWidget(divider)

        layout.addSpacing(20)

        # Tính năng nhanh
        features = [
            ("01", "Đánh giá năng lực chuyên nghiệp"),
            ("02", "Cấp chứng nhận kỹ năng"),
            ("03", "Theo dõi lộ trình học tập"),
        ]
        for icon, text in features:
            row = QWidget()
            row.setStyleSheet("background:transparent;")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 4, 0, 4)
            rl.setSpacing(10)
            il = QLabel(icon)
            il.setStyleSheet("font-size:16px; background:transparent;")
            il.setFixedWidth(24)
            tl = QLabel(text)
            tl.setStyleSheet(f"color:rgba(255,255,255,0.7); font-size:12px; background:transparent;")
            rl.addWidget(il)
            rl.addWidget(tl)
            rl.addStretch()
            layout.addWidget(row)

        layout.addStretch()

        footer = QLabel("© 2024 SkillProof Team")
        footer.setStyleSheet(f"color:rgba(255,255,255,0.3); font-size:11px; background:transparent;")
        layout.addWidget(footer)


# ══════════════════════════════════════════════════════════════════════════════
# Form panel (bên phải)
# ══════════════════════════════════════════════════════════════════════════════

class _LoginFormPanel(QWidget):
    """Panel trắng bên phải — form đăng nhập."""

    # Signal nội bộ để báo đăng nhập thành công lên LoginScreen
    login_success = Signal(object)   # payload: UserModel
    go_register = Signal()
    login_thread_success = Signal(object)
    login_thread_error = Signal(str)
    server_check_result = Signal(bool, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(f"background-color: {COLOR_OFF_WHITE};")
        self.login_thread_success.connect(self._handle_login_thread_success)
        self.login_thread_error.connect(self._handle_login_thread_error)
        self.server_check_result.connect(self._handle_server_check_result)
        self._saved_logins = SavedLogins()
        self._filled_identity = None
        self._pending_login = None
        self._setup_ui()
        self._refresh_saved_accounts()

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Căn giữa theo chiều dọc
        outer.addStretch(2)

        # Card trung tâm
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_WHITE};
                border-radius: 16px;
                border: 1px solid {COLOR_LIGHT_GRAY};
            }}
        """)
        card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        card.setFixedWidth(400)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(32, 24, 32, 24)
        card_layout.setSpacing(0)

        # ── Tiêu đề form ──────────────────────────────────────────────────────
        heading = QLabel("Đăng nhập")
        heading.setStyleSheet(f"color:{COLOR_NAVY_DARK}; font-size:24px; font-weight:700;")
        card_layout.addWidget(heading)

        subheading = QLabel("Nhập thông tin tài khoản của bạn")
        subheading.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:13px; margin-top:4px;")
        card_layout.addWidget(subheading)

        card_layout.addSpacing(16)

        server_row = QHBoxLayout()
        server_row.addWidget(QLabel("Máy chủ"))
        server_row.addStretch()
        card_layout.addLayout(server_row)
        server_inputs = QHBoxLayout()
        self._host_input = QLineEdit("127.0.0.1")
        self._host_input.setMinimumHeight(44)
        self._host_input.setStyleSheet(self._input_style())
        self._port_input = QLineEdit("5055")
        self._port_input.setMinimumHeight(44)
        self._port_input.setMaximumWidth(100)
        self._port_input.setStyleSheet(self._input_style())
        server_inputs.addWidget(self._host_input, 1)
        server_inputs.addWidget(self._port_input)
        card_layout.addLayout(server_inputs)
        self._check_server_btn = QPushButton("Kiểm tra kết nối")
        self._check_server_btn.setMinimumHeight(36)
        self._check_server_btn.setStyleSheet(
            secondary_button_style(font_size=12, padding="7px 12px")
        )
        self._check_server_btn.clicked.connect(self._check_server)
        card_layout.addWidget(self._check_server_btn)
        card_layout.addSpacing(10)

        self._saved_account = QComboBox()
        self._saved_account.setMinimumHeight(36)
        self._saved_account.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._saved_account.setMinimumContentsLength(16)
        self._saved_account.setToolTip("Chọn tài khoản đã lưu cho máy chủ này")
        self._saved_account.activated.connect(self._select_saved_account)
        self._forget_btn = QPushButton("Xóa lưu")
        self._forget_btn.setMinimumHeight(36)
        self._forget_btn.setToolTip("Xóa mật khẩu đã lưu trên máy này, không xóa tài khoản")
        self._forget_btn.setStyleSheet(secondary_button_style(font_size=12, padding="4px 8px"))
        self._forget_btn.clicked.connect(self._forget_saved_account)
        saved_row = QHBoxLayout()
        saved_row.addWidget(self._saved_account, 1)
        saved_row.addWidget(self._forget_btn)
        card_layout.addLayout(saved_row)
        card_layout.addSpacing(10)

        # ── Email ─────────────────────────────────────────────────────────────
        email_label = QLabel("Email")
        email_label.setStyleSheet(f"color:{COLOR_TEXT_DARK}; font-size:13px; font-weight:600;")
        card_layout.addWidget(email_label)
        card_layout.addSpacing(6)

        self._email_input = QLineEdit()
        self._email_input.setPlaceholderText("example@email.com")
        self._email_input.setFixedHeight(44)
        self._email_input.setStyleSheet(self._input_style())
        self._email_input.returnPressed.connect(self._on_login_clicked)
        card_layout.addWidget(self._email_input)

        card_layout.addSpacing(16)

        # ── Mật khẩu ─────────────────────────────────────────────────────────
        pw_label_row = QHBoxLayout()
        pw_label = QLabel("Mật khẩu")
        pw_label.setStyleSheet(f"color:{COLOR_TEXT_DARK}; font-size:13px; font-weight:600;")
        pw_label_row.addWidget(pw_label)
        pw_label_row.addStretch()
        card_layout.addLayout(pw_label_row)
        card_layout.addSpacing(6)

        self._password_field = PasswordField(
            "Nhập mật khẩu", height=44, toggle_size=32,
            toggle_font_size=16, focus_border=True,
            tooltip="Hiện/ẩn mật khẩu",
        )
        self._password_input = self._password_field.line_edit
        self._password_input.returnPressed.connect(self._on_login_clicked)
        card_layout.addWidget(self._password_field)
        card_layout.addSpacing(8)
        self._remember_password = QCheckBox("Ghi nhớ mật khẩu trên máy này")
        self._remember_password.setStyleSheet(f"color:{COLOR_TEXT_DARK}; background:transparent; border:none;")
        self._remember_password.setToolTip("Chỉ lưu sau khi đăng nhập thành công; không dùng trên máy dùng chung.")
        self._remember_password.setEnabled(self._saved_logins.available)
        if not self._saved_logins.available:
            self._remember_password.setToolTip("Tính năng lưu mật khẩu hỗ trợ Windows.")
        card_layout.addWidget(self._remember_password)
        card_layout.addSpacing(12)
        self._host_input.textChanged.connect(self._saved_endpoint_changed)
        self._port_input.textChanged.connect(self._saved_endpoint_changed)
        self._email_input.textChanged.connect(self._saved_identity_changed)

        # ── Nút đăng nhập ─────────────────────────────────────────────────────
        self._login_btn = QPushButton("Đăng nhập")
        self._login_btn.setFixedHeight(46)
        self._login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._login_btn.setStyleSheet(primary_button_style(font_size=15, padding="10px 0"))
        self._login_btn.clicked.connect(self._on_login_clicked)
        card_layout.addWidget(self._login_btn)

        card_layout.addSpacing(16)

        # ── Thông báo lỗi / thành công ────────────────────────────────────────
        self._msg_label = QLabel("")
        self._msg_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._msg_label.setWordWrap(True)
        self._msg_label.setStyleSheet(f"color:{COLOR_ERROR}; font-size:12px; min-height:20px;")
        self._msg_label.hide()
        card_layout.addWidget(self._msg_label)

        # Card căn giữa trong outer layout
        center_h = QHBoxLayout()
        center_h.addStretch()
        center_h.addWidget(card)
        center_h.addStretch()
        outer.addLayout(center_h)

        outer.addStretch(2)

        # ── Footer: link đăng ký ────────────────────────────────────────────────
        footer_row = QHBoxLayout()
        footer_row.addStretch()

        footer_lbl = QLabel("Chưa có tài khoản?")
        footer_lbl.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:11px;")
        footer_row.addWidget(footer_lbl)

        self._register_link = QPushButton("Đăng ký")
        self._register_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._register_link.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {COLOR_ACCENT};
                border: none;
                font-size: 11px;
                font-weight: 600;
                padding: 0 2px;
            }}
            QPushButton:hover {{ text-decoration: underline; color: {COLOR_NAVY_LIGHT}; }}
        """)
        self._register_link.clicked.connect(self.go_register.emit)
        footer_row.addWidget(self._register_link)

        footer_row.addStretch()

        footer_widget = QWidget()
        footer_widget.setLayout(footer_row)
        footer_widget.setStyleSheet("background: transparent;")
        footer_widget.setFixedHeight(30)
        outer.addWidget(footer_widget)

    # ── Input style ───────────────────────────────────────────────────────────

    def _input_style(self, error: bool = False) -> str:
        border = COLOR_ERROR if error else COLOR_LIGHT_GRAY
        return f"""
            QLineEdit {{
                background-color: {COLOR_WHITE};
                color: {COLOR_TEXT_DARK};
                border: 1.5px solid {border};
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 13px;
            }}
            QLineEdit:focus {{
                border-color: {COLOR_ACCENT if not error else COLOR_ERROR};
            }}
            QLineEdit:hover {{
                border-color: {COLOR_NAVY_LIGHT if not error else COLOR_ERROR};
            }}
        """

    # ── Handlers ─────────────────────────────────────────────────────────────

    def _show_message(self, text: str, is_error: bool = True) -> None:
        color = COLOR_ERROR if is_error else COLOR_SUCCESS
        self._msg_label.setStyleSheet(
            f"color:{color}; font-size:12px; min-height:20px;"
        )
        self._msg_label.setText(text)
        self._msg_label.show()

    def _clear_message(self) -> None:
        self._msg_label.hide()
        self._msg_label.setText("")

    def _set_input_error(self, field: str) -> None:
        """Highlight input bị lỗi."""
        if field == "email":
            self._email_input.setStyleSheet(self._input_style(error=True))
        elif field == "password":
            self._password_field.set_text_color(COLOR_ERROR)

    def _reset_input_styles(self) -> None:
        self._email_input.setStyleSheet(self._input_style(error=False))
        self._password_field.set_text_color(COLOR_TEXT_DARK)

    def _saved_endpoint(self):
        try:
            host = self._host_input.text().strip().lower()
            port = int(self._port_input.text().strip())
            if host and 1 <= port <= 65535:
                return host, port
        except ValueError:
            pass
        return None

    def _refresh_saved_accounts(self):
        endpoint = self._saved_endpoint()
        try:
            accounts = self._saved_logins.accounts(*endpoint) if endpoint else []
        except OSError:
            accounts = []
        self._saved_account.clear()
        self._saved_account.addItem("Chọn tài khoản đã lưu", None)
        for email in accounts:
            self._saved_account.addItem(email, email)
        self._saved_account.setEnabled(bool(accounts))
        self._forget_btn.setEnabled(False)

    def _saved_identity_changed(self, *_):
        identity = (*self._saved_endpoint(), self._email_input.text().strip().lower()) if self._saved_endpoint() else None
        if self._filled_identity is not None and self._filled_identity != identity:
            self._filled_identity = None
            self._password_input.clear()
            self._remember_password.setChecked(False)
            self._saved_account.setCurrentIndex(0)
            self._forget_btn.setEnabled(False)

    def _saved_endpoint_changed(self, *_):
        self._saved_identity_changed()
        self._refresh_saved_accounts()

    def _select_saved_account(self, index):
        email = self._saved_account.itemData(index)
        endpoint = self._saved_endpoint()
        if not email or not endpoint:
            if self._filled_identity is not None:
                self._password_input.clear()
                self._remember_password.setChecked(False)
                self._filled_identity = None
            self._forget_btn.setEnabled(False)
            return
        try:
            password = self._saved_logins.load(*endpoint, email)
        except (OSError, ValueError, TypeError):
            self._password_input.clear()
            self._filled_identity = None
            self._remember_password.setChecked(False)
            self._forget_btn.setEnabled(True)
            self._show_message("Không đọc được mật khẩu đã lưu. Hãy nhập lại mật khẩu.")
            return
        self._filled_identity = None
        self._email_input.setText(email)
        self._password_input.setText(password)
        self._password_field.reset_visibility()
        self._filled_identity = (*endpoint, email)
        self._remember_password.setChecked(True)
        self._forget_btn.setEnabled(True)
        self._clear_message()

    def _forget_saved_account(self):
        endpoint = self._saved_endpoint()
        email = self._saved_account.currentData()
        if not endpoint or not email:
            return
        try:
            self._saved_logins.forget(*endpoint, email)
        except OSError:
            self._show_message("Không thể xóa mật khẩu đã lưu.")
            return
        self._filled_identity = None
        self._password_input.clear()
        self._remember_password.setChecked(False)
        self._refresh_saved_accounts()
        self._show_message("Đã xóa mật khẩu lưu trên máy này.", is_error=False)

    def _on_login_clicked(self) -> None:
        """Xử lý nhấn nút Đăng nhập."""
        if not self._login_btn.isEnabled():
            return
        self._reset_input_styles()
        self._clear_message()

        email    = self._email_input.text()
        password = self._password_input.text()

        # Disable nút tránh double-click
        self._login_btn.setEnabled(False)
        self._login_btn.setText("Đang xử lý...")

        host = self._host_input.text().strip()
        try:
            port = int(self._port_input.text().strip())
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            self._login_btn.setEnabled(True)
            self._login_btn.setText("Đăng nhập")
            self._show_message("Port máy chủ không hợp lệ.")
            return

        self._pending_login = (host, port, email, password) if self._remember_password.isChecked() else None
        session = DesktopTcpSession.instance()
        session.configure(host, port)

        def on_success() -> None:
            data = session.get_user()
            user = UserModel(
                id=int(data.get("user_id", data.get("id", 0))),
                username=str(data.get("username") or data.get("email") or ""),
                email=str(data.get("email") or email),
                full_name=str(data.get("full_name") or ""),
                role=str(data.get("role") or ""),
                avatar_path=None,
                is_active=True,
                created_at="",
                updated_at="",
            )
            self.login_thread_success.emit(user)

        def on_error(message: str) -> None:
            self.login_thread_error.emit(message)

        session.connect_async(
            email,
            password,
            host=host,
            port=port,
            on_success=on_success,
            on_error=on_error,
        )

    def _handle_login_thread_success(self, user: UserModel) -> None:
        pending, self._pending_login = self._pending_login, None
        saved_ok = True
        if pending is not None:
            try:
                self._saved_logins.save(*pending)
            except (OSError, ValueError):
                saved_ok = False
        self._filled_identity = None
        self._login_btn.setEnabled(True)
        self._login_btn.setText("Đăng nhập")
        self._password_input.clear()
        self._show_message(
            (f"Đăng nhập thành công! Xin chào {user.display_name}." if saved_ok
             else "Đăng nhập thành công nhưng không lưu được mật khẩu."),
            is_error=not saved_ok,
        )
        QTimer.singleShot(400, lambda: self.login_success.emit(user))

    def _handle_login_thread_error(self, message: str) -> None:
        self._pending_login = None
        self._login_btn.setEnabled(True)
        self._login_btn.setText("Đăng nhập")
        text = str(message)
        lower = text.lower()
        if "mật khẩu" in lower or "password" in lower:
            self._set_input_error("password")
        elif "email" in lower:
            self._set_input_error("email")
        elif "refused" in lower or "chưa chạy" in lower:
            text = "Không thể kết nối máy chủ. Kiểm tra địa chỉ IP, Port và trạng thái Server."
        elif "timeout" in lower or "time out" in lower:
            text = "Máy chủ không phản hồi trong thời gian chờ."
        self._show_message(text)

    def _check_server(self) -> None:
        host = self._host_input.text().strip()
        try:
            port = int(self._port_input.text().strip())
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            self._show_message("Địa chỉ Server hoặc Port không hợp lệ.")
            return
        self._check_server_btn.setEnabled(False)
        self._check_server_btn.setText("Đang kiểm tra...")

        def result(success: bool, message: str) -> None:
            self.server_check_result.emit(success, message)

        DesktopTcpSession.instance().check_server_async(host, port, result)

    def _handle_server_check_result(self, success: bool, message: str) -> None:
        self._check_server_btn.setEnabled(True)
        self._check_server_btn.setText("Kiểm tra kết nối")
        self._show_message(message, is_error=not success)

    def reset_form(self) -> None:
        """Reset form về trạng thái ban đầu."""
        self._pending_login = None
        self._filled_identity = None
        self._email_input.clear()
        self._password_input.clear()
        self._remember_password.setChecked(False)
        self._refresh_saved_accounts()
        self._reset_input_styles()
        self._clear_message()
        self._password_field.reset_visibility()
        self._login_btn.setEnabled(True)
        self._login_btn.setText("Đăng nhập")


# ══════════════════════════════════════════════════════════════════════════════
# LoginScreen — màn hình chính
# ══════════════════════════════════════════════════════════════════════════════

class LoginScreen(QWidget):
    """
    Màn hình đăng nhập gồm 2 panel.

    Kết nối từ MainWindow:
        screen.on_login_success = lambda user: ...
        screen.on_back          = lambda: ...
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(WELCOME_WIDTH, WELCOME_HEIGHT)
        self._on_login_success_cb = None
        self._on_back_cb          = None
        self._on_go_register_cb   = None
        self._setup_ui()
        QTimer.singleShot(80, self._animate_in)

    # ── Callback properties ───────────────────────────────────────────────────

    @property
    def on_login_success(self):
        return self._on_login_success_cb

    @on_login_success.setter
    def on_login_success(self, cb):
        self._on_login_success_cb = cb

    @property
    def on_back(self):
        return self._on_back_cb

    @on_back.setter
    def on_back(self, cb):
        self._on_back_cb = cb

    @property
    def on_go_register(self):
        return self._on_go_register_cb

    @on_go_register.setter
    def on_go_register(self, cb):
        self._on_go_register_cb = cb

    # ── Setup UI ──────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        main = QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        self._brand_panel = _LoginBrandPanel()
        self._form_panel  = _LoginFormPanel()

        # Kết nối signal từ form
        self._form_panel.login_success.connect(self._handle_login_success)
        self._form_panel.go_register.connect(self._handle_go_register)

        # Nút quay lại (trên nền brand panel)
        back_btn = QPushButton("← Quay lại")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: rgba(255,255,255,0.7);
                border: none;
                font-size: 12px;
                font-weight: 500;
                padding: 4px 8px;
            }}
            QPushButton:hover {{ color: {COLOR_WHITE}; }}
        """)
        back_btn.clicked.connect(self._handle_back)

        # Back button được inject vào layout của brand panel ngay dưới đây.
        # (Đã dọn các wrapper chết: top_overlay/container/back_bar/inner_stack
        #  trước đây được tạo nhưng không bao giờ add vào widget tree.)

        main.addWidget(self._brand_panel, stretch=4)
        main.addWidget(self._form_panel,  stretch=5)

        self._inject_back_button(back_btn)

    def _inject_back_button(self, btn: QPushButton) -> None:
        """Thêm nút quay lại vào góc trên brand panel."""
        brand_layout = self._brand_panel.layout()
        if brand_layout:
            back_row = QHBoxLayout()
            back_row.setContentsMargins(0, 0, 0, 8)
            back_row.addWidget(btn)
            back_row.addStretch()
            back_widget = QWidget()
            back_widget.setStyleSheet("background: transparent;")
            back_widget.setLayout(back_row)
            brand_layout.insertWidget(0, back_widget)

    # ── Animation ─────────────────────────────────────────────────────────────

    def _animate_in(self) -> None:
        self._opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity_effect)
        self._opacity_effect.setOpacity(0.0)
        self._anim = QPropertyAnimation(self._opacity_effect, b"opacity")
        self._anim.setDuration(500)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    # ── Handlers ─────────────────────────────────────────────────────────────

    def _handle_login_success(self, user) -> None:
        if callable(self._on_login_success_cb):
            self._on_login_success_cb(user)

    def _handle_back(self) -> None:
        self._form_panel.reset_form()
        if callable(self._on_back_cb):
            self._on_back_cb()

    def _handle_go_register(self) -> None:
        if callable(self._on_go_register_cb):
            self._on_go_register_cb()

    def reset(self) -> None:
        """Reset form khi màn hình được hiển thị lại."""
        self._form_panel.reset_form()
