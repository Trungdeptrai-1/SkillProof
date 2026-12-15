import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.models.user_model import ROLE_LABELS, UserModel
from app.services.auth_service import AuthService, SessionManager
from app.utils.helpers import hash_password


@pytest.fixture
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()


@pytest.fixture(autouse=True)
def reset_session():
    SessionManager._instance = None
    yield
    if SessionManager._instance is not None:
        SessionManager.instance().end_session()
    SessionManager._instance = None


def _insert_and_login(fresh_db, role, email):
    password = "StrongPassword1"
    fresh_db.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active) "
        "VALUES(?,?,?,?,?,1)",
        (role + "_qa", email, hash_password(password), role.title() + " QA", role),
    )
    result = AuthService().login(email, password)
    assert result.success
    return result.user


def test_first_run_setup_is_not_client_database_routing(fresh_db, qt_app):
    from app.ui.main_window import MainWindow

    window = MainWindow()
    assert window._stack.currentWidget() is window._welcome
    assert window._first_run is None
    window.deleteLater()


@pytest.fixture
def live_gui_session(fresh_db):
    """Start a real TCP server for the production UI using the isolated test DB."""
    from client.network.desktop_tcp_session import DesktopTcpSession
    from server.network.tcp_server import SkillProofTCPServer

    session = DesktopTcpSession.instance()
    previous_host, previous_port = session.host, session.port
    session.disconnect()
    server = SkillProofTCPServer(host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for _ in range(150):
            sock = getattr(server, "_server_sock", None)
            if sock is not None:
                try:
                    port = sock.getsockname()[1]
                    if port:
                        break
                except OSError:
                    pass
            time.sleep(0.02)
        else:
            pytest.fail("TCP server did not start")
        session.configure("127.0.0.1", port)
        yield session
    finally:
        session.disconnect()
        session.configure(previous_host, previous_port)
        server.stop()
        thread.join(timeout=5)
        assert not thread.is_alive(), "TCP server did not stop"


def _wait_for(qt_app, condition):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        qt_app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    assert condition(), "UI transition did not finish"


def _login_through_form(window, qt_app, session, email, password, role):
    form = window._login._form_panel
    form._host_input.setText(session.host)
    form._port_input.setText(str(session.port))
    form._email_input.setText(email)
    form._password_input.setText(password)
    form._login_btn.click()
    _wait_for(
        qt_app,
        lambda: session.is_connected
        and window._dashboard is not None
        and window._dashboard._user.role == role
        and window._stack.currentWidget() is not window._login,
    )


def test_registration_login_logout_and_screen_navigation(
    fresh_db, qt_app, live_gui_session
):
    from app.ui.main_window import MainWindow

    session = live_gui_session
    window = MainWindow()
    try:
        window._welcome._action_panel.btn_start.click()
        assert window._stack.currentWidget() is window._login

        window._login._form_panel._register_link.click()
        assert window._stack.currentWidget() is window._register

        form = window._register._form_panel
        form._host_input.setText(session.host)
        form._port_input.setText(str(session.port))
        form._name_input.setText("Candidate UI")
        form._email_input.setText("candidate-ui@example.com")
        form._pw1_input.setText("StrongPassword1")
        form._pw2_input.setText("StrongPassword1")
        form._submit_btn.click()

        _wait_for(qt_app, lambda: window._stack.currentWidget() is window._login)
        assert fresh_db.fetchone(
            "SELECT id FROM users WHERE email=?", ("candidate-ui@example.com",)
        )

        for _ in range(2):
            _login_through_form(
                window, qt_app, session, "candidate-ui@example.com", "StrongPassword1", "candidate"
            )
            assert window._stack.currentWidget() is window._marketplace
            assert window._marketplace.role == "candidate"
            assert window._dashboard._user.role == "candidate"
            assert session.is_connected

            logout_button = next(
                button
                for button in window._dashboard.findChildren(QPushButton)
                if "Đăng xuất" in button.text()
            )
            logout_button.click()
            assert window._stack.currentWidget() is window._login
            assert not session.is_connected
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()


@pytest.mark.parametrize(
    "role", ["admin", "instructor", "student", "candidate", "company", "expert"]
)
def test_dashboard_displays_role_specific_content(role, qt_app):
    from client.views.dashboard_screen import DashboardScreen, ROLE_CONFIG

    user = UserModel(
        id=1,
        username="qa-user",
        email="qa@example.com",
        full_name="QA User",
        role=role,
        avatar_path=None,
        is_active=True,
        created_at="",
        updated_at="",
    )
    screen = DashboardScreen(user)
    visible_text = {label.text() for label in screen.findChildren(QLabel)}

    assert ROLE_CONFIG[role]["title"] in visible_text
    assert ROLE_LABELS[role] in visible_text
    screen.deleteLater()


def test_company_profile_screen_creates_profile(fresh_db, qt_app):
    from app.ui.screens.company_profile_screen import CompanyProfileScreen

    _insert_and_login(fresh_db, "company", "company-ui@example.com")
    screen = CompanyProfileScreen()
    screen._company_name.setText("QA Company")
    screen._industry.setText("Software")
    screen._website.setText("https://example.com")
    screen._description.setPlainText("Company profile UI test")
    screen._tax_code.setText("QA-001")
    screen._address.setText("Hanoi")
    screen._btn_save.click()

    assert screen._profile is not None
    assert screen._profile.company_name == "QA Company"
    screen._btn_edit.click()
    screen._company_name.setText("QA Company Updated")
    screen._btn_save.click()
    assert screen._profile.company_name == "QA Company Updated"
    assert screen._controller.get_profile().profile.company_name == "QA Company Updated"
    screen.deleteLater()


def test_expert_profile_screen_creates_profile(fresh_db, qt_app):
    from app.ui.screens.expert_profile_screen import ExpertProfileScreen

    _insert_and_login(fresh_db, "expert", "expert-ui@example.com")
    screen = ExpertProfileScreen()
    screen._title_input.setText("QA Expert")
    screen._spec_input.setText("Python")
    screen._bio_input.setPlainText("Expert profile UI test")
    screen._rate_input.setValue(100000)
    screen._btn_save.click()

    assert screen._profile is not None
    assert screen._profile.title == "QA Expert"
    screen._btn_edit.click()
    screen._title_input.setText("QA Expert Updated")
    screen._btn_save.click()
    assert screen._profile.title == "QA Expert Updated"
    assert screen._controller.get_profile().profile.title == "QA Expert Updated"
    screen.deleteLater()


@pytest.mark.parametrize(
    ("role", "email", "menu_label", "profile_attribute"),
    [
        ("company", "company-navigation@example.com", "Hồ sơ doanh nghiệp", "_company_profile"),
        ("expert", "expert-navigation@example.com", "Hồ sơ chuyên gia", "_expert_profile"),
    ],
)
def test_company_and_expert_dashboard_profile_navigation(
    fresh_db, qt_app, live_gui_session, role, email, menu_label, profile_attribute
):
    from app.ui.main_window import MainWindow

    password = "StrongPassword1"
    fresh_db.execute(
        "INSERT INTO users(username,email,password,full_name,role,is_active) "
        "VALUES(?,?,?,?,?,1)",
        (role + "_qa", email, hash_password(password), role.title() + " QA", role),
    )
    window = MainWindow()
    window._welcome._action_panel.btn_start.click()
    _login_through_form(window, qt_app, live_gui_session, email, password, role)

    profile_button = next(
        button
        for button in window._dashboard.findChildren(QPushButton)
        if button.text().strip().endswith(menu_label)
    )
    profile_button.click()

    profile_screen = getattr(window, profile_attribute)
    assert profile_screen is not None
    assert window._stack.currentWidget() is profile_screen

    back_button = next(
        button
        for button in profile_screen.findChildren(QPushButton)
        if button.text().strip().endswith("Quay lại Dashboard")
    )
    back_button.click()
    assert window._stack.currentWidget() is window._dashboard

    window.close()
    window.deleteLater()
    qt_app.processEvents()
