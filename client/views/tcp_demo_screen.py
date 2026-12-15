"""Shared TCP connection diagnostics for the authenticated Desktop session."""

from __future__ import annotations

import csv
import threading
import time
from queue import Empty, SimpleQueue

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from client.network.desktop_tcp_session import DesktopTcpSession


_ACTION_LABELS = {
    "LOGIN": "Đăng nhập", "LOGOUT": "Đăng xuất", "REGISTER": "Đăng ký",
    "PING": "Kiểm tra kết nối / heartbeat", "SERVER_INFO": "Thông tin máy chủ",
    "POSITION_CREATE": "Tạo vị trí tuyển dụng", "POSITION_LIST": "Danh sách vị trí",
    "POSITION_UPDATE": "Cập nhật vị trí tuyển dụng",
    "MARKETPLACE_BROWSE_JOBS": "Tìm việc làm", "MARKETPLACE_APPLY": "Nộp hồ sơ ứng tuyển",
    "MARKETPLACE_APPLICANTS": "Xem hồ sơ ứng tuyển", "MARKETPLACE_MY_APPLICATIONS": "Xem đơn của tôi",
    "MARKETPLACE_SAVED_JOBS": "Xem việc đã lưu",
    "EXAM_BANK_LIST": "Xem ngân hàng câu hỏi", "EXAM_BANK_ADD": "Thêm câu hỏi",
    "EXAM_BANK_PYTHON_SAMPLE": "Thêm bộ câu hỏi mẫu",
    "EXAM_BANK_CREATE_PAPER": "Tạo bài thi", "EXAM_LIST_INVITATIONS": "Tải lời mời thi",
    "EXAM_LIST_COMPANY": "Xem bài thi doanh nghiệp",
    "LIST_MY_INTERVIEWS": "Xem lịch phỏng vấn", "SCHEDULE_INTERVIEW": "Lên lịch phỏng vấn",
    "JOIN_CALL": "Tham gia cuộc gọi", "LEAVE_CALL": "Rời cuộc gọi",
    "UPDATE_INTERVIEW_STATUS": "Cập nhật trạng thái phỏng vấn",
    "SUBMIT_INTERVIEW_EVALUATION": "Gửi đánh giá phỏng vấn",
    "PROFILE_GET": "Xem hồ sơ", "PROFILE_SAVE": "Lưu hồ sơ",
    "MARKETPLACE_APPLICATION_DETAIL": "Xem chi tiết hồ sơ",
    "MARKETPLACE_APPLICATION_DOWNLOAD": "Mở tài liệu ứng tuyển",
    "MARKETPLACE_SHARE_DOCUMENTS": "Chia sẻ CV và bảng điểm",
    "MARKETPLACE_SCREENING_NOTE": "Lưu ghi chú sơ tuyển",
    "MARKETPLACE_UPDATE_APPLICATION_STATUS": "Cập nhật sơ tuyển",
    "MARKETPLACE_INVITE_APPLICANT_TO_EXAM": "Mời ứng viên làm bài",
    "MARKETPLACE_SCHEDULE_APPLICATION_INTERVIEW": "Lên lịch phỏng vấn ứng viên",
    "MARKETPLACE_DECIDE_AFTER_INTERVIEW": "Quyết định tuyển dụng",
    "MARKETPLACE_RESPOND_OFFER": "Phản hồi đề nghị tuyển dụng",
    "EXAM_OPEN": "Bắt đầu bài thi", "EXAM_SUBMIT": "Nộp bài thi",
    "EXAM_SAVE_ANSWER": "Lưu đáp án", "EXAM_SAVE_WRITTEN": "Lưu bài tự luận / coding",
    "EXAM_RESULT": "Xem kết quả thi", "EXAM_RELEASE_RESULTS": "Công bố kết quả",
    "ADMIN_STATISTICS": "Xem thống kê quản trị",
    "ADMIN_LIST_USERS": "Danh sách người dùng", "ADMIN_LIST_SKILLS": "Danh mục kỹ năng",
    "DIRECT_INVITE_SEND": "Gửi lời mời tuyển dụng", "DIRECT_INVITE_RESPOND": "Phản hồi lời mời",
}
_ROLES = {"admin": "Quản trị viên", "candidate": "Ứng viên",
          "company": "Doanh nghiệp", "expert": "Chuyên gia", "": "Chưa xác thực"}

def _action_label(action):
    return _ACTION_LABELS.get(action, action)

class TCPDemoScreen(QWidget):
    """Connection diagnostics. It never creates or logs into another TCP session."""

    ping_result = Signal(bool, float, str)
    server_info_result = Signal(bool, object, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.on_back = None
        self._closed = False
        self.setObjectName("TCPDiagnosticRoot")
        self._session = DesktopTcpSession.instance()
        self.ping_result.connect(self._handle_ping_result)
        self.server_info_result.connect(self._handle_server_info_result)
        self._results = SimpleQueue()
        self._activity_pending = False
        self._activity_next = 0.0
        self._server_history = False
        self._history_token = None
        self._entries = []
        self._visible_entries = []
        self._build_ui()
        # Workers only write Python data to the queue; never touch a QObject
        # which can be deleted while a network response is still in flight.
        self._result_timer = QTimer(self)
        self._result_timer.setInterval(50)
        self._result_timer.timeout.connect(self._drain_results)
        self._result_timer.start()
        self._history_timer = QTimer(self)
        self._history_timer.setInterval(500)
        self._history_timer.timeout.connect(self._poll_history)
        self._history_timer.start()
        self.refresh()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QWidget#TCPDiagnosticRoot {background:#F7F9FC;}
            QLabel {background:transparent;border:none;color:#334155;}
            QLabel#MonitorTitle {font-size:26px;font-weight:700;color:#102A43;}
            QLabel#MetricValue {font-size:26px;font-weight:700;color:#102A43;}
            QLabel#MetricLabel {font-size:12px;font-weight:600;color:#52677D;}
            QPushButton {background:white;border:1px solid #CBD5E1;border-radius:6px;
                color:#234D79;padding:4px 12px;min-height:0px;font-weight:600;}
            QPushButton:hover {background:#EAF2FF;border-color:#93B5E6;}
            QPushButton#MonitorPrimary {background:#2563EB;color:white;border:1px solid #2563EB;}
            QPushButton#MonitorPrimary:hover {background:#1D4ED8;}
            QPushButton:disabled, QPushButton#MonitorPrimary:disabled {
                background:#EFF3F7;color:#94A3B8;border:1px solid #DFE6EE;}
            QLineEdit, QComboBox {background:white;border:1px solid #CBD5E1;
                border-radius:6px;padding:4px 8px;min-height:0px;}
            QTableWidget {background:white;alternate-background-color:#F5F8FC;
                border:1px solid #E2E8F0;border-radius:6px;gridline-color:transparent;
                selection-background-color:#DBEAFE;selection-color:#102A43;}
            QHeaderView::section {background:#EAF0F6;color:#334E68;border:0;
                border-bottom:1px solid #DCE4ED;padding:8px;font-weight:600;}
            QPlainTextEdit {background:#F0F4F8;border:none;border-radius:0;
                color:#334155;padding:6px;font-size:12px;min-height:0px;}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        title = QLabel("TCP Activity Monitor")
        title.setObjectName("MonitorTitle")
        heading.addWidget(title)
        self._scope_label = QLabel("Nhật ký Client hiện tại")
        heading.addWidget(self._scope_label)
        header.addLayout(heading, 1)
        self._btn_back = self._button("Quay lại Dashboard", self._handle_back)
        header.addWidget(self._btn_back)
        root.addLayout(header)

        connection = QHBoxLayout()
        connection.setSpacing(10)
        self._status_badge = QLabel("Đang kiểm tra")
        connection.addWidget(self._status_badge)
        self._host_label = QLabel()
        connection.addWidget(self._host_label, 1)
        self._btn_ping = self._button("Kiểm tra kết nối", self.check_connection, True)
        self._btn_refresh = self._button("Làm mới thông tin", self.refresh)
        connection.addWidget(self._btn_ping)
        connection.addWidget(self._btn_refresh)
        root.addLayout(connection)
        self._account_label = QLabel()
        self._server_label = QLabel()
        self._latency_label = QLabel()
        for label in (self._account_label, self._server_label, self._latency_label):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        info = QHBoxLayout()
        info.addWidget(self._account_label, 2)
        info.addWidget(self._server_label, 2)
        info.addWidget(self._latency_label, 1)
        root.addLayout(info)
        root.addWidget(self._divider())

        metrics = QHBoxLayout()
        self._metrics = {}
        for key, caption in (
            ("total", "Yêu cầu đã ghi"), ("success", "Thành công"),
            ("failed", "Thất bại"), ("average", "Độ trễ trung bình"),
            ("connections", "Kết nối TCP"),
        ):
            column = QVBoxLayout()
            column.setSpacing(4)
            label = QLabel(caption)
            label.setObjectName("MetricLabel")
            value = QLabel("—")
            value.setObjectName("MetricValue")
            if key in ("success", "failed"):
                value.setStyleSheet("font-size:26px;font-weight:700;color:" + ("#087F5B" if key == "success" else "#B42318") + ";")
            column.addWidget(label)
            column.addWidget(value)
            self._metrics[key] = value
            metrics.addLayout(column, 1)
        root.addLayout(metrics)
        root.addWidget(self._divider())

        tools = QHBoxLayout()
        log_title = QLabel("Nhật ký hoạt động")
        log_title.setStyleSheet("font-size:17px;font-weight:700;color:#102A43;")
        tools.addWidget(log_title)
        tools.addStretch()
        self._action_filter = QLineEdit()
        self._action_filter.setPlaceholderText("Tìm tài khoản, hoạt động, Request ID")
        self._action_filter.setMinimumWidth(170)
        self._action_filter.setFixedHeight(36)
        self._action_filter.textChanged.connect(self._apply_filter)
        tools.addWidget(self._action_filter, 1)
        self._role_filter = QComboBox()
        self._role_filter.addItem("Tất cả vai trò", None)
        for role, label in _ROLES.items():
            self._role_filter.addItem(label, role)
        self._role_filter.setFixedHeight(36)
        self._role_filter.currentIndexChanged.connect(self._apply_filter)
        tools.addWidget(self._role_filter)
        self._status_filter = QComboBox()
        self._status_filter.addItem("Tất cả trạng thái", None)
        self._status_filter.addItem("Thành công", True)
        self._status_filter.addItem("Thất bại", False)
        self._status_filter.setFixedHeight(36)
        self._status_filter.currentIndexChanged.connect(self._apply_filter)
        tools.addWidget(self._status_filter)
        self._export_button = self._button("Xuất CSV", self._export_csv)
        tools.addWidget(self._export_button)
        root.addLayout(tools)

        self._log_table = QTableWidget(0, 6)
        self._log_table.setHorizontalHeaderLabels(
            ["Thời gian", "Tài khoản", "Vai trò", "Hoạt động / Action", "Kết quả", "ms"])
        self._log_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._log_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._log_table.setAlternatingRowColors(True)
        self._log_table.setShowGrid(False)
        self._log_table.verticalHeader().setVisible(False)
        self._log_table.verticalHeader().setDefaultSectionSize(36)
        h = self._log_table.horizontalHeader()
        for i in (0, 2, 4, 5):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._log_table.itemSelectionChanged.connect(self._render_details)
        root.addWidget(self._log_table, 1)

        self._log_summary = QLabel("Chưa có dữ liệu")
        root.addWidget(self._log_summary)
        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setFixedHeight(135)
        self._log_view.setPlaceholderText("Chọn một dòng để xem trường gửi đi, trường phản hồi và mã đối chiếu.")
        root.addWidget(self._log_view)

        self._tabs = None
        self._host_edit = None
        self._port_edit = None
        self._btn_connect = self._btn_ping
        self._btn_sinfo = self._btn_refresh

    @staticmethod
    def _divider():
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#E2E8F0;border:none;")
        return line

    @staticmethod
    def _button(text, callback, primary=False):
        button = QPushButton(text)
        button.setFixedHeight(36)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if primary:
            button.setObjectName("MonitorPrimary")
        button.clicked.connect(callback)
        return button

    def refresh(self) -> None:
        if self._closed:
            return
        connected = self._session.is_connected
        user = self._session.get_user()
        self._status_badge.setText("Đã kết nối" if connected else "Mất kết nối")
        self._status_badge.setStyleSheet(
            "background:transparent;color:#166534;border:none;"
            "padding:6px 12px;font-weight:700;"
            if connected
            else "background:transparent;color:#991B1B;border:none;"
            "padding:6px 12px;font-weight:700;"
        )
        self._host_label.setText(
            f"Máy chủ: {self._session.host}:{self._session.port}"
        )
        self._account_label.setText(
            f"Tài khoản: {user.get('full_name') or user.get('email') or 'Chưa đăng nhập'}"
            f"  •  Vai trò: {user.get('role') or 'Chưa xác định'}"
        )
        self._latency_label.setText("Độ trễ PING: chưa kiểm tra")
        self._server_label.setText(
            "Thông tin Server: chưa cập nhật"
        )
        if not self._server_history:
            self._entries = self._local_entries()
        self._apply_filter()
        if self._session.is_connected:
            self._request_server_info()
            self._request_activity()

    def _poll_history(self):
        if self._closed:
            return
        if self._history_token != self._session.get_token():
            self._history_token = self._session.get_token()
            self._server_history = False
            self._entries = []
            self._metrics["connections"].setText("—")
            self._scope_label.setText("Nhật ký Client hiện tại")
            self._apply_filter()
        self._render_log()
        if self._session.is_connected:
            self._request_activity()
        if not self._session.is_connected:
            self._status_badge.setText("Mất kết nối")
            self._status_badge.setStyleSheet("color:#B42318;font-weight:700;border:none;")

    def _local_entries(self):
        return [e for e in self._session.get_request_log()
                if e.get("action") != "TCP_ACTIVITY_LIST"]

    def _request_activity(self):
        token = self._session.get_token()
        if not token or self._activity_pending or time.monotonic() < self._activity_next:
            return
        self._history_token = token
        self._activity_pending = True
        self._activity_next = time.monotonic() + 2.0
        session, results = self._session, self._results
        def work():
            try:
                response = session.send("TCP_ACTIVITY_LIST", expected_token=token)
                results.put(("activity", response.success, (token, response.data), ""))
            except Exception:
                results.put(("activity", False, (token, None), ""))
        threading.Thread(target=work, daemon=True, name="TCPActivityMonitor").start()

    def _handle_activity(self, success, value):
        self._activity_pending = False
        token, data = value
        if token != self._session.get_token():
            return
        if success and isinstance(data, dict) and isinstance(data.get("entries"), list):
            self._server_history = True
            self._entries = data["entries"]
            self._metrics["connections"].setText(str(data.get("active_connections", "—")))
            self._scope_label.setText("Server · Toàn bộ tài khoản (Admin)" if data.get("scope") == "all"
                                      else "Server · Hoạt động của tài khoản hiện tại")
            self._apply_filter()
        else:
            self._server_history = False
            self._metrics["connections"].setText("—")
            self._scope_label.setText("Nhật ký Client hiện tại · chưa tải được nhật ký Server")
            self._entries = self._local_entries()
            self._apply_filter()

    def _render_log(self) -> None:
        if self._server_history:
            return
        entries = self._local_entries()
        if entries == self._entries:
            return
        self._entries = entries
        self._apply_filter()

    def _apply_filter(self, *_):
        if self._closed:
            return
        entries = self._entries
        ok = sum(bool(entry.get("success")) for entry in entries)
        self._metrics["total"].setText(str(len(entries)))
        self._metrics["success"].setText(f"{ok} ({100*ok/len(entries):.0f}%)" if entries else "0")
        self._metrics["failed"].setText(str(len(entries) - ok))
        delays = [e["latency_ms"] for e in entries if isinstance(e.get("latency_ms"), (int, float))]
        self._metrics["average"].setText(f"{sum(delays)/len(delays):.1f} ms" if delays else "—")
        query = self._action_filter.text().strip().casefold()
        state = self._status_filter.currentData()
        role = self._role_filter.currentData()
        row = self._log_table.currentRow()
        selected = self._visible_entries[row].get("request_id") if 0 <= row < len(self._visible_entries) else None
        self._visible_entries = [
            e for e in entries if (state is None or bool(e.get("success")) == state)
            and (role is None or e.get("role", "") == role)
            and (not query or query in " ".join(str(v) for v in (e.get("action", ""),
                 _action_label(e.get("action", "")), e.get("request_id", ""), e.get("account", ""),
                 e.get("email", ""), e.get("peer", ""))).casefold())
        ]
        self._log_table.blockSignals(True)
        try:
            self._log_table.clearContents()
            self._log_table.setRowCount(len(self._visible_entries))
            self._log_table.clearSelection()
            selected_row = -1
            for index, entry in enumerate(self._visible_entries):
                ts = str(entry.get("timestamp") or "—")
                time_display = ts[11:23] if len(ts) >= 23 else ts
                success = bool(entry.get("success"))
                result = "Thành công" if success else ("Lỗi Server" if entry.get("response_received") else "Lỗi TCP")
                action = str(entry.get("action") or "—")
                values = (time_display, str(entry.get("account") or "Phiên Client"),
                          _ROLES.get(entry.get("role"), "—"),
                          f"{_action_label(action)} · {action}" if _action_label(action) != action else action,
                          result, str(entry.get("latency_ms", "—")))
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(ts if col == 0 else value)
                    if col == 4:
                        item.setForeground(QColor("#087F5B" if success else "#B42318"))
                    if col == 5:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._log_table.setItem(index, col, item)
                if selected and entry.get("request_id") == selected:
                    selected_row = index
            if selected_row >= 0:
                self._log_table.selectRow(selected_row)
            else:
                self._log_table.setCurrentCell(-1, -1)
        finally:
            self._log_table.blockSignals(False)
        self._log_summary.setText(
            f"Hiển thị {len(self._visible_entries)} / {len(entries)} yêu cầu gần nhất · "
            + ("Server: tối đa 500, cập nhật 2 giây" if self._server_history else "Client: tối đa 100"))
        self._export_button.setEnabled(bool(self._visible_entries))
        self._render_details()

    def _render_details(self):
        row = self._log_table.currentRow()
        if not 0 <= row < len(self._visible_entries) or not self._log_table.selectedItems():
            self._log_view.clear()
            return
        entry = self._visible_entries[row]
        fields = list((entry.get("payload") or {}).keys())
        response = entry.get("response_fields") or []
        outcome = ("Thành công" if entry.get("success") else "Server báo lỗi"
                   if entry.get("response_received") else "Không nhận được phản hồi hợp lệ")
        ids = entry.get("object_ids") or {}
        self._log_view.setPlainText(
            f"Tài khoản: {entry.get('account') or 'Phiên Client'} | {entry.get('email') or '—'} | "
            f"Vai trò: {_ROLES.get(entry.get('role'), '—')} | Client: {entry.get('peer') or '—'}\n"
            f"Nghiệp vụ: {_action_label(entry.get('action', ''))} | "
            f"Mã đối tượng: {', '.join(f'{key}={value}' for key,value in ids.items()) or '—'}\n"
            f"Request ID: {entry.get('request_id') or '—'}   |   {entry.get('timestamp') or '—'}\n"
            f"Client → Server: {entry.get('action')}   |   Trường gửi: {', '.join(fields) or 'không có'}\n"
            f"Server → Client: {outcome} ({entry.get('error') or 'OK'})"
            f"   |   Trường phản hồi: {', '.join(response) or 'không có'}"
        )

    @staticmethod
    def _csv_cell(value):
        text = str(value if value is not None else "")
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text

    def _write_csv(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["timestamp", "action", "request_id", "success", "latency_ms",
                             "response_received", "error", "request_fields", "response_fields",
                             "user_id", "account", "email", "role", "peer", "object_ids"])
            for e in self._visible_entries:
                row = [e.get(k) for k in ("timestamp", "action", "request_id", "success",
                                         "latency_ms", "response_received", "error")]
                row.extend([", ".join((e.get("payload") or {}).keys()),
                            ", ".join(e.get("response_fields") or [])])
                row.extend([e.get(k) for k in ("user_id", "account", "email", "role", "peer", "object_ids")])
                writer.writerow([self._csv_cell(value) for value in row])

    def _export_csv(self):
        if not self._visible_entries:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Xuất nhật ký TCP", "skillproof_tcp_log.csv", "CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            self._write_csv(path)
        except OSError as exc:
            QMessageBox.warning(self, "Không thể xuất nhật ký", str(exc))
        else:
            QMessageBox.information(self, "Xuất nhật ký", "Đã lưu dữ liệu đang hiển thị.")

    def _request_server_info(self) -> None:
        results = self._results
        self._session.server_info_async(
            lambda success, data, error: results.put(("info", success, data or {}, error))
        )

    def _drain_results(self) -> None:
        if self._closed:
            return
        while True:
            try:
                kind, success, value, message = self._results.get_nowait()
            except Empty:
                break
            if kind == "activity":
                self._handle_activity(success, value)
            elif kind == "ping":
                self.ping_result.emit(success, value, message)
            else:
                self.server_info_result.emit(success, value, message)

    def check_connection(self) -> None:
        if self._closed:
            return
        self._btn_ping.setEnabled(False)
        self._btn_ping.setText("Đang kiểm tra...")
        results = self._results
        self._session.ping_async(
            lambda success, latency, message: results.put(("ping", success, latency, message))
        )
        self._request_server_info()

    def _handle_server_info_result(
        self,
        success: bool,
        data: dict | None,
        error: str,
    ) -> None:
        if self._closed:
            return
        if success and data:
            self._server_label.setText(
                f"Thông tin Server: {data.get('app_name','SkillProof')} "
                f"{data.get('app_version','')} · "
                f"Phiên hoạt động: {data.get('active_sessions',0)}"
            )
        elif error:
            self._server_label.setText(f"Thông tin Server: {error}")

    def _handle_ping_result(self, success: bool, latency: float, message: str) -> None:
        if self._closed:
            return
        self._btn_ping.setEnabled(True)
        self._btn_ping.setText("Kiểm tra kết nối")
        if success:
            self._status_badge.setText("Đã kết nối")
            self._status_badge.setStyleSheet(
                "background:transparent;color:#166534;border:none;"
                "padding:6px 12px;font-weight:700;"
            )
            self._latency_label.setText(f"Độ trễ PING: {latency:.1f} ms")
            # SERVER_INFO owns the server description; PING only updates latency.
        else:
            self._status_badge.setText("Mất kết nối")
            self._status_badge.setStyleSheet(
                "background:transparent;color:#991B1B;border:none;"
                "padding:6px 12px;font-weight:700;"
            )
            self._latency_label.setText("Độ trễ PING: không xác định")
            self._server_label.setText(f"Thông tin Server: {message}")
        self._render_log()

    def cleanup(self) -> None:
        self._closed = True
        self._result_timer.stop()
        self._history_timer.stop()
        self.on_back = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self.cleanup()
        super().closeEvent(event)

    def _handle_back(self) -> None:
        if callable(self.on_back):
            self.on_back()

