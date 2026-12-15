"""Shared TCP connection diagnostics for the authenticated Desktop session."""

from __future__ import annotations

import csv
from queue import Empty, SimpleQueue

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from client.network.desktop_tcp_session import DesktopTcpSession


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
        title = QLabel("TCP Network Monitor")
        title.setObjectName("MonitorTitle")
        heading.addWidget(title)
        heading.addWidget(QLabel("Theo dõi giao tiếp Client – Server của phiên hiện tại"))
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
        log_title = QLabel("Nhật ký Request / Response")
        log_title.setStyleSheet("font-size:17px;font-weight:700;color:#102A43;")
        tools.addWidget(log_title)
        tools.addStretch()
        self._action_filter = QLineEdit()
        self._action_filter.setPlaceholderText("Tìm Action hoặc Request ID")
        self._action_filter.setMinimumWidth(170)
        self._action_filter.setFixedHeight(36)
        self._action_filter.textChanged.connect(self._apply_filter)
        tools.addWidget(self._action_filter, 1)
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

        self._log_table = QTableWidget(0, 5)
        self._log_table.setHorizontalHeaderLabels(
            ["Thời gian", "Action", "Request ID", "Kết quả", "Độ trễ (ms)"])
        self._log_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._log_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._log_table.setAlternatingRowColors(True)
        self._log_table.setShowGrid(False)
        self._log_table.verticalHeader().setVisible(False)
        self._log_table.verticalHeader().setDefaultSectionSize(36)
        h = self._log_table.horizontalHeader()
        for i in (0, 3, 4):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._log_table.itemSelectionChanged.connect(self._render_details)
        root.addWidget(self._log_table, 1)

        self._log_summary = QLabel("Chưa có dữ liệu")
        root.addWidget(self._log_summary)
        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setFixedHeight(88)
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
        self._entries = self._session.get_request_log()
        self._apply_filter()
        if self._session.is_connected:
            self._request_server_info()

    def _poll_history(self):
        if self._closed:
            return
        self._render_log()
        if not self._session.is_connected:
            self._status_badge.setText("Mất kết nối")
            self._status_badge.setStyleSheet("color:#B42318;font-weight:700;border:none;")

    def _render_log(self) -> None:
        entries = self._session.get_request_log()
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
        row = self._log_table.currentRow()
        selected = self._visible_entries[row].get("request_id") if 0 <= row < len(self._visible_entries) else None
        self._visible_entries = [
            e for e in entries if (state is None or bool(e.get("success")) == state)
            and (not query or query in (str(e.get("action", "")) + " " + str(e.get("request_id", ""))).casefold())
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
                values = (time_display, str(entry.get("action") or "—"),
                          str(entry.get("request_id") or "—"), result,
                          str(entry.get("latency_ms", "—")))
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(ts if col == 0 else value)
                    if col == 3:
                        item.setForeground(QColor("#087F5B" if success else "#B42318"))
                    if col == 4:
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
            f"Hiển thị {len(self._visible_entries)} / {len(entries)} yêu cầu gần nhất (tối đa 100) · tự cập nhật mỗi 0,5 giây")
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
        self._log_view.setPlainText(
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
                             "response_received", "error", "request_fields", "response_fields"])
            for e in self._visible_entries:
                row = [e.get(k) for k in ("timestamp", "action", "request_id", "success",
                                         "latency_ms", "response_received", "error")]
                row.extend([", ".join((e.get("payload") or {}).keys()),
                            ", ".join(e.get("response_fields") or [])])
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
            if kind == "ping":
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

