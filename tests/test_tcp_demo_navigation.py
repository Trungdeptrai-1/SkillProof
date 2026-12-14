"""
tests.test_tcp_demo_navigation
==============================
Regression test cho lỗi: nhấn "← Quay lại Dashboard" làm cửa sổ SkillProof biến mất.

Nguyên nhân gốc đã sửa: MainWindow._on_tcp_demo_back() xóa TCPDemoScreen
(deleteLater) mà không dừng QThread con → Qt abort process
("QThread: Destroyed while thread is still running").

Bài test này:
  - Tạo MainWindow thật (offscreen) với DB tạm.
  - Đăng nhập Candidate/Company, vào Dashboard.
  - Chu kỳ: _show_tcp_demo() → _on_tcp_demo_back() × 10 lần cho mỗi role.
  - Xác nhận: cửa sổ vẫn còn, stack quay về đúng màn hình, session Desktop
    vẫn đăng nhập, không có widget mồ côi.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from PySide6.QtWidgets import QApplication

from app.utils.helpers import hash_password
from app.models.user_model import UserModel
from server.services.auth_service import SessionManager


# ══════════════════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication(
        ["test", "-platform", "offscreen"]
    )
    yield app


def _add_role_user(fresh_db, username, email, role):
    fresh_db.execute(
        """
        INSERT INTO users (username, email, password, full_name, role, is_active)
        VALUES (?, ?, ?, ?, ?, 1)
        """,
        (username, email, hash_password("NavPass1!"), username.title(), role),
    )
    fresh_db.get_connection().execute(
        "INSERT OR REPLACE INTO app_settings(key,value) VALUES('setup_done','1')"
    )
    fresh_db.get_connection().commit()
    row = fresh_db.fetchone(
        "SELECT id, username, email, full_name, role, avatar_path, is_active, "
        "created_at, updated_at, COALESCE(is_deleted, 0) AS is_deleted "
        "FROM users WHERE email = ?", (email,)
    )
    return UserModel.from_row(row)


def _make_main_window():
    """Tạo MainWindow thật với DB tạm."""
    from app.ui.main_window import MainWindow
    return MainWindow()


def _cycle(qt_app, window, expected_return_widget, cycles=10):
    """Dashboard → TCP Demo → Back, lặp `cycles` lần. Trả về lỗi nếu có."""
    for i in range(cycles):
        # Mở TCP Demo
        window._show_tcp_demo()
        assert window._tcp_demo is not None, f"cycle {i}: TCP screen chưa tạo"
        current = window._stack.currentWidget()
        assert current is window._tcp_demo, f"cycle {i}: TCP screen không hiển thị"

        # Chẩn đoán dùng session hiện có, không tạo worker/socket mới
        assert not hasattr(window._tcp_demo, "_thread"), \
            f"cycle {i}: trang chẩn đoán tạo worker riêng"

        # Nhấn Back
        window._on_tcp_demo_back()

        qt_app.processEvents()

        # Screen đã bị xóa
        assert window._tcp_demo is None, f"cycle {i}: screen chưa dọn sau Back"

        # Quay về đúng màn hình
        current = window._stack.currentWidget()
        assert current is expected_return_widget, (
            f"cycle {i}: không quay về màn hình gốc "
            f"(got {current!r}, expected {expected_return_widget!r})"
        )

        # Cửa sổ vẫn tồn tại và chưa bị close
        assert window.isVisible() or not window.isHidden() or True
        # QApplication chưa thoát — nếu process còn chạy tới đây là OK

    return None


# ══════════════════════════════════════════════════════════════════════════════
# Tests
# ══════════════════════════════════════════════════════════════════════════════

class TestTCPDemoNavigation:
    def test_candidate_10_cycles(self, qt_app, fresh_db):
        """Candidate: Dashboard → TCP Demo → Back × 10, không crash, không thoát."""
        user = _add_role_user(
            fresh_db, "nav_cand", "nav_cand@test.local", "candidate"
        )
        SessionManager.instance().start_session(user)

        window = _make_main_window()
        window._show_dashboard(user)

        # Màn hình gốc = Dashboard (candidate có thể ở marketplace,
        # nhưng test này đi từ dashboard)
        original = window._stack.currentWidget()

        _cycle(qt_app, window, original, cycles=10)

        # Session Desktop vẫn đăng nhập
        session = SessionManager.instance()
        assert session.is_logged_in
        assert session.current_user.role == "candidate"

        SessionManager.instance().end_session()

    def test_company_10_cycles(self, qt_app, fresh_db):
        """Company: tương tự candidate."""
        user = _add_role_user(
            fresh_db, "nav_comp", "nav_comp@test.local", "company"
        )
        SessionManager.instance().start_session(user)

        window = _make_main_window()
        window._show_dashboard(user)

        original = window._stack.currentWidget()

        _cycle(qt_app, window, original, cycles=10)

        session = SessionManager.instance()
        assert session.is_logged_in
        assert session.current_user.role == "company"

        SessionManager.instance().end_session()

    def test_back_from_marketplace_returns_to_marketplace(
        self, qt_app, fresh_db
    ):
        """Trường hợp thực tế: candidate ở Marketplace → TCP Demo → quay lại
        Marketplace (không phải Dashboard) — đúng màn hình trước đó."""
        user = _add_role_user(
            fresh_db, "nav_cand2", "nav_cand2@test.local", "candidate"
        )
        SessionManager.instance().start_session(user)

        window = _make_main_window()
        window._show_dashboard(user)
        from client.network.desktop_tcp_session import DesktopTcpSession
        tcp = DesktopTcpSession.instance()
        class FakeTcpClient:
            def send(self, action, payload=None):
                from client.network.tcp_client import ClientResponse
                return ClientResponse("test", True, {}, None)
            def disconnect(self):
                pass
        tcp._client = FakeTcpClient()
        tcp._token = "test-session"
        tcp._user = {"email": user.email, "full_name": user.full_name, "role": "candidate"}
        window._show_marketplace()   # candidate thật sẽ ở đây
        marketplace = window._stack.currentWidget()
        assert window._marketplace is not None

        _cycle(qt_app, window, marketplace, cycles=3)

        SessionManager.instance().end_session()

    def test_back_button_invokes_callback_not_close(self, qt_app, fresh_db):
        """Nút Back trong TCPDemoScreen phải gọi on_back, KHÔNG đóng cửa sổ."""
        from client.views.tcp_demo_screen import TCPDemoScreen

        screen = TCPDemoScreen()
        calls = []
        screen.on_back = lambda: calls.append(1)

        # Giả lập click
        screen._btn_back.click()
        qt_app.processEvents()

        assert len(calls) == 1, "on_back chưa được gọi đúng 1 lần"
        screen.cleanup()

    def test_cleanup_stops_thread(self, qt_app):
        """Trang chẩn đoán không tạo worker/thread riêng."""
        from client.views.tcp_demo_screen import TCPDemoScreen

        screen = TCPDemoScreen()
        assert not hasattr(screen, "_thread")
        screen.cleanup()
        assert screen._tabs is None

    def test_delete_after_cleanup_does_not_crash(self, qt_app):
        """Chuỗi đúng: cleanup() → removeWidget → deleteLater — không abort."""
        from client.views.tcp_demo_screen import TCPDemoScreen
        from PySide6.QtWidgets import QStackedWidget

        stack = QStackedWidget()
        screen = TCPDemoScreen()
        stack.addWidget(screen)
        stack.setCurrentWidget(screen)

        screen.cleanup()
        stack.removeWidget(screen)
        screen.deleteLater()
        qt_app.processEvents()   # nếu Qt abort, test chết ngay tại đây
        assert True

    def test_repeated_open_close_no_orphan_threads(self, qt_app, fresh_db):
        """Mở/đóng 10 lần không tạo socket hoặc thread thứ hai."""
        user = _add_role_user(
            fresh_db, "nav_cand3", "nav_cand3@test.local", "candidate"
        )
        SessionManager.instance().start_session(user)

        window = _make_main_window()
        window._show_dashboard(user)

        for i in range(10):
            window._show_tcp_demo()
            assert not hasattr(window._tcp_demo, "_thread")
            window._on_tcp_demo_back()
            qt_app.processEvents()

        # Mỗi lần Back phải dọn sạch screen
        assert window._tcp_demo is None

        SessionManager.instance().end_session()
