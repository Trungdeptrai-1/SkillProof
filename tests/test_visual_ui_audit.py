import os
import gc
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget


OUTPUT_DIR = Path(
    os.environ.get(
        "SKILLPROOF_UI_AUDIT_DIR",
        r"C:\Users\Admin\.copilot\session-state\1c553a40-92c7-477c-8838-e3a08d3972a5\files\ui-audit",
    )
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
    yield app
    for widget in list(app.topLevelWidgets()):
        animation = getattr(widget, "_anim", None)
        if animation is not None:
            animation.stop()
        if hasattr(widget, "cleanup"):
            try:
                widget.cleanup()
            except Exception:
                pass
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _grab(screen: QWidget, name: str, width: int, height: int) -> Path:
    screen.resize(width, height)
    screen.show()
    QApplication.processEvents()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"{name}-{width}x{height}.png"
    assert screen.grab().save(str(path), "PNG")
    screen.close()
    QApplication.processEvents()
    return path


@pytest.mark.parametrize(
    ("name", "factory"),
    [
        ("welcome", lambda: __import__(
            "client.views.welcome_screen",
            fromlist=["WelcomeScreen"],
        ).WelcomeScreen()),
        ("login", lambda: __import__(
            "client.views.login_screen",
            fromlist=["LoginScreen"],
        ).LoginScreen()),
        ("register", lambda: __import__(
            "client.views.register_screen",
            fromlist=["RegisterScreen"],
        ).RegisterScreen()),
        ("recruitment-assessment", lambda: __import__(
            "client.views.company_recruitment_screen",
            fromlist=["CompanyRecruitmentScreen"],
        ).CompanyRecruitmentScreen()),
        ("candidate-assessment", lambda: __import__(
            "client.views.candidate_assessment_screen",
            fromlist=["CandidateAssessmentScreen"],
        ).CandidateAssessmentScreen()),
        ("grading", lambda: __import__(
            "client.views.grading_screen",
            fromlist=["GradingScreen"],
        ).GradingScreen()),
        ("certificate", lambda: __import__(
            "client.views.certificate_screen",
            fromlist=["CertificateScreen"],
        ).CertificateScreen("candidate")),
        ("exam-monitor", lambda: __import__(
            "client.views.exam_monitor_screen",
            fromlist=["ExamMonitorScreen"],
        ).ExamMonitorScreen()),
        ("tcp-demo-integrated", lambda: __import__(
            "client.views.tcp_demo_screen",
            fromlist=["TCPDemoScreen"],
        ).TCPDemoScreen()),
        ("tcp-demo-standalone", lambda: __import__(
            "demo_tcp_client",
            fromlist=["DemoWindow"],
        ).DemoWindow()),
    ],
)
@pytest.mark.parametrize("size", [(1280, 720), (1366, 768), (1920, 1080)])
def test_visual_audit_renders_without_geometry_crash(qt_app, name, factory, size):
    screen = factory()
    path = _grab(screen, name, *size)
    assert path.exists()
