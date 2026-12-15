"""Interview schedule and evaluation notes view."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QDateTime, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDateTimeEdit,
    QFormLayout,
    QGridLayout,
    QSizePolicy,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.utils.constants import COLOR_OFF_WHITE
from app.utils.styles import secondary_button_style
from client.components.status_banner import StatusBanner
from client.components.workflow_page import add_workflow_header
from client.views.extended_workflow_contracts import InterviewController, InterviewEntry


class InterviewScreen(QWidget):
    """Displays Controller-provided schedules; does not simulate a video call."""

    def __init__(
        self,
        role: str,
        controller: InterviewController | None = None,
        parent: QWidget | None = None,
        # TCP video call support (opt-in — không bắt buộc, không phá giao diện cũ)
        tcp_client: object | None = None,
        session_token: str = "",
    ) -> None:
        super().__init__(parent)
        self._role = role
        self._controller = controller
        self._on_back_cb: Callable[[], None] | None = None
        self._interviews: dict[int, InterviewEntry] = {}
        self._selected: InterviewEntry | None = None
        # TCP video call
        self._tcp_client     = tcp_client
        self._session_token  = session_token
        self._video_screen   = None   # VideoCallScreen instance khi đang gọi
        self.setObjectName("InterviewRoot")
        self.setStyleSheet(f"QWidget#InterviewRoot {{background:{COLOR_OFF_WHITE};}}"
                           "QLabel {background:transparent;border:none;}"
                           "QPushButton {min-height:0px;}"
                           "QSpinBox {min-height:0px;padding:4px 8px;}")
        self._build_ui()
        if controller is None:
            self._status.set_status(
                "Chưa có Interview Controller. Lịch và ghi chú chưa thể tải "
                "hoặc lưu; chưa có cuộc gọi video nào được tạo.",
                "unavailable",
            )
        else:
            self.refresh()

    @property
    def on_back(self) -> Callable[[], None] | None:
        return self._on_back_cb

    @on_back.setter
    def on_back(self, callback: Callable[[], None] | None) -> None:
        self._on_back_cb = callback

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        self._back_button = add_workflow_header(
            layout, "Lịch phỏng vấn", self._handle_back
        )
        self._status = StatusBanner()
        layout.addWidget(self._status)
        toolbar = QHBoxLayout()
        self._refresh_button = QPushButton("Tải lịch")
        self._refresh_button.setStyleSheet(secondary_button_style(font_size=12))
        self._refresh_button.clicked.connect(self.refresh)
        toolbar.addStretch()
        toolbar.addWidget(self._refresh_button)
        layout.addLayout(toolbar)

        # ── Splitter dọc: danh sách (trên) | chi tiết có cuộn (dưới) ────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(
            ["Buổi phỏng vấn", "Ứng viên", "Thời gian", "Trạng thái"]
        )
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setMinimumHeight(160)
        self._table.setWordWrap(True)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(44)
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self._table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        self._table.setColumnWidth(1, 118)
        self._table.setColumnWidth(2, 150)
        self._table.setColumnWidth(3, 105)
        self._table.itemSelectionChanged.connect(self._selection_changed)
        splitter.addWidget(self._table)

        # ── Vùng chi tiết ────────────────────────────────────────────────────
        detail_container = QWidget()
        detail_lay = QVBoxLayout(detail_container)
        detail_lay.setContentsMargins(0, 0, 6, 0)
        detail_lay.setSpacing(10)

        # Liên kết họp + nút tham gia
        link_card = QFrame()
        link_card.setObjectName("InterviewLinkCard")
        link_card.setStyleSheet(
            "QFrame#InterviewLinkCard{background:white;"
            "border:1px solid #DCE3EB;border-radius:8px;}"
        )
        link_lay = QVBoxLayout(link_card)
        link_lay.setSpacing(10)
        self._selected_heading = QLabel("Chọn buổi phỏng vấn")
        self._selected_heading.setWordWrap(True)
        self._selected_heading.setStyleSheet("font-size:17px;font-weight:700;color:#102A43;")
        link_lay.addWidget(self._selected_heading)
        link_lay.setContentsMargins(14, 10, 14, 10)
        self._meeting_link = QLabel("Liên kết họp ngoài: chưa có dữ liệu.")
        self._meeting_link.setWordWrap(True)
        link_lay.addWidget(self._meeting_link)
        self._join_button = QPushButton("Mở link họp ngoài")
        self._join_button.setEnabled(False)
        self._join_button.setStyleSheet(secondary_button_style(font_size=12))
        self._join_button.clicked.connect(self._join_meeting)
        link_lay.addWidget(self._join_button)

        # Nút Video Call nội bộ (TCP-based) — luôn visible, kết nối khi cần
        self._btn_video_call = QPushButton("Gọi video nội bộ")
        self._btn_video_call.setStyleSheet(
            "QPushButton{background:#1A5276;color:white;border:none;"
            "border-radius:6px;padding:7px 14px;font-size:12px;font-weight:600;}"
            "QPushButton:hover{background:#1F618D;}"
            "QPushButton:disabled{background:#E8EDF4;color:#6B7F99;}"
        )
        self._btn_video_call.clicked.connect(self._start_video_call)
        self._btn_video_call.setEnabled(False)   # enable khi chọn lịch valid
        self._btn_video_call.setVisible(True)    # luôn hiển thị
        link_lay.addWidget(self._btn_video_call)
        detail_lay.addWidget(link_card)

        # Company: tạo lịch mới (chỉ hiển thị khi role == "company")
        self._schedule_section = QFrame()
        self._schedule_section.setObjectName("ScheduleCard")
        self._schedule_section.setStyleSheet(
            "QFrame#ScheduleCard{background:white;"
            "border:1px solid #DCE3EB;border-radius:8px;}"
        )
        sc_lay = QVBoxLayout(self._schedule_section)
        sc_lay.setContentsMargins(16, 12, 16, 12)
        sc_lay.setSpacing(8)
        sc_title = QLabel("Đặt lịch phỏng vấn mới")
        sc_title.setStyleSheet("font-size:13px;font-weight:600;color:#132D4D;")
        sc_lay.addWidget(sc_title)
        sc_note = QLabel(
            "Chọn ứng viên và chuyên gia từ danh sách được phép truy cập."
        )
        sc_note.setWordWrap(True)
        sc_note.setStyleSheet("font-size:11px;color:#66768B;")
        sc_lay.addWidget(sc_note)
        schedule_form = QFormLayout()
        schedule_form.setSpacing(8)
        self._candidate_id = QComboBox()
        self._candidate_id.setToolTip("Chọn ứng viên thực có trong danh sách.")
        self._candidate_id.addItem("Chưa có ứng viên", 0)
        self._expert_id = QComboBox()
        self._expert_id.setToolTip("Chọn chuyên gia đã được phân công.")
        self._expert_id.addItem("Không chỉ định", 0)
        if self._role == "company" and callable(getattr(self._controller, "list_scheduling_options", None)):
            options = self._controller.list_scheduling_options()
            for candidate in options.candidates:
                self._candidate_id.addItem(
                    str(candidate.get("label") or candidate.get("name") or "Ứng viên"),
                    int(candidate["id"]),
                )
            for expert in options.experts:
                self._expert_id.addItem(
                    str(expert.get("label") or expert.get("name") or "Chuyên gia"),
                    int(expert["id"]),
                )
        self._interview_title = QLineEdit()
        self._interview_title.setPlaceholderText("Ví dụ: Phỏng vấn kỹ thuật vòng 1")
        self._scheduled_at = QDateTimeEdit()
        self._scheduled_at.setCalendarPopup(True)
        self._scheduled_at.setDateTime(QDateTime.currentDateTime().addDays(1))
        self._schedule_button = QPushButton("Tạo lịch phỏng vấn")
        self._schedule_button.setStyleSheet(secondary_button_style(font_size=12))
        self._schedule_button.clicked.connect(self._schedule_interview)
        schedule_form.addRow("Ứng viên:", self._candidate_id)
        schedule_form.addRow("Chuyên gia:", self._expert_id)
        schedule_form.addRow("Tiêu đề:", self._interview_title)
        schedule_form.addRow("Thời gian:", self._scheduled_at)
        schedule_form.addRow("", self._schedule_button)
        sc_lay.addLayout(schedule_form)
        detail_lay.addWidget(self._schedule_section)

        # Cập nhật trạng thái (company + expert)
        self._status_section = QFrame()
        self._status_section.setObjectName("StatusCard")
        self._status_section.setStyleSheet(
            "QFrame#StatusCard{background:white;"
            "border:1px solid #DCE3EB;border-radius:8px;}"
        )
        st_lay = QHBoxLayout(self._status_section)
        st_lay.setContentsMargins(14, 10, 14, 10)
        st_lay.addWidget(QLabel("Chuyển trạng thái:"))
        self._next_status = QComboBox()
        for label, status in (
            ("Đang diễn ra", "in_progress"),
            ("Hoàn thành", "completed"),
            ("Đã hủy", "cancelled"),
            ("Ứng viên vắng mặt", "no_show"),
        ):
            self._next_status.addItem(label, status)
        self._update_status_button = QPushButton("Cập nhật")
        self._update_status_button.setStyleSheet(secondary_button_style(font_size=12))
        self._update_status_button.clicked.connect(self._update_status)
        st_lay.addWidget(self._next_status, 1)
        st_lay.addWidget(self._update_status_button)
        detail_lay.addWidget(self._status_section)

        # Expert: đánh giá
        self._evaluation_section = QFrame()
        self._evaluation_section.setObjectName("EvalCard")
        self._evaluation_section.setStyleSheet(
            "QFrame#EvalCard{background:white;"
            "border:1px solid #DCE3EB;border-radius:8px;}"
        )
        ev_lay = QVBoxLayout(self._evaluation_section)
        ev_lay.setContentsMargins(16, 12, 16, 12)
        ev_lay.setSpacing(8)
        ev_title = QLabel("Ghi chú đánh giá (chuyên gia)")
        ev_title.setStyleSheet("font-size:13px;font-weight:600;color:#132D4D;")
        ev_lay.addWidget(ev_title)
        self._evaluation_notes = QPlainTextEdit()
        self._evaluation_notes.setPlaceholderText("Nhập nhận xét sau buổi phỏng vấn.")
        self._evaluation_notes.setMinimumHeight(100)
        self._evaluation_notes.setMaximumHeight(150)
        self._evaluation_notes.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        ev_lay.addWidget(self._evaluation_notes)
        # Điểm 4 tiêu chí
        self._scores: list[QSpinBox] = []
        self._score_section = QWidget()
        score_row = QGridLayout(self._score_section)
        score_row.setSpacing(10)
        score_row.setContentsMargins(0, 0, 0, 0)
        for i, criterion in enumerate(("Kỹ thuật", "Giao tiếp", "Giải quyết vấn đề", "Tổng thể")):
            lbl = QLabel(criterion)
            lbl.setStyleSheet("font-size:11px;color:#66768B;")
            sp = QSpinBox()
            sp.setRange(1, 5)
            sp.setValue(3)
            sp.setMinimumWidth(85)
            sp.setFixedHeight(40)
            sp.setSuffix(" / 5")
            self._scores.append(sp)
            field = QVBoxLayout()
            field.setSpacing(4)
            field.addWidget(lbl)
            field.addWidget(sp)
            score_row.addLayout(field, i // 2, i % 2)
        ev_lay.addWidget(self._score_section)
        self._save_button = QPushButton("Lưu ghi chú")
        self._save_button.setStyleSheet(secondary_button_style(font_size=12))
        self._save_button.clicked.connect(self._save_evaluation)
        ev_lay.addWidget(self._save_button, 0, Qt.AlignmentFlag.AlignRight)
        detail_lay.addWidget(self._evaluation_section)
        self._company_evaluations = QLabel("")
        self._company_evaluations.setWordWrap(True)
        self._company_evaluations.setTextFormat(Qt.TextFormat.PlainText)
        self._company_evaluations.setVisible(self._role == "company")
        detail_lay.addWidget(self._company_evaluations)
        detail_lay.addStretch()

        detail_scroll = QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        detail_scroll.setWidget(detail_container)
        splitter.addWidget(detail_scroll)

        detail_scroll.setMinimumWidth(320)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([630, 420])
        layout.addWidget(splitter, 1)

        # ── Trạng thái nút theo role ──────────────────────────────────────────
        self._refresh_button.setEnabled(self._controller is not None)
        self._save_button.setEnabled(False)
        self._join_button.setEnabled(False)
        self._join_button.setVisible(self._role in {"candidate", "company", "expert"})

        if self._role == "candidate":
            self._schedule_section.hide()
            self._evaluation_section.hide()
            # Ẩn trực tiếp từng widget con: Qt isHidden() chỉ phản ánh
            # hide() tường minh trên chính widget đó, không kế thừa từ cha.
            self._evaluation_notes.hide()
            self._save_button.hide()
            self._status_section.hide()
        elif self._role == "company":
            self._schedule_section.show()
            self._status_section.show()
            self._evaluation_section.hide()
            self._evaluation_notes.hide()
            self._save_button.hide()
        else:  # expert
            self._schedule_section.hide()
            self._status_section.show()
            self._evaluation_section.show()

        # Chỉ ẩn/hiện score_section dựa trên role
        self._score_section.setVisible(self._role == "expert")
        self._schedule_button.setEnabled(self._controller is not None)
        self._update_status_button.setEnabled(False)

        # Alias cho backward compat với _show_interview
        self._evaluation_label = ev_title

    def refresh(self) -> None:
        if self._controller is None:
            self._status.set_status(
                "Chưa có Interview Controller; lịch chưa được kết nối.",
                "unavailable",
            )
            return
        self._status.set_status("Đang tải lịch phỏng vấn...", "loading")
        result = self._controller.list_interviews()
        self._table.setRowCount(0)
        self._interviews = {item.id: item for item in result.items}
        self._selected = None
        if not result.success:
            self._status.set_status(
                result.message or "Không thể tải lịch phỏng vấn.", "error"
            )
            self._show_interview(None)
            return
        for item in result.items:
            row = self._table.rowCount()
            self._table.insertRow(row)
            values = (item.title, item.candidate_name, item.scheduled_at.replace("T", " "), {"scheduled": "Đã lên lịch", "in_progress": "Đang diễn ra", "completed": "Hoàn thành", "cancelled": "Đã hủy", "no_show": "Vắng mặt"}.get(item.status, item.status))
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, item.id)
                self._table.setItem(row, column, cell)
        self._status.set_status(
            "" if result.items else "Chưa có lịch phỏng vấn.",
            "info" if result.items else "empty",
        )
        self._show_interview(None)

    def _selection_changed(self) -> None:
        row = self._table.currentRow()
        cell = self._table.item(row, 0) if row >= 0 else None
        interview_id = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        self._show_interview(self._interviews.get(interview_id))

    def _show_interview(self, item: InterviewEntry | None) -> None:
        self._selected = item
        self._selected_heading.setText(item.title if item else "Chọn buổi phỏng vấn")
        self._company_evaluations.clear()
        if item is None:
            self._meeting_link.setText("Liên kết họp ngoài: chưa có dữ liệu.")
            self._evaluation_notes.clear()
            self._save_button.setEnabled(False)
            self._update_status_button.setEnabled(False)
            self._join_button.setEnabled(False)
            self._btn_video_call.setEnabled(False)
            return
        meeting_url = self._meeting_url(item.meeting_url)
        if item.meeting_url and meeting_url is None:
            self._meeting_link.setText(
                "Liên kết họp ngoài không hợp lệ; không thể mở an toàn."
            )
        else:
            self._meeting_link.setText(
                f"Liên kết họp ngoài: {item.meeting_url or 'Chưa được cung cấp.'}"
            )
        if self._role == "company" and callable(getattr(self._controller, "list_interview_evaluations", None)):
            reply = self._controller.list_interview_evaluations(item.id)
            if reply.success:
                summaries = [
                    f"{row.get('expert_name', 'Chuyên gia')} — Tổng thể: {row.get('overall_rating', '?')}/5"
                    f" | Kỹ thuật: {row.get('technical_score', '?')}/5"
                    f" | Giao tiếp: {row.get('communication_score', '?')}/5"
                    f" | Giải quyết vấn đề: {row.get('problem_solving_score', '?')}/5"
                    f"\n{row.get('feedback') or ''}"
                    for row in reply.data
                ]
                self._company_evaluations.setText("Đánh giá của chuyên gia:\n" + "\n".join(summaries)
                                                  if summaries else "Chưa có nhận xét phỏng vấn của chuyên gia.")
            else:
                self._company_evaluations.setText(reply.message)
        # Ghi chú đánh giá là dữ liệu nội bộ của expert: chỉ nạp vào UI
        # cho đúng role. Candidate và company không được nhận nội dung này,
        # kể cả khi widget đã bị ẩn.
        if self._role == "expert":
            self._evaluation_notes.setPlainText(item.evaluation_notes)
        else:
            self._evaluation_notes.clear()
        self._join_button.setEnabled(
            self._role in {"candidate", "company", "expert"}
            and self._controller is not None
            and meeting_url is not None
            and item.status in {"scheduled", "in_progress"}
        )
        # Nút Video Call nội bộ — hiện khi có TCP client và interview đúng trạng thái
        self._btn_video_call.setEnabled(
            bool(self._tcp_client and self._session_token)
            and item.status in {"scheduled", "in_progress"}
            and self._role in {"candidate", "company", "expert"}
        )
        self._save_button.setEnabled(
            self._controller is not None
            and self._role == "expert"
            and item.status in {"in_progress", "completed"}
        )
        self._update_status_button.setEnabled(
            self._controller is not None
            and self._role in {"company", "expert"}
            and item.status in {"scheduled", "in_progress"}
        )

    def _save_evaluation(self) -> None:
        if (
            self._controller is None
            or self._selected is None
            or self._role != "expert"
        ):
            return
        result = self._controller.save_evaluation(
            self._selected.id,
            self._evaluation_notes.toPlainText().strip(),
            *(score.value() for score in self._scores),
        )
        self._status.set_status(
            result.message or (
                "Đã lưu ghi chú đánh giá."
                if result.success
                else "Không thể lưu ghi chú."
            ),
            "success" if result.success else "error",
        )
        if result.success:
            self.refresh()

    def _schedule_interview(self) -> None:
        if self._controller is None or self._role != "company":
            return
        title = self._interview_title.text().strip()
        if not title:
            self._status.set_status("Nhập tiêu đề buổi phỏng vấn.", "error")
            return
        scheduled_at = self._scheduled_at.dateTime().toString(
            "yyyy-MM-dd'T'HH:mm:ss"
        )
        candidate_id = int(self._candidate_id.currentData() or 0)
        expert_id = int(self._expert_id.currentData() or 0)
        if candidate_id <= 0:
            self._status.set_status("Chọn ứng viên trước khi tạo lịch.", "error")
            return
        result = self._controller.schedule_interview(
            candidate_id,
            title,
            scheduled_at,
            (expert_id,) if expert_id > 0 else (),
        )
        self._status.set_status(
            result.message or (
                "Đã tạo lịch phỏng vấn."
                if result.success
                else "Không thể tạo lịch phỏng vấn."
            ),
            "success" if result.success else "error",
        )
        if result.success:
            self._interview_title.clear()
            self.refresh()

    def _update_status(self) -> None:
        if self._controller is None or self._selected is None:
            return
        result = self._controller.update_status(
            self._selected.id, self._next_status.currentData()
        )
        self._status.set_status(
            result.message or (
                "Đã cập nhật trạng thái."
                if result.success
                else "Không thể cập nhật trạng thái."
            ),
            "success" if result.success else "error",
        )
        if result.success:
            self.refresh()

    @staticmethod
    def _meeting_url(value: str) -> QUrl | None:
        url = QUrl(value.strip())
        if (
            not url.isValid()
            or url.scheme().lower() not in {"http", "https"}
            or not url.host()
        ):
            return None
        return url

    def _join_meeting(self) -> None:
        if self._selected is None or self._role not in {
            "candidate",
            "company",
            "expert",
        }:
            self._status.set_status(
                "Bạn không có quyền tham gia buổi phỏng vấn này.", "error"
            )
            return
        if self._selected.status not in {"scheduled", "in_progress"}:
            self._status.set_status(
                "Buổi phỏng vấn hiện không ở trạng thái có thể tham gia.",
                "unavailable",
            )
            return
        url = self._meeting_url(self._selected.meeting_url)
        if url is None:
            self._status.set_status(
                "Buổi phỏng vấn chưa có liên kết HTTPS/HTTP hợp lệ.", "unavailable"
            )
            return
        if not QDesktopServices.openUrl(url):
            self._status.set_status(
                "Không thể mở liên kết họp bằng trình duyệt hệ thống.", "error"
            )
            return
        self._status.set_status(
            "Đã mở liên kết phỏng vấn trong trình duyệt hệ thống.", "success"
        )

    def _start_video_call(self) -> None:
        """Mở VideoCallScreen để gọi video nội bộ qua TCP.

        Luồng:
        1. Kiểm tra TCP session qua DesktopTcpSession singleton
        2. Nếu mất kết nối, yêu cầu đăng nhập lại
        3. Sau khi có session, mở VideoCallScreen
        """
        if not self._selected:
            self._status.set_status(
                "Chọn một lịch phỏng vấn trước khi bắt đầu cuộc gọi.", "error"
            )
            return

        if self._selected.status not in {"scheduled", "in_progress"} or self._role not in {"candidate", "company", "expert"}:
            self._status.set_status("Lịch phỏng vấn không còn khả dụng.", "error")
            return

        # Kiểm tra TCP session production
        from client.network.desktop_tcp_session import DesktopTcpSession
        tcp_sess = DesktopTcpSession.instance()

        if not tcp_sess.is_connected:
            self._status.set_status("Mất kết nối máy chủ. Vui lòng đăng nhập lại.", "error")
            self._btn_video_call.setEnabled(False)
            return

        session_token = tcp_sess.get_token()

        if not tcp_sess.get_client() or not session_token:
            self._status.set_status("Không thể lấy TCP session.", "error")
            return

        # Cập nhật instance attributes để _start_video_call_with_session
        self._tcp_client    = tcp_sess
        self._session_token = session_token

        from client.views.video_call_screen import VideoCallScreen

        if self._video_screen is not None:
            self._video_screen.show()
            self._video_screen.raise_()
            return

        # Tách cặp cổng theo vai trò để hai tiến trình trên cùng máy không tranh cổng.
        video_port = {"company": 7001, "candidate": 7003, "expert": 7005}[self._role]
        self._video_screen = VideoCallScreen(
            session_token   = self._session_token,
            interview_id    = self._selected.id,
            interview_title = self._selected.title,
            candidate_name  = self._selected.candidate_name,
            my_role         = self._role,
            tcp_client      = self._tcp_client,
            video_port      = video_port,
            audio_port      = video_port + 1,
        )
        self._video_screen.on_ended = self._on_video_call_ended
        self._video_screen.setWindowTitle(
            f"Video Call — {self._selected.title}"
        )
        self._video_screen.show()

    def _on_video_call_ended(self) -> None:
        """Dọn dẹp sau khi cuộc gọi kết thúc."""
        screen, self._video_screen = self._video_screen, None
        if screen is not None:
            screen.on_ended = None
            screen.hide()
            screen.deleteLater()
        self._status.set_status(
            "Cuộc gọi video đã kết thúc.", "info"
        )

    def cleanup_video_call(self) -> None:
        if self._video_screen is not None:
            self._video_screen.close()

    def _handle_back(self) -> None:
        self.cleanup_video_call()
        if self._on_back_cb is not None:
            self._on_back_cb()


