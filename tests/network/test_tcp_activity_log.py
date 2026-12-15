"""Activity history is derived from authenticated TCP sessions, not client claims."""
import socket
import threading
import uuid
from unittest.mock import patch

from server.network.activity_log import ActivityLog
from server.network.session_manager import tcp_session_manager
from server.network.tcp_server import ClientHandler
from shared.network.protocol import build_request, recv_frame, send_frame


def test_tcp_activity_attribution_scope_and_redaction():
    activity = ActivityLog()
    admin_token = tcp_session_manager.create_session(901, "admin@test", "Admin", "admin")
    candidate_token = tcp_session_manager.create_session(902, "candidate@test", "Candidate", "candidate")
    other_token = tcp_session_manager.create_session(903, "other@test", "Other", "company")
    workers, clients = [], []

    def connect(port):
        client, server = socket.socketpair()
        client.settimeout(3)
        handler = ClientHandler(server, ("127.0.0.1", port), None, "127.0.0.1", 5055, activity)
        worker = threading.Thread(target=handler.run, daemon=True)
        worker.start()
        clients.append(client)
        workers.append(worker)
        return client

    def request(client, action, payload):
        rid = str(uuid.uuid4())
        send_frame(client, build_request(action, payload, rid))
        response = recv_frame(client)
        assert response["request_id"] == rid
        return response

    def fake_dispatch(action, payload, **kwargs):
        if action == "LOGIN":
            return {"session_token": candidate_token, "user": {"id": 902}}, None
        if action == "LOGOUT":
            tcp_session_manager.destroy_session(payload["session_token"])
            return {}, None
        return {"application_id": 9, "private": "secret-response"}, None

    try:
        with patch("server.network.tcp_server.dispatch", side_effect=fake_dispatch):
            a, b, c = connect(10001), connect(10002), connect(10003)
            request(a, "LOGIN", {"password": "secret-password", "email": "spoofed@test"})
            applied = request(a, "MARKETPLACE_APPLY", {"session_token": candidate_token,
                "job_id": 12, "role": "admin", "user_id": 901, "cover_letter": "secret-letter"})
            request(b, "POSITION_LIST", {"session_token": other_token})
            denied = request(c, "TCP_ACTIVITY_LIST", {"role": "admin"})
            assert not denied["success"]
            own = request(a, "TCP_ACTIVITY_LIST", {"session_token": candidate_token, "role": "admin"})["data"]
            assert own["scope"] == "own"
            assert {e["user_id"] for e in own["entries"]} == {902}
            all_data = request(c, "TCP_ACTIVITY_LIST", {"session_token": admin_token})["data"]
            assert all_data["scope"] == "all"
            assert all_data["active_connections"] == 3
            row = next(e for e in all_data["entries"] if e["request_id"] == applied["request_id"])
            assert row["account"] == "Candidate" and row["role"] == "candidate"
            assert row["object_ids"] == {"job_id": 12, "application_id": 9}
            assert row["peer"] == "127.0.0.1:10001"
            for private in (admin_token, candidate_token, other_token, "secret-password",
                            "secret-response", "secret-letter", "spoofed@test"):
                assert private not in repr(all_data)
            assert not any(e["action"] == "TCP_ACTIVITY_LIST" for e in all_data["entries"])
            request(a, "LOGOUT", {"session_token": candidate_token})
            # Same-connection barrier: prior response has been recorded before next request.
            request(a, "TCP_ACTIVITY_LIST", {})
            all_data = request(c, "TCP_ACTIVITY_LIST", {"session_token": admin_token})["data"]
            assert all_data["entries"][0]["action"] == "LOGOUT"
            assert all_data["entries"][0]["user_id"] == 902
    finally:
        for client in clients:
            client.close()
        for worker in workers:
            worker.join(3)
        for token in (admin_token, candidate_token, other_token):
            tcp_session_manager.destroy_session(token)


def test_bounded_snapshot_and_no_mutable_history():
    history = ActivityLog()
    token = tcp_session_manager.create_session(904, "test@test", "Test", "admin")
    try:
        actor = tcp_session_manager.get_session(token)
        for i in range(510):
            history.record("peer", "PING", str(i), actor, {"session_token": token}, {}, True, 1)
        data, error = history.snapshot(actor)
        assert error is None and len(data["entries"]) == 500
        assert data["entries"][0]["request_id"] == "509"
        data["entries"][0]["payload"]["session_token"] = "changed"
        assert history.snapshot(actor)[0]["entries"][0]["payload"]["session_token"] == "***"
    finally:
        tcp_session_manager.destroy_session(token)
