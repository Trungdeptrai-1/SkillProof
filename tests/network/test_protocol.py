"""
tests.network.test_protocol
============================
Kiểm thử đơn vị cho shared.network.protocol.

Bao phủ:
  - Gói JSON bình thường (send + recv một lần)
  - Header bị chia nhỏ thành nhiều lần recv (socketpair + giả lập)
  - Body nhận thành nhiều phần
  - Nhiều gói liên tiếp trên cùng kết nối
  - Gói rỗng (body 0 byte) → lỗi
  - JSON lỗi / không phải dict
  - Gói vượt giới hạn kích thước (FrameTooLargeError)
  - Client đóng kết nối giữa chừng (ConnectionClosedError)
  - Timeout trên socket (TimeoutError được truyền qua)
  - build_request / build_response / build_error_response
"""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
from io import BytesIO
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from shared.network.protocol import (
    MAX_FRAME_BYTES,
    ConnectionClosedError,
    FrameError,
    FrameTooLargeError,
    build_error_response,
    build_request,
    build_response,
    recv_exact,
    recv_frame,
    send_frame,
)

# ── Helpers ────────────────────────────────────────────────────────────────

def _make_raw_frame(payload: dict[str, Any]) -> bytes:
    """Tạo frame bytes thô (header + body) từ dict."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header = struct.pack("!I", len(body))
    return header + body


def _socketpair_loopback() -> tuple[socket.socket, socket.socket]:
    """Trả về cặp socket AF_INET loopback kết nối nhau."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.connect(("127.0.0.1", port))

    server_conn, _ = srv.accept()
    srv.close()
    return client, server_conn


# ═══════════════════════════════════════════════════════════════════════════
# recv_exact
# ═══════════════════════════════════════════════════════════════════════════

class TestRecvExact:
    def test_zero_bytes_returns_empty(self):
        sock = MagicMock()
        result = recv_exact(sock, 0)
        assert result == b""
        sock.recv_into.assert_not_called()

    def test_reads_in_one_chunk(self):
        """recv_into trả đủ dữ liệu trong một lần."""
        data = b"hello"
        sock = MagicMock()
        def _recv_into(view, n):
            view[:len(data)] = data
            return len(data)
        sock.recv_into.side_effect = _recv_into
        assert recv_exact(sock, len(data)) == data

    def test_reads_in_multiple_chunks(self):
        """recv_into trả từng byte một — phải ghép đủ."""
        data = b"ABCDE"
        chunks = [bytes([b]) for b in data]
        idx = [0]

        def _recv_into(view, n):
            chunk = chunks[idx[0]]
            idx[0] += 1
            view[:1] = chunk
            return 1

        sock = MagicMock()
        sock.recv_into.side_effect = _recv_into
        assert recv_exact(sock, len(data)) == data
        assert sock.recv_into.call_count == len(data)

    def test_eof_raises_connection_closed(self):
        """recv_into trả 0 → ConnectionClosedError."""
        sock = MagicMock()
        sock.recv_into.return_value = 0
        with pytest.raises(ConnectionClosedError):
            recv_exact(sock, 10)


# ═══════════════════════════════════════════════════════════════════════════
# send_frame + recv_frame — qua socketpair thật
# ═══════════════════════════════════════════════════════════════════════════

class TestSendRecvFrame:
    def setup_method(self):
        self.client, self.server = _socketpair_loopback()

    def teardown_method(self):
        for s in (self.client, self.server):
            try:
                s.close()
            except OSError:
                pass

    def test_normal_roundtrip(self):
        payload = {"key": "value", "num": 42}
        send_frame(self.client, payload)
        result = recv_frame(self.server)
        assert result == payload

    def test_unicode_payload(self):
        payload = {"msg": "xin chào thế giới 🌍"}
        send_frame(self.client, payload)
        result = recv_frame(self.server)
        assert result["msg"] == "xin chào thế giới 🌍"

    def test_multiple_frames_same_connection(self):
        """Nhiều gói liên tiếp trên cùng kết nối."""
        frames = [{"n": i, "data": f"frame_{i}"} for i in range(5)]
        for f in frames:
            send_frame(self.client, f)
        for expected in frames:
            received = recv_frame(self.server)
            assert received == expected

    def test_fragmented_recv(self):
        """Body gửi từng byte một vẫn được ghép đúng."""
        payload = {"fragmented": True, "value": "test123"}
        raw = _make_raw_frame(payload)

        # Gửi từng byte qua thread
        def _send_slowly():
            for b in raw:
                self.client.send(bytes([b]))
                time.sleep(0.001)
            # đóng để server biết không còn data
        t = threading.Thread(target=_send_slowly)
        t.start()
        result = recv_frame(self.server)
        t.join()
        assert result == payload

    def test_send_too_large_raises(self):
        """Payload > MAX_FRAME_BYTES → FrameTooLargeError."""
        big = {"data": "x" * (MAX_FRAME_BYTES + 1)}
        with pytest.raises(FrameTooLargeError):
            send_frame(self.client, big)

    def test_recv_too_large_declared_in_header(self):
        """Header khai báo kích thước > MAX_FRAME_BYTES → FrameTooLargeError."""
        # Gửi header giả: kích thước = MAX + 1
        fake_header = struct.pack("!I", MAX_FRAME_BYTES + 1)
        self.client.sendall(fake_header)
        with pytest.raises(FrameTooLargeError) as exc_info:
            recv_frame(self.server)
        assert exc_info.value.declared_size == MAX_FRAME_BYTES + 1

    def test_recv_empty_body_raises(self):
        """Header = 0 byte → FrameError (body rỗng không hợp lệ)."""
        fake_header = struct.pack("!I", 0)
        self.client.sendall(fake_header)
        with pytest.raises(FrameError):
            recv_frame(self.server)

    def test_recv_invalid_json(self):
        """Body không phải JSON hợp lệ → FrameError."""
        bad_body = b"not json at all!!!"
        header = struct.pack("!I", len(bad_body))
        self.client.sendall(header + bad_body)
        with pytest.raises(FrameError):
            recv_frame(self.server)

    def test_recv_json_not_dict(self):
        """Body là JSON list → FrameError (phải là dict)."""
        body = json.dumps([1, 2, 3]).encode("utf-8")
        header = struct.pack("!I", len(body))
        self.client.sendall(header + body)
        with pytest.raises(FrameError):
            recv_frame(self.server)

    def test_client_closes_mid_header(self):
        """Client đóng kết nối khi server đang đọc header → ConnectionClosedError."""
        self.client.sendall(b"\x00\x00")   # chỉ 2 byte của header 4 byte
        self.client.close()
        with pytest.raises(ConnectionClosedError):
            recv_frame(self.server)

    def test_client_closes_mid_body(self):
        """Client đóng kết nối khi server đang đọc body → ConnectionClosedError."""
        body = b'{"incomplete": true}'
        header = struct.pack("!I", len(body) + 100)  # khai báo nhiều hơn thực tế
        self.client.sendall(header + body)
        self.client.close()
        with pytest.raises(ConnectionClosedError):
            recv_frame(self.server)

    def test_timeout_propagates(self):
        """Timeout từ socket truyền thẳng qua recv_exact."""
        self.server.settimeout(0.05)
        # Không gửi gì → timeout khi đọc header
        with pytest.raises((TimeoutError, OSError)):
            recv_frame(self.server)


# ═══════════════════════════════════════════════════════════════════════════
# build_* helpers
# ═══════════════════════════════════════════════════════════════════════════

class TestBuildHelpers:
    def test_build_request_structure(self):
        req = build_request("PING")
        assert req["action"] == "PING"
        assert req["payload"] == {}
        assert isinstance(req["request_id"], str)
        assert len(req["request_id"]) > 0

    def test_build_request_custom_id(self):
        req = build_request("PING", request_id="my-id-123")
        assert req["request_id"] == "my-id-123"

    def test_build_request_with_payload(self):
        req = build_request("LIST_JOBS", {"filter": "published"})
        assert req["payload"]["filter"] == "published"

    def test_build_response_structure(self):
        resp = build_response("req-1", {"message": "PONG"})
        assert resp["request_id"] == "req-1"
        assert resp["success"] is True
        assert resp["data"]["message"] == "PONG"
        assert resp["error"] is None

    def test_build_error_response_structure(self):
        resp = build_error_response("req-2", "Something went wrong")
        assert resp["request_id"] == "req-2"
        assert resp["success"] is False
        assert resp["error"] == "Something went wrong"
        assert resp["data"] == {}

    def test_build_response_empty_data(self):
        resp = build_response("req-3")
        assert resp["data"] == {}

    def test_unique_request_ids(self):
        ids = {build_request("PING")["request_id"] for _ in range(100)}
        assert len(ids) == 100  # tất cả khác nhau


# ═══════════════════════════════════════════════════════════════════════════
# No HTTP / pickle check
# ═══════════════════════════════════════════════════════════════════════════

class TestNoForbiddenDeps:
    def test_protocol_does_not_import_http(self):
        import sys
        import importlib
        # Reload để kiểm tra import sạch
        import shared.network.protocol as proto
        source = proto.__file__
        with open(source, encoding="utf-8") as f:
            src = f.read()
        for forbidden in ("import flask", "import fastapi", "import http.server",
                          "import pickle", "import requests"):
            assert forbidden not in src, f"Tìm thấy {forbidden!r} trong protocol.py"
