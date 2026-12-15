"""Regressions for business-friendly recruiting dashboard navigation."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton, QLabel
from client.views.dashboard_screen import DashboardScreen
from server.models.user_model import UserModel


def _company():
    return UserModel(
        id=101, username="test_company", email="company@example.test",
        full_name="Test Company", role="company", avatar_path=None,
        is_active=True, created_at="", updated_at="",
    )


def test_company_overview_uses_real_action_callbacks():
    app = QApplication.instance() or QApplication([])
    screen = DashboardScreen(_company())
    opened = []
    screen.on_open_company_recruitment = lambda: opened.append("positions")
    screen.on_open_marketplace = lambda: opened.append("applicants")
    screen.on_open_extended_workflow = lambda route: opened.append(route)

    action_buttons = {btn.property("workspaceRoute"): btn
                      for btn in screen._content.findChildren(QPushButton)
                      if btn.property("workspaceRoute")}
    for route in ("positions", "applicants", "interviews", "grading"):
        action_buttons[route].click()
    assert opened == ["positions", "applicants", "interviews", "manual_grading"]
    visible_labels = [label.text() for label in screen._content.findChildren(QLabel)]
    assert not any("BƯỚC " in text or "Trong menu" in text for text in visible_labels)
    assert "Hoạt động của bạn" in visible_labels
    assert [label.text() for label in screen._content._metric_values] == ["—"] * 3

    animation = getattr(screen, "_anim", None)
    if animation is not None:
        animation.stop()
    screen.close()
    screen.deleteLater()
    app.processEvents()


def test_company_sidebar_is_grouped_by_business_workflow():
    app = QApplication.instance() or QApplication([])
    screen = DashboardScreen(_company())
    labels = [widget.text() for widget in screen._sidebar.findChildren(QLabel)]
    assert "TUYỂN DỤNG" in labels
    assert "HỒ SƠ" in labels
    assert "HỢP TÁC CHUYÊN MÔN" in labels
    buttons = [btn.text() for btn in screen._sidebar.findChildren(QPushButton)]
    assert any("Tuyển dụng & đánh giá" in text for text in buttons)
    assert any("Hồ sơ ứng tuyển" in text for text in buttons)
    assert not any("Trong menu" in text for text in buttons)
    screen.close()
    screen.deleteLater()
    app.processEvents()

def test_candidate_and_expert_overviews_use_wired_workflow_actions():
    app = QApplication.instance() or QApplication([])
    cases = (
        ("candidate", ["jobs", "candidate_profile", "candidate_assessment", "interviews"], ["jobs", "profile", "assessment", "interviews"]),
        ("expert", ["expert_profile", "question_bank", "grading", "interviews", "contracts"], ["profile", "question_bank", "manual_grading", "interviews", "contracts"]),
    )
    for role, routes, expected in cases:
        user = _company()
        user.role = role
        dashboard = DashboardScreen(user)
        events = []
        dashboard.on_open_marketplace = lambda: events.append("jobs")
        dashboard.on_open_candidate_profile = lambda: events.append("profile")
        dashboard.on_open_candidate_assessments = lambda: events.append("assessment")
        dashboard.on_open_expert_profile = lambda: events.append("profile")
        dashboard.on_open_contracts = lambda: events.append("contracts")
        dashboard.on_open_extended_workflow = lambda route: events.append(route)

        buttons = {btn.property("workspaceRoute"): btn
                   for btn in dashboard._content.findChildren(QPushButton)
                   if btn.property("workspaceRoute")}
        for route in routes:
            buttons[route].click()
        assert events == expected
        dashboard.close()
        dashboard.deleteLater()
    app.processEvents()

def test_localized_workflow_status_keeps_machine_value():
    from PySide6.QtCore import Qt
    from client.views.marketplace_screen import table, populate
    app = QApplication.instance() or QApplication([])
    statuses = ("shortlisted", "assessment", "interview", "offered")
    widget = table(["ID", "Trạng thái"])
    populate(widget, [
        {"id": index + 1, "status": status}
        for index, status in enumerate(statuses)
    ], ["id", "status"])
    assert widget.isColumnHidden(0)
    for index, status in enumerate(statuses):
        cell = widget.item(index, 1)
        assert cell.text() != status
        assert cell.data(Qt.ItemDataRole.UserRole + 1) == status
    widget.close()
    widget.deleteLater()
    app.processEvents()



def test_workspace_uses_real_metrics_and_preserves_unknown_values(monkeypatch):
    from types import SimpleNamespace
    from client.network.desktop_tcp_session import DesktopTcpSession
    from PySide6.QtTest import QTest
    app = QApplication.instance() or QApplication([])
    user = _company()
    calls = []
    class Session:
        def get_token(self): return "test"
        def get_user(self): return {"id": user.id}
        @property
        def is_connected(self): return True
        def send(self, action, *, expected_token):
            assert expected_token == "test"
            calls.append(action)
            data = {
                "POSITION_LIST": {"positions": [{"status": "published"}, {"status": "draft"}]},
                "EXAM_LIST_COMPANY": {"exams": []},
                "LIST_MY_INTERVIEWS": {},
            }[action]
            return SimpleNamespace(success=action != "LIST_MY_INTERVIEWS", data=data)
    monkeypatch.setattr(DesktopTcpSession, "instance", classmethod(lambda cls: Session()))
    screen = DashboardScreen(user)
    screen._content._refresh_metrics()
    for _ in range(100):
        QTest.qWait(20)
        if screen._content._metric_queue is None:
            break
    assert calls == ["POSITION_LIST", "EXAM_LIST_COMPANY", "LIST_MY_INTERVIEWS"]
    assert [label.text() for label in screen._content._metric_values] == ["1", "0", "—"]
    screen.close()
    screen.deleteLater()
    app.processEvents()


def test_workspace_disconnected_session_is_not_called(monkeypatch):
    from client.network.desktop_tcp_session import DesktopTcpSession
    app = QApplication.instance() or QApplication([])
    user = _company()
    class Session:
        def get_token(self): return "test"
        def get_user(self): return {"id": user.id}
        @property
        def is_connected(self): return False
        def send(self, *args, **kwargs):
            raise AssertionError("Disconnected workspace must not request metrics")
    monkeypatch.setattr(DesktopTcpSession, "instance", classmethod(lambda cls: Session()))
    screen = DashboardScreen(user)
    screen._content._refresh_metrics()
    assert screen._content._metric_queue is None
    assert screen._content._metric_status.text() == "Chưa kết nối máy chủ"
    assert [label.text() for label in screen._content._metric_values] == ["—"] * 3
    screen.close()
    screen.deleteLater()
    app.processEvents()
