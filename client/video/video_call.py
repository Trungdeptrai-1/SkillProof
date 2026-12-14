"""
client.video.video_call
========================
UDP P2P video/audio engine cho SkillProof Video Call.

Kiến trúc:
  Video capture:
    QCamera → QMediaCaptureSession → QVideoSink
      → _on_video_frame() → scale to 640×360 → JPEG(q=50)
      → struct.pack("!I", len) + jpeg_bytes → UDP sendto peer

  Video display:
    UDP recvfrom → struct.unpack header → jpeg_bytes
      → QImage.loadFromData → emit remote_frame_ready(QImage)

  Audio capture (PySide6/Qt6):
    QAudioSource(device, format) → start() → QIODevice
      → QIODevice.readyRead → readAll() → PCM bytes
      → accumulate → 20ms chunks (640 bytes @ 16kHz s16le mono)
      → struct.pack("!I", len) + pcm → UDP sendto peer

  Audio playback:
    UDP recvfrom → struct.unpack header → pcm_bytes
      → QAudioSink (non-pull mode: sink.start() returns QIODevice)
      → write(pcm_bytes) → speaker output

UDP packet format:
    [4 bytes big-endian uint32 = payload length][payload]
    Max video packet: 128 KB (single JPEG frame, UDP fragment if needed)
    Max audio packet: 4 KB (20ms PCM chunk)

Giới hạn:
    - UDP: không đảm bảo thứ tự, có thể mất gói → chấp nhận được cho LAN demo
    - Không có jitter buffer → audio có thể ngắt ngắn khi mạng congested
    - JPEG q=50 → ~15–50 KB/frame → ~225–750 KB/s @ 15fps (OK trên LAN)
"""

from __future__ import annotations

import logging
from collections import deque
import socket
import struct
import threading
import time
from typing import Any

from PySide6.QtCore import (
    QByteArray, QBuffer, QIODevice, QObject, QThread, QTimer, Signal, Slot,
)
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import (
    QAudioFormat,
    QAudioSink,
    QAudioSource,
    QCamera,
    QMediaCaptureSession,
    QMediaDevices,
    QVideoSink,
    QVideoFrame,
)

logger = logging.getLogger(__name__)

# ── Cấu hình ─────────────────────────────────────────────────────────────────
VIDEO_MAX_PACKET  = 128 * 1024   # 128 KB max per JPEG — single UDP datagram
AUDIO_MAX_PACKET  = 4  * 1024   # 4 KB max per audio chunk
VIDEO_FRAME_W     = 640
VIDEO_FRAME_H     = 360
FRAME_RATE_FPS    = 15
AUDIO_SAMPLE_RATE = 16000        # Hz
AUDIO_CHANNELS    = 1
AUDIO_BITS        = 16           # s16le
AUDIO_CHUNK_MS    = 20           # ms per chunk
AUDIO_CHUNK_BYTES = int(
    AUDIO_SAMPLE_RATE * AUDIO_CHANNELS * (AUDIO_BITS // 8) * AUDIO_CHUNK_MS / 1000
)  # = 640 bytes
JPEG_QUALITY      = 50
RECV_TIMEOUT_SEC  = 0.2
HEADER_FMT        = "!I"
HEADER_SIZE       = struct.calcsize(HEADER_FMT)   # 4 bytes


# ── UDP helpers ───────────────────────────────────────────────────────────────

def _send_packet(sock: socket.socket, addr: tuple[str, int], payload: bytes) -> None:
    """Gửi [4-byte length][payload] qua UDP. Fire-and-forget, không throw."""
    if not payload or len(payload) > max(VIDEO_MAX_PACKET, AUDIO_MAX_PACKET):
        return
    try:
        packet = struct.pack(HEADER_FMT, len(payload)) + payload
        sock.sendto(packet, addr)
    except OSError:
        pass


def _unpack_packet(data: bytes) -> bytes | None:
    """Giải mã [4-byte length][payload] từ một UDP datagram.
    Trả None nếu malformed."""
    if len(data) < HEADER_SIZE:
        return None
    (length,) = struct.unpack_from(HEADER_FMT, data, 0)
    if length == 0 or length != len(data) - HEADER_SIZE:
        return None
    return data[HEADER_SIZE:]


# ── UDP receiver (runs in its own QThread) ────────────────────────────────────

class _UdpReceiver(QObject):
    """Recv loop cho một UDP port. Chạy trong QThread riêng."""

    packet_received = Signal(bytes)   # raw payload (JPEG or PCM)
    error_occurred  = Signal(str)

    def __init__(self, local_port: int, label: str = "udp",
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._port  = local_port
        self._label = label
        self._stop  = threading.Event()
        self._sock: socket.socket | None = None

    @Slot()
    def start_recv(self) -> None:
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            # Increase recv buffer for video
            self._sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024 * 1024
            )
            self._sock.bind(("0.0.0.0", self._port))
            self._sock.settimeout(RECV_TIMEOUT_SEC)
            logger.info("[%s] UDP recv bound on port %d", self._label, self._port)
        except OSError as exc:
            msg = f"Không thể bind UDP port {self._port}: {exc}"
            logger.error("[%s] %s", self._label, msg)
            self.error_occurred.emit(msg)
            return

        # UDP: each recvfrom() is exactly one datagram — no stream reassembly
        while not self._stop.is_set():
            try:
                data, _addr = self._sock.recvfrom(VIDEO_MAX_PACKET + HEADER_SIZE)
            except TimeoutError:
                continue
            except OSError:
                break

            payload = _unpack_packet(data)
            if payload:
                self.packet_received.emit(payload)

        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        logger.info("[%s] UDP recv stopped on port %d", self._label, self._port)

    def stop(self) -> None:
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass


# ── Audio input device (QIODevice → accumulate → emit chunks) ─────────────────

class _AudioInputDevice(QObject):
    """PCM chunk accumulator, not a Qt virtual QIODevice override.

    The legacy class/method names are kept for tests and callers. QAudioSource
    owns its native read device; Python never implements native writeData.
    """

    chunk_ready = Signal(bytes)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._buf = bytearray()

    # Legacy buffer interface
    def readData(self, max_size: int) -> bytes:
        return b""

    def writeData(self, data, length: int | None = None) -> int:
        raw = bytes(data) if not isinstance(data, bytes) else data
        if length is not None:
            raw = raw[:length]
        self._buf.extend(raw)
        while len(self._buf) >= AUDIO_CHUNK_BYTES:
            chunk = bytes(self._buf[:AUDIO_CHUNK_BYTES])
            del self._buf[:AUDIO_CHUNK_BYTES]
            self.chunk_ready.emit(chunk)
        return len(raw)


# ── Main engine ───────────────────────────────────────────────────────────────

class VideoCallEngine(QObject):
    """
    Điều phối video/audio call qua UDP P2P.

    Signals:
      remote_frame_ready(QImage) — frame từ peer (render trong UI thread)
      status_changed(str)        — "waiting"|"connected"|"ended"|"error"
      error_occurred(str)        — thông báo lỗi
    """

    local_frame_ready  = Signal(QImage)
    camera_error = Signal(str)
    remote_frame_ready = Signal(QImage)
    participant_frame_ready = Signal(int, QImage)
    remote_audio_ready = Signal(bytes)
    status_changed     = Signal(str)
    error_occurred     = Signal(str)

    def __init__(
        self,
        video_port: int,
        audio_port: int,
        peer_host:  str = "",
        peer_video: int = 0,
        peer_audio: int = 0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._video_port = video_port
        self._audio_port = audio_port
        self._peer_host  = peer_host
        self._peer_video = peer_video
        self._peer_audio = peer_audio
        self._group_peers = {}
        self._group_audio = {}
        self._group_mode = False
        self._mix_timer = QTimer(self)
        self._mix_timer.setInterval(AUDIO_CHUNK_MS)
        self._mix_timer.timeout.connect(self._mix_audio)

        self._running        = False
        self._camera_muted   = False
        self._mic_muted      = False
        self._last_vid_time  = 0.0
        self._frame_interval = 1.0 / FRAME_RATE_FPS

        # Objects initialised in start()
        self._camera:            QCamera | None             = None
        self._capture_session:   QMediaCaptureSession | None = None
        self._video_sink:        QVideoSink | None           = None
        self._audio_source:      QAudioSource | None         = None
        self._audio_input_dev:   QIODevice | None = None
        self._audio_accumulator: _AudioInputDevice | None = None
        self._audio_sink:        QAudioSink | None           = None
        self._audio_sink_io:     QIODevice | None            = None
        self._video_send_sock:   socket.socket | None        = None
        self._audio_send_sock:   socket.socket | None        = None
        self._video_recv:        _UdpReceiver | None         = None
        self._audio_recv:        _UdpReceiver | None         = None
        self._video_recv_thread: QThread | None              = None
        self._audio_recv_thread: QThread | None              = None

    # ══════════════════════════════════════════════════════════════════════
    # Lifecycle
    # ══════════════════════════════════════════════════════════════════════

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        logger.info(
            "VideoCallEngine.start: video=%d audio=%d peer=%s:%d/%d",
            self._video_port, self._audio_port,
            self._peer_host, self._peer_video, self._peer_audio,
        )
        # UDP send sockets
        self._video_send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._audio_send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        if not self._camera_muted:
            self._start_camera()
        if not self._mic_muted:
            self._start_audio_input()
        self._start_audio_output()
        self._start_recv_loops()

        self.status_changed.emit(
            "connected" if (self._peer_host and self._peer_video) else "waiting"
        )

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._mix_timer.stop()
        self._group_audio.clear()
        logger.info("VideoCallEngine.stop")

        # Stop ingress first so no new media callbacks arrive during teardown.
        for recv in (self._video_recv, self._audio_recv):
            if recv is not None:
                self._safe_cleanup(recv.stop)
        for thread in (self._video_recv_thread, self._audio_recv_thread):
            if thread is not None:
                self._safe_cleanup(thread.quit)
                self._safe_cleanup(lambda t=thread: t.wait(1500))

        self._release_camera()
        self._stop_audio_input()
        if self._audio_sink is not None:
            self._safe_cleanup(self._audio_sink.stop)
            self._audio_sink = None
            self._audio_sink_io = None

        for sock in (self._video_send_sock, self._audio_send_sock):
            if sock is not None:
                self._safe_cleanup(sock.close)
        self._video_send_sock = None
        self._audio_send_sock = None

        self.status_changed.emit("ended")
        logger.info("VideoCallEngine: fully stopped")

    @staticmethod
    def _safe_cleanup(callback) -> None:
        try:
            callback()
        except Exception:
            logger.exception("Media cleanup failed")

    def _release_camera(self) -> None:
        camera, self._camera = self._camera, None
        capture, self._capture_session = self._capture_session, None
        sink, self._video_sink = self._video_sink, None
        if camera is not None:
            self._safe_cleanup(camera.stop)
        if capture is not None:
            self._safe_cleanup(lambda: capture.setCamera(None))
            self._safe_cleanup(lambda: capture.setVideoSink(None))
        for obj in (camera, capture, sink):
            if obj is not None:
                self._safe_cleanup(obj.deleteLater)

    def _stop_audio_input(self) -> None:
        source, self._audio_source = self._audio_source, None
        device, self._audio_input_dev = self._audio_input_dev, None
        accumulator, self._audio_accumulator = self._audio_accumulator, None
        # Native QIODevice belongs to QAudioSource and is invalid after stop().
        if device is not None:
            self._safe_cleanup(lambda: device.readyRead.disconnect(self._drain_audio_input))
        if source is not None:
            self._safe_cleanup(source.stop)
            self._safe_cleanup(source.deleteLater)
        if accumulator is not None:
            self._safe_cleanup(accumulator.deleteLater)

    def set_peer(self, host: str, video_port: int, audio_port: int) -> None:
        """Gọi khi peer join phòng (phát hiện qua polling JOIN_CALL)."""
        self._peer_host  = host
        self._peer_video = video_port
        self._peer_audio = audio_port
        if self._running and host and video_port and audio_port:
            self.status_changed.emit("connected")
            logger.info(
                "VideoCallEngine: peer=%s video=%d audio=%d",
                host, video_port, audio_port,
            )

    def set_peers(self, peers) -> None:
        """Each role has a distinct advertised video port (one expert per interview)."""
        self._group_mode = True
        self._group_peers = {
            int(peer["video_port"]): (str(peer["host"]), int(peer["video_port"]), int(peer["audio_port"]))
            for peer in peers if peer.get("host") and peer.get("video_port") and peer.get("audio_port")
        }
        self._group_audio = {
            port: self._group_audio.get(port, deque(maxlen=6)) for port in self._group_peers
        }
        if self._running and self._group_peers:
            if not self._mix_timer.isActive():
                self._mix_timer.start()
        else:
            self._mix_timer.stop()

    def _tag(self, payload: bytes) -> bytes:
        return b"SPM1" + struct.pack("!I", self._video_port) + payload

    def _untag(self, payload: bytes):
        if len(payload) < 8 or payload[:4] != b"SPM1":
            return None, payload
        return struct.unpack("!I", payload[4:8])[0], payload[8:]

    def _mix_audio(self) -> None:
        chunks = [queue.popleft() for queue in self._group_audio.values() if queue]
        if not chunks:
            return
        samples = [struct.unpack("<" + "h" * (len(chunk)//2), chunk) for chunk in chunks]
        mixed = [max(-32768, min(32767, sum(values))) for values in zip(*samples)]
        self._play_pcm(struct.pack("<" + "h" * len(mixed), *mixed))

    # ══════════════════════════════════════════════════════════════════════
    # Camera (video capture)
    # ══════════════════════════════════════════════════════════════════════

    def _start_camera(self) -> None:
        if self._camera is not None or not self._running:
            return
        try:
            cameras = QMediaDevices.videoInputs()
            if not cameras:
                self._camera_muted = True
                self.camera_error.emit("Không tìm thấy camera. Kiểm tra thiết bị hoặc quyền camera Windows.")
                return
            self._camera = QCamera(cameras[0], self)
            self._video_sink = QVideoSink(self)
            self._capture_session = QMediaCaptureSession(self)
            self._capture_session.setCamera(self._camera)
            self._capture_session.setVideoSink(self._video_sink)
            self._video_sink.videoFrameChanged.connect(self._on_video_frame)
            self._camera.errorOccurred.connect(self._on_camera_error)
            self._last_vid_time = 0.0
            self._camera.start()
            logger.info("Camera: %s", cameras[0].description())
        except Exception as exc:
            self._camera_muted = True
            self._release_camera()
            self.camera_error.emit(f"Không mở được camera: {exc}")

    def _on_camera_error(self, error, message: str) -> None:
        if not self._running or self._camera_muted:
            return
        self._camera_muted = True
        self.camera_error.emit(message or "Camera không khả dụng.")

    @Slot(QVideoFrame)
    def _on_video_frame(self, frame) -> None:
        """Capture frame từ camera → JPEG → UDP → peer."""
        if not self._running or self._camera_muted:
            return
        now = time.monotonic()
        if now - self._last_vid_time < self._frame_interval:
            return
        self._last_vid_time = now

        if not frame.isValid():
            return

        img = frame.toImage()
        if img.isNull():
            return

        # Scale to target resolution (maintain aspect ratio)
        if img.width() > VIDEO_FRAME_W or img.height() > VIDEO_FRAME_H:
            img = img.scaled(
                VIDEO_FRAME_W, VIDEO_FRAME_H,
                Qt_KeepAspectRatio,
                Qt_SmoothTransformation,
            )

        self.local_frame_ready.emit(img)

        # Encode to JPEG in memory
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QBuffer.OpenModeFlag.WriteOnly)
        ok = img.save(buf, "JPEG", JPEG_QUALITY)
        buf.close()
        if not ok:
            return

        jpeg = bytes(ba)
        if jpeg and self._group_mode and self._video_send_sock:
            if len(jpeg) + 8 + HEADER_SIZE <= 65507:
                for host, video, _audio in self._group_peers.values():
                    _send_packet(self._video_send_sock, (host, video), self._tag(jpeg))
        elif jpeg and self._peer_host and self._peer_video and self._video_send_sock:
            _send_packet(
                self._video_send_sock,
                (self._peer_host, self._peer_video),
                jpeg,
            )

    def get_capture_session(self) -> QMediaCaptureSession | None:
        return self._capture_session

    # ══════════════════════════════════════════════════════════════════════
    # Audio input (microphone → UDP)
    # ══════════════════════════════════════════════════════════════════════

    def _audio_format(self) -> QAudioFormat:
        fmt = QAudioFormat()
        fmt.setSampleRate(AUDIO_SAMPLE_RATE)
        fmt.setChannelCount(AUDIO_CHANNELS)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        return fmt

    def _start_audio_input(self) -> None:
        mics = QMediaDevices.audioInputs()
        if not mics:
            logger.warning("VideoCallEngine: no microphone")
            return

        fmt = self._audio_format()
        # Use the native device returned by QAudioSource.start(). This avoids
        # PySide's version-dependent virtual writeData(data, length) binding.
        try:
            self._audio_source = QAudioSource(mics[0], fmt, self)
            self._audio_accumulator = _AudioInputDevice(self)
            self._audio_accumulator.chunk_ready.connect(self._on_audio_chunk)
            self._audio_input_dev = self._audio_source.start()
            if self._audio_input_dev is None:
                raise RuntimeError("QAudioSource.start() không trả thiết bị thu âm.")
            self._audio_input_dev.readyRead.connect(self._drain_audio_input)
            self._drain_audio_input()
        except Exception as exc:
            self._mic_muted = True
            self._stop_audio_input()
            self.error_occurred.emit(f"Không mở được microphone: {exc}")
            logger.warning("Microphone startup failed: %s", exc)
            return
        logger.info(
            "AudioSource started: %s  chunk=%d bytes",
            mics[0].description(), AUDIO_CHUNK_BYTES,
        )

    @Slot()
    def _drain_audio_input(self) -> None:
        device = self._audio_input_dev
        accumulator = self._audio_accumulator
        if not self._running or self._mic_muted or device is None or accumulator is None:
            return
        try:
            data = bytes(device.readAll())
        except (RuntimeError, TypeError) as exc:
            logger.warning("Microphone read failed: %s", exc)
            return
        if data:
            accumulator.writeData(data)

    @Slot(bytes)
    def _on_audio_chunk(self, pcm: bytes) -> None:
        """PCM chunk ready → gửi đến peer."""
        if not self._running or self._mic_muted:
            return
        if self._group_mode and self._audio_send_sock:
            for host, _video, audio in self._group_peers.values():
                _send_packet(self._audio_send_sock, (host, audio), self._tag(pcm))
        elif self._peer_host and self._peer_audio and self._audio_send_sock:
            _send_packet(
                self._audio_send_sock,
                (self._peer_host, self._peer_audio),
                pcm,
            )

    # ══════════════════════════════════════════════════════════════════════
    # Audio output (UDP → speaker)
    # ══════════════════════════════════════════════════════════════════════

    def _start_audio_output(self) -> None:
        speakers = QMediaDevices.audioOutputs()
        if not speakers:
            logger.warning("VideoCallEngine: no audio output device")
            return

        fmt = self._audio_format()
        self._audio_sink   = QAudioSink(speakers[0], fmt, self)
        # Pull mode: sink.start() returns a QIODevice we write PCM into
        self._audio_sink_io = self._audio_sink.start()
        if self._audio_sink_io is None:
            logger.error("AudioSink.start() returned None")
        else:
            logger.info("AudioSink started: %s", speakers[0].description())

    def _play_pcm(self, pcm: bytes) -> None:
        """Write PCM bytes to audio sink. Called from recv thread via signal."""
        if not self._running or not self._audio_sink_io:
            return
        try:
            written = self._audio_sink_io.write(pcm)
            if written < len(pcm):
                logger.debug("AudioSink partial write %d/%d", written, len(pcm))
        except Exception as exc:
            logger.debug("AudioSink write error: %s", exc)

    # ══════════════════════════════════════════════════════════════════════
    # UDP receive loops
    # ══════════════════════════════════════════════════════════════════════

    def _start_recv_loops(self) -> None:
        # Video receiver
        self._video_recv        = _UdpReceiver(self._video_port, "video")
        self._video_recv_thread = QThread(self)
        self._video_recv.moveToThread(self._video_recv_thread)
        self._video_recv_thread.started.connect(self._video_recv.start_recv)
        self._video_recv.packet_received.connect(self._on_remote_video)
        self._video_recv.error_occurred.connect(
            lambda e: self.error_occurred.emit(f"Video recv: {e}")
        )
        self._video_recv_thread.start()

        # Audio receiver
        self._audio_recv        = _UdpReceiver(self._audio_port, "audio")
        self._audio_recv_thread = QThread(self)
        self._audio_recv.moveToThread(self._audio_recv_thread)
        self._audio_recv_thread.started.connect(self._audio_recv.start_recv)
        self._audio_recv.packet_received.connect(self._on_remote_audio)
        self._audio_recv.error_occurred.connect(
            lambda e: self.error_occurred.emit(f"Audio recv: {e}")
        )
        self._audio_recv_thread.start()

    @Slot(bytes)
    def _on_remote_video(self, jpeg: bytes) -> None:
        """JPEG bytes từ peer → QImage → signal → UI render."""
        port, jpeg = self._untag(jpeg)
        if self._group_mode and port not in self._group_peers:
            return
        img = QImage()
        if self._running and img.loadFromData(jpeg, "JPEG") and not img.isNull():
            if port is not None:
                self.participant_frame_ready.emit(port, img)
            self.remote_frame_ready.emit(img)

    @Slot(bytes)
    def _on_remote_audio(self, pcm: bytes) -> None:
        """PCM bytes từ peer → phát loa."""
        port, pcm = self._untag(pcm)
        if self._group_mode:
            if port in self._group_audio and len(pcm) == AUDIO_CHUNK_BYTES:
                self._group_audio[port].append(pcm)
        else:
            self._play_pcm(pcm)
        self.remote_audio_ready.emit(pcm)

    # ══════════════════════════════════════════════════════════════════════
    # Controls
    # ══════════════════════════════════════════════════════════════════════

    def toggle_camera(self, muted: bool) -> None:
        self._camera_muted = muted
        if muted:
            self._release_camera()
        elif self._running:
            self._release_camera()
            self._start_camera()

    def toggle_mic(self, muted: bool) -> None:
        self._mic_muted = muted
        if muted:
            self._stop_audio_input()
        elif self._running and self._audio_source is None:
            self._start_audio_input()
        logger.info("Mic %s", "muted" if muted else "unmuted")

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def has_camera(self) -> bool:
        return self._camera is not None

    @property
    def has_microphone(self) -> bool:
        return self._audio_source is not None and self._audio_input_dev is not None


# ── Qt enum aliases (avoid import of Qt at module top to keep headless tests fast) ──

try:
    from PySide6.QtCore import Qt
    Qt_KeepAspectRatio     = Qt.AspectRatioMode.KeepAspectRatio
    Qt_SmoothTransformation = Qt.TransformationMode.SmoothTransformation
except ImportError:
    Qt_KeepAspectRatio      = 1   # fallback for unit tests without display
    Qt_SmoothTransformation = 1

