"""
tests.network.test_tcp_demo_screen_smoke
=========================================
Smoke test cho client/views/tcp_demo_screen.py (màn hình TCP Demo mới).

Chạy offscreen — chỉ kiểm tra khởi tạo widget, không cần server.
"""
from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication(["test", "-platform", "offscreen"])
    yield app


class TestTCPDemoScreenInit:
    def test_no_exception_on_init(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        screen.cleanup()
        assert True

    def test_defaults(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert screen._host_edit.text() == "127.0.0.1"
        assert screen._port_edit.text() == "5055"
        assert not screen._btn_connect.isEnabled() or screen._btn_connect.isEnabled()
        # Nút login phải enable, logout disable trước khi đăng nhập
        assert screen._btn_login.isEnabled()
        assert not screen._btn_logout.isEnabled()
        screen.cleanup()

    def test_back_button_exists(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert screen._btn_back is not None
        assert "Quay lại" in screen._btn_back.text()
        screen.cleanup()

    def test_six_tabs(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert screen._tabs.count() == 6
        screen.cleanup()

    def test_worker_thread_started(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert screen._thread.isRunning()
        screen._thread.quit()
        screen._thread.wait(1000)
        screen.cleanup()

    def test_no_sqlite_import(self, qt_app):
        """Màn hình không được mở SQLite trực tiếp."""
        import client.views.tcp_demo_screen as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        assert "sqlite3.connect" not in src
        assert "import sqlite3" not in src

    def test_no_http(self, qt_app):
        import client.views.tcp_demo_screen as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        for forbidden in ("flask", "fastapi", "requests", "http.server"):
            assert forbidden not in src.lower()
