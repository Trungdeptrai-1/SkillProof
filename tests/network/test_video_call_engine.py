"""
tests.network.test_video_call_engine
======================================
Unit tests cho video_call.py engine (không cần camera/mic hardware).

Bao phủ:
  - _send_packet / _unpack_packet: format, max size, malformed
  - _AudioInputDevice: accumulate, emit chunks, flush
  - _UdpReceiver: packet parsing, stop cleanup
  - VideoCallEngine: init, set_peer, toggle_camera/mic, stop cleanup
  - UDP loopback: send + recv trên localhost (không cần peer)
"""

from __future__ import annotations

import os
import socket
import struct
import sys
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest

from client.video.video_call import (
    AUDIO_CHUNK_BYTES,
    HEADER_FMT,
    HEADER_SIZE,
    VIDEO_MAX_PACKET,
    _AudioInputDevice,
    _UdpReceiver,
    _send_packet,
    _unpack_packet,
)


# ══════════════════════════════════════════════════════════════════════════════
# _send_packet / _unpack_packet
# ══════════════════════════════════════════════════════════════════════════════

class TestPacketFormat:
    def test_round_trip_small(self):
        """pack → send → recv → unpack gives back original bytes."""
        payload = b"Hello SkillProof"
        sock_send = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock_recv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock_recv.bind(("127.0.0.1", 0))
        port = sock_recv.getsockname()[1]
        sock_recv.settimeout(1.0)
        try:
            _send_packet(sock_send, ("127.0.0.1", port), payload)
            data, _ = sock_recv.recvfrom(4096)
            result = _unpack_packet(data)
            assert result == payload
        finally:
            sock_send.close()
            sock_recv.close()

    def test_unpack_correct_length(self):
        payload = b"x" * 100
        packet  = struct.pack(HEADER_FMT, len(payload)) + payload
        assert _unpack_packet(packet) == payload

    def test_unpack_wrong_length_returns_none(self):
        """Header says 100 but payload is 50 → malformed."""
        packet = struct.pack(HEADER_FMT, 100) + b"x" * 50
        assert _unpack_packet(packet) is None

    def test_unpack_zero_length_returns_none(self):
        packet = struct.pack(HEADER_FMT, 0)
        assert _unpack_packet(packet) is None

    def test_unpack_too_short_returns_none(self):
        assert _unpack_packet(b"\x00\x01") is None

    def test_send_too_large_silently_dropped(self):
        """Payload > VIDEO_MAX_PACKET: _send_packet does nothing, no exception."""
        big = b"x" * (VIDEO_MAX_PACKET + 1)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            _send_packet(sock, ("127.0.0.1", 9999), big)  # should not raise
        finally:
            sock.close()

    def test_send_empty_payload_silently_dropped(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            _send_packet(sock, ("127.0.0.1", 9999), b"")  # should not raise
        finally:
            sock.close()

    def test_round_trip_max_audio(self):
        """Round-trip với audio chunk kích thước chuẩn."""
        payload = bytes(range(256)) * (AUDIO_CHUNK_BYTES // 256) + \
                  bytes(range(AUDIO_CHUNK_BYTES % 256))
        sock_send = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock_recv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock_recv.bind(("127.0.0.1", 0))
        port = sock_recv.getsockname()[1]
        sock_recv.settimeout(1.0)
        try:
            _send_packet(sock_send, ("127.0.0.1", port), payload)
            data, _ = sock_recv.recvfrom(4096)
            assert _unpack_packet(data) == payload
        finally:
            sock_send.close()
            sock_recv.close()


# ══════════════════════════════════════════════════════════════════════════════
# _AudioInputDevice
# ══════════════════════════════════════════════════════════════════════════════

class TestAudioInputDevice:
    def test_accumulates_until_chunk_size(self):
        """Partial writes accumulate; emit when >= AUDIO_CHUNK_BYTES."""
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(
            ["-platform", "offscreen"]
        )

        chunks_received = []
        dev = _AudioInputDevice()
        dev.chunk_ready.connect(lambda c: chunks_received.append(c))

        # Write less than a chunk
        half = AUDIO_CHUNK_BYTES // 2
        dev.writeData(bytes(half))
        assert len(chunks_received) == 0

        # Write the rest → 1 chunk emitted
        dev.writeData(bytes(half))
        app.processEvents()
        assert len(chunks_received) == 1
        assert len(chunks_received[0]) == AUDIO_CHUNK_BYTES

    def test_multiple_chunks_in_one_write(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(
            ["-platform", "offscreen"]
        )

        chunks_received = []
        dev = _AudioInputDevice()
        dev.chunk_ready.connect(lambda c: chunks_received.append(c))

        # Write 3× chunk size
        dev.writeData(bytes(AUDIO_CHUNK_BYTES * 3))
        app.processEvents()
        assert len(chunks_received) == 3

    def test_returns_write_length(self):
        dev = _AudioInputDevice()
        data = bytes(100)
        result = dev.writeData(data)
        assert result == 100

    def test_read_data_returns_empty(self):
        dev = _AudioInputDevice()
        assert dev.readData(1024) == b""


# ══════════════════════════════════════════════════════════════════════════════
# _UdpReceiver (loopback, no hardware)
# ══════════════════════════════════════════════════════════════════════════════

class TestUdpReceiver:
    def test_receives_valid_packet(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(
            ["-platform", "offscreen"]
        )

        # Bind a free port
        recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        recv_sock.bind(("127.0.0.1", 0))
        port = recv_sock.getsockname()[1]
        recv_sock.close()

        received = []
        receiver = _UdpReceiver(port, "test")
        receiver.packet_received.connect(lambda p: received.append(p))

        t = threading.Thread(target=receiver.start_recv, daemon=True)
        t.start()
        time.sleep(0.2)   # let it bind

        # Send a valid packet
        payload = b"test_payload_123"
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        _send_packet(s, ("127.0.0.1", port), payload)
        s.close()

        time.sleep(0.3)
        app.processEvents()
        receiver.stop()
        t.join(timeout=2)

        assert len(received) == 1
        assert received[0] == payload

    def test_malformed_packet_ignored(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(
            ["-platform", "offscreen"]
        )

        recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        recv_sock.bind(("127.0.0.1", 0))
        port = recv_sock.getsockname()[1]
        recv_sock.close()

        received = []
        receiver = _UdpReceiver(port, "test_bad")
        receiver.packet_received.connect(lambda p: received.append(p))

        t = threading.Thread(target=receiver.start_recv, daemon=True)
        t.start()
        time.sleep(0.2)

        # Send malformed packet (bad length header)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(struct.pack(HEADER_FMT, 9999) + b"short", ("127.0.0.1", port))
        s.close()

        time.sleep(0.3)
        app.processEvents()
        receiver.stop()
        t.join(timeout=2)

        assert len(received) == 0, "Malformed packet should be ignored"

    def test_stop_cleans_up(self):
        """stop() should not raise and recv loop should terminate."""
        recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        recv_sock.bind(("127.0.0.1", 0))
        port = recv_sock.getsockname()[1]
        recv_sock.close()

        receiver = _UdpReceiver(port, "test_stop")
        t = threading.Thread(target=receiver.start_recv, daemon=True)
        t.start()
        time.sleep(0.2)
        receiver.stop()
        t.join(timeout=3)
        assert not t.is_alive(), "Recv loop did not stop within 3s"


# ══════════════════════════════════════════════════════════════════════════════
# VideoCallEngine — no hardware (no camera/mic)
# ══════════════════════════════════════════════════════════════════════════════

class TestVideoCallEngine:
    def test_init_does_not_start(self):
        from client.video.video_call import VideoCallEngine
        engine = VideoCallEngine(video_port=17001, audio_port=17002)
        assert not engine.is_running

    def test_set_peer_before_start(self):
        from client.video.video_call import VideoCallEngine
        engine = VideoCallEngine(video_port=17003, audio_port=17004)
        engine.set_peer("192.168.1.100", 7001, 7002)
        assert engine._peer_host  == "192.168.1.100"
        assert engine._peer_video == 7001
        assert engine._peer_audio == 7002

    def test_toggle_mic_does_not_crash(self):
        from client.video.video_call import VideoCallEngine
        engine = VideoCallEngine(video_port=17005, audio_port=17006)
        engine.toggle_mic(True)
        assert engine._mic_muted is True
        engine.toggle_mic(False)
        assert engine._mic_muted is False

    def test_toggle_camera_does_not_crash_when_none(self):
        from client.video.video_call import VideoCallEngine
        engine = VideoCallEngine(video_port=17007, audio_port=17008)
        # _camera is None, should not crash
        engine.toggle_camera(True)
        engine.toggle_camera(False)

    def test_native_microphone_read_device_avoids_virtual_write_data(self, monkeypatch):
        from client.video import video_call as module

        class SignalStub:
            def __init__(self):
                self.callback = None

            def connect(self, callback):
                self.callback = callback

            def disconnect(self, callback):
                assert self.callback == callback
                self.callback = None

        class NativeDevice:
            def __init__(self):
                self.readyRead = SignalStub()
                self.pending = b""

            def readAll(self):
                data, self.pending = self.pending, b""
                return data

        device = NativeDevice()
        started, stopped, packets = [], [], []

        class Source:
            def __init__(self, *args):
                pass

            def start(self, *args):
                assert args == ()  # native read mode, not Python QIODevice
                started.append(True)
                return device

            def stop(self):
                assert device.readyRead.callback is None
                stopped.append(True)

            def deleteLater(self):
                pass

        class Mic:
            def description(self):
                return "Test mic"

        class Devices:
            @staticmethod
            def audioInputs():
                return [Mic()]

        monkeypatch.setattr(module, "QMediaDevices", Devices)
        monkeypatch.setattr(module, "QAudioSource", Source)
        monkeypatch.setattr(module, "_send_packet", lambda sock, addr, payload: packets.append(payload))

        engine = module.VideoCallEngine(17011, 17012)
        engine._running = True
        engine._audio_send_sock = object()
        engine.set_peer("127.0.0.1", 17013, 17014)
        engine._start_audio_input()
        assert started == [True]
        assert engine.has_microphone
        device.pending = b"a" * (AUDIO_CHUNK_BYTES // 2)
        device.readyRead.callback()
        assert packets == []
        device.pending = b"b" * (AUDIO_CHUNK_BYTES // 2)
        device.readyRead.callback()
        assert packets == [b"a" * (AUDIO_CHUNK_BYTES // 2) + b"b" * (AUDIO_CHUNK_BYTES // 2)]
        engine._stop_audio_input()
        assert stopped == [True]
        assert not engine.has_microphone

    def test_pcm_accumulator_accepts_explicit_length(self):
        dev = _AudioInputDevice()
        received = []
        dev.chunk_ready.connect(received.append)
        payload = b"x" * AUDIO_CHUNK_BYTES + b"extra"
        assert dev.writeData(payload, AUDIO_CHUNK_BYTES) == AUDIO_CHUNK_BYTES
        assert received == [b"x" * AUDIO_CHUNK_BYTES]

    def test_stop_before_start_does_not_crash(self):
        from client.video.video_call import VideoCallEngine
        engine = VideoCallEngine(video_port=17009, audio_port=17010)
        engine.stop()   # should be a no-op

    def test_start_creates_send_sockets(self):
        """start() creates UDP send sockets even without camera.
        SKIP in subprocess/headless: requires Qt display/GPU for QCamera init."""
        pytest.skip(
            "Qt Multimedia requires GPU/display driver — "
            "run directly on Windows: py -3.13 -m pytest tests/network/test_video_call_engine.py::TestVideoCallEngine::test_start_creates_send_sockets"
        )

    def test_double_start_idempotent(self):
        pytest.skip("Qt Multimedia requires GPU/display driver — test manually")

    def test_send_send_sockets_closed_after_stop(self):
        pytest.skip("Qt Multimedia requires GPU/display driver — test manually")


# ══════════════════════════════════════════════════════════════════════════════
# Security: peer authentication notes
# ══════════════════════════════════════════════════════════════════════════════

class TestSecurityNotes:
    """
    UDP P2P không có per-packet authentication bởi vì:
    1. UDP là connectionless — không có handshake
    2. Trên LAN demo (closed network), nguy cơ spoofing rất thấp
    3. Authentication thực sự nằm ở TCP signaling (JOIN_CALL yêu cầu token)

    Nếu cần production-grade security:
    - Thêm HMAC-SHA256 header trên mỗi packet (cần shared secret từ signaling)
    - Hoặc dùng DTLS (Datagram TLS) — không có thêm deps nếu dùng ssl module
    
    Test này chỉ xác nhận spoofed packets không crash engine.
    """

    def test_spoofed_video_packet_does_not_crash(self):
        """Gửi JPEG giả từ IP không phải peer — engine phải không crash.
        SKIP in subprocess/headless: requires Qt Multimedia GPU driver."""
        pytest.skip("Requires Qt Multimedia GPU driver — test manually on Windows")


def test_group_audio_fanout_and_mixing_without_hardware(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from client.video.video_call import VideoCallEngine
    app = QApplication.instance() or QApplication(["-platform", "offscreen"])
    receivers = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
    engine = VideoCallEngine(7001, 7002)
    engine._running = True
    engine._audio_send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for sock in receivers:
            sock.bind(("127.0.0.1", 0))
            sock.settimeout(1)
        engine.set_peers([
            {"host": "127.0.0.1", "video_port": port,
             "audio_port": sock.getsockname()[1]}
            for port, sock in zip((7003, 7005), receivers)
        ])
        chunk = struct.pack("<h", 1000) * (AUDIO_CHUNK_BYTES // 2)
        engine._on_audio_chunk(chunk)
        for sock in receivers:
            packet, _ = sock.recvfrom(4096)
            assert engine._untag(_unpack_packet(packet)) == (7001, chunk)
        mixed = []
        monkeypatch.setattr(engine, "_play_pcm", mixed.append)
        for port in (7003, 7005):
            engine._on_remote_audio(b"SPM1" + struct.pack("!I", port) + chunk)
        engine._mix_audio()
        assert mixed == [struct.pack("<h", 2000) * (AUDIO_CHUNK_BYTES // 2)]
        engine.set_peers([])
        assert not engine._group_audio
    finally:
        engine.stop()
        for sock in receivers:
            sock.close()

