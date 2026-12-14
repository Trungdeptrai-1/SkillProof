"""Video call UI lifecycle tests (no real camera or server required)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from client.views.video_call_screen import VideoCallScreen


@pytest.fixture
def screen(monkeypatch):
    app = QApplication.instance() or QApplication(["test"])
    monkeypatch.setattr(VideoCallScreen, "_join_call", lambda self: None)
    window = VideoCallScreen("test", 1, "Interview", "Candidate", "company", tcp_client=object())
    yield window
    window.close()
    app.processEvents()


class FakeEngine:
    def __init__(self):
        self.camera_toggles = []
        self.stopped = 0
        self.has_microphone = True

    def toggle_camera(self, muted):
        self.camera_toggles.append(muted)

    def stop(self):
        self.stopped += 1


def test_camera_starts_off_and_preview_updates_only_after_frame(screen):
    engine = FakeEngine()
    screen._engine = engine
    assert not screen._camera_on
    screen._toggle_camera()
    assert engine.camera_toggles == [False]
    assert screen._camera_timer.isActive()
    image = QImage(10, 10, QImage.Format.Format_RGB32)
    image.fill(0xff00ff00)
    screen._on_local_frame(image)
    assert not screen._camera_timer.isActive()
    assert screen._btn_cam.text() == "Tắt camera"
    assert not screen._local_video.pixmap().isNull()
    screen._toggle_camera()
    assert engine.camera_toggles == [False, True]
    assert screen._local_video.text() == "Camera tắt"


def test_camera_failure_allows_retry(screen):
    screen._engine = FakeEngine()
    screen._toggle_camera()
    screen._camera_timeout()
    assert not screen._camera_on
    assert screen._btn_cam.text() == "Bật lại camera"
    assert "Không mở được camera" in screen._local_video.text()
    screen._toggle_camera()
    assert screen._camera_on


def test_end_call_hides_and_notifies_even_if_media_stop_fails(screen, monkeypatch):
    class BadEngine:
        def stop(self):
            raise RuntimeError("media error")
    sent, ended = [], []
    screen._engine = BadEngine()
    screen._join_requested = True
    monkeypatch.setattr(screen, "_submit_signal", lambda action, payload, notify=True: sent.append((action, notify)))
    screen.on_ended = lambda: ended.append(True)
    screen.show()
    screen._end_call()
    screen._end_call()
    assert screen.isHidden()
    assert screen._ended
    assert screen._engine is None
    assert sent == [("LEAVE_CALL", False)]
    assert ended == [True]


def test_end_call_before_join_response_still_queues_leave(screen, monkeypatch):
    sent = []
    screen._join_requested = True
    assert not screen._joined
    monkeypatch.setattr(screen, "_submit_signal", lambda action, payload, notify=True: sent.append(action))
    screen._end_call()
    assert sent == ["LEAVE_CALL"]
