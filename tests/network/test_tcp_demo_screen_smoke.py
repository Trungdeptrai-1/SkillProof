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
        assert "127.0.0.1" in screen._host_label.text()
        assert "5055" in screen._host_label.text()
        assert screen._btn_ping.isEnabled()
        screen.cleanup()

    def test_back_button_exists(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert screen._btn_back is not None
        assert "Quay lại" in screen._btn_back.text()
        screen.cleanup()

    def test_diagnostic_has_no_duplicate_business_tabs(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert screen._tabs is None
        assert "Việc làm" not in screen._log_view.toPlainText()
        assert "Ứng tuyển" not in screen._log_view.toPlainText()
        screen.cleanup()

    def test_diagnostic_has_no_second_socket(self, qt_app):
        from client.views.tcp_demo_screen import TCPDemoScreen
        screen = TCPDemoScreen()
        assert not hasattr(screen, "_thread")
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


def test_late_network_response_after_diagnostic_is_deleted(qt_app, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid
    from client.network.desktop_tcp_session import DesktopTcpSession
    from client.views.tcp_demo_screen import TCPDemoScreen

    callbacks = []
    session = DesktopTcpSession.instance()
    monkeypatch.setattr(session, "ping_async", callbacks.append)
    monkeypatch.setattr(session, "server_info_async", callbacks.append)
    screen = TCPDemoScreen()
    screen.check_connection()
    ping_callback, info_callback = callbacks[-2:]
    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(ping_callback, True, 2.0, "PONG").result()
        screen._drain_results()
        assert screen._btn_ping.isEnabled()
        assert "2.0 ms" in screen._latency_label.text()
        screen.cleanup()
        assert not screen._result_timer.isActive()
        screen.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not isValid(screen)
        # An in-flight callback after deletion must only enqueue Python data.
        worker.submit(info_callback, True, {"app_name": "SkillProof"}, "").result()
        worker.submit(ping_callback, True, 3.0, "PONG").result()



def test_monitor_filters_and_exports_metadata(qt_app, monkeypatch, tmp_path):
    import csv
    from client.network.desktop_tcp_session import DesktopTcpSession
    from client.views.tcp_demo_screen import TCPDemoScreen

    entries = [
        {"timestamp": "2026-12-15T12:00:00.123+07:00", "action": "PING",
         "request_id": "ping-id", "success": True, "latency_ms": 2.0,
         "response_received": True, "payload": {}, "response_fields": ["pong"]},
        {"timestamp": "2026-12-15T11:59:00.123+07:00", "action": "LOGIN",
         "request_id": "login-id", "success": False, "latency_ms": 8.0,
         "response_received": True, "payload": {"password": "***"},
         "response_fields": [], "error": "SERVER_ERROR"},
    ]
    session = DesktopTcpSession.instance()
    monkeypatch.setattr(session, "get_request_log", lambda: list(entries))
    screen = TCPDemoScreen()
    try:
        assert screen._log_table.rowCount() == 2
        assert screen._metrics["average"].text() == "5.0 ms"
        screen._action_filter.setText("LOGIN")
        assert screen._log_table.rowCount() == 1
        screen._log_table.selectRow(0)
        assert "login-id" in screen._log_view.toPlainText()
        assert "password" in screen._log_view.toPlainText()
        screen._status_filter.setCurrentIndex(1)
        assert screen._log_table.rowCount() == 0
        screen._status_filter.setCurrentIndex(2)
        assert screen._log_table.rowCount() == 1
        output = tmp_path / "monitor.csv"
        screen._write_csv(str(output))
        with output.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        assert len(rows) == 1
        assert rows[0]["request_id"] == "login-id"
        assert rows[0]["request_fields"] == "password"
        screen._action_filter.clear()
        screen._status_filter.setCurrentIndex(0)
        entries.clear()
        screen._poll_history()
        assert screen._log_table.rowCount() == 0
    finally:
        screen.cleanup()
        assert not screen._history_timer.isActive()
        screen.deleteLater()
        qt_app.processEvents()


def test_activity_monitor_actor_filter_and_csv(qt_app, monkeypatch, tmp_path):
    import csv
    from client.network.desktop_tcp_session import DesktopTcpSession
    from client.views.tcp_demo_screen import TCPDemoScreen
    session = DesktopTcpSession.instance()
    monkeypatch.setattr(session, "get_token", lambda: "test-token")
    monkeypatch.setattr(TCPDemoScreen, "_request_activity", lambda self: None)
    screen = TCPDemoScreen()
    try:
        screen._handle_activity(True, ("test-token", {"scope": "all", "active_connections": 4,
            "entries": [
                {"action": "MARKETPLACE_APPLY", "account": "Nguyen Van An", "role": "candidate",
                 "request_id": "apply-id", "success": True, "response_received": True, "latency_ms": 3,
                 "peer": "127.0.0.1:1234", "object_ids": {"job_id": 12}},
                {"action": "POSITION_CREATE", "account": "FPT", "role": "company",
                 "request_id": "create-id", "success": True, "response_received": True, "latency_ms": 5},
            ]}))
        assert screen._metrics["connections"].text() == "4"
        assert screen._log_table.rowCount() == 2
        screen._role_filter.setCurrentIndex(screen._role_filter.findData("candidate"))
        assert screen._log_table.rowCount() == 1
        screen._log_table.selectRow(0)
        assert "Nguyen Van An" in screen._log_view.toPlainText()
        assert "job_id=12" in screen._log_view.toPlainText()
        out = tmp_path / "activity.csv"
        screen._write_csv(out)
        with out.open(encoding="utf-8-sig") as stream:
            row = next(csv.DictReader(stream))
        assert row["role"] == "candidate" and row["account"] == "Nguyen Van An"
        assert row["request_id"] == "apply-id"
        screen._action_filter.setText("FPT")
        assert screen._log_table.rowCount() == 0
    finally:
        screen.cleanup()
        screen.deleteLater()
        qt_app.processEvents()
