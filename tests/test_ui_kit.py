"""
tests.test_ui_kit
=================
Smoke tests cho app/utils/ui_kit.py và AdminDashboardScreen đã nâng cấp.

Offscreen — không cần màn hình thật.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from PySide6.QtWidgets import QApplication, QFrame, QPushButton, QLabel


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication(
        ["test", "-platform", "offscreen"]
    )
    yield app


class TestPageHeader:
    def test_no_exception(self, qt_app):
        from app.utils.ui_kit import page_header
        header = page_header("Test", "Subtitle")
        assert header is not None
        assert isinstance(header, QFrame)

    def test_with_action_button(self, qt_app):
        from app.utils.ui_kit import page_header
        clicked = []
        header = page_header(
            "Test", "Sub", action_text="Click", action_callback=lambda: clicked.append(1)
        )
        btn = header.findChild(QPushButton)
        assert btn is not None
        btn.click()
        qt_app.processEvents()
        assert len(clicked) == 1

    def test_without_action_button(self, qt_app):
        from app.utils.ui_kit import page_header
        header = page_header("Test")
        btn = header.findChild(QPushButton)
        assert btn is None


class TestStatCard:
    def test_no_exception(self, qt_app):
        from app.utils.ui_kit import StatCard
        card = StatCard("TÀI KHOẢN", "42", "Hoạt động: 40")
        assert card is not None

    def test_set_value_updates(self, qt_app):
        from app.utils.ui_kit import StatCard
        card = StatCard("T", "—", "")
        card.set_value("99")
        value_lbl = card.findChild(QLabel, "StatCardValue")
        assert value_lbl.text() == "99"

    def test_set_detail_updates(self, qt_app):
        from app.utils.ui_kit import StatCard
        card = StatCard("T", "5", "")
        card.set_detail("Chi tiết mới")
        detail_lbl = card.findChild(QLabel, "StatCardDetail")
        assert detail_lbl.text() == "Chi tiết mới"


class TestEmptyState:
    def test_no_exception(self, qt_app):
        from app.utils.ui_kit import empty_state
        empty = empty_state("Chưa có dữ liệu", "Mô tả lý do")
        assert empty is not None
        assert isinstance(empty, QFrame)

    def test_action_button_wired(self, qt_app):
        from app.utils.ui_kit import empty_state
        calls = []
        empty = empty_state(
            "Trống", "Mô tả",
            action_text="Tải lại",
            action_callback=lambda: calls.append(1),
        )
        btn = empty.findChild(QPushButton)
        assert btn is not None
        btn.click()
        qt_app.processEvents()
        assert len(calls) == 1

    def test_no_action_button_when_none(self, qt_app):
        from app.utils.ui_kit import empty_state
        empty = empty_state("Trống", "Mô tả")
        btn = empty.findChild(QPushButton)
        assert btn is None


class TestAdminDashboardUpgrade:
    def _make_screen(self, qt_app, controller=None):
        from app.models.user_model import UserModel
        from client.views.admin_dashboard_screen import AdminDashboardScreen

        user = UserModel(
            id=1, username="admin", email="a@t.local",
            full_name="Admin", role="admin", avatar_path=None,
            is_active=True, created_at="", updated_at="",
        )
        return AdminDashboardScreen(user, controller=controller)

    def test_screen_inits_with_stub_controller(self, qt_app):
        """AdminDashboard khởi tạo với stub controller có statistics thật."""

        class _Stats:
            total_users = 10
            active_users = 8
            inactive_users = 1
            deleted_users = 1
            candidate_profiles = 3
            company_profiles = 2
            expert_profiles = 1
            total_skills = 5
            active_skills = 4
            inactive_skills = 1

        class _Result:
            success = True
            message = ""
            statistics = _Stats()

        class _Ctrl:
            def get_statistics(self):
                return _Result()

        screen = self._make_screen(qt_app, controller=_Ctrl())
        # Số lớn đã hiển thị đúng giá trị
        assert screen._users_value.text() == "10"
        assert screen._profiles_value.text() == "6"   # 3+2+1
        assert screen._skills_value.text() == "5"
        # Detail có breakdown
        assert "Đang hoạt động: 8" in screen._users_detail.text()
        assert "Ứng viên: 3" in screen._profiles_detail.text()

    def test_screen_inits_without_controller(self, qt_app):
        """Không có controller — không crash, hiện lỗi."""
        screen = self._make_screen(qt_app, controller=None)
        assert screen._users_value.text() == "—"
        assert "Controller" in screen._statistics_status.text()

    def test_content_inside_scrollarea(self, qt_app):
        """Content phải nằm trong QScrollArea (fix tràn màn hình nhỏ)."""
        from PySide6.QtWidgets import QScrollArea
        screen = self._make_screen(qt_app)
        scrolls = screen.findChildren(QScrollArea)
        assert len(scrolls) >= 1, "AdminDashboard thiếu QScrollArea"


class TestLoginScreenDeadCode:
    def test_login_screen_inits(self, qt_app):
        from client.views.login_screen import LoginScreen
        screen = LoginScreen()
        # Back button vẫn hoạt động sau dọn code chết
        assert screen._on_back_cb is None or callable(screen._on_back_cb)
        screen.close()
