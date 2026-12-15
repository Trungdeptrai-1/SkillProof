"""
client.views.video_call_screen
================================
Màn hình gọi video cho SkillProof — tích hợp vào InterviewScreen.

Layout:
  ┌─────────────────────────────────────────────────────┐
  │  Header: thông tin cuộc gọi + trạng thái            │
  ├─────────────────────────────────────────────────────┤
  │                                                     │
  │   Remote video (lớn)        Local preview (nhỏ)    │
  │                                                     │
  ├─────────────────────────────────────────────────────┤
  │  Controls: Mic | Camera | Kết thúc                  │
  └─────────────────────────────────────────────────────┘

Không phụ thuộc extra libs — chỉ PySide6 + stdlib.
Video/audio chạy trên QThread riêng qua VideoCallEngine.
UI thread chỉ nhận Signal để render.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
import weakref
import os
import sys
from typing import Any, Callable

from PySide6.QtCore import Qt, QObject, QThread, Signal, Slot, QTimer
from PySide6.QtGui import QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

logger = logging.getLogger(__name__)
# Serialize JOIN/POLL/LEAVE in each process; never block Qt on TCP requests.
_signal_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-signaling")

# ── Palette ───────────────────────────────────────────────────────────────────
_DARK  = "#0A1628"
_NAVY  = "#0D2137"
_MID   = "#1A3A5C"
_WHITE = "#FFFFFF"
_MUTED = "#6B7F99"
_GREEN = "#27AE60"
_RED   = "#E74C3C"
_AMBER = "#F39C12"
_ACCENT= "#2E86DE"


class VideoCallScreen(QWidget):
    """
    Màn hình video call độc lập.

    Callbacks:
      on_ended: Callable[[], None] — gọi khi cuộc gọi kết thúc

    Cách dùng:
      screen = VideoCallScreen(
          session_token=token,
          interview_id=iv_id,
          interview_title="Phỏng vấn Java – Vòng 1",
          candidate_name="Nguyễn Văn An",
          my_role="company",
          tcp_client=tcp,
          video_port=7001,
          audio_port=7002,
      )
      screen.on_ended = self._on_call_ended
      screen.show()
    """

    on_ended: Callable[[], None] | None = None
    signaling_result = Signal(str, object, str)

    def __init__(
        self,
        session_token:   str,
        interview_id:    int,
        interview_title: str,
        candidate_name:  str,
        my_role:         str,
        tcp_client:      Any = None,     # client.network.tcp_client.TCPClient
        video_port:      int = 7001,
        audio_port:      int = 7002,
        parent:          QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._token          = session_token
        self._interview_id   = interview_id
        self._interview_title = interview_title
        self._candidate_name = candidate_name
        self._my_role        = my_role
        self._tcp            = tcp_client
        self._video_port     = video_port
        self._audio_port     = audio_port

        self._engine: "VideoCallEngine | None" = None  # type: ignore[name-defined]
        self._mic_on    = False
        self._camera_on = False
        self._status    = "connecting"
        self._ended = False
        self._joined = False
        self._join_requested = False
        self._inflight = False
        self._peer_present = False
        self._build_ui()
        self.signaling_result.connect(self._on_signaling_result)
        self._camera_timer = QTimer(self)
        self._camera_timer.setSingleShot(True)
        self._camera_timer.timeout.connect(self._camera_timeout)
        QTimer.singleShot(0, self._join_call)

    # ══════════════════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════════════════

    def _build_ui(self) -> None:
        self.setObjectName("VideoCallRoot")
        self.setStyleSheet(f"QWidget#VideoCallRoot{{background:{_DARK};}}")
        self.setMinimumSize(900, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._make_header())
        root.addWidget(self._make_video_area(), 1)
        root.addWidget(self._make_controls())

    def _make_header(self) -> QWidget:
        hdr = QFrame()
        hdr.setFixedHeight(56)
        hdr.setStyleSheet(f"background:{_NAVY};")
        lay = QHBoxLayout(hdr)
        lay.setContentsMargins(20, 0, 20, 0)

        self._title_lbl = QLabel(self._interview_title)
        self._title_lbl.setStyleSheet(
            f"color:{_WHITE};font-size:14px;font-weight:700;"
        )
        lay.addWidget(self._title_lbl)
        lay.addStretch()

        self._status_dot = QLabel("⬤")
        self._status_lbl = QLabel("Đang kết nối...")
        self._status_dot.setStyleSheet(f"color:{_AMBER};font-size:12px;")
        self._status_lbl.setStyleSheet(f"color:{_MUTED};font-size:12px;")
        lay.addWidget(self._status_dot)
        lay.addWidget(self._status_lbl)
        return hdr

    def _make_video_area(self) -> QWidget:
        area = QWidget()
        area.setStyleSheet(f"background:{_DARK};")
        grid = QGridLayout(area)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setSpacing(8)

        self._peer_tiles = {}
        self._peer_grid = QGridLayout()
        self._remote_video = QLabel("Đang chờ người tham gia...")
        self._remote_video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._remote_video.setStyleSheet(f"background:{_NAVY};color:{_MUTED};")
        self._peer_grid.addWidget(self._remote_video, 0, 0)
        grid.addLayout(self._peer_grid, 0, 0, 1, 3)

        # Local preview — small overlay at bottom-right
        self._local_video = QLabel("Camera tắt – nhấn Bật camera")
        self._local_video.setWordWrap(True)
        self._local_video.setObjectName("LocalVideo")
        self._local_video.setStyleSheet(
            f"QLabel#LocalVideo{{background:{_MID};color:{_MUTED};"
            "border:2px solid #1E4D7B;border-radius:8px;font-size:12px;}"
        )
        self._local_video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._local_video.setFixedSize(220, 150)
        grid.addWidget(
            self._local_video, 1, 2,
            alignment=Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
        )

        # Peer name label
        self._peer_lbl = QLabel(
            f"{'Ứng viên' if self._my_role == 'company' else 'Nhà tuyển dụng'}: "
            f"{self._candidate_name}"
        )
        self._peer_lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        self._peer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(self._peer_lbl, 2, 0, 1, 3)

        return area

    def _make_controls(self) -> QWidget:
        bar = QFrame()
        bar.setFixedHeight(72)
        bar.setStyleSheet(f"background:{_NAVY};")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addStretch()

        self._btn_mic = self._ctrl_btn("Bật mic", _MID)
        self._btn_mic.setEnabled(False)
        self._btn_mic.clicked.connect(self._toggle_mic)
        lay.addWidget(self._btn_mic)
        lay.addSpacing(16)

        self._btn_cam = self._ctrl_btn("Bật camera", _MID)
        self._btn_cam.setEnabled(False)
        self._btn_cam.clicked.connect(self._toggle_camera)
        lay.addWidget(self._btn_cam)
        lay.addSpacing(32)

        self._btn_end = self._ctrl_btn("📵  Kết thúc", _RED)
        self._btn_end.setFixedWidth(160)
        self._btn_end.clicked.connect(self._end_call)
        lay.addWidget(self._btn_end)

        lay.addStretch()
        return bar

    @staticmethod
    def _ctrl_btn(text: str, bg: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedSize(140, 44)
        btn.setStyleSheet(
            f"QPushButton{{background:{bg};color:{_WHITE};border:none;"
            "border-radius:8px;font-size:13px;font-weight:600;}"
            f"QPushButton:hover{{background:#1E4D7B;}}"
        )
        return btn

    # ══════════════════════════════════════════════════════════════════════
    # Signaling via TCP
    # ══════════════════════════════════════════════════════════════════════

    def _local_ip(self) -> str:
        import socket
        # Chọn giao diện theo chính địa chỉ TCP server, không phụ thuộc Internet.
        host = getattr(self._tcp, "host", "127.0.0.1")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((host, getattr(self._tcp, "port", 5055)))
            return sock.getsockname()[0]

    def _submit_signal(self, action: str, payload: dict, notify: bool = True) -> None:
        tcp, token = self._tcp, self._token
        ref = weakref.ref(self)
        def work():
            response = None
            error = ""
            try:
                if hasattr(tcp, "get_token"):
                    response = tcp.send(action, payload, expected_token=token)
                else:
                    response = tcp.send(action, payload)
            except Exception as exc:
                error = str(exc)
            if notify:
                screen = ref()
                if screen is not None:
                    try:
                        screen.signaling_result.emit(action, response, error)
                    except RuntimeError:
                        pass  # Window already destroyed.
            elif error or (response is not None and not response.success):
                logger.warning("Video LEAVE_CALL failed: %s", error or response.error)
        _signal_executor.submit(work)

    def _join_call(self) -> None:
        if self._ended or self._inflight or self._tcp is None:
            return
        try:
            local_ip = self._local_ip()
        except OSError as exc:
            self._set_status("error", f"Lỗi địa chỉ mạng: {exc}")
            return
        self._inflight = True
        self._join_requested = True
        self._submit_signal("JOIN_CALL", {
            "session_token": self._token,
            "interview_id": self._interview_id,
            "video_port": self._video_port,
            "audio_port": self._audio_port,
            "host": local_ip,
        })

    @Slot(str, object, str)
    def _on_signaling_result(self, action, response, error):
        if self._ended:
            return
        self._inflight = False
        if error or response is None or not response.success:
            self._set_status("error", error or getattr(response, "error", "") or "Không thể kết nối phòng gọi.")
            return
        self._joined = True
        if self._engine is None:
            try:
                self._start_engine()
            except Exception as exc:
                logger.exception("Video media startup failed")
                self._set_status("error", f"Không khởi động được media: {exc}")
                return
            self._btn_cam.setEnabled(True)
            self._btn_mic.setEnabled(True)
            self._poll_timer = QTimer(self)
            self._poll_timer.setInterval(3000)
            self._poll_timer.timeout.connect(self._join_call)
            self._poll_timer.start()
        peers = response.data.get("peers", [])
        self._engine.set_peers(peers)
        self._sync_peer_tiles(peers)
        self._peer_present = bool(peers)
        if peers:
            self._peer_lbl.setText(" • ".join(p.get("full_name") or "Người tham gia" for p in peers))
            self._set_status("connected", f"Trong phòng: {len(peers)+1} người")
        else:
            self._peer_lbl.setText("Chưa có người khác trong phòng")
            self._set_status("waiting", "Đang chờ người tham gia…")

    def _sync_peer_tiles(self, peers) -> None:
        ports = {int(peer["video_port"]) for peer in peers}
        for port in list(self._peer_tiles):
            if port not in ports:
                tile, _video = self._peer_tiles.pop(port)
                self._peer_grid.removeWidget(tile)
                tile.deleteLater()
        self._remote_video.setVisible(not ports)
        for index, peer in enumerate(peers):
            port = int(peer["video_port"])
            if port not in self._peer_tiles:
                tile = QFrame()
                layout = QVBoxLayout(tile)
                video = QLabel("Đang chờ hình ảnh…")
                video.setAlignment(Qt.AlignmentFlag.AlignCenter)
                video.setMinimumSize(240, 160)
                video.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                video.setStyleSheet(f"background:{_NAVY};color:{_MUTED};")
                name = QLabel(peer.get("full_name") or "Người tham gia")
                name.setAlignment(Qt.AlignmentFlag.AlignCenter)
                name.setStyleSheet(f"color:{_WHITE};")
                layout.addWidget(video, 1)
                layout.addWidget(name)
                self._peer_tiles[port] = tile, video
            tile, _ = self._peer_tiles[port]
            self._peer_grid.addWidget(tile, index//2, index%2)

    @Slot(int, QImage)
    def _on_participant_frame(self, port, img):
        if self._ended or port not in self._peer_tiles:
            return
        _, video = self._peer_tiles[port]
        video.setPixmap(QPixmap.fromImage(img).scaled(
            video.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))

    def _start_engine(self) -> None:
        from client.video.video_call import VideoCallEngine
        self._engine = VideoCallEngine(
            video_port=self._video_port,
            audio_port=self._audio_port,
        )
        self._engine.toggle_camera(True)
        self._engine.toggle_mic(True)
        self._engine.camera_error.connect(self._camera_failed)
        self._engine.local_frame_ready.connect(self._on_local_frame)
        self._engine.participant_frame_ready.connect(self._on_participant_frame)
        self._engine.status_changed.connect(self._on_engine_status)
        self._engine.error_occurred.connect(
            lambda e: self._set_status("error", e)
        )
        self._engine.start()

        # Preview dùng cùng nguồn frame với encoder, không thay QVideoSink.

    # ══════════════════════════════════════════════════════════════════════
    # Slots
    # ══════════════════════════════════════════════════════════════════════

    @Slot(QImage)
    def _on_remote_frame(self, img: QImage) -> None:
        if self._ended:
            return
        pm = QPixmap.fromImage(img).scaled(
            self._remote_video.width(),
            self._remote_video.height(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._remote_video.setPixmap(pm)

    @Slot(QImage)
    def _on_local_frame(self, img: QImage) -> None:
        if self._ended or not self._camera_on or img.isNull():
            return
        self._camera_timer.stop()
        self._btn_cam.setText("Tắt camera")
        pm = QPixmap.fromImage(img).scaled(
            self._local_video.width(),
            self._local_video.height(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._local_video.setPixmap(pm)

    @Slot(str)
    def _on_engine_status(self, status: str) -> None:
        labels = {
            "waiting":   ("⬤", _AMBER, "Đang chờ người còn lại..."),
            "connected": ("⬤", _GREEN, "Đang kết nối"),
            "ended":     ("⬤", _RED,   "Cuộc gọi đã kết thúc"),
            "error":     ("⬤", _RED,   "Lỗi kết nối"),
        }
        dot, color, text = labels.get(status, ("⬤", _MUTED, status))
        self._status_dot.setStyleSheet(f"color:{color};font-size:12px;")
        self._status_lbl.setText(text)

    def _set_status(self, status: str, message: str = "") -> None:
        self._status = status
        colors = {
            "connecting": _AMBER, "waiting": _AMBER,
            "connected":  _GREEN, "error":   _RED, "ended": _RED,
        }
        c = colors.get(status, _MUTED)
        self._status_dot.setStyleSheet(f"color:{c};font-size:12px;")
        self._status_lbl.setText(message or status)

    # ══════════════════════════════════════════════════════════════════════
    # Controls
    # ══════════════════════════════════════════════════════════════════════

    def _toggle_mic(self) -> None:
        self._mic_on = not self._mic_on
        if self._engine:
            try:
                self._engine.toggle_mic(not self._mic_on)
                if self._mic_on and not self._engine.has_microphone:
                    self._mic_on = False
                    self._btn_mic.setToolTip("Không tìm thấy microphone khả dụng.")
            except Exception as exc:
                self._mic_on = False
                self._btn_mic.setToolTip(str(exc))
                logger.warning("Mic unavailable: %s", exc)
        icon = "Tắt mic" if self._mic_on else "Bật mic"
        bg   = _MID if self._mic_on else "#7F3838"
        self._btn_mic.setText(icon)
        self._btn_mic.setStyleSheet(
            f"QPushButton{{background:{bg};color:{_WHITE};border:none;"
            "border-radius:8px;font-size:13px;font-weight:600;}"
            f"QPushButton:hover{{background:#1E4D7B;}}"
        )

    def _toggle_camera(self) -> None:
        if self._engine is None or self._ended:
            return
        self._camera_on = not self._camera_on
        self._local_video.clear()
        if self._camera_on:
            self._btn_cam.setText("Tắt camera")
            self._local_video.setText("Đang mở camera…")
            self._camera_timer.start(5000)
        else:
            self._camera_timer.stop()
            self._btn_cam.setText("Bật camera")
            self._local_video.setText("Camera tắt")
        try:
            self._engine.toggle_camera(not self._camera_on)
        except Exception as exc:
            self._camera_failed(str(exc))

    @Slot(str)
    def _camera_failed(self, message: str) -> None:
        if self._ended or not self._camera_on:
            return
        self._camera_on = False
        self._camera_timer.stop()
        self._btn_cam.setText("Bật lại camera")
        self._local_video.clear()
        self._local_video.setText("Không mở được camera. Kiểm tra quyền hoặc camera đang bị ứng dụng khác sử dụng.")
        self._local_video.setToolTip(message)
        logger.warning("Camera unavailable: %s", message)
        # Stop outside the QCamera error signal's own call stack.
        QTimer.singleShot(0, self._release_failed_camera)

    def _release_failed_camera(self):
        if not self._ended and not self._camera_on and self._engine is not None:
            self._engine.toggle_camera(True)

    def _camera_timeout(self):
        self._camera_failed("Không nhận được frame camera sau 5 giây.")

    def _end_call(self) -> None:
        """Rời phòng ngay cả khi mạng hoặc thiết bị media bị lỗi."""
        if self._ended:
            return
        self._ended = True
        self._btn_end.setEnabled(False)
        self._camera_timer.stop()
        if hasattr(self, "_poll_timer"):
            self._poll_timer.stop()
        self.hide()
        # Queue LEAVE after any in-flight JOIN, even when JOIN response chưa về.
        if self._tcp is not None and self._join_requested:
            self._submit_signal("LEAVE_CALL", {
                "session_token": self._token,
                "interview_id": self._interview_id,
            }, notify=False)
        engine, self._engine = self._engine, None
        try:
            if engine is not None:
                engine.stop()
        except Exception:
            logger.exception("Failed to stop video engine")
        finally:
            self._set_status("ended", "Cuộc gọi đã kết thúc.")
            callback, self.on_ended = self.on_ended, None
            if callable(callback):
                callback()

    # ── Cleanup on close ─────────────────────────────────────────────────

    def closeEvent(self, event) -> None:
        self._end_call()
        super().closeEvent(event)

