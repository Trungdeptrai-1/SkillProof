"""
tests.network.test_tcp_client
==============================
Kiểm thử đơn vị và tích hợp cho client.network.tcp_client.TCPClient.

Bao phủ:
  - connect() thất bại khi server chưa chạy
  - connect() idempotent (gọi 2 lần không lỗi)
  - disconnect() idempotent (gọi 2 lần không lỗi)
  - send() khi chưa kết nối → NotConnectedError
  - request_id mismatch → RequestIdMismatchError
  - ClientResponse.from_frame() — các trường được ánh xạ đúng
  - context manager (__enter__ / __exit__)
"""

from __future__ import annotations

import json
import socket
import struct
import threading
from typing import Any

import pytest

from client.network.tcp_client import (
    ClientResponse,
    NotConnectedError,
    RequestIdMismatchError,
    TCPClient,
    TCPClientError,
)
from shared.network.protocol import build_response, recv_frame, send_frame


# ── Helpers ────────────────────────────────────────────────────────────────

def _start_echo_server(
    response_factory,
) -> tuple[str, int, threading.Event]:
    """
    Khởi động mini TCP server trong thread.

    response_factory(request: dict) -> dict
        Nhận request frame, trả response frame để gửi về client.
    """
    stop_event = threading.Event()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    srv.settimeout(2.0)
    host, port = srv.getsockname()

    def _serve():
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except (TimeoutError, OSError):
                continue
            try:
                conn.settimeout(2.0)
                request = recv_frame(conn)
                response = response_factory(request)
                send_frame(conn, response)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
        srv.close()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    return host, port, stop_event


def _pong_factory(request: dict) -> dict:
    """Phản hồi mọi request bằng PONG."""
    return build_response(request.get("request_id", ""), {"message": "PONG"})


def _mismatch_factory(request: dict) -> dict:
    """Trả response với request_id khác (giả lập lỗi)."""
    return build_response("WRONG-ID-999", {"message": "PONG"})


# ═══════════════════════════════════════════════════════════════════════════
# ClientResponse
# ═══════════════════════════════════════════════════════════════════════════

class TestClientResponse:
    def test_from_frame_success(self):
        frame = {
            "request_id": "req-1",
            "success": True,
            "data": {"message": "PONG"},
            "error": None,
        }
        resp = ClientResponse.from_frame(frame)
        assert resp.request_id == "req-1"
        assert resp.success is True
        assert resp.data["message"] == "PONG"
        assert resp.error is None

    def test_from_frame_error(self):
        frame = {
            "request_id": "req-2",
            "success": False,
            "data": {},
            "error": "Something went wrong",
        }
        resp = ClientResponse.from_frame(frame)
        assert resp.success is False
        assert resp.error == "Something went wrong"

    def test_from_frame_missing_fields_defaults(self):
        """Thiếu trường không được ném ngoại lệ — dùng giá trị mặc định."""
        resp = ClientResponse.from_frame({})
        assert resp.request_id == ""
        assert resp.success is False
        assert resp.data == {}
        assert resp.error is None


# ═══════════════════════════════════════════════════════════════════════════
# TCPClient — kết nối
# ═══════════════════════════════════════════════════════════════════════════

class TestTCPClientConnect:
    def test_connect_refused_raises_tcpclienterror(self):
        """Port không có server → TCPClientError."""
        # Dùng port không có gì lắng nghe
        client = TCPClient("127.0.0.1", 19999, timeout=1.0)
        with pytest.raises(TCPClientError):
            client.connect()

    def test_connect_idempotent(self):
        """Gọi connect() 2 lần không gây lỗi."""
        host, port, stop = _start_echo_server(_pong_factory)
        try:
            client = TCPClient(host, port, timeout=2.0)
            client.connect()
            client.connect()   # lần 2 — không lỗi
            assert client.is_connected
        finally:
            client.disconnect()
            stop.set()

    def test_is_connected_false_before_connect(self):
        client = TCPClient("127.0.0.1", 5055)
        assert not client.is_connected

    def test_is_connected_true_after_connect(self):
        host, port, stop = _start_echo_server(_pong_factory)
        try:
            client = TCPClient(host, port, timeout=2.0)
            client.connect()
            assert client.is_connected
        finally:
            client.disconnect()
            stop.set()

    def test_disconnect_idempotent(self):
        host, port, stop = _start_echo_server(_pong_factory)
        try:
            client = TCPClient(host, port, timeout=2.0)
            client.connect()
            client.disconnect()
            client.disconnect()   # lần 2 — không lỗi
            assert not client.is_connected
        finally:
            stop.set()


# ═══════════════════════════════════════════════════════════════════════════
# TCPClient — send
# ═══════════════════════════════════════════════════════════════════════════

class TestTCPClientSend:
    def test_send_without_connect_raises(self):
        client = TCPClient("127.0.0.1", 5055)
        with pytest.raises(NotConnectedError):
            client.send("PING")

    def test_send_ping_returns_pong(self):
        host, port, stop = _start_echo_server(_pong_factory)
        try:
            with TCPClient(host, port, timeout=2.0) as client:
                resp = client.ping()
            assert resp.success is True
            assert resp.data["message"] == "PONG"
        finally:
            stop.set()

    def test_send_checks_request_id(self):
        """Server trả request_id sai → RequestIdMismatchError."""
        host, port, stop = _start_echo_server(_mismatch_factory)
        try:
            client = TCPClient(host, port, timeout=2.0)
            client.connect()
            with pytest.raises(RequestIdMismatchError) as exc_info:
                client.ping()
            assert exc_info.value.received == "WRONG-ID-999"
        finally:
            client.disconnect()
            stop.set()

    def test_context_manager(self):
        host, port, stop = _start_echo_server(_pong_factory)
        try:
            with TCPClient(host, port, timeout=2.0) as client:
                assert client.is_connected
                resp = client.send("PING")
                assert resp.success
            assert not client.is_connected
        finally:
            stop.set()

    def test_server_error_response(self):
        """Server trả success=False — không ném exception, trả ClientResponse."""
        def _error_factory(request):
            return {
                "request_id": request.get("request_id", ""),
                "success": False,
                "data": {},
                "error": "action không xác định",
            }

        host, port, stop = _start_echo_server(_error_factory)
        try:
            with TCPClient(host, port, timeout=2.0) as client:
                resp = client.send("BAD_ACTION")
            assert resp.success is False
            assert resp.error is not None
        finally:
            stop.set()

    def test_server_closes_connection(self):
        """Server đóng kết nối ngay → TCPClientError."""
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        host, port = srv.getsockname()

        def _close_immediately():
            try:
                conn, _ = srv.accept()
                conn.close()
            except OSError:
                pass
            finally:
                srv.close()

        t = threading.Thread(target=_close_immediately, daemon=True)
        t.start()

        client = TCPClient(host, port, timeout=2.0)
        client.connect()
        with pytest.raises(TCPClientError):
            client.send("PING")
        t.join(timeout=2)

    def test_no_sqlite_in_client(self):
        """Kiểm tra client không import sqlite3 cho nghiệp vụ network."""
        import client.network.tcp_client as mod
        with open(mod.__file__, encoding="utf-8") as f:
            src = f.read()
        # tcp_client không được tự mở DB
        assert "sqlite3.connect" not in src, \
            "tcp_client.py không được gọi sqlite3.connect() trực tiếp"
