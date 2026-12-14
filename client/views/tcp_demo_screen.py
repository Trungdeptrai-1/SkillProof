"""
client.views.tcp_demo_screen
============================
Màn hình TCP Demo — tích hợp vào SkillProof Desktop chính.

Mở từ Dashboard (candidate hoặc company) qua nút "🔌 TCP Demo".
Toàn bộ I/O socket chạy trên QThread riêng — không bao giờ trên UI thread.

Các luồng qua TCP thật:
  LOGIN, LOGOUT, LIST_JOBS, JOB_DETAIL, APPLY_JOB,
  MY_APPLICATIONS, COMPANY_APPLICATIONS, PING, SERVER_INFO.

Chế độ Desktop cũ KHÔNG bị ảnh hưởng:
  - Session TCP hoàn toàn độc lập với SessionManager Desktop.
  - Màn hình này không ghi vào DB, không thay đổi schema.
  - Đóng màn hình → tự LOGOUT và ngắt kết nối.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

from PySide6.QtCore import Qt, QObject, QThread, Signal, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
    QPushButton, QSplitter, QStatusBar, QTabWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Design tokens (SkillProof palette)
# ─────────────────────────────────────────────────────────────────────────────
_NAVY      = "#0D2137"
_NAVY_DARK = "#0A1628"
_ACCENT    = "#2E86DE"
_WHITE     = "#FFFFFF"
_OFF_WHITE = "#F4F7FB"
_GRAY      = "#E8EDF4"
_SUCCESS   = "#27AE60"
_ERROR     = "#E74C3C"
_MUTED     = "#6B7F99"

_BTN = (
    f"QPushButton{{background:{_ACCENT};color:{_WHITE};border:none;"
    f"border-radius:5px;padding:7px 16px;font-size:13px;font-weight:600;}}"
    f"QPushButton:hover{{background:#1A73C8;}}"
    f"QPushButton:pressed{{background:#155FA0;}}"
    f"QPushButton:disabled{{background:{_GRAY};color:{_MUTED};}}"
)
_BTN_GHOST = (
    f"QPushButton{{background:transparent;color:{_ACCENT};border:1px solid {_ACCENT};"
    f"border-radius:5px;padding:6px 14px;font-size:13px;}}"
    f"QPushButton:hover{{background:#EEF6FF;}}"
    f"QPushButton:disabled{{border-color:{_GRAY};color:{_MUTED};}}"
)
_BTN_BACK = (
    f"QPushButton{{background:{_GRAY};color:{_NAVY};border:none;"
    f"border-radius:5px;padding:7px 16px;font-size:13px;font-weight:600;}}"
    f"QPushButton:hover{{background:#D0D8E4;}}"
)
_BTN_DANGER = (
    f"QPushButton{{background:#C0392B;color:{_WHITE};border:none;"
    f"border-radius:5px;padding:7px 16px;font-size:13px;font-weight:600;}}"
    f"QPushButton:hover{{background:{_ERROR};}}"
    f"QPushButton:disabled{{background:{_GRAY};color:{_MUTED};}}"
)
_INPUT = (
    f"QLineEdit{{border:1px solid {_GRAY};border-radius:5px;"
    f"padding:6px 10px;font-size:13px;background:{_WHITE};}}"
    f"QLineEdit:focus{{border-color:{_ACCENT};}}"
)
_GROUP = (
    f"QGroupBox{{font-weight:600;font-size:12px;color:{_NAVY};"
    f"border:1px solid {_GRAY};border-radius:7px;margin-top:14px;"
    f"background:{_WHITE};}}"
    f"QGroupBox::title{{subcontrol-origin:margin;left:10px;padding:0 4px;}}"
)
_EDITOR = (
    f"QPlainTextEdit{{background:{_NAVY_DARK};color:#A8D8A8;"
    f"border:none;border-radius:5px;padding:8px;font-family:Consolas,monospace;}}"
)
_LIST = (
    f"QListWidget{{background:{_WHITE};border:1px solid {_GRAY};"
    f"border-radius:5px;font-size:13px;}}"
    f"QListWidget::item{{padding:8px 10px;border-bottom:1px solid {_GRAY};}}"
    f"QListWidget::item:selected{{background:{_ACCENT};color:{_WHITE};}}"
    f"QListWidget::item:hover{{background:#EEF6FF;}}"
)


# ─────────────────────────────────────────────────────────────────────────────
# Network Worker
# ─────────────────────────────────────────────────────────────────────────────

class _NetworkWorker(QObject):
    """Toàn bộ socket I/O chạy trên thread riêng — không bao giờ trên UI."""

    connected             = Signal(str)
    disconnected          = Signal()
    request_logged        = Signal(str)
    response_logged       = Signal(str)
    error_occurred        = Signal(str)
    login_ok              = Signal(dict)
    logout_ok             = Signal()
    jobs_received         = Signal(list)
    job_detail_received   = Signal(dict)
    apply_ok              = Signal(str)
    my_apps_received      = Signal(list)
    company_apps_received = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self._client = None

    def _fmt(self, obj: Any) -> str:
        try:
            return json.dumps(obj, ensure_ascii=False, indent=2)
        except Exception:
            return str(obj)

    def _make_client(self, host: str, port: int):
        from client.network.tcp_client import TCPClient
        return TCPClient(host, port, timeout=10.0)

    def _send(self, action: str, payload: dict | None = None) -> dict | None:
        if self._client is None:
            self.error_occurred.emit("Chưa kết nối — nhấn Kết nối trước.")
            return None
        import uuid
        req_id = str(uuid.uuid4())
        log_payload = dict(payload or {})
        if "password" in log_payload:
            log_payload["password"] = "***"
        if "session_token" in log_payload:
            tok = str(log_payload["session_token"])
            log_payload["session_token"] = tok[:8] + "..."
        self.request_logged.emit(
            self._fmt({"request_id": req_id, "action": action, "payload": log_payload})
        )
        try:
            resp = self._client.send(action, payload, request_id=req_id)
        except Exception as exc:
            self._client = None
            self.disconnected.emit()
            self.error_occurred.emit(f"Lỗi mạng: {exc}")
            return None
        log_resp: dict[str, Any] = {
            "request_id": resp.request_id,
            "success": resp.success,
            "data": resp.data,
            "error": resp.error,
        }
        if isinstance(log_resp.get("data"), dict) and "session_token" in log_resp["data"]:
            d = dict(log_resp["data"])
            d["session_token"] = str(d["session_token"])[:8] + "..."
            log_resp["data"] = d
        self.response_logged.emit(self._fmt(log_resp))
        if not resp.success:
            self.error_occurred.emit(resp.error or "Server trả lỗi không rõ.")
            return None
        return resp.data

    # ── Slots ─────────────────────────────────────────────────────────────

    @Slot(str, int)
    def do_connect(self, host: str, port: int) -> None:
        from client.network.tcp_client import TCPClientError
        try:
            if self._client:
                self._client.disconnect()
            self._client = self._make_client(host, port)
            self._client.connect()
            self.connected.emit(f"{host}:{port}")
        except TCPClientError as exc:
            self._client = None
            self.error_occurred.emit(str(exc))
        except Exception as exc:
            self._client = None
            self.error_occurred.emit(f"Lỗi không xác định: {exc}")

    @Slot()
    def do_disconnect(self) -> None:
        if self._client:
            self._client.disconnect()
            self._client = None
        self.disconnected.emit()

    @Slot(str)
    def do_simple(self, action: str) -> None:
        self._send(action)

    @Slot(str, str)
    def do_login(self, email: str, password: str) -> None:
        data = self._send("LOGIN", {"email": email, "password": password})
        if data:
            self.login_ok.emit(data)

    @Slot(str)
    def do_logout(self, token: str) -> None:
        self._send("LOGOUT", {"session_token": token})
        self.logout_ok.emit()

    @Slot()
    def do_list_jobs(self) -> None:
        data = self._send("LIST_JOBS")
        if data:
            self.jobs_received.emit(data.get("jobs", []))

    @Slot(int)
    def do_job_detail(self, job_id: int) -> None:
        data = self._send("JOB_DETAIL", {"job_id": job_id})
        if data:
            self.job_detail_received.emit(data.get("job", {}))

    @Slot(str, int, str)
    def do_apply(self, token: str, job_id: int, cover_letter: str) -> None:
        data = self._send("APPLY_JOB", {
            "session_token": token,
            "job_id": job_id,
            "cover_letter": cover_letter,
        })
        if data:
            self.apply_ok.emit(data.get("message", "Nộp đơn thành công."))

    @Slot(str)
    def do_my_apps(self, token: str) -> None:
        data = self._send("MY_APPLICATIONS", {"session_token": token})
        if data:
            self.my_apps_received.emit(data.get("applications", []))

    @Slot(str)
    def do_company_apps(self, token: str) -> None:
        data = self._send("COMPANY_APPLICATIONS", {"session_token": token})
        if data:
            self.company_apps_received.emit(data.get("applications", []))


# ─────────────────────────────────────────────────────────────────────────────
# TCPDemoScreen — màn hình chính
# ─────────────────────────────────────────────────────────────────────────────

class TCPDemoScreen(QWidget):
    """Màn hình TCP Demo nhúng vào QStackedWidget của MainWindow."""

    # Callback về Dashboard
    on_back: object = None

    # UI → Worker
    _sig_connect    = Signal(str, int)
    _sig_disconnect = Signal()
    _sig_simple     = Signal(str)
    _sig_login      = Signal(str, str)
    _sig_logout     = Signal(str)
    _sig_list_jobs  = Signal()
    _sig_job_detail = Signal(int)
    _sig_apply      = Signal(str, int, str)
    _sig_my_apps    = Signal(str)
    _sig_comp_apps  = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TCPDemoRoot")
        self.setStyleSheet(f"QWidget#TCPDemoRoot{{background:{_OFF_WHITE};}}")

        self._token: str = ""
        self._role:  str = ""
        self._jobs:  list[dict] = []
        self._selected_job_id: int = 0

        self._build_ui()
        self._setup_worker()
        self._set_connected(False)
        self._set_logged_in(False)

    # ══════════════════════════════════════════════════════════════════════
    # UI
    # ══════════════════════════════════════════════════════════════════════

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._make_header())

        body = QWidget()
        bl = QHBoxLayout(body)
        bl.setContentsMargins(12, 12, 12, 12)
        bl.setSpacing(12)
        bl.addWidget(self._make_left_panel(), 0)
        bl.addWidget(self._make_right_panel(), 1)
        root.addWidget(body, 1)

        self._statusbar = QStatusBar(self)
        self._statusbar.setStyleSheet(
            f"background:{_GRAY};color:{_MUTED};font-size:11px;"
        )
        self._statusbar.showMessage("Nhập IP/Port và nhấn Kết nối.")
        root.addWidget(self._statusbar)

    # ── Header ────────────────────────────────────────────────────────────

    def _make_header(self) -> QWidget:
        hdr = QFrame()
        hdr.setFixedHeight(52)
        hdr.setStyleSheet(f"background:{_NAVY_DARK};")
        lay = QHBoxLayout(hdr)
        lay.setContentsMargins(16, 0, 16, 0)

        self._btn_back = QPushButton("← Quay lại Dashboard")
        self._btn_back.setStyleSheet(_BTN_BACK)
        self._btn_back.clicked.connect(self._handle_back)
        lay.addWidget(self._btn_back)

        lay.addSpacing(12)
        title = QLabel("🔌  SkillProof — TCP Client Demo")
        title.setStyleSheet(f"color:{_WHITE};font-size:14px;font-weight:700;")
        lay.addWidget(title)
        lay.addStretch()

        self._status_dot = QLabel("⬤")
        self._status_lbl = QLabel("Chưa kết nối")
        self._status_dot.setStyleSheet(f"color:{_ERROR};font-size:13px;")
        self._status_lbl.setStyleSheet(f"color:{_WHITE};font-size:12px;")
        lay.addWidget(self._status_dot)
        lay.addWidget(self._status_lbl)
        return hdr

    # ── Left panel ────────────────────────────────────────────────────────

    def _make_left_panel(self) -> QWidget:
        pane = QWidget()
        pane.setFixedWidth(260)
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Kết nối
        cg = QGroupBox("Kết nối Server")
        cg.setStyleSheet(_GROUP)
        cl = QVBoxLayout(cg)
        cl.setSpacing(6)

        self._host_edit = QLineEdit("127.0.0.1")
        self._host_edit.setStyleSheet(_INPUT)
        self._port_edit = QLineEdit("5055")
        self._port_edit.setStyleSheet(_INPUT)
        self._btn_connect    = QPushButton("🔗  Kết nối")
        self._btn_disconnect = QPushButton("✖  Ngắt kết nối")
        self._btn_connect.setStyleSheet(_BTN)
        self._btn_disconnect.setStyleSheet(_BTN_DANGER)

        cl.addWidget(QLabel("Host / IP:"))
        cl.addWidget(self._host_edit)
        cl.addWidget(QLabel("Port:"))
        cl.addWidget(self._port_edit)
        cl.addWidget(self._btn_connect)
        cl.addWidget(self._btn_disconnect)
        lay.addWidget(cg)

        # Đăng nhập TCP (phiên riêng — độc lập session Desktop)
        lg = QGroupBox("Đăng nhập TCP")
        lg.setStyleSheet(_GROUP)
        ll = QVBoxLayout(lg)
        ll.setSpacing(6)

        self._email_edit = QLineEdit()
        self._email_edit.setPlaceholderText("email@demo.test")
        self._email_edit.setStyleSheet(_INPUT)
        self._pass_edit = QLineEdit()
        self._pass_edit.setPlaceholderText("Mật khẩu")
        self._pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._pass_edit.setStyleSheet(_INPUT)

        hint = QLabel(
            "<small><b>Demo:</b><br>"
            "tcp_candidate@demo.test<br>"
            "tcp_company@demo.test<br>"
            "Mật khẩu: <b>SkillProof2026!</b></small>"
        )
        hint.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        hint.setWordWrap(True)
        hint.setTextFormat(Qt.TextFormat.RichText)

        self._btn_login  = QPushButton("🔑  Đăng nhập")
        self._btn_logout = QPushButton("🚪  Đăng xuất")
        self._btn_login.setStyleSheet(_BTN)
        self._btn_logout.setStyleSheet(_BTN_GHOST)

        self._user_lbl = QLabel("Chưa đăng nhập vào TCP")
        self._user_lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        self._user_lbl.setWordWrap(True)

        ll.addWidget(QLabel("Email:"))
        ll.addWidget(self._email_edit)
        ll.addWidget(QLabel("Mật khẩu:"))
        ll.addWidget(self._pass_edit)
        ll.addWidget(hint)
        ll.addWidget(self._btn_login)
        ll.addWidget(self._btn_logout)
        ll.addWidget(self._user_lbl)
        lay.addWidget(lg)

        # Thao tác nhanh
        qa = QGroupBox("Thao tác nhanh")
        qa.setStyleSheet(_GROUP)
        ql = QVBoxLayout(qa)
        ql.setSpacing(5)

        self._btn_ping      = QPushButton("📡  PING")
        self._btn_sinfo     = QPushButton("ℹ️  SERVER_INFO")
        self._btn_listjobs  = QPushButton("📋  Danh sách việc làm")
        self._btn_myapps    = QPushButton("📄  Đơn của tôi")
        self._btn_compapps  = QPushButton("🏢  Đơn doanh nghiệp")

        for b in (self._btn_ping, self._btn_sinfo, self._btn_listjobs,
                  self._btn_myapps, self._btn_compapps):
            b.setStyleSheet(_BTN_GHOST)
            ql.addWidget(b)

        lay.addWidget(qa)
        lay.addStretch()
        return pane

    # ── Right panel (tabs) ────────────────────────────────────────────────

    def _make_right_panel(self) -> QWidget:
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            f"QTabWidget::pane{{border:1px solid {_GRAY};border-radius:5px;"
            f"background:{_WHITE};}}"
            f"QTabBar::tab{{padding:7px 16px;font-size:13px;border:1px solid {_GRAY};"
            f"border-bottom:none;margin-right:2px;border-radius:4px 4px 0 0;}}"
            f"QTabBar::tab:selected{{background:{_ACCENT};color:{_WHITE};}}"
            f"QTabBar::tab:hover:!selected{{background:{_GRAY};}}"
        )
        self._tabs.addTab(self._make_jobs_tab(),    "📋 Việc làm")
        self._tabs.addTab(self._make_detail_tab(),  "🔍 Chi tiết")
        self._tabs.addTab(self._make_apply_tab(),   "✉️ Ứng tuyển")
        self._tabs.addTab(self._make_myapps_tab(),  "📄 Đơn của tôi")
        self._tabs.addTab(self._make_compapps_tab(),"🏢 Đơn DN")
        self._tabs.addTab(self._make_log_tab(),     "📡 TCP Log")
        return self._tabs

    def _make_jobs_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(QLabel("Tin tuyển dụng công khai (status = published):"))
        top.addStretch()
        self._btn_refresh_jobs = QPushButton("🔄 Làm mới")
        self._btn_refresh_jobs.setStyleSheet(_BTN_GHOST)
        top.addWidget(self._btn_refresh_jobs)
        lay.addLayout(top)
        self._jobs_list = QListWidget()
        self._jobs_list.setStyleSheet(_LIST)
        lay.addWidget(self._jobs_list, 1)
        bot = QHBoxLayout()
        self._jobs_count_lbl = QLabel("Chưa tải.")
        self._jobs_count_lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        bot.addWidget(self._jobs_count_lbl)
        bot.addStretch()
        self._btn_view_detail = QPushButton("🔍 Xem chi tiết")
        self._btn_view_detail.setStyleSheet(_BTN)
        bot.addWidget(self._btn_view_detail)
        lay.addLayout(bot)
        return w

    def _make_detail_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        self._detail_view = QTextEdit()
        self._detail_view.setReadOnly(True)
        self._detail_view.setStyleSheet(
            f"QTextEdit{{background:{_WHITE};border:1px solid {_GRAY};"
            f"border-radius:5px;padding:10px;font-size:13px;}}"
        )
        self._detail_view.setPlaceholderText(
            "Chọn tin từ tab 'Việc làm' rồi nhấn Xem chi tiết."
        )
        lay.addWidget(self._detail_view, 1)
        bot = QHBoxLayout()
        bot.addStretch()
        self._btn_go_apply = QPushButton("✉️ Ứng tuyển ngay")
        self._btn_go_apply.setStyleSheet(_BTN)
        bot.addWidget(self._btn_go_apply)
        lay.addLayout(bot)
        return w

    def _make_apply_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        self._apply_job_lbl = QLabel("Chưa chọn tin tuyển dụng.")
        self._apply_job_lbl.setStyleSheet(
            f"font-size:14px;font-weight:600;color:{_NAVY};"
        )
        self._apply_job_lbl.setWordWrap(True)
        lay.addWidget(self._apply_job_lbl)
        lay.addWidget(QLabel("Cover letter (tùy chọn, tối đa 4000 ký tự):"))
        self._cover_edit = QTextEdit()
        self._cover_edit.setPlaceholderText("Nhập cover letter hoặc để trống…")
        self._cover_edit.setStyleSheet(
            f"QTextEdit{{border:1px solid {_GRAY};border-radius:5px;"
            f"padding:8px;font-size:13px;}}"
        )
        lay.addWidget(self._cover_edit, 1)
        bot = QHBoxLayout()
        self._apply_status_lbl = QLabel("")
        self._apply_status_lbl.setStyleSheet(f"font-size:12px;color:{_MUTED};")
        self._apply_status_lbl.setWordWrap(True)
        bot.addWidget(self._apply_status_lbl, 1)
        self._btn_submit = QPushButton("✉️  Nộp đơn ứng tuyển")
        self._btn_submit.setStyleSheet(_BTN)
        bot.addWidget(self._btn_submit)
        lay.addLayout(bot)
        return w

    def _make_myapps_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(QLabel("Đơn ứng tuyển của bạn:"))
        top.addStretch()
        self._btn_refresh_myapps = QPushButton("🔄 Làm mới")
        self._btn_refresh_myapps.setStyleSheet(_BTN_GHOST)
        top.addWidget(self._btn_refresh_myapps)
        lay.addLayout(top)
        self._myapps_list = QListWidget()
        self._myapps_list.setStyleSheet(_LIST)
        lay.addWidget(self._myapps_list, 1)
        self._myapps_count_lbl = QLabel("Chưa tải.")
        self._myapps_count_lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        lay.addWidget(self._myapps_count_lbl)
        return w

    def _make_compapps_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(QLabel("Đơn ứng tuyển thuộc doanh nghiệp của bạn:"))
        top.addStretch()
        self._btn_refresh_compapps = QPushButton("🔄 Làm mới")
        self._btn_refresh_compapps.setStyleSheet(_BTN_GHOST)
        top.addWidget(self._btn_refresh_compapps)
        lay.addLayout(top)
        self._compapps_list = QListWidget()
        self._compapps_list.setStyleSheet(_LIST)
        lay.addWidget(self._compapps_list, 1)
        self._compapps_count_lbl = QLabel("Chưa tải.")
        self._compapps_count_lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        lay.addWidget(self._compapps_count_lbl)
        return w

    def _make_log_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Vertical)

        req_box = QGroupBox("→ Request gửi đi")
        req_box.setStyleSheet(_GROUP)
        ri = QVBoxLayout(req_box)
        self._req_view = QPlainTextEdit()
        self._req_view.setReadOnly(True)
        self._req_view.setStyleSheet(_EDITOR)
        self._req_view.setFont(QFont("Consolas", 10))
        ri.addWidget(self._req_view)

        resp_box = QGroupBox("← Response nhận được")
        resp_box.setStyleSheet(_GROUP)
        rpi = QVBoxLayout(resp_box)
        self._resp_view = QPlainTextEdit()
        self._resp_view.setReadOnly(True)
        self._resp_view.setStyleSheet(_EDITOR)
        self._resp_view.setFont(QFont("Consolas", 10))
        rpi.addWidget(self._resp_view)

        splitter.addWidget(req_box)
        splitter.addWidget(resp_box)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        lay.addWidget(splitter, 1)

        clr = QPushButton("🗑  Xóa log")
        clr.setFixedHeight(28)
        clr.setStyleSheet(
            f"QPushButton{{background:{_GRAY};color:{_MUTED};border:none;"
            f"border-radius:4px;font-size:12px;}}"
            f"QPushButton:hover{{background:#D0D8E4;}}"
        )
        clr.clicked.connect(lambda: (
            self._req_view.clear(),
            self._resp_view.clear(),
            self._tabs.setTabText(5, "📡 TCP Log"),
            self._statusbar.showMessage("Đã xóa log."),
        ))
        lay.addWidget(clr)
        return w

    # ══════════════════════════════════════════════════════════════════════
    # Worker
    # ══════════════════════════════════════════════════════════════════════

    def _setup_worker(self) -> None:
        self._thread = QThread(self)
        self._worker = _NetworkWorker()
        self._worker.moveToThread(self._thread)
        self._thread.start()

        # UI → Worker
        self._sig_connect.connect(self._worker.do_connect)
        self._sig_disconnect.connect(self._worker.do_disconnect)
        self._sig_simple.connect(self._worker.do_simple)
        self._sig_login.connect(self._worker.do_login)
        self._sig_logout.connect(self._worker.do_logout)
        self._sig_list_jobs.connect(self._worker.do_list_jobs)
        self._sig_job_detail.connect(self._worker.do_job_detail)
        self._sig_apply.connect(self._worker.do_apply)
        self._sig_my_apps.connect(self._worker.do_my_apps)
        self._sig_comp_apps.connect(self._worker.do_company_apps)

        # Worker → UI
        self._worker.connected.connect(self._on_connected)
        self._worker.disconnected.connect(self._on_disconnected)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.request_logged.connect(self._on_req_log)
        self._worker.response_logged.connect(self._on_resp_log)
        self._worker.login_ok.connect(self._on_login_ok)
        self._worker.logout_ok.connect(self._on_logout_ok)
        self._worker.jobs_received.connect(self._on_jobs_received)
        self._worker.job_detail_received.connect(self._on_job_detail)
        self._worker.apply_ok.connect(self._on_apply_ok)
        self._worker.my_apps_received.connect(self._on_my_apps)
        self._worker.company_apps_received.connect(self._on_company_apps)

        # Buttons
        self._btn_connect.clicked.connect(self._handle_connect)
        self._btn_disconnect.clicked.connect(self._sig_disconnect.emit)
        self._btn_login.clicked.connect(self._handle_login)
        self._btn_logout.clicked.connect(self._handle_logout)
        self._btn_ping.clicked.connect(lambda: self._sig_simple.emit("PING"))
        self._btn_sinfo.clicked.connect(lambda: self._sig_simple.emit("SERVER_INFO"))
        self._btn_listjobs.clicked.connect(self._sig_list_jobs.emit)
        self._btn_refresh_jobs.clicked.connect(self._sig_list_jobs.emit)
        self._btn_view_detail.clicked.connect(self._handle_view_detail)
        self._btn_go_apply.clicked.connect(lambda: self._tabs.setCurrentIndex(2))
        self._btn_submit.clicked.connect(self._handle_apply)
        self._btn_myapps.clicked.connect(self._handle_my_apps)
        self._btn_compapps.clicked.connect(self._handle_comp_apps)
        self._btn_refresh_myapps.clicked.connect(self._handle_my_apps)
        self._btn_refresh_compapps.clicked.connect(self._handle_comp_apps)
        self._jobs_list.itemDoubleClicked.connect(
            lambda _: self._handle_view_detail()
        )

    # ══════════════════════════════════════════════════════════════════════
    # Button handlers
    # ══════════════════════════════════════════════════════════════════════

    def _handle_back(self) -> None:
        """Quay về màn hình trước. Không tự emit signal — cleanup() trong
        MainWindow._on_tcp_demo_back sẽ xử lý logout/disconnect theo đúng
        thứ tự (emit → quit thread → wait) trước khi widget bị xóa."""
        if callable(self.on_back):
            self.on_back()

    def _handle_connect(self) -> None:
        host = self._host_edit.text().strip()
        port_s = self._port_edit.text().strip()
        if not host:
            self._on_error("Host không được để trống.")
            return
        try:
            port = int(port_s)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            self._on_error(f"Port không hợp lệ: {port_s!r}")
            return
        self._statusbar.showMessage(f"Đang kết nối tới {host}:{port}…")
        self._btn_connect.setEnabled(False)
        self._sig_connect.emit(host, port)

    def _handle_login(self) -> None:
        email = self._email_edit.text().strip()
        pwd   = self._pass_edit.text()
        if not email or not pwd:
            self._on_error("Nhập đầy đủ email và mật khẩu.")
            return
        self._statusbar.showMessage("Đang đăng nhập vào TCP Server…")
        self._btn_login.setEnabled(False)
        self._sig_login.emit(email, pwd)

    def _handle_logout(self) -> None:
        if self._token:
            self._sig_logout.emit(self._token)
        else:
            self._on_logout_ok()

    def _handle_view_detail(self) -> None:
        items = self._jobs_list.selectedItems()
        if not items:
            self._statusbar.showMessage("Chọn một tin tuyển dụng trước.")
            return
        job_id = items[0].data(Qt.ItemDataRole.UserRole)
        if not job_id:
            return
        self._selected_job_id = int(job_id)
        self._sig_job_detail.emit(int(job_id))
        self._tabs.setCurrentIndex(1)

    def _handle_apply(self) -> None:
        if not self._token or self._role != "candidate":
            self._on_error("Vui lòng đăng nhập bằng tài khoản ứng viên.")
            return
        if self._selected_job_id <= 0:
            self._on_error("Chưa chọn tin. Quay tab Việc làm chọn tin trước.")
            return
        cover = self._cover_edit.toPlainText().strip()
        self._apply_status_lbl.setText("Đang nộp đơn…")
        self._apply_status_lbl.setStyleSheet(f"color:{_MUTED};font-size:12px;")
        self._btn_submit.setEnabled(False)
        self._sig_apply.emit(self._token, self._selected_job_id, cover)

    def _handle_my_apps(self) -> None:
        if not self._token or self._role != "candidate":
            self._on_error("Vui lòng đăng nhập bằng tài khoản ứng viên.")
            return
        self._sig_my_apps.emit(self._token)
        self._tabs.setCurrentIndex(3)

    def _handle_comp_apps(self) -> None:
        if not self._token or self._role != "company":
            self._on_error("Vui lòng đăng nhập bằng tài khoản doanh nghiệp.")
            return
        self._sig_comp_apps.emit(self._token)
        self._tabs.setCurrentIndex(4)

    # ══════════════════════════════════════════════════════════════════════
    # Worker callbacks
    # ══════════════════════════════════════════════════════════════════════

    @Slot(str)
    def _on_connected(self, addr: str) -> None:
        self._set_connected(True)
        self._statusbar.showMessage(f"✅ Đã kết nối TCP tới {addr}")

    @Slot()
    def _on_disconnected(self) -> None:
        self._set_connected(False)
        self._set_logged_in(False)
        self._token = ""
        self._role  = ""
        self._statusbar.showMessage("Đã ngắt kết nối.")

    @Slot(str)
    def _on_error(self, msg: str) -> None:
        self._btn_connect.setEnabled(True)
        self._btn_login.setEnabled(True)
        if self._role == "candidate" and self._btn_disconnect.isEnabled():
            self._btn_submit.setEnabled(True)
        self._apply_status_lbl.setText(f"❌ {msg}")
        self._apply_status_lbl.setStyleSheet(f"color:{_ERROR};font-size:12px;")
        self._resp_view.appendPlainText(f"\n❌ LỖI: {msg}\n")
        self._statusbar.showMessage(f"Lỗi: {msg}")

    @Slot(str)
    def _on_req_log(self, text: str) -> None:
        self._req_view.appendPlainText("─" * 48 + "\n" + text + "\n")
        self._req_view.verticalScrollBar().setValue(
            self._req_view.verticalScrollBar().maximum()
        )
        self._tabs.setTabText(5, "📡 TCP Log ●")

    @Slot(str)
    def _on_resp_log(self, text: str) -> None:
        self._resp_view.appendPlainText("─" * 48 + "\n" + text + "\n")
        self._resp_view.verticalScrollBar().setValue(
            self._resp_view.verticalScrollBar().maximum()
        )

    @Slot(dict)
    def _on_login_ok(self, data: dict) -> None:
        self._token = data.get("session_token", "")
        user = data.get("user", {})
        self._role = user.get("role", "")
        name  = user.get("full_name", "")
        email = user.get("email", "")
        self._set_logged_in(True)
        self._user_lbl.setText(f"✅ {name}\n{email}\nRole: {self._role}")
        self._user_lbl.setStyleSheet(f"color:{_SUCCESS};font-size:11px;")
        self._statusbar.showMessage(f"✅ TCP Login: {name} ({self._role})")
        # Tự tải dữ liệu phù hợp
        self._sig_list_jobs.emit()
        if self._role == "candidate":
            self._sig_my_apps.emit(self._token)
        elif self._role == "company":
            self._sig_comp_apps.emit(self._token)

    @Slot()
    def _on_logout_ok(self) -> None:
        self._token = ""
        self._role  = ""
        self._set_logged_in(False)
        self._user_lbl.setText("Chưa đăng nhập vào TCP")
        self._user_lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;")
        self._statusbar.showMessage("Đã đăng xuất khỏi TCP.")

    @Slot(list)
    def _on_jobs_received(self, jobs: list) -> None:
        self._jobs = jobs
        self._jobs_list.clear()
        for job in jobs:
            item = QListWidgetItem(
                f"[ID:{job.get('id')}]  {job.get('title','')}\n"
                f"  🏢 {job.get('company_name','')}   📍 {job.get('location','')}"
            )
            item.setData(Qt.ItemDataRole.UserRole, job.get("id", 0))
            self._jobs_list.addItem(item)
        self._jobs_count_lbl.setText(f"Tổng: {len(jobs)} tin tuyển dụng")
        self._statusbar.showMessage(f"✅ {len(jobs)} tin từ SQLite Server.")
        self._tabs.setCurrentIndex(0)

    @Slot(dict)
    def _on_job_detail(self, job: dict) -> None:
        if not job:
            self._detail_view.setPlainText("Không tìm thấy tin.")
            return
        self._selected_job_id = int(job.get("id", 0))
        html = (
            f"<h2 style='color:{_NAVY};'>{job.get('title','')}</h2>"
            f"<p><b>Công ty:</b> {job.get('company_name','')}</p>"
            f"<p><b>Địa điểm:</b> {job.get('location','')}</p>"
            f"<hr/>"
            f"<p><b>Mô tả:</b></p><p>{job.get('description','')}</p>"
            f"<p><b>Yêu cầu:</b></p><p>{job.get('requirements','')}</p>"
            f"<hr/>"
            f"<p style='color:{_MUTED};font-size:11px;'>"
            f"ID: {job.get('id')}  |  Đăng: {job.get('created_at','')}</p>"
        )
        self._detail_view.setHtml(html)
        self._apply_job_lbl.setText(
            f"Ứng tuyển: [{job.get('id')}] {job.get('title','')}"
        )

    @Slot(str)
    def _on_apply_ok(self, msg: str) -> None:
        self._btn_submit.setEnabled(True)
        self._apply_status_lbl.setText(f"✅ {msg}")
        self._apply_status_lbl.setStyleSheet(f"color:{_SUCCESS};font-size:12px;")
        self._statusbar.showMessage(f"✅ {msg}")
        if self._token and self._role == "candidate":
            self._sig_my_apps.emit(self._token)

    @Slot(list)
    def _on_my_apps(self, apps: list) -> None:
        self._myapps_list.clear()
        icons = {
            "submitted": "🔵", "reviewing": "🟡", "shortlisted": "🟢",
            "offered": "🏆", "rejected": "🔴", "withdrawn": "⚫",
            "assessment": "🟠", "interview": "🟣",
        }
        for app in apps:
            icon = icons.get(app.get("status", ""), "⚪")
            item = QListWidgetItem(
                f"{icon} [{app.get('id')}]  {app.get('job_title','')}\n"
                f"  🏢 {app.get('company_name','')}   📅 {app.get('applied_at','')}   {app.get('status','')}"
            )
            self._myapps_list.addItem(item)
        self._myapps_count_lbl.setText(f"Tổng: {len(apps)} đơn")
        self._statusbar.showMessage(f"✅ {len(apps)} đơn ứng tuyển của bạn.")

    @Slot(list)
    def _on_company_apps(self, apps: list) -> None:
        self._compapps_list.clear()
        icons = {
            "submitted": "🔵", "reviewing": "🟡", "shortlisted": "🟢",
            "offered": "🏆", "rejected": "🔴", "withdrawn": "⚫",
        }
        for app in apps:
            icon = icons.get(app.get("status", ""), "⚪")
            item = QListWidgetItem(
                f"{icon} [{app.get('id')}]  {app.get('candidate_name','')}\n"
                f"  💼 {app.get('job_title','')}   📅 {app.get('applied_at','')}   {app.get('status','')}"
            )
            self._compapps_list.addItem(item)
        self._compapps_count_lbl.setText(f"Tổng: {len(apps)} đơn")
        self._statusbar.showMessage(f"✅ {len(apps)} đơn thuộc doanh nghiệp của bạn.")

    # ══════════════════════════════════════════════════════════════════════
    # State
    # ══════════════════════════════════════════════════════════════════════

    def _set_connected(self, connected: bool) -> None:
        self._btn_connect.setEnabled(not connected)
        self._btn_disconnect.setEnabled(connected)
        for b in (self._btn_ping, self._btn_sinfo, self._btn_listjobs,
                  self._btn_refresh_jobs):
            b.setEnabled(connected)
        if not connected:
            self._set_logged_in(False)
        dot_color = _SUCCESS if connected else _ERROR
        self._status_dot.setStyleSheet(f"color:{dot_color};font-size:13px;")
        self._status_lbl.setText("Đã kết nối TCP" if connected else "Chưa kết nối")

    def _set_logged_in(self, logged: bool) -> None:
        self._btn_login.setEnabled(not logged)
        self._btn_logout.setEnabled(logged)
        self._btn_submit.setEnabled(logged and self._role == "candidate")
        self._btn_myapps.setEnabled(logged and self._role == "candidate")
        self._btn_compapps.setEnabled(logged and self._role == "company")
        self._btn_refresh_myapps.setEnabled(logged and self._role == "candidate")
        self._btn_refresh_compapps.setEnabled(logged and self._role == "company")

    # ── Cleanup ───────────────────────────────────────────────────────────

    def cleanup(self) -> None:
        """Dừng worker thread và đóng socket — BẮT BUỘC gọi trước deleteLater().

        Thứ tự đảm bảo:
        1. Emit logout + disconnect (queued — được event loop xử lý trước quit)
        2. Direct-disconnect socket (fallback nếu queued event chưa kịp chạy)
        3. thread.quit() + wait() — thread dừng hẳn trước khi widget bị hủy
        """
        # 1. Best-effort logout qua worker (queued, xử lý trước quit vì FIFO)
        if self._token:
            self._sig_logout.emit(self._token)
        self._sig_disconnect.emit()

        # 2. Direct teardown socket — an toàn vì không có send nào đang chờ
        worker_client = getattr(self._worker, "_client", None)
        if worker_client is not None:
            try:
                worker_client.disconnect()
            except Exception:
                pass
            self._worker._client = None

        # 3. Dừng thread hẳn
        self._thread.quit()
        if not self._thread.wait(3000):
            logger.warning("TCP worker thread không dừng trong 3s.")
        self._token = ""
        self._role = ""
