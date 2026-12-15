"""Save an explicitly requested PDF without trusting the remote filename as a path."""
from pathlib import Path, PurePosixPath
import base64
import binascii
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox


def save_pdf(parent, response):
    if not response.success:
        QMessageBox.warning(parent, "Tài liệu", response.message)
        return
    data = response.data or {}
    try:
        encoded = data["content_b64"]
        if not isinstance(encoded,str) or len(encoded)>((2*1024*1024+2)//3)*4:
            raise ValueError("size")
        content = base64.b64decode(encoded, validate=True)
        if not content.startswith(b"%PDF-") or len(content)>2*1024*1024:
            raise ValueError("pdf")
    except (ValueError, KeyError, TypeError, binascii.Error):
        QMessageBox.warning(parent, "Tài liệu", "Dữ liệu PDF máy chủ trả về không hợp lệ.")
        return
    filename = PurePosixPath(str(data.get("filename") or "document.pdf").replace(chr(92),"/")).name
    filename = "".join(c if c not in '<>:"/\\|?*' and ord(c)>=32 else "_" for c in filename)
    path, _ = QFileDialog.getSaveFileName(parent, "Lưu tài liệu PDF", filename, "PDF (*.pdf)")
    if not path:
        return
    dest = Path(path)
    if dest.suffix.lower() != ".pdf":
        dest = dest.with_suffix(".pdf")
        if dest.exists() and QMessageBox.question(parent, "Ghi đè tài liệu", f"File {dest.name} đã tồn tại. Ghi đè?") != QMessageBox.StandardButton.Yes:
            return
    try:
        dest.write_bytes(content)
    except OSError:
        QMessageBox.warning(parent, "Tài liệu", "Không thể lưu PDF.")
        return
    if QMessageBox.question(parent, "Đã lưu PDF", "Mở tài liệu bằng trình đọc PDF mặc định?") == QMessageBox.StandardButton.Yes:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(dest.resolve()))):
            QMessageBox.warning(parent, "Tài liệu", "Không thể mở PDF; bạn có thể mở file đã lưu.")
