"""
client.views.video_call_connect_dialog
========================================
Dialog kết nối TCP để lấy session token cho Video Call.

Xuất hiện khi user nhấn 🎥 Gọi video nội bộ mà chưa có TCP session.
Cho phép nhập:
  - Địa chỉ TCP Server (mặc định 127.0.0.1:5055)
  - Mật khẩu (không lưu, chỉ dùng để lấy token)

Kết nối + LOGIN chạy blocking trong dialog (acceptable vì user đang chờ).
Trả True nếu kết nối thành công.

Không lưu password sau khi đóng dialog.
"""

from __future__ import annotations

import logging
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout,
)

logger = logging.getLogger(__name__)

_NAVY = "#0D2137"
_ACCENT = "#2E86DE"
_WHITE = "#FFFFFF"
_GRAY = "#E8EDF4"
_ERROR = "#E74C3C"
_MUTED = "#6B7F99"


class VideoCallConnectDialog(QDialog):
    """Dialog kết nối TCP Server để lấy session token cho Video Call."""

    def __init__(
        self,
        email: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._email = email
        self.setWindowTitle("Kết nối Video Call")
        self.setFixedSize(420, 300)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            f"QDialog{{background:#F4F7FB;}}"
            f"QLabel{{color:{_NAVY};}}"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)

        title = QLabel("🎥  Kết nối TCP Server để gọi video")
        title.setStyleSheet(
            f"font-size:14px;font-weight:700;color:{_NAVY};"
        )
        root.addWidget(title)

        note = QLabel(
            f"Đăng nhập TCP với tài khoản: <b>{self._email}</b><br>"
            "Mật khẩu chỉ dùng để lấy token, không được lưu lại."
        )
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.RichText)
        note.setStyleSheet(f"font-size:12px;color:{_MUTED};")
        root.addWidget(note)

        form = QFormLayout()
        form.setSpacing(8)

        self._host_edit = QLineEdit(
            os.environ.get("SKILLPROOF_TCP_HOST", "127.0.0.1")
        )
        self._host_edit.setStyleSheet(self._input_style())

        self._port_edit = QLineEdit(
            os.environ.get("SKILLPROOF_TCP_PORT", "5055")
        )
        self._port_edit.setStyleSheet(self._input_style())

        self._pass_edit = QLineEdit()
        self._pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._pass_edit.setPlaceholderText("Mật khẩu tài khoản demo")
        self._pass_edit.setStyleSheet(self._input_style())
        self._pass_edit.returnPressed.connect(self._on_connect)

        form.addRow("TCP Server Host:", self._host_edit)
        form.addRow("Port:", self._port_edit)
        form.addRow("Mật khẩu:", self._pass_edit)
        root.addLayout(form)

        self._status_lbl = QLabel("")
        self._status_lbl.setStyleSheet(
            f"font-size:12px;color:{_ERROR};"
        )
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        btns = QHBoxLayout()
        self._btn_cancel = QPushButton("Hủy")
        self._btn_cancel.setStyleSheet(
            f"QPushButton{{background:{_GRAY};color:{_MUTED};"
            "border:none;border-radius:6px;padding:8px 16px;font-size:13px;}}"
            f"QPushButton:hover{{background:#D0D8E4;}}"
        )
        self._btn_cancel.clicked.connect(self.reject)

        self._btn_connect = QPushButton("Kết nối")
        self._btn_connect.setStyleSheet(
            f"QPushButton{{background:{_ACCENT};color:{_WHITE};"
            "border:none;border-radius:6px;padding:8px 16px;"
            "font-size:13px;font-weight:600;}}"
            "QPushButton:hover{background:#1A73C8;}"
            "QPushButton:disabled{background:#E8EDF4;color:#6B7F99;}"
        )
        self._btn_connect.clicked.connect(self._on_connect)
        btns.addWidget(self._btn_cancel)
        btns.addStretch()
        btns.addWidget(self._btn_connect)
        root.addLayout(btns)

    @staticmethod
    def _input_style() -> str:
        return (
            f"QLineEdit{{border:1px solid {_GRAY};border-radius:5px;"
            "padding:6px 10px;font-size:13px;background:white;}}"
            f"QLineEdit:focus{{border-color:{_ACCENT};}}"
        )

    def _on_connect(self) -> None:
        host = self._host_edit.text().strip()
        port_s = self._port_edit.text().strip()
        password = self._pass_edit.text()

        if not host:
            self._status_lbl.setText("Nhập địa chỉ host.")
            return
        try:
            port = int(port_s)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            self._status_lbl.setText(f"Port không hợp lệ: {port_s!r}")
            return
        if not password:
            self._status_lbl.setText("Nhập mật khẩu.")
            return

        self._btn_connect.setEnabled(False)
        self._btn_connect.setText("Đang kết nối...")
        self._status_lbl.setText("")

        try:
            from client.network.desktop_tcp_session import DesktopTcpSession
            from client.network.tcp_client import TCPClient, TCPClientError

            # Blocking connect — acceptable trong dialog modal
            client = TCPClient(host, port, timeout=5.0)
            client.connect()

            resp = client.send("LOGIN", {
                "email":    self._email,
                "password": password,
            })
            if not resp.success:
                client.disconnect()
                self._status_lbl.setText(
                    resp.error or "Đăng nhập TCP thất bại."
                )
                self._btn_connect.setEnabled(True)
                self._btn_connect.setText("Kết nối")
                return

            token = resp.data.get("session_token", "")
            if not token:
                client.disconnect()
                self._status_lbl.setText("Server không trả session_token.")
                self._btn_connect.setEnabled(True)
                self._btn_connect.setText("Kết nối")
                return

            # Lưu vào singleton
            tcp_sess = DesktopTcpSession.instance()
            tcp_sess.configure(host, port)
            # Update internal fields directly (đã có client + token)
            with tcp_sess._conn_lock:
                if tcp_sess._client:
                    try:
                        tcp_sess._client.disconnect()
                    except Exception:
                        pass
                tcp_sess._client = client
                tcp_sess._token  = token

            logger.info(
                "VideoCallConnectDialog: connected %s:%d token[0:8]=%s",
                host, port, token[:8],
            )
            # Xóa password khỏi input trước khi đóng
            self._pass_edit.clear()
            self.accept()

        except Exception as exc:
            self._status_lbl.setText(f"Lỗi: {exc}")
            self._btn_connect.setEnabled(True)
            self._btn_connect.setText("Kết nối")
