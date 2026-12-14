import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QScrollArea

from app.utils.constants import (
    COLOR_NAVY_DARK,
    COLOR_ACCENT,
    COLOR_OFF_WHITE,
    COLOR_WHITE,
    COLOR_TEXT_DARK,
    COLOR_TEXT_MUTED,
    COLOR_LIGHT_GRAY,
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    yield app


def test_enterprise_blue_palette_is_centralized():
    assert COLOR_NAVY_DARK == "#102A43"
    assert COLOR_ACCENT == "#2563EB"
    assert COLOR_OFF_WHITE == "#F1F5F9"
    assert COLOR_WHITE == "#FFFFFF"
    assert COLOR_TEXT_DARK == "#0F172A"
    assert COLOR_TEXT_MUTED == "#64748B"
    assert COLOR_LIGHT_GRAY == "#E2E8F0"


def test_standalone_tcp_demo_has_scrollable_side_panel(qt_app):
    from demo_tcp_client import DemoWindow

    screen = DemoWindow()
    left_scrolls = [
        widget for widget in screen.findChildren(QScrollArea)
        if widget.minimumWidth() >= 300
    ]
    assert left_scrolls
    assert "Kiểm tra kết nối (PING)" in screen._btn_ping.text()
    assert "Thông tin máy chủ (SERVER_INFO)" in screen._btn_server_info.text()
    assert screen._host_edit.minimumHeight() >= 38
    assert screen._password_edit.minimumHeight() >= 38
    assert screen._btn_connect.minimumHeight() >= 38
    assert screen._btn_logout.minimumHeight() >= 38
    screen.close()


def test_integrated_tcp_demo_has_scrollable_side_panel(qt_app):
    from client.views.tcp_demo_screen import TCPDemoScreen

    screen = TCPDemoScreen()
    assert "Kiểm tra kết nối" in screen._btn_ping.text()
    assert screen._tabs is None
    assert "Nhật ký" in screen._log_view.parentWidget().layout().itemAt(0).widget().text()
    screen.cleanup()
    screen.close()
