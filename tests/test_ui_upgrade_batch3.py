"""
tests.test_ui_upgrade_batch3
=============================
Smoke tests cho 3 màn hình đã nâng cấp UI trong Đợt 3.

- ExpertSearchScreen: card nâng cấp không crash
- CandidateAssessmentScreen: QScrollArea trong exam tab, result card
- CompanyRecruitmentScreen: QSplitter trong tab Vị trí tuyển dụng
"""

from __future__ import annotations

import os
import sys
import gc

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QSplitter


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication(
        ["test", "-platform", "offscreen"]
    )
    yield app
    for widget in list(app.topLevelWidgets()):
        animation = getattr(widget, "_anim", None)
        if animation is not None:
            animation.stop()
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


# ══════════════════════════════════════════════════════════════════════════════
# ExpertSearchScreen
# ══════════════════════════════════════════════════════════════════════════════

class TestExpertSearchBatch3:
    def test_no_crash(self, qt_app):
        from client.views.expert_search_screen import ExpertSearchScreen
        screen = ExpertSearchScreen()
        assert screen is not None

    def test_has_search_input(self, qt_app):
        from client.views.expert_search_screen import ExpertSearchScreen
        from PySide6.QtWidgets import QLineEdit
        screen = ExpertSearchScreen()
        assert screen._spec_input is not None
        assert isinstance(screen._spec_input, QLineEdit)

    def test_has_scroll_area_in_content(self, qt_app):
        from client.views.expert_search_screen import ExpertSearchScreen
        screen = ExpertSearchScreen()
        scrolls = screen.findChildren(QScrollArea)
        assert len(scrolls) >= 1, "ExpertSearchScreen cần QScrollArea"

    def test_results_container_starts_empty(self, qt_app):
        from client.views.expert_search_screen import ExpertSearchScreen
        screen = ExpertSearchScreen()
        assert screen._results_layout.count() == 0


# ══════════════════════════════════════════════════════════════════════════════
# CandidateAssessmentScreen
# ══════════════════════════════════════════════════════════════════════════════

class TestCandidateAssessmentBatch3:
    def _make(self, qt_app):
        from client.views.candidate_assessment_screen import CandidateAssessmentScreen
        return CandidateAssessmentScreen(controller=None)

    def test_no_crash(self, qt_app):
        assert self._make(qt_app) is not None

    def test_exam_tab_has_scroll_area(self, qt_app):
        screen = self._make(qt_app)
        # QScrollArea phải tồn tại trong vùng tab làm bài
        scrolls = screen._exam_tab.findChildren(QScrollArea)
        assert len(scrolls) >= 1, "Tab làm bài cần QScrollArea để câu hỏi dài được cuộn"

    def test_result_tab_has_card_frame(self, qt_app):
        screen = self._make(qt_app)
        frames = screen._result_tab.findChildren(QFrame)
        named = [f for f in frames if f.objectName() == "ResultCard"]
        assert len(named) >= 1, "Tab kết quả cần QFrame#ResultCard"

    def test_progress_bar_exists(self, qt_app):
        from PySide6.QtWidgets import QProgressBar
        screen = self._make(qt_app)
        assert screen._progress is not None
        assert isinstance(screen._progress, QProgressBar)

    def test_buttons_disabled_without_controller(self, qt_app):
        screen = self._make(qt_app)
        assert not screen._start_exam_button.isEnabled()
        assert not screen._submit_exam_button.isEnabled()
        assert not screen._save_answer_button.isEnabled()

    def test_tabs_exist(self, qt_app):
        screen = self._make(qt_app)
        assert screen._tabs.count() == 3
        # Tab labels
        labels = [screen._tabs.tabText(i) for i in range(3)]
        assert "Lời mời" in labels
        assert "Làm bài" in labels
        assert "Kết quả" in labels


# ══════════════════════════════════════════════════════════════════════════════
# CompanyRecruitmentScreen
# ══════════════════════════════════════════════════════════════════════════════

class TestCompanyRecruitmentBatch3:
    def _make(self, qt_app):
        from client.views.company_recruitment_screen import CompanyRecruitmentScreen
        return CompanyRecruitmentScreen(controller=None)

    def test_no_crash(self, qt_app):
        assert self._make(qt_app) is not None

    def test_positions_tab_has_splitter(self, qt_app):
        from PySide6.QtCore import Qt
        screen = self._make(qt_app)
        splitters = screen._positions_tab.findChildren(QSplitter)
        horizontal = [s for s in splitters
                      if s.orientation() == Qt.Orientation.Horizontal]
        assert len(horizontal) >= 1, \
            "Tab Vị trí tuyển dụng cần QSplitter Horizontal (danh sách | form)"

    def test_positions_tab_has_scroll_area(self, qt_app):
        screen = self._make(qt_app)
        scrolls = screen._positions_tab.findChildren(QScrollArea)
        assert len(scrolls) >= 1, "Tab Vị trí cần QScrollArea bao form"

    def test_positions_tab_has_form_card(self, qt_app):
        screen = self._make(qt_app)
        frames = screen._positions_tab.findChildren(QFrame)
        named = [f for f in frames if f.objectName() == "PositionFormCard"]
        assert len(named) >= 1, "Form tạo tin nên nằm trong QFrame#PositionFormCard"

    def test_tabs_count(self, qt_app):
        screen = self._make(qt_app)
        assert screen._tabs.count() == 4
        labels = [screen._tabs.tabText(i) for i in range(4)]
        assert "Vị trí tuyển dụng" in labels
        assert "Bài thi" in labels

    def test_save_button_disabled_without_controller(self, qt_app):
        screen = self._make(qt_app)
        assert not screen._position_save.isEnabled()
        assert not screen._position_edit.isEnabled()

    def test_positions_table_exists(self, qt_app):
        from PySide6.QtWidgets import QTableWidget
        screen = self._make(qt_app)
        assert isinstance(screen._positions_table, QTableWidget)
        assert screen._positions_table.columnCount() == 4
