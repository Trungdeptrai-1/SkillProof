"""Candidate invitations, multiple-choice exam flow, and results."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
import time
import math
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QPlainTextEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.utils.constants import (
    COLOR_ACCENT,
    COLOR_NAVY_DARK,
    COLOR_OFF_WHITE,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
    WINDOW_MIN_HEIGHT,
    WINDOW_MIN_WIDTH,
)
from app.utils.styles import primary_button_style, secondary_button_style
from client.components.status_banner import StatusBanner
from client.views.recruitment_contracts import (
    CandidateAssessmentController,
    CandidateInvitation,
    CandidateResult,
    ExamDetails,
    ExamQuestion,
)


class CandidateAssessmentScreen(QWidget):
    """Candidate exam workflow; submission and answers always go through Controller."""

    def __init__(
        self,
        controller: CandidateAssessmentController | None = None,
        parent: QWidget | None = None,
        *, monitor_controller=None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumSize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self._controller = controller
        self._monitor_controller = monitor_controller
        self._monitor_session_id = None
        self._monitor_alerts = 0
        self._on_back_cb: Callable[[], None] | None = None
        self._invitations: tuple[CandidateInvitation, ...] = ()
        self._active_invitation: CandidateInvitation | None = None
        self._exam: ExamDetails | None = None
        self._question_index = 0
        self._saved_answers: dict[int, int | tuple[str, str | None]] = {}
        self._draft_answers: dict[int, int | tuple[str, str | None]] = {}
        self._submitted_invitation_ids: set[int] = set()
        self._submission_in_progress = False
        self._submitted = False
        self._result_invitation_id: int | None = None
        self._rendering_question = False
        self._option_buttons: dict[int, QRadioButton] = {}
        self._deadline = None
        self._last_autosave = 0.0
        self._timeout_recorded = False
        self._exam_timer = QTimer(self)
        self._exam_timer.setInterval(1000)
        self._exam_timer.timeout.connect(self._tick_exam)
        self._setup_ui()
        if self._controller is None:
            self._set_unavailable()
        else:
            self.refresh_invitations()

    @property
    def on_back(self) -> Callable[[], None] | None:
        return self._on_back_cb

    @on_back.setter
    def on_back(self, callback: Callable[[], None] | None) -> None:
        self._on_back_cb = callback

    def _setup_ui(self) -> None:
        self.setObjectName("RecruitmentWorkspace")
        self.setStyleSheet(f"""
            QWidget#RecruitmentWorkspace {{ background: {COLOR_OFF_WHITE}; }}
            QTabWidget::pane {{ background: transparent; border: none; }}
            QTabBar::tab {{ background: transparent; color: #61758E;
                padding: 12px 20px; border: none;
                border-bottom: 2px solid transparent; }}
            QTabBar::tab:selected {{ color: #1E4D7B;
                border-bottom: 2px solid {COLOR_NAVY_DARK}; font-weight: 700; }}
            QTabBar::tab:hover {{ color: #1E4D7B; }}
            QTableWidget {{ background: white; alternate-background-color: #F7F9FC;
                gridline-color: #E8EDF4; border: 1px solid #DDE6EF;
                border-radius: 11px; selection-background-color: #E6F1FF;
                selection-color: #112C46; }}
            QHeaderView::section {{ background: #EEF3F9;
                color: #425674; padding: 11px; border: none;
                border-bottom: 1px solid #DFE7F1; font-weight: 600; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 30, 34, 28)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Lời mời và bài thi")
        title.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:25px;font-weight:700;"
        )
        self._back_button = QPushButton("← Quay lại Dashboard")
        self._back_button.setStyleSheet(secondary_button_style(font_size=12))
        self._back_button.clicked.connect(self._handle_back)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self._back_button)
        layout.addLayout(header)

        self._status = StatusBanner()
        layout.addWidget(self._status)

        self._tabs = QTabWidget()
        self._invitations_tab = self._build_invitations_tab()
        self._exam_tab = self._build_exam_tab()
        self._result_tab = self._build_result_tab()
        self._tabs.addTab(self._invitations_tab, "Lời mời")
        self._tabs.addTab(self._exam_tab, "Làm bài")
        self._tabs.addTab(self._result_tab, "Kết quả")
        self._tabs.tabBarClicked.connect(self._refresh_result_tab_clicked)
        layout.addWidget(self._tabs, stretch=1)

    def _build_invitations_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        controls = QHBoxLayout()
        intro = QLabel("Các bài thi được doanh nghiệp gửi cho bạn.")
        intro.setStyleSheet(f"color:{COLOR_TEXT_MUTED};")
        controls.addWidget(intro)
        controls.addStretch()
        self._invitations_refresh = QPushButton("Tải lời mời")
        self._invitations_refresh.setStyleSheet(secondary_button_style(font_size=12))
        self._invitations_refresh.clicked.connect(self.refresh_invitations)
        controls.addWidget(self._invitations_refresh)
        layout.addLayout(controls)

        self._invitations_table = self._make_table(
            ["Doanh nghiệp", "Vị trí", "Bài thi", "Thời lượng", "Trạng thái"]
        )
        self._invitations_table.itemSelectionChanged.connect(
            self._invitation_selection_changed
        )
        layout.addWidget(self._invitations_table, stretch=1)

        actions = QHBoxLayout()
        self._start_exam_button = QPushButton("Mở bài thi")
        self._start_exam_button.setStyleSheet(
            primary_button_style(font_size=12, padding="8px 14px")
        )
        self._start_exam_button.clicked.connect(self._open_selected_exam)
        self._view_result_button = QPushButton("Xem kết quả")
        self._view_result_button.setStyleSheet(secondary_button_style(font_size=12))
        self._view_result_button.clicked.connect(self._view_selected_result)
        actions.addStretch()
        actions.addWidget(self._view_result_button)
        actions.addWidget(self._start_exam_button)
        layout.addLayout(actions)
        self._start_exam_button.setEnabled(False)
        self._view_result_button.setEnabled(False)
        return tab

    def _build_exam_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        # Header: tiêu đề + meta
        self._exam_title = QLabel("Chọn lời mời để tải bài thi.")
        self._exam_title.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:19px;font-weight:700;"
        )
        layout.addWidget(self._exam_title)
        self._exam_meta = QLabel("")
        self._exam_meta.setStyleSheet(f"color:{COLOR_TEXT_MUTED};")
        layout.addWidget(self._exam_meta)
        self._time_label = QLabel("")
        layout.addWidget(self._time_label)
        self._monitor_notice = QLabel("")
        self._monitor_notice.setWordWrap(True)
        self._monitor_notice.setVisible(self._monitor_controller is not None)
        layout.addWidget(self._monitor_notice)

        # Thanh tiến độ
        self._progress_label = QLabel("Chưa có câu trả lời được lưu.")
        layout.addWidget(self._progress_label)
        self._progress = QProgressBar()
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setFormat("%v/%m đáp án đã lưu")
        self._progress.setStyleSheet(
            "QProgressBar{background:#E8EDF4;border-radius:5px;height:10px;}"
            f"QProgressBar::chunk{{background:{COLOR_ACCENT};border-radius:5px;}}"
        )
        layout.addWidget(self._progress)

        # Điều hướng câu hỏi
        question_header = QHBoxLayout()
        self._question_counter = QLabel("")
        self._question_counter.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:15px;font-weight:600;"
        )
        question_header.addWidget(self._question_counter)
        question_header.addStretch()
        self._previous_question = QPushButton("← Câu trước")
        self._previous_question.setStyleSheet(secondary_button_style(font_size=12))
        self._previous_question.clicked.connect(
            lambda: self._show_question(self._question_index - 1)
        )
        self._next_question = QPushButton("Câu tiếp →")
        self._next_question.setStyleSheet(secondary_button_style(font_size=12))
        self._next_question.clicked.connect(
            lambda: self._show_question(self._question_index + 1)
        )
        question_header.addWidget(self._previous_question)
        question_header.addWidget(self._next_question)
        layout.addLayout(question_header)

        # Vùng câu hỏi + options trong QScrollArea
        question_area = QWidget()
        question_area_lay = QVBoxLayout(question_area)
        question_area_lay.setContentsMargins(0, 0, 0, 0)
        question_area_lay.setSpacing(12)

        self._question_prompt = QLabel("")
        self._question_prompt.setWordWrap(True)
        self._question_prompt.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:15px;background:white;"
            "border:1px solid #DCE3EB;border-radius:8px;padding:16px;"
        )
        self._question_prompt.setMinimumHeight(80)
        question_area_lay.addWidget(self._question_prompt)

        self._options_group = QButtonGroup(self)
        self._options_group.setExclusive(True)
        self._options_layout = QVBoxLayout()
        self._options_layout.setSpacing(8)
        question_area_lay.addLayout(self._options_layout)
        question_area_lay.addStretch()

        question_scroll = QScrollArea()
        question_scroll.setWidgetResizable(True)
        question_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        question_scroll.setWidget(question_area)
        layout.addWidget(question_scroll, 1)

        # Nút hành động
        actions = QHBoxLayout()
        self._save_answer_button = QPushButton("Lưu đáp án")
        self._save_answer_button.setStyleSheet(secondary_button_style(font_size=12))
        self._save_answer_button.clicked.connect(self._save_current_answer)
        self._submit_exam_button = QPushButton("Nộp bài")
        self._submit_exam_button.setStyleSheet(
            primary_button_style(font_size=12, padding="8px 18px")
        )
        self._submit_exam_button.clicked.connect(self._submit_exam)
        actions.addStretch()
        actions.addWidget(self._save_answer_button)
        actions.addWidget(self._submit_exam_button)
        layout.addLayout(actions)
        self._set_exam_controls_enabled(False)
        return tab

    def _build_result_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(14)

        controls = QHBoxLayout()
        controls.addStretch()
        self._result_refresh = QPushButton("Tải lại kết quả")
        self._result_refresh.setStyleSheet(secondary_button_style(font_size=12))
        self._result_refresh.clicked.connect(self._refresh_result)
        self._result_refresh.setEnabled(self._controller is not None)
        controls.addWidget(self._result_refresh)
        layout.addLayout(controls)

        # Card kết quả
        result_card = QFrame()
        result_card.setObjectName("ResultCard")
        result_card.setStyleSheet(
            "QFrame#ResultCard{background:white;border:1px solid #DCE3EB;"
            "border-radius:12px;}"
        )
        card_lay = QVBoxLayout(result_card)
        card_lay.setContentsMargins(24, 20, 24, 20)
        card_lay.setSpacing(10)

        self._result_title = QLabel("Chưa chọn kết quả.")
        self._result_title.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:18px;font-weight:700;"
        )
        self._result_title.setWordWrap(True)
        card_lay.addWidget(self._result_title)

        self._result_score = QLabel("")
        self._result_score.setStyleSheet(
            f"color:{COLOR_ACCENT};font-size:28px;font-weight:700;"
        )
        card_lay.addWidget(self._result_score)

        self._result_status = QLabel("")
        self._result_status.setStyleSheet(
            f"color:{COLOR_TEXT_MUTED};font-size:13px;"
        )
        self._result_status.setWordWrap(True)
        card_lay.addWidget(self._result_status)

        self._result_date = QLabel("")
        self._result_date.setStyleSheet(
            f"color:{COLOR_TEXT_MUTED};font-size:12px;"
        )
        self._result_date.setWordWrap(True)
        card_lay.addWidget(self._result_date)

        layout.addWidget(result_card)
        layout.addStretch()
        return tab

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _set_unavailable(self) -> None:
        self._status.set_status(
            "Candidate Assessment Controller chưa được cung cấp. Lời mời và "
            "kết quả không được giả lập; tải, lưu đáp án và nộp bài đã bị khoá.",
            "unavailable",
        )
        for widget in (
            self._invitations_refresh,
            self._invitations_table,
            self._start_exam_button,
            self._view_result_button,
            self._save_answer_button,
            self._submit_exam_button,
        ):
            widget.setEnabled(False)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_monitor()
        if hasattr(self, "_options_group"):
            self._options_group.setExclusive(False)
            for button in list(self._option_buttons.values()):
                self._options_group.removeButton(button)
            self._options_group.setExclusive(True)
        super().closeEvent(event)

    def refresh_invitations(self) -> str | None:
        if self._controller is None:
            self._set_unavailable()
            return self._status.text()
        self._status.set_status("Đang tải lời mời...", "loading")
        result = self._controller.list_invitations()
        if not result.success:
            self._invitations = ()
            self._invitations_table.setRowCount(0)
            self._start_exam_button.setEnabled(False)
            self._view_result_button.setEnabled(False)
            self._status.set_status(
                result.message or "Không thể tải lời mời làm bài.", "error"
            )
            return result.message or "Không thể tải lời mời làm bài."
        self._invitations = tuple(
            replace(invitation, status="completed")
            if invitation.id in self._submitted_invitation_ids
            else invitation
            for invitation in result.items
        )
        self._render_invitations()
        if not self._invitations:
            self._status.set_status("Bạn chưa có lời mời làm bài.", "empty")
        else:
            self._status.set_status(
                f"Đã tải {len(self._invitations)} lời mời.", "success"
            )
        return None

    def _render_invitations(self) -> None:
        self._invitations_table.setRowCount(len(self._invitations))
        for row, invitation in enumerate(self._invitations):
            values = (
                invitation.company_name,
                invitation.position_title,
                invitation.assessment_title,
                f"{invitation.duration_minutes} phút",
                invitation.status,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, invitation.id)
                self._invitations_table.setItem(row, column, item)
        self._invitation_selection_changed()

    def _selected_invitation(self) -> CandidateInvitation | None:
        row = self._invitations_table.currentRow()
        if row < 0:
            return None
        item = self._invitations_table.item(row, 0)
        if item is None:
            return None
        invitation_id = item.data(Qt.ItemDataRole.UserRole)
        return next((i for i in self._invitations if i.id == invitation_id), None)

    def _invitation_selection_changed(self) -> None:
        invitation = self._selected_invitation()
        self._start_exam_button.setEnabled(
            self._controller is not None
            and invitation is not None
            and invitation.id not in self._submitted_invitation_ids
            and invitation.status in ("scheduled", "in_progress")
        )
        self._view_result_button.setEnabled(
            self._controller is not None
            and invitation is not None
            and invitation.status == "completed"
        )

    def _open_selected_exam(self) -> None:
        invitation = self._selected_invitation()
        if self._controller is None or invitation is None:
            self._status.set_status("Chọn lời mời hợp lệ trước.", "error")
            return
        if invitation.id in self._submitted_invitation_ids:
            self._load_result(invitation.id)
            return
        if invitation.status not in ("scheduled", "in_progress"):
            self._status.set_status("Lời mời này không thể mở bài thi.", "error")
            return
        if self._monitor_controller is not None:
            consent = QMessageBox.question(
                self, "Xác nhận giám sát bài thi",
                "Hệ thống sẽ tự động ghi nhận thời điểm rời cửa sổ SkillProof "
                "và gián đoạn phiên thi để doanh nghiệp xem xét. Không ghi màn hình, "
                "camera hoặc âm thanh. Bạn có thể không tham gia hoặc rời bài thi. "
                "Bạn đồng ý bắt đầu/tiếp tục?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if consent != QMessageBox.StandardButton.Yes:
                return
        self._stop_monitor()
        self._active_invitation = None
        self._exam = None
        self._set_exam_controls_enabled(False)
        self._exam_title.setText("Đang tải bài thi...")
        self._question_prompt.clear()
        self._question_counter.clear()
        self._clear_options()
        self._status.set_status("Đang tải bài thi...", "loading")
        response = self._controller.get_exam(invitation.id)
        if not response.success or response.exam is None:
            self.refresh_invitations()
            self._status.set_status(
                response.message or "Không thể tải nội dung bài thi.", "error"
            )
            return
        exam = response.exam
        if exam.invitation_id != invitation.id:
            self._status.set_status(
                "Bài thi trả về không khớp với lời mời đã chọn.", "error"
            )
            return
        if exam.duration_minutes <= 0:
            self._status.set_status(
                "Thời lượng bài thi không hợp lệ.", "error"
            )
            return
        if not exam.questions:
            self._status.set_status("Bài thi chưa có câu hỏi.", "empty")
            return
        question_ids = [question.id for question in exam.questions]
        if len(question_ids) != len(set(question_ids)) or any(
            not question.prompt.strip()
            or question.kind not in ("multiple_choice", "essay", "coding")
            or (question.kind == "multiple_choice" and len(question.options) < 2)
            or (question.kind == "coding" and not question.supported_languages)
            or any(not option.text.strip() for option in question.options)
            or len({option.id for option in question.options})
            != len(question.options)
            for question in exam.questions
        ):
            self._status.set_status(
                "Bài thi có câu hỏi hoặc phương án trả lời không hợp lệ.", "error"
            )
            return
        if self._monitor_controller is not None and not self._start_monitor(exam.session_id):
            return
        self._load_exam(invitation, exam)

    def _load_exam(
        self, invitation: CandidateInvitation, exam: ExamDetails
    ) -> None:
        self._monitor_alerts = 0
        self._monitor_notice.setText("Giám sát tự động đang hoạt động." if self._monitor_session_id is not None else "")
        self._active_invitation = invitation
        self._exam = exam
        self._question_index = 0
        invalid_saved_answer = False
        self._saved_answers = {}
        for question in exam.questions:
            if question.kind != "multiple_choice":
                if question.saved_answer is not None:
                    self._saved_answers[question.id] = (question.saved_answer, question.saved_language)
                continue
            option_ids = {option.id for option in question.options}
            if question.selected_option_id is None:
                continue
            if question.selected_option_id not in option_ids:
                invalid_saved_answer = True
                continue
            self._saved_answers[question.id] = question.selected_option_id
        self._draft_answers = dict(self._saved_answers)
        self._submitted = (
            invitation.status == "completed"
            or invitation.id in self._submitted_invitation_ids
        )
        self._submission_in_progress = False
        self._exam_title.setText(exam.title)
        self._exam_meta.setText(
            f"{exam.duration_minutes} phút · {len(exam.questions)} câu hỏi"
        )
        if not exam.questions:
            self._question_prompt.setText("Bài thi chưa có câu hỏi.")
            self._question_counter.clear()
            self._set_exam_controls_enabled(False)
            self._status.set_status("Bài thi chưa có câu hỏi.", "empty")
            self._tabs.setCurrentWidget(self._exam_tab)
            return
        self._set_exam_controls_enabled(not self._submitted)
        self._show_question(0)
        self._status.set_status(
            "Một đáp án đã lưu không còn hợp lệ; vui lòng chọn lại."
            if invalid_saved_answer
            else "Đã tải bài thi.",
            "error" if invalid_saved_answer else "success",
        )
        self._tabs.setCurrentWidget(self._exam_tab)
        if exam.remaining_seconds is not None and not self._submitted:
            self._deadline = time.monotonic() + max(0, exam.remaining_seconds)
            self._last_autosave = time.monotonic()
            self._timeout_recorded = False
            self._exam_timer.start()
            self._tick_exam()

    def _tick_exam(self):
        if self._deadline is None or self._submitted or self._submission_in_progress:
            return
        remaining = max(0, math.ceil(self._deadline - time.monotonic()))
        self._time_label.setText(f"Thời gian còn lại: {remaining//60:02d}:{remaining%60:02d}")
        self._time_label.setStyleSheet("font-weight:700;color:" + ("#B42318" if remaining <= 60 else "#1E4D7B"))
        if remaining == 0:
            if not self._timeout_recorded and self._monitor_session_id is not None:
                self._monitor_controller.record_timeout(self._monitor_session_id)
                self._timeout_recorded = True
            self._submit_exam(timed_out=True)
        elif time.monotonic() - self._last_autosave >= 5:
            self._last_autosave = time.monotonic()
            self._autosave_drafts()

    def _autosave_drafts(self):
        if self._active_invitation is None or self._exam is None:
            return
        for question_id, draft in list(self._draft_answers.items()):
            if self._saved_answers.get(question_id) == draft:
                continue
            if isinstance(draft, tuple):
                if not draft[0].strip():
                    continue
                result = self._controller.save_written_answer(self._active_invitation.id, question_id, *draft)
            else:
                result = self._controller.save_answer(self._active_invitation.id, question_id, draft)
            if result.success:
                self._saved_answers[question_id] = draft
            else:
                self._status.set_status(result.message or "Chưa lưu được đáp án tự động.", "error")
        self._update_progress()

    def _show_question(self, index: int) -> None:
        if self._exam is None or not self._exam.questions:
            return
        if index < 0 or index >= len(self._exam.questions):
            return
        self._question_index = index
        question = self._exam.questions[index]
        self._question_counter.setText(
            f"Câu {index + 1} / {len(self._exam.questions)}"
        )
        kind_label = {"multiple_choice": "Trắc nghiệm", "essay": "Tự luận", "coding": "Coding"}.get(question.kind, question.kind)
        self._question_prompt.setText(f"{kind_label} · {question.points:g} điểm\n{question.prompt}" if question.kind != "multiple_choice" else question.prompt)
        self._previous_question.setEnabled(index > 0 and not self._submitted)
        self._next_question.setEnabled(
            index < len(self._exam.questions) - 1 and not self._submitted
        )
        self._render_options(question)
        self._update_progress()

    def _render_options(self, question: ExamQuestion) -> None:
        self._clear_options()
        self._rendering_question = True
        selected_id = self._draft_answers.get(question.id)
        if question.kind != "multiple_choice":
            draft = selected_id if isinstance(selected_id, tuple) else ("", None)
            language = QComboBox()
            if question.kind == "coding":
                for name in question.supported_languages:
                    language.addItem(name, name)
                if draft[1] in question.supported_languages:
                    language.setCurrentIndex(language.findData(draft[1]))
                self._options_layout.addWidget(language)
                for sample_in, sample_out in question.public_cases:
                    label = QLabel(f"Ví dụ: Input: {sample_in} → Output: {sample_out}")
                    label.setWordWrap(True)
                    self._options_layout.addWidget(label)
            if question.kind != "coding":
                self._options_layout.addWidget(language)
                language.hide()
            editor = QPlainTextEdit()
            editor.setMinimumHeight(180)
            editor.setPlaceholderText("Nhập mã nguồn" if question.kind == "coding" else "Nhập câu trả lời tự luận")
            editor.setPlainText(draft[0])
            editor.setReadOnly(self._submitted)
            language.setEnabled(not self._submitted)
            self._options_layout.addWidget(editor)
            def changed():
                if not self._rendering_question and not self._submitted:
                    self._draft_answers[question.id] = (editor.toPlainText(), language.currentData() if question.kind == "coding" else None)
                    self._update_progress()
            editor.textChanged.connect(changed)
            language.currentIndexChanged.connect(changed)
            self._rendering_question = False
            return
        for option in question.options:
            button = QRadioButton(option.text)
            button.setProperty("option_id", option.id)
            button.setEnabled(not self._submitted)
            self._options_group.addButton(button, option.id)
            self._options_layout.addWidget(button)
            self._option_buttons[option.id] = button
            button.toggled.connect(
                lambda checked, qid=question.id, oid=option.id: self._option_changed(
                    qid, oid, checked
                )
            )
            if selected_id == option.id:
                button.setChecked(True)
        self._rendering_question = False

    def _clear_options(self) -> None:
        self._rendering_question = True
        for button in self._option_buttons.values():
            self._options_group.removeButton(button)
            button.deleteLater()
        self._option_buttons.clear()
        while self._options_layout.count():
            item = self._options_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._rendering_question = False

    def _option_changed(self, question_id: int, option_id: int, checked: bool) -> None:
        if checked and not self._rendering_question and not self._submitted:
            self._draft_answers[question_id] = option_id
            self._update_progress()
            self._status.set_status(
                "Đáp án đã thay đổi; hãy lưu trước khi nộp bài.", "info"
            )

    def _save_current_answer(self) -> None:
        if (
            self._controller is None
            or self._exam is None
            or self._active_invitation is None
            or self._submitted
            or self._submission_in_progress
        ):
            return
        question = self._exam.questions[self._question_index]
        if question.kind != "multiple_choice":
            draft = self._draft_answers.get(question.id)
            if not isinstance(draft, tuple) or not draft[0].strip():
                self._status.set_status("Nhập câu trả lời trước khi lưu.", "error")
                return
            result = self._controller.save_written_answer(self._active_invitation.id, question.id, *draft)
            if not result.success:
                self._status.set_status(result.message or "Không thể lưu bài làm.", "error")
                return
            self._saved_answers[question.id] = draft
            self._update_progress()
            self._status.set_status("Đã lưu bài làm.", "success")
            return
        option_id = self._options_group.checkedId()
        if option_id < 0:
            self._status.set_status("Chọn một đáp án trước khi lưu.", "error")
            return
        self._status.set_status("Đang lưu đáp án...", "loading")
        result = self._controller.save_answer(
            self._active_invitation.id, question.id, option_id
        )
        if not result.success:
            self._status.set_status(
                result.message or "Không thể lưu đáp án.", "error"
            )
            return
        self._draft_answers[question.id] = option_id
        self._saved_answers[question.id] = option_id
        self._update_progress()
        self._status.set_status("Đáp án đã được lưu.", "success")

    def _update_progress(self) -> None:
        question_count = len(self._exam.questions) if self._exam else 0
        saved_count = sum(
            1
            for question_id, option_id in self._saved_answers.items()
            if self._draft_answers.get(question_id) == option_id
        )
        self._progress.setRange(0, max(1, question_count))
        self._progress.setValue(saved_count)
        self._progress_label.setText(
            f"Đã lưu {saved_count} / {question_count} đáp án"
            + (
                " · Có đáp án chưa lưu"
                if any(
                    self._draft_answers.get(question.id)
                    != self._saved_answers.get(question.id)
                    for question in self._exam.questions
                    if question.id in self._draft_answers
                )
                else ""
            )
        )

    def _start_monitor(self, session_id) -> bool:
        if not session_id:
            self._status.set_status("Không có mã phiên thi để bắt đầu giám sát.", "error")
            return False
        result = self._monitor_controller.start_monitoring(session_id)
        if not result.success:
            self._status.set_status(result.message or "Không thể bắt đầu giám sát.", "error")
            return False
        self._monitor_session_id = session_id
        self._monitor_was_inactive = False
        QApplication.instance().applicationStateChanged.connect(self._monitor_app_state)
        self._monitor_notice.setText("Giám sát tự động đang hoạt động.")
        return True

    def _monitor_app_state(self, state) -> None:
        if self._monitor_session_id is None or self._submission_in_progress:
            return
        if state == Qt.ApplicationState.ApplicationActive:
            self._monitor_was_inactive = False
            return
        if getattr(self, "_monitor_was_inactive", False):
            return
        self._monitor_was_inactive = True
        result = self._monitor_controller.record_focus_lost(self._monitor_session_id)
        if result.success:
            self._monitor_alerts += 1
            self._monitor_notice.setText(f"Đang giám sát · {self._monitor_alerts} cảnh báo trong lượt này")
        else:
            self._monitor_notice.setText(result.message)

    def _stop_monitor(self, *, submitted: bool = False) -> None:
        self._exam_timer.stop()
        self._deadline = None
        session_id = self._monitor_session_id
        if session_id is None:
            return
        self._monitor_session_id = None
        self._monitor_was_inactive = False
        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.disconnect(self._monitor_app_state)
        if submitted:
            self._monitor_notice.setText("Đã kết thúc giám sát cùng bài thi.")
            return
        result = self._monitor_controller.stop_monitoring(session_id)
        self._set_exam_controls_enabled(False)
        self._tabs.setCurrentWidget(self._invitations_tab)
        self._monitor_notice.setText(
            "Đã rời phiên thi. Hãy mở lại lời mời để tiếp tục."
            if result.success else result.message
        )

    def hideEvent(self, event) -> None:  # noqa: N802
        if not event.spontaneous():
            self._stop_monitor()
        super().hideEvent(event)

    def _set_exam_controls_enabled(self, enabled: bool) -> None:
        self._save_answer_button.setEnabled(enabled)
        self._submit_exam_button.setEnabled(enabled)
        self._previous_question.setEnabled(False)
        self._next_question.setEnabled(False)

    def _submit_exam(self, timed_out: bool = False) -> None:
        if (
            self._controller is None
            or self._active_invitation is None
            or self._exam is None
            or self._submitted
            or self._submission_in_progress
        ):
            return
        if not timed_out and any(
            self._draft_answers.get(question.id)
            != self._saved_answers.get(question.id)
            for question in self._exam.questions
            if question.id in self._draft_answers
        ):
            self._status.set_status(
                "Lưu các đáp án đã chọn trước khi nộp bài.", "error"
            )
            return
        if not timed_out and any(q.kind != "multiple_choice" for q in self._exam.questions) and any(q.id not in self._saved_answers for q in self._exam.questions):
            self._status.set_status("Hoàn thành và lưu tất cả câu trắc nghiệm, tự luận và Coding trước khi nộp.", "error")
            return
        if not timed_out:
            answer = QMessageBox.question(
                self,
                "Xác nhận nộp bài",
                "Bạn chắc chắn muốn nộp bài? Sau khi nộp, đáp án sẽ không thể thay đổi.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes or self._submitted or self._submission_in_progress:
                return

        self._submission_in_progress = True
        self._set_exam_controls_enabled(False)
        self._status.set_status("Đang nộp bài...", "loading")
        response = self._controller.submit_exam(self._active_invitation.id)
        self._submission_in_progress = False
        if not response.success:
            self._status.set_status(
                response.message or "Không thể nộp bài.", "error"
            )
            if not timed_out:
                self._set_exam_controls_enabled(True)
                self._show_question(self._question_index)
            return

        self._stop_monitor(submitted=True)
        self._submitted = True
        self._submitted_invitation_ids.add(self._active_invitation.id)
        self._set_exam_controls_enabled(False)
        self._render_options(self._exam.questions[self._question_index])
        invitation_refresh_error = self.refresh_invitations()
        if (
            response.result is not None
            and response.result.invitation_id == self._active_invitation.id
        ):
            self._display_result(response.result)
        elif response.result is not None:
            self._status.set_status(
                "Kết quả trả về không khớp với lời mời đã nộp.", "error"
            )
        else:
            self._load_result(self._active_invitation.id)
        if invitation_refresh_error:
            self._status.set_status(
                f"{self._status.text()} Lời mời chưa thể tải lại: "
                f"{invitation_refresh_error}",
                "error",
            )
        self._tabs.setCurrentWidget(self._result_tab)

    def _view_selected_result(self) -> None:
        invitation = self._selected_invitation()
        if invitation is None or (
            invitation.status != "completed"
            and invitation.id not in self._submitted_invitation_ids
        ):
            self._status.set_status("Chỉ xem được kết quả bài đã hoàn thành.", "error")
            return
        self._load_result(invitation.id)

    def _refresh_result_tab_clicked(self, index: int) -> None:
        if self._tabs.widget(index) is self._result_tab:
            if self._tabs.currentWidget() is self._invitations_tab:
                selected = self._selected_invitation()
                if selected is not None and selected.status == "completed":
                    self._load_result(selected.id)
                    return
            self._refresh_result()

    def _refresh_result(self) -> None:
        invitation_id = self._result_invitation_id
        if invitation_id is None:
            invitation = self._selected_invitation()
            if invitation is not None and (
                invitation.status == "completed" or invitation.id in self._submitted_invitation_ids
            ):
                invitation_id = invitation.id
            else:
                completed = [item for item in self._invitations if item.status == "completed"]
                if len(completed) == 1:
                    invitation_id = completed[0].id
        if invitation_id is None:
            self._status.set_status("Chọn bài đã hoàn thành trong tab Lời mời để xem kết quả.", "info")
            return
        self._load_result(invitation_id)

    def _load_result(self, invitation_id: int) -> None:
        if self._controller is None:
            return
        self._result_invitation_id = invitation_id
        self._status.set_status("Đang tải kết quả...", "loading")
        response = self._controller.get_result(invitation_id)
        if not response.success or response.result is None:
            self._status.set_status(
                response.message or "Không thể tải kết quả bài thi.", "error"
            )
            return
        if response.result.invitation_id != invitation_id:
            self._status.set_status(
                "Kết quả trả về không khớp với lời mời đã chọn.", "error"
            )
            return
        self._display_result(response.result)
        self._tabs.setCurrentWidget(self._result_tab)

    def _display_result(self, result: CandidateResult) -> None:
        self._result_invitation_id = result.invitation_id
        invitation = next(
            (item for item in self._invitations if item.id == result.invitation_id),
            self._active_invitation,
        )
        self._result_title.setText(
            invitation.assessment_title if invitation else "Kết quả bài thi"
        )
        if result.score is None:
            score_text = "Đang chờ chuyên gia chấm" if result.status == "grading" else "Chưa công bố điểm"
        elif result.max_score is None:
            score_text = f"Điểm: {result.score:g}"
        elif result.max_score > 0:
            normalized = 10 * result.score / result.max_score
            score_text = f"Điểm: {normalized:.2f} / 10 (điểm gốc: {result.score:g} / {result.max_score:g})"
        else:
            score_text = "Chưa xác định thang điểm"
        self._result_score.setText(score_text)
        status_text = {"completed": "Đã nộp bài – chờ công bố", "grading": "Chờ chuyên gia chấm", "graded": "Đã chấm – chờ công bố", "released": "Đã công bố"}.get(result.status, result.status)
        if result.status == "released" and result.score is not None and result.max_score:
            status_text += " · " + ("Đạt" if result.score * 100 >= result.max_score * result.pass_percentage else "Không đạt")
            status_text += f" (ngưỡng {result.pass_percentage}%)"
        self._result_status.setText(f"Trạng thái: {status_text}")
        details = [f"Hoàn thành: {result.submitted_at}"] if result.submitted_at else []
        labels = {"multiple_choice": "Trắc nghiệm", "essay": "Tự luận", "coding": "Lập trình"}
        order = {"multiple_choice": 0, "essay": 1, "coding": 2}
        for kind, earned, maximum in sorted(getattr(result, "breakdown", ()), key=lambda row: order.get(row[0], 3)):
            details.append(f"{labels.get(kind, kind)}: {earned:g}/{maximum:g}")
        self._result_date.setText("\n".join(details))
        self._status.set_status(result.message or "Đã tải kết quả.", "success")

    def _handle_back(self) -> None:
        self._stop_monitor()
        if self._on_back_cb is not None:
            self._on_back_cb()

