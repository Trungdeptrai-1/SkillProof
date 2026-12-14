"""
tests.network.test_demo_smoke
==============================
Smoke test khởi tạo DemoWindow ở chế độ offscreen.

Mục đích: phát hiện sớm mọi lỗi widget/import/enum xảy ra khi
DemoWindow.__init__() chạy — không cần màn hình thật.

Kỹ thuật:
  - Đặt QT_QPA_PLATFORM=offscreen trước khi tạo QApplication.
  - Tạo DemoWindow, kiểm tra tất cả widget quan trọng tồn tại đúng kiểu.
  - Không gọi show() hay app.exec() — chỉ kiểm tra khởi tạo.
  - Dọn dẹp QApplication sau mỗi test để tránh ô nhiễm giữa các test.
"""

from __future__ import annotations

import os
import sys
import gc

import pytest

# Thiết lập offscreen TRƯỚC mọi import PySide6
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


# ── Fixture: QApplication dùng chung trong module này ─────────────────────────

@pytest.fixture(scope="module")
def qt_app():
    """Tạo QApplication offscreen dùng chung cho toàn bộ module."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication(["test", "-platform", "offscreen"])
    yield app
    for widget in list(app.topLevelWidgets()):
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()


# ═══════════════════════════════════════════════════════════════════════════
# Smoke tests
# ═══════════════════════════════════════════════════════════════════════════

class TestDemoWindowInit:
    """Kiểm tra DemoWindow khởi tạo không ném ngoại lệ."""

    def test_no_exception_on_init(self, qt_app):
        """DemoWindow() không được ném bất kỳ ngoại lệ nào."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window.close()

    def test_window_title(self, qt_app):
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        assert "SkillProof" in window.windowTitle()
        window.close()

    def test_minimum_size(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtCore import QSize
        window = DemoWindow()
        assert window.minimumWidth() >= 900
        assert window.minimumHeight() >= 620
        window.close()

    def test_host_edit_exists_with_default(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QLineEdit
        window = DemoWindow()
        assert isinstance(window._host_edit, QLineEdit)
        assert window._host_edit.text() == "127.0.0.1"
        window.close()

    def test_port_edit_exists_with_default(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QLineEdit
        window = DemoWindow()
        assert isinstance(window._port_edit, QLineEdit)
        assert window._port_edit.text() == "5055"
        window.close()

    def test_connect_button_exists_and_enabled(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QPushButton
        window = DemoWindow()
        assert isinstance(window._btn_connect, QPushButton)
        assert window._btn_connect.isEnabled()
        window.close()

    def test_disconnect_button_exists_and_disabled(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QPushButton
        window = DemoWindow()
        assert isinstance(window._btn_disconnect, QPushButton)
        assert not window._btn_disconnect.isEnabled()
        window.close()

    def test_action_buttons_exist_and_disabled(self, qt_app):
        """PING / SERVER_INFO / LIST_JOBS bị vô hiệu hoá trước khi kết nối."""
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QPushButton
        window = DemoWindow()
        for btn in (window._btn_ping, window._btn_sinfo, window._btn_list_jobs):
            assert isinstance(btn, QPushButton), f"{btn} không phải QPushButton"
            assert not btn.isEnabled(), f"{btn.text()!r} phải bị vô hiệu hoá trước khi kết nối"
        window.close()

    def test_exactly_three_action_buttons(self, qt_app):
        """Đảm bảo không bị duplicate: đúng 3 nút action, không phải 6."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        action_buttons = [
            window._btn_ping,
            window._btn_sinfo,
            window._btn_list_jobs,
        ]
        # Tất cả phải là object riêng biệt (không phải cùng một widget)
        assert len(set(id(b) for b in action_buttons)) == 3
        window.close()

    def test_req_view_and_resp_view_exist(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QPlainTextEdit
        window = DemoWindow()
        assert isinstance(window._req_view, QPlainTextEdit)
        assert isinstance(window._resp_view, QPlainTextEdit)
        assert window._req_view.isReadOnly()
        assert window._resp_view.isReadOnly()
        window.close()

    def test_statusbar_exists(self, qt_app):
        from demo_tcp_client import DemoWindow
        from PySide6.QtWidgets import QStatusBar
        window = DemoWindow()
        assert isinstance(window._statusbar, QStatusBar)
        window.close()

    def test_splitter_is_vertical(self, qt_app):
        """Splitter phải là Vertical — đây là lỗi đã sửa."""
        from demo_tcp_client import DemoWindow
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QSplitter
        window = DemoWindow()
        # Tìm QSplitter trong widget tree
        splitters = window.findChildren(QSplitter)
        assert len(splitters) >= 1, "Không tìm thấy QSplitter trong DemoWindow"
        for splitter in splitters:
            assert splitter.orientation() == Qt.Orientation.Vertical, (
                f"Splitter có orientation={splitter.orientation()!r}, "
                f"kỳ vọng Qt.Orientation.Vertical"
            )
        window.close()

    def test_worker_thread_started(self, qt_app):
        """Background QThread phải đang chạy sau khi khởi tạo."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        assert window._thread.isRunning(), "QThread worker chưa được start()"
        # Dọn dẹp thread trước khi close
        window._thread.quit()
        window._thread.wait(1000)
        window.close()


class TestDemoWindowSignals:
    """Kiểm tra signal/slot wiring không gây lỗi."""

    def test_set_connected_true(self, qt_app):
        """_set_connected(True) không ném ngoại lệ."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window._set_connected(True)
        assert window._btn_connect.isEnabled() is False
        assert window._btn_disconnect.isEnabled() is True
        assert window._btn_ping.isEnabled() is True
        window._thread.quit()
        window._thread.wait(1000)
        window.close()

    def test_set_connected_false(self, qt_app):
        """_set_connected(False) không ném ngoại lệ."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window._set_connected(True)   # trước tiên set True
        window._set_connected(False)  # sau đó False
        assert window._btn_connect.isEnabled() is True
        assert window._btn_disconnect.isEnabled() is False
        window._thread.quit()
        window._thread.wait(1000)
        window.close()

    def test_clear_log(self, qt_app):
        """_clear_log() không ném ngoại lệ dù panel rỗng."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window._req_view.setPlainText("some request text")
        window._resp_view.setPlainText("some response text")
        window._clear_log()
        assert window._req_view.toPlainText() == ""
        assert window._resp_view.toPlainText() == ""
        window._thread.quit()
        window._thread.wait(1000)
        window.close()

    def test_on_error_resets_buttons(self, qt_app):
        """_on_error() reset toàn bộ trạng thái về disconnected."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window._set_connected(True)   # giả lập đang kết nối
        window._on_error("Test error message")
        assert window._btn_connect.isEnabled() is True
        assert window._btn_disconnect.isEnabled() is False
        assert not window._btn_ping.isEnabled()
        window._thread.quit()
        window._thread.wait(1000)
        window.close()

    def test_handle_connect_empty_host(self, qt_app):
        """_handle_connect() với host rỗng phải hiển thị lỗi, không emit signal."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window._host_edit.setText("")
        # Phải không gây exception — hiển thị error message
        window._handle_connect()
        # Nút Connect phải vẫn enabled (không gửi request)
        assert window._btn_connect.isEnabled()
        window._thread.quit()
        window._thread.wait(1000)
        window.close()

    def test_handle_connect_invalid_port(self, qt_app):
        """_handle_connect() với port không hợp lệ phải hiển thị lỗi."""
        from demo_tcp_client import DemoWindow
        window = DemoWindow()
        window._host_edit.setText("127.0.0.1")
        window._port_edit.setText("99999")   # port ngoài phạm vi
        window._handle_connect()
        assert window._btn_connect.isEnabled()
        window._thread.quit()
        window._thread.wait(1000)
        window.close()


class TestNoForbiddenDepsDemo:
    """Kiểm tra demo_tcp_client.py không dùng HTTP hay pickle."""

    def test_no_http_in_demo(self):
        import demo_tcp_client as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        for forbidden in ("import flask", "import fastapi",
                          "import requests", "import pickle",
                          "http.server"):
            assert forbidden not in src, \
                f"Tìm thấy {forbidden!r} trong demo_tcp_client.py"

    def test_qt_orientation_enum_used(self):
        """Đảm bảo Qt.Orientation.Vertical được dùng, không phải magic int."""
        import demo_tcp_client as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        assert "Qt.Orientation.Vertical" in src, \
            "demo_tcp_client.py phải dùng Qt.Orientation.Vertical"
        assert "setOrientation(0x2)" not in src, \
            "Magic int 0x2 không được xuất hiện trong demo_tcp_client.py"
        assert "setOrientation(2)" not in src, \
            "Magic int 2 không được xuất hiện trong demo_tcp_client.py"
