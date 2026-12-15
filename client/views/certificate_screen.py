"""Certificate listing, issuance, and verification view."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.utils.constants import COLOR_OFF_WHITE
from app.utils.styles import primary_button_style, secondary_button_style
from client.components.status_banner import StatusBanner
from client.components.workflow_page import add_workflow_header
from client.views.extended_workflow_contracts import CertificateController


class CertificateScreen(QWidget):
    """Certificate actions are gated by permissions from the real Controller."""

    _MANAGER_ROLES = {"company", "expert", "admin"}

    def __init__(
        self,
        role: str,
        controller: CertificateController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._role = role
        self._controller = controller
        self._on_back_cb: Callable[[], None] | None = None
        self.setObjectName("ManagementPage")
        self.setStyleSheet(f"QWidget#ManagementPage {{ background:{COLOR_OFF_WHITE}; }}"
                           "QLabel {background:transparent;border:none;}"
                           "QPushButton {min-height:0px;}"
                           "QLineEdit, QComboBox {min-height:0px;padding:7px 10px;}")
        self._build_ui()
        if controller is None:
            self._status.set_status(
                "Chưa có Certificate Controller. Danh sách, cấp mới và xác minh "
                "chưa được kết nối; không có chứng chỉ mẫu.",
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
            layout, "Chứng chỉ kỹ năng", self._handle_back
        )
        self._status = StatusBanner()
        layout.addWidget(self._status)

        toolbar = QHBoxLayout()
        self._refresh_button = QPushButton("Tải chứng chỉ")
        self._refresh_button.setStyleSheet(secondary_button_style(font_size=12))
        self._refresh_button.clicked.connect(self.refresh)
        toolbar.addStretch()
        toolbar.addWidget(self._refresh_button)
        layout.addLayout(toolbar)

        # ── Splitter ngang: bảng (trái) | panel hành động (phải, có cuộn) ────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(6)

        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels(
            ["Mã chứng chỉ", "Chủ sở hữu", "Kỹ năng",
             "Điểm", "Trạng thái", "Cấp ngày", "Hết hạn"]
        )
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._table.horizontalHeader().setMinimumSectionSize(70)
        for column in (3, 4, 5, 6):
            self._table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(42)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.itemSelectionChanged.connect(self._selection_changed)
        splitter.addWidget(self._table)

        # ── Panel phải: xác minh + cấp + thu hồi ────────────────────────────
        right_container = QWidget()
        right_lay = QVBoxLayout(right_container)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(12)

        # Xác minh
        self._verify_panel = QFrame()
        self._verify_panel.setObjectName("CertificateVerifyPanel")
        self._verify_panel.setStyleSheet(
            "QFrame#CertificateVerifyPanel{background:#FFFFFF;"
            "border:1px solid #DEE7F0;border-radius:12px;}"
        )
        verify_lay = QVBoxLayout(self._verify_panel)
        verify_lay.setContentsMargins(18, 14, 18, 14)
        verify_lay.setSpacing(8)
        v_title = QLabel("Tra cứu và xác minh chứng chỉ")
        v_title.setStyleSheet("font-size:13px;font-weight:600;color:#132D4D;")
        verify_lay.addWidget(v_title)
        verify_form = QFormLayout()
        verify_form.setSpacing(6)
        self._verify_code = QLineEdit()
        self._verify_code.setPlaceholderText("Nhập mã chứng chỉ")
        self._verify_button = QPushButton("Xác minh")
        self._verify_button.setStyleSheet(secondary_button_style(font_size=12))
        self._verify_button.clicked.connect(self._verify_certificate)
        verify_form.addRow("Mã chứng chỉ:", self._verify_code)
        verify_form.addRow("", self._verify_button)
        verify_lay.addLayout(verify_form)
        right_lay.addWidget(self._verify_panel)

        # Cấp chứng chỉ (admin/có quyền)
        self._issue_panel = QFrame()
        self._issue_panel.setObjectName("CertificateIssuePanel")
        self._issue_panel.setStyleSheet(
            "QFrame#CertificateIssuePanel{background:#FFFFFF;"
            "border:1px solid #DEE7F0;border-radius:12px;}"
        )
        issue_lay = QVBoxLayout(self._issue_panel)
        issue_lay.setContentsMargins(18, 14, 18, 14)
        issue_lay.setSpacing(8)
        i_title = QLabel("Cấp chứng chỉ")
        i_title.setStyleSheet("font-size:13px;font-weight:600;color:#132D4D;")
        issue_lay.addWidget(i_title)
        i_note = QLabel(
            "Chọn ứng viên đã đạt bài đánh giá và kỹ năng tương ứng. Điểm lấy từ kết quả công bố."
        )
        i_note.setWordWrap(True)
        i_note.setStyleSheet("font-size:11px;color:#66768B;")
        issue_lay.addWidget(i_note)
        issue_form = QFormLayout()
        issue_form.setSpacing(6)
        self._user_id = QComboBox()
        self._user_id.addItem("Chọn ứng viên", 0)
        self._eligible = None
        self._user_id.currentIndexChanged.connect(self._refresh_eligible_skills)
        self._user_id.setToolTip("Chọn ứng viên có trong danh sách.")
        self._skill_id = QComboBox()
        self._skill_id.addItem("Chọn kỹ năng", 0)
        self._skill_id.setToolTip("Chọn kỹ năng đã được quản lý.")
        self._user_id.value = lambda: int(self._user_id.currentData() or 0)
        self._skill_id.value = lambda: int(self._skill_id.currentData() or 0)
        self._user_id.setValue = lambda value: self._set_combo_value(
            self._user_id, int(value), "Ứng viên"
        )
        self._skill_id.setValue = lambda value: self._set_combo_value(
            self._skill_id, int(value), "Kỹ năng"
        )
        self._issue_button = QPushButton("Cấp chứng chỉ")
        self._issue_button.setStyleSheet(
            primary_button_style(font_size=12, padding="8px 14px")
        )
        self._issue_button.clicked.connect(self._issue_certificate)
        self._revoke_button = QPushButton("Thu hồi chứng chỉ đã chọn")
        self._revoke_button.setStyleSheet(secondary_button_style(font_size=12))
        self._revoke_button.clicked.connect(self._revoke_certificate)
        issue_form.addRow("Ứng viên:", self._user_id)
        issue_form.addRow("Kỹ năng:", self._skill_id)
        issue_form.addRow("", self._issue_button)
        issue_form.addRow("", self._revoke_button)
        issue_lay.addLayout(issue_form)
        right_lay.addWidget(self._issue_panel)

        self._verification_status = QLabel("")
        self._verification_status.setWordWrap(True)
        self._verification_status.setStyleSheet(
            "font-size:12px;padding:6px;border-radius:6px;"
        )
        right_lay.addWidget(self._verification_status)
        right_lay.addStretch()

        # Scroll area cho panel phải
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        right_scroll.setWidget(right_container)
        right_scroll.setMinimumWidth(300)
        right_scroll.setMaximumWidth(460)
        splitter.addWidget(right_scroll)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        # ── Trạng thái ban đầu ────────────────────────────────────────────────
        self._management_section = right_container   # backward compat

        if self._role == "candidate":
            self._issue_panel.hide()
        self._refresh_button.setEnabled(self._controller is not None)
        self._set_management_enabled(False, False)
        self._revoke_button.setEnabled(False)

    def refresh(self) -> None:
        if self._controller is None:
            self._status.set_status(
                "Chưa có Certificate Controller; thao tác đang khóa.",
                "unavailable",
            )
            return
        permissions = self._controller.get_permissions()
        can_manage = self._role in self._MANAGER_ROLES
        self._set_management_enabled(
            can_manage and permissions.can_issue,
            can_manage and permissions.can_verify,
        )
        self._revoke_button.setVisible(self._role == "admin")
        self._revoke_button.setEnabled(False)
        if permissions.can_issue and callable(getattr(self._controller, "list_eligible", None)):
            data, error = self._controller.list_eligible()
            self._eligible = (data or {}).get("eligible", [])
            self._user_id.blockSignals(True)
            self._user_id.clear()
            self._user_id.addItem("Chọn ứng viên đủ điều kiện", 0)
            names = {row["user_id"]: row["subject_name"] for row in self._eligible}
            for uid, name in names.items():
                self._user_id.addItem(name, uid)
            self._user_id.blockSignals(False)
            self._refresh_eligible_skills()
            if error:
                self._status.set_status(error, "error")
                return
        self._status.set_status("Đang tải chứng chỉ...", "loading")
        result = self._controller.list_certificates()
        self._table.setRowCount(0)
        if not result.success:
            self._status.set_status(
                result.message or "Không thể tải chứng chỉ.", "error"
            )
            return
        for certificate in result.items:
            row = self._table.rowCount()
            self._table.insertRow(row)
            values = (
                certificate.cert_code,
                certificate.subject_name,
                certificate.skill_name,
                f"{certificate.score:g}" if certificate.score is not None else "—",
                {
                    "active": "Có hiệu lực",
                    "revoked": "Đã thu hồi",
                    "expired": "Hết hạn",
                }.get(certificate.status, certificate.status),
                certificate.issued_at,
                certificate.expires_at or "Không thời hạn",
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, certificate.id)
                self._table.setItem(row, column, cell)
        self._status.set_status(
            "" if result.items else "Chưa có chứng chỉ.",
            "info" if result.items else "empty",
        )
        self._revoke_button.setEnabled(False)

    def _refresh_eligible_skills(self, *_):
        if self._eligible is None:
            return
        self._skill_id.clear()
        self._skill_id.addItem("Chọn kỹ năng", 0)
        for row in self._eligible:
            if row["user_id"] == self._user_id.currentData():
                self._skill_id.addItem(f'{row["skill_name"]} ({row["score"]:g}/100)', row["skill_id"])

    def _set_management_enabled(self, can_issue: bool, can_verify: bool) -> None:
        self._issue_panel.setVisible(can_issue)
        self._verify_panel.setVisible(can_verify)
        self._management_section.setVisible(can_issue or can_verify)
        self._issue_button.setEnabled(can_issue)
        self._user_id.setEnabled(can_issue)
        self._skill_id.setEnabled(can_issue)
        self._verify_code.setEnabled(can_verify)
        self._verify_button.setEnabled(can_verify)

    @staticmethod
    def _select_combo_data(combo: QComboBox, data: int) -> None:
        for index in range(combo.count()):
            if int(combo.itemData(index) or 0) == data:
                combo.setCurrentIndex(index)
                return

    def _set_combo_value(self, combo: QComboBox, data: int, kind: str) -> None:
        if data <= 0:
            combo.setCurrentIndex(0)
            return
        self._select_combo_data(combo, data)
        if combo.currentData() != data:
            combo.addItem(f"{kind} #{data}", data)
            combo.setCurrentIndex(combo.count() - 1)

    def _issue_certificate(self) -> None:
        if self._controller is None or self._role not in self._MANAGER_ROLES:
            return
        if self._user_id.value() <= 0 or self._skill_id.value() <= 0:
            self._status.set_status(
                "Nhập Candidate ID và Skill ID hợp lệ.", "error"
            )
            return
        confirmation = QMessageBox.question(
            self,
            "Cấp chứng chỉ",
            "Xác nhận cấp chứng chỉ cho Candidate và kỹ năng đã chọn?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmation != QMessageBox.StandardButton.Yes:
            return
        result = self._controller.issue_certificate(
            self._user_id.value(), self._skill_id.value(), None
        )
        self._status.set_status(
            result.message or (
                "Đã cấp chứng chỉ."
                if result.success
                else "Không thể cấp chứng chỉ."
            ),
            "success" if result.success else "error",
        )
        if result.success:
            self.refresh()

    def _selection_changed(self) -> None:
        row = self._table.currentRow()
        cell = self._table.item(row, 0) if row >= 0 else None
        certificate_id = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        self._revoke_button.setEnabled(
            self._controller is not None
            and self._role == "admin"
            and isinstance(certificate_id, int)
        )

    def _verify_certificate(self) -> None:
        if self._controller is None or self._role not in self._MANAGER_ROLES:
            return
        code = self._verify_code.text().strip()
        if not code:
            self._verification_status.setText("Vui lòng nhập mã chứng chỉ.")
            return
        result = self._controller.verify_certificate(code)
        if not result.success or result.certificate is None:
            self._verification_status.setText(
                result.message or "Không tìm thấy chứng chỉ hợp lệ."
            )
            return
        certificate = result.certificate
        score = (
            f" | Điểm: {certificate.score:g}"
            if certificate.score is not None
            else ""
        )
        self._verification_status.setText(
            f"Mã {certificate.cert_code} — {certificate.subject_name} — "
            f"{certificate.skill_name} — {certificate.status}{score}"
        )

    def _revoke_certificate(self) -> None:
        if self._controller is None or self._role != "admin":
            return
        row = self._table.currentRow()
        cell = self._table.item(row, 0) if row >= 0 else None
        certificate_id = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not isinstance(certificate_id, int):
            self._status.set_status("Chọn chứng chỉ cần thu hồi.", "error")
            return
        confirmation = QMessageBox.question(
            self,
            "Thu hồi chứng chỉ",
            "Chứng chỉ đã thu hồi không thể được kích hoạt lại. Tiếp tục?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmation != QMessageBox.StandardButton.Yes:
            return
        if callable(getattr(self._controller, "list_eligible", None)):
            reason, ok = QInputDialog.getText(self, "Lý do thu hồi", "Nhập lý do thu hồi chứng chỉ:")
            if not ok or not reason.strip():
                return
            result = self._controller.revoke_certificate(certificate_id, reason.strip())
        else:
            result = self._controller.revoke_certificate(certificate_id)
        self._status.set_status(
            result.message or (
                "Đã thu hồi chứng chỉ."
                if result.success
                else "Không thể thu hồi chứng chỉ."
            ),
            "success" if result.success else "error",
        )
        if result.success:
            self.refresh()

    def _handle_back(self) -> None:
        if self._on_back_cb is not None:
            self._on_back_cb()

