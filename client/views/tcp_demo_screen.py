"""Shared TCP connection diagnostics for the authenticated Desktop session."""

from __future__ import annotations

import json
from queue import Empty, SimpleQueue

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.utils.constants import (
    COLOR_ACCENT,
    COLOR_LIGHT_GRAY,
    COLOR_NAVY_DARK,
    COLOR_OFF_WHITE,
    COLOR_TEXT_MUTED,
    COLOR_WHITE,
)
from app.utils.styles import primary_button_style, secondary_button_style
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
        self._build_ui()
        # Workers only write Python data to the queue; never touch a QObject
        # which can be deleted while a network response is still in flight.
        self._result_timer = QTimer(self)
        self._result_timer.setInterval(50)
        self._result_timer.timeout.connect(self._drain_results)
        self._result_timer.start()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Trạng thái kết nối hệ thống")
        title.setStyleSheet(
            f"color:{COLOR_NAVY_DARK};font-size:24px;font-weight:700;"
        )
        self._btn_back = QPushButton("Quay lại Dashboard")
        self._btn_back.setStyleSheet(
            secondary_button_style(font_size=12, padding="7px 12px")
        )
        self._btn_back.clicked.connect(self._handle_back)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self._btn_back)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        status_card = QFrame()
        status_card.setStyleSheet(
            f"QFrame{{background:{COLOR_WHITE};border:1px solid {COLOR_LIGHT_GRAY};"
            "border-radius:12px;}"
        )
        status_layout = QHBoxLayout(status_card)
        status_layout.setContentsMargins(20, 16, 20, 16)
        self._status_badge = QLabel("Đang kiểm tra")
        self._status_badge.setMinimumHeight(32)
        self._status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_layout.addWidget(self._status_badge)
        status_layout.addStretch()
        self._btn_ping = QPushButton("Kiểm tra kết nối")
        self._btn_ping.setStyleSheet(
            primary_button_style(font_size=13, padding="8px 16px")
        )
        self._btn_ping.clicked.connect(self.check_connection)
        self._btn_refresh = QPushButton("Làm mới thông tin")
        self._btn_refresh.setStyleSheet(
            secondary_button_style(font_size=13, padding="8px 16px")
        )
        self._btn_refresh.clicked.connect(self.refresh)
        status_layout.addWidget(self._btn_ping)
        status_layout.addWidget(self._btn_refresh)
        layout.addWidget(status_card)

        details = QFrame()
        details.setStyleSheet(
            f"QFrame{{background:{COLOR_WHITE};border:1px solid {COLOR_LIGHT_GRAY};"
            "border-radius:12px;}"
        )
        detail_layout = QVBoxLayout(details)
        detail_layout.setContentsMargins(20, 16, 20, 16)
        detail_layout.setSpacing(8)
        self._host_label = QLabel()
        self._account_label = QLabel()
        self._latency_label = QLabel()
        self._server_label = QLabel()
        for label in (
            self._host_label,
            self._account_label,
            self._latency_label,
            self._server_label,
        ):
            label.setWordWrap(True)
            detail_layout.addWidget(label)
        layout.addWidget(details)

        log_card = QFrame()
        log_card.setStyleSheet(
            f"QFrame{{background:{COLOR_WHITE};border:1px solid {COLOR_LIGHT_GRAY};"
            "border-radius:12px;}"
        )
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(20, 16, 20, 16)
        log_layout.setSpacing(8)
        log_layout.addWidget(QLabel("Nhật ký request/response"))
        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setMinimumHeight(240)
        self._log_view.setPlaceholderText(
            "Các thao tác nghiệp vụ được ghi lại khi sử dụng ứng dụng."
        )
        log_layout.addWidget(self._log_view)
        layout.addWidget(log_card)

        layout.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        self._tabs = None
        self._host_edit = None
        self._port_edit = None
        self._btn_connect = self._btn_ping
        self._btn_sinfo = self._btn_refresh

    def refresh(self) -> None:
        if self._closed:
            return
        connected = self._session.is_connected
        user = self._session.get_user()
        self._status_badge.setText("Đã kết nối" if connected else "Mất kết nối")
        self._status_badge.setStyleSheet(
            "background:#DCFCE7;color:#166534;border:none;border-radius:16px;"
            "padding:6px 12px;font-weight:700;"
            if connected
            else "background:#FEE2E2;color:#991B1B;border:none;border-radius:16px;"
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
        self._render_log()
        if self._session.is_connected:
            self._request_server_info()

    def _render_log(self) -> None:
        entries = self._session.get_request_log()
        lines = []
        for entry in entries:
            safe_payload = dict(entry.get("payload") or {})
            lines.append(
                f"{entry.get('action')} · "
                f"{'thành công' if entry.get('success') else 'thất bại'}"
                f" · {entry.get('latency_ms')} ms"
            )
            lines.append(json.dumps(safe_payload, ensure_ascii=False))
            if entry.get("error"):
                lines.append(str(entry["error"]))
        self._log_view.setPlainText("\n".join(lines))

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
                "background:#DCFCE7;color:#166534;border:none;border-radius:16px;"
                "padding:6px 12px;font-weight:700;"
            )
            self._latency_label.setText(f"Độ trễ PING: {latency:.1f} ms")
            self._server_label.setText("Thông tin Server: phản hồi PONG")
        else:
            self._status_badge.setText("Mất kết nối")
            self._status_badge.setStyleSheet(
                "background:#FEE2E2;color:#991B1B;border:none;border-radius:16px;"
                "padding:6px 12px;font-weight:700;"
            )
            self._latency_label.setText("Độ trễ PING: không xác định")
            self._server_label.setText(f"Thông tin Server: {message}")
        self._render_log()

    def cleanup(self) -> None:
        self._closed = True
        self._result_timer.stop()
        self.on_back = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self.cleanup()
        super().closeEvent(event)

    def _handle_back(self) -> None:
        if callable(self.on_back):
            self.on_back()
