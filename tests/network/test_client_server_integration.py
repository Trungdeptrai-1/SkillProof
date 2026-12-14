from __future__ import annotations

import os
import socket
import threading
import time
import os

import pytest

from client.network.tcp_client import TCPClient
from server.network.tcp_server import SkillProofTCPServer


@pytest.fixture()
def live_tcp_server(tmp_path, monkeypatch):
    db_path = str(tmp_path / "client_server.db")
    monkeypatch.setenv("SKILLPROOF_DB_PATH", db_path)
    from app.database import connection as conn_module
    conn_module.DatabaseConnection._instance = None
    conn_module.DatabaseConnection._connection = None
    monkeypatch.setattr(conn_module, "_DB_PATH_OVERRIDE", db_path, raising=False)
    from server.database import connection as server_conn_module
    server_conn_module.DatabaseConnection._instance = None
    server_conn_module.DatabaseConnection._connection = None
    monkeypatch.setattr(server_conn_module, "DB_PATH", db_path)
    server = SkillProofTCPServer(host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    for _ in range(100):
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

    from client.network.desktop_tcp_session import DesktopTcpSession
    session = DesktopTcpSession.instance()
    previous_host, previous_port = session.host, session.port
    try:
        yield server, port
    finally:
        session.disconnect()
        session.configure(previous_host, previous_port)
        server.stop()
        thread.join(timeout=3)
        conn_module.DatabaseConnection._instance = None
        conn_module.DatabaseConnection._connection = None


def test_two_clients_register_login_and_logout(live_tcp_server):
    server, port = live_tcp_server
    client_a = TCPClient("127.0.0.1", port, timeout=3)
    client_b = TCPClient("127.0.0.1", port, timeout=3)
    client_a.connect()
    client_b.connect()
    try:
        registered_a = client_a.send(
            "REGISTER",
            {
                "full_name": "Candidate One",
                "email": "candidate.one@test.local",
                "password": "StrongPass1",
                "confirm_password": "StrongPass1",
            },
        )
        assert registered_a.success

        login_a = client_a.send(
            "LOGIN",
            {"email": "candidate.one@test.local", "password": "StrongPass1"},
        )
        assert login_a.success
        token_a = login_a.data["session_token"]
        assert login_a.data["user"]["role"] == "candidate"

        profile_a = client_a.send(
            "PROFILE_GET",
            {"session_token": token_a},
        )
        assert profile_a.success

        ping_b = client_b.send("PING")
        assert ping_b.success
        assert ping_b.data["message"] == "PONG"

        logout_a = client_a.send("LOGOUT", {"session_token": token_a})
        assert logout_a.success
    finally:
        client_a.disconnect()
        client_b.disconnect()


def test_two_role_end_to_end_position_application_and_interview(live_tcp_server):
    server, port = live_tcp_server
    from app.utils.helpers import hash_password

    conn = server._db_conn
    conn.execute(
        """
        INSERT INTO users(username,email,password,full_name,role,is_active,is_deleted)
        VALUES(?,?,?,?,'company',1,0)
        """,
        ("company_e2e", "company.e2e@test.local", hash_password("StrongPass1"), "E2E Company"),
    )
    conn.execute(
        """
        INSERT INTO users(username,email,password,full_name,role,is_active,is_deleted)
        VALUES(?,?,?,?,'expert',1,0)
        """,
        ("expert_e2e", "expert.e2e@test.local", hash_password("StrongPass1"), "E2E Expert"),
    )
    conn.commit()

    company = TCPClient("127.0.0.1", port, timeout=3)
    candidate = TCPClient("127.0.0.1", port, timeout=3)
    company.connect()
    candidate.connect()
    try:
        candidate_reg = candidate.send(
            "REGISTER",
            {
                "full_name": "Candidate E2E",
                "email": "candidate.e2e@test.local",
                "password": "StrongPass1",
                "confirm_password": "StrongPass1",
            },
        )
        assert candidate_reg.success
        candidate_login = candidate.send(
            "LOGIN",
            {"email": "candidate.e2e@test.local", "password": "StrongPass1"},
        )
        assert candidate_login.success
        candidate_token = candidate_login.data["session_token"]
        candidate_id = candidate_login.data["user"]["user_id"]

        company_login = company.send(
            "LOGIN",
            {"email": "company.e2e@test.local", "password": "StrongPass1"},
        )
        assert company_login.success
        company_token = company_login.data["session_token"]

        position = company.send(
            "POSITION_CREATE",
            {
                "session_token": company_token,
                "title": "Python Engineer",
                "description": "Backend role",
                "requirements": "Python",
                "location": "Hanoi",
                "status": "published",
            },
        )
        assert position.success
        position_id = position.data["position_id"]

        browse = candidate.send(
            "MARKETPLACE_BROWSE_JOBS",
            {"session_token": candidate_token, "search": "Python", "location": ""},
        )
        assert browse.success
        assert any(job["id"] == position_id for job in browse.data["jobs"])

        apply = candidate.send(
            "MARKETPLACE_APPLY",
            {
                "session_token": candidate_token,
                "job_id": position_id,
                "cover_letter": "Ready",
            },
        )
        assert apply.success

        applicants = company.send(
            "MARKETPLACE_APPLICANTS",
            {"session_token": company_token, "job_id": position_id},
        )
        assert applicants.success
        application_id = applicants.data["applications"][0]["id"]

        interview = company.send(
            "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW",
            {
                "session_token": company_token,
                "application_id": application_id,
                "title": "Technical interview",
                "scheduled_at": "2026-12-20 10:00",
                "duration_min": 60,
            },
        )
        assert interview.success

        candidate_interviews = candidate.send(
            "LIST_MY_INTERVIEWS",
            {"session_token": candidate_token},
        )
        assert candidate_interviews.success
        assert len(candidate_interviews.data["interviews"]) >= 1

        decision = company.send(
            "MARKETPLACE_DECIDE_AFTER_INTERVIEW",
            {
                "session_token": company_token,
                "application_id": application_id,
                "decision": "offer",
                "note": "Pass",
            },
        )
        assert decision.success
    finally:
        company.disconnect()
        candidate.disconnect()


def test_login_screen_button_transitions_after_real_login(live_tcp_server):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from client.views.login_screen import LoginScreen

    app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    server, port = live_tcp_server
    seed = TCPClient("127.0.0.1", port, timeout=3)
    seed.connect()
    registration = seed.send(
        "REGISTER",
        {
            "full_name": "Login UI Company",
            "email": "login.ui.company@test.local",
            "password": "StrongPass1",
            "confirm_password": "StrongPass1",
        },
    )
    seed.disconnect()
    assert registration.success

    screen = LoginScreen()
    form = screen._form_panel
    form._host_input.setText("127.0.0.1")
    form._port_input.setText(str(port))
    form._email_input.setText("login.ui.company@test.local")
    form._password_input.setText("StrongPass1")
    emitted = []
    form.login_success.connect(lambda user: emitted.append(user))
    form._login_btn.click()

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not emitted:
        app.processEvents()
        time.sleep(0.02)
    assert emitted
    assert emitted[0].role == "candidate"
    assert form._login_btn.isEnabled()
    assert form._login_btn.text() == "Đăng nhập"
    screen.close()
    from client.network.desktop_tcp_session import DesktopTcpSession
    DesktopTcpSession.instance().disconnect()


def test_login_screen_wrong_password_and_server_unavailable_reset_loading(live_tcp_server):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from client.views.login_screen import LoginScreen
    from client.network.desktop_tcp_session import DesktopTcpSession
    session = DesktopTcpSession.instance()
    previous_host, previous_port = session.host, session.port

    app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    server, port = live_tcp_server
    screen = LoginScreen()
    form = screen._form_panel
    form._host_input.setText("127.0.0.1")
    form._port_input.setText(str(port))
    form._email_input.setText("missing@test.local")
    form._password_input.setText("WrongPassword1")
    form._login_btn.click()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        app.processEvents()
        if form._login_btn.isEnabled() and form._login_btn.text() == "Đăng nhập":
            if form._msg_label.isVisible():
                break
        time.sleep(0.02)
    assert form._login_btn.isEnabled()
    assert "Email hoặc mật khẩu" in form._msg_label.text()

    form._host_input.setText("127.0.0.1")
    form._port_input.setText("59999")
    form._login_btn.click()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        app.processEvents()
        if form._login_btn.isEnabled() and form._login_btn.text() == "Đăng nhập":
            if form._msg_label.isVisible():
                break
        time.sleep(0.02)
    assert form._login_btn.isEnabled()
    assert "Server" in form._msg_label.text() or "máy chủ" in form._msg_label.text()
    screen.close()
    session.disconnect()
    session.configure(previous_host, previous_port)


def test_real_marketplace_screens_load_direct_invitations(live_tcp_server, monkeypatch):
    """A real TCP response must reach the UI as rows, not dictionary keys."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from app.integration.remote_adapters import (
        RemoteDirectInvitationAdapter, RemoteMarketplaceAdapter, RemoteSessionAdapter,
    )
    from app.utils.helpers import hash_password
    from client.views.marketplace_screen import MarketplaceScreen

    app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    server, port = live_tcp_server
    conn = server._db_conn
    conn.execute(
        """INSERT INTO users(username,email,password,full_name,role,is_active,is_deleted)
           VALUES(?,?,?,?,'company',1,0)""",
        ("market_ui_company", "market.ui.company@test.local", hash_password("StrongPass1"), "Marketplace UI Company"),
    )
    conn.commit()
    company = TCPClient("127.0.0.1", port, timeout=3)
    candidate = TCPClient("127.0.0.1", port, timeout=3)
    company.connect()
    candidate.connect()
    screens = []
    try:
        assert candidate.send("REGISTER", {
            "full_name": "Marketplace UI Candidate", "email": "market.ui.candidate@test.local",
            "password": "StrongPass1", "confirm_password": "StrongPass1",
        }).success
        candidate_login = candidate.send("LOGIN", {"email": "market.ui.candidate@test.local", "password": "StrongPass1"})
        company_login = company.send("LOGIN", {"email": "market.ui.company@test.local", "password": "StrongPass1"})
        assert candidate_login.success and company_login.success
        candidate_token = candidate_login.data["session_token"]
        company_token = company_login.data["session_token"]
        candidate_id = candidate_login.data["user"]["user_id"]
        position = company.send("POSITION_CREATE", {
            "session_token": company_token, "title": "Marketplace UI Java", "description": "Backend",
            "requirements": "Java", "location": "Da Nang", "status": "published",
        })
        assert position.success
        assert candidate.send("MARKETPLACE_SET_DISCOVERABLE", {"session_token": candidate_token, "visible": True}).success
        invitation = company.send("DIRECT_INVITE_SEND", {
            "session_token": company_token, "job_id": position.data["position_id"],
            "candidate_id": candidate_id, "message": "Welcome",
        })
        assert invitation.success, invitation.error
        applied = candidate.send("MARKETPLACE_APPLY", {"session_token": candidate_token, "job_id": position.data["position_id"], "cover_letter": "Ready"})
        assert applied.success, applied.error

        # Use actual TCP clients and tokens, not fabricated controller results.
        for role, client, token in (
            ("candidate", candidate, candidate_token), ("company", company, company_token),
        ):
            def transport(self, action, payload=None):
                response = client.send(action, {**(payload or {}), "session_token": token})
                return (response.data, None) if response.success else (None, response.error)

            monkeypatch.setattr(RemoteSessionAdapter, "_send", transport)
            screen = MarketplaceScreen(
                role, controller=RemoteMarketplaceAdapter(),
                invitation_controller=RemoteDirectInvitationAdapter(),
            )
            screens.append(screen)
            if role == "candidate":
                assert screen.received_table.rowCount() == 1
                assert screen.received_table.item(0, 1).text() == "Marketplace UI Java"
                assert screen.visibility.isChecked()
                assert not screen.apply_button.isEnabled()
                assert screen.apply_button.text() == "Đã ứng tuyển"
                assert screen.apps_table.rowCount() == 1
                assert screen.apps_table.item(0, 1).text() == "Marketplace UI Java"
            else:
                assert screen.sent_table.rowCount() == 1
                assert screen.positions.count() == 1
                assert screen.positions.currentText() == "Marketplace UI Java"
                assert screen.applicants_table.rowCount() == 1
                assert screen.applicants_table.item(0, 1).text() == "Marketplace UI Candidate"
                screen._load_positions()
                assert screen.applicants_table.rowCount() == 1
    finally:
        for screen in screens:
            screen.close()
            screen.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        candidate.disconnect()
        company.disconnect()
