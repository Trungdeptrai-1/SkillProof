"""
shared.network.protocol
=======================
Giao thức TCP đóng khung cho SkillProof.

Định dạng gói tin (wire format):
    [4 byte big-endian unsigned int — độ dài body tính bằng byte]
    [body — JSON UTF-8]

Giới hạn:
    MAX_FRAME_BYTES = 4 MiB  (4 * 1024 * 1024)

Không dùng pickle. Không ghi mật khẩu / token vào log.
Không giả sử recv() một lần đã đủ — luôn dùng recv_exact().
"""

from __future__ import annotations

import json
import logging
import socket
import struct
import uuid
from typing import Any

logger = logging.getLogger(__name__)

# ── Giới hạn kích thước ──────────────────────────────────────────────────────
MAX_FRAME_BYTES: int = 4 * 1024 * 1024   # 4 MiB

# Header: 4 byte big-endian unsigned int
_HEADER_FMT  = "!I"
_HEADER_SIZE = struct.calcsize(_HEADER_FMT)   # == 4


# ── Ngoại lệ ────────────────────────────────────────────────────────────────

class FrameError(OSError):
    """Lỗi cơ sở của giao thức đóng khung."""


class FrameTooLargeError(FrameError):
    """Gói tin vượt MAX_FRAME_BYTES."""

    def __init__(self, declared_size: int) -> None:
        super().__init__(
            f"Frame quá lớn: {declared_size} byte "
            f"(giới hạn {MAX_FRAME_BYTES} byte)"
        )
        self.declared_size = declared_size


class ConnectionClosedError(FrameError):
    """Kết nối bị đóng trước khi đọc đủ dữ liệu (EOF)."""

    def __init__(self, context: str = "") -> None:
        msg = "Kết nối đóng bất ngờ (EOF)"
        if context:
            msg = f"{msg} — {context}"
        super().__init__(msg)


# ── Hàm cơ sở ───────────────────────────────────────────────────────────────

def recv_exact(sock: socket.socket, n: int) -> bytes:
    """Đọc đúng ``n`` byte từ socket, bất kể TCP phân mảnh thế nào.

    Raises
    ------
    ConnectionClosedError
        Nếu kết nối đóng trước khi đọc đủ ``n`` byte.
    OSError / TimeoutError
        Truyền thẳng từ socket.
    """
    if n == 0:
        return b""
    buf = bytearray(n)
    view = memoryview(buf)
    received = 0
    while received < n:
        chunk = sock.recv_into(view[received:], n - received)
        if chunk == 0:
            raise ConnectionClosedError(
                f"đã nhận {received}/{n} byte"
            )
        received += chunk
    return bytes(buf)


def recv_frame(sock: socket.socket) -> dict[str, Any]:
    """Đọc một gói tin hoàn chỉnh từ socket.

    Trả về dict Python đã giải mã từ JSON.

    Raises
    ------
    FrameTooLargeError
        Header khai báo kích thước > MAX_FRAME_BYTES.
    FrameError
        Body không phải JSON hợp lệ hoặc không phải dict.
    ConnectionClosedError
        EOF trước khi đọc đủ header hoặc body.
    OSError / TimeoutError
        Truyền thẳng từ socket.
    """
    # Đọc header
    raw_header = recv_exact(sock, _HEADER_SIZE)
    (body_len,) = struct.unpack(_HEADER_FMT, raw_header)

    if body_len > MAX_FRAME_BYTES:
        raise FrameTooLargeError(body_len)

    if body_len == 0:
        raise FrameError("Body rỗng (0 byte) không hợp lệ")

    # Đọc body
    raw_body = recv_exact(sock, body_len)

    # Giải mã JSON
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FrameError(f"Body không phải JSON hợp lệ: {exc}") from exc

    if not isinstance(payload, dict):
        raise FrameError("Payload phải là JSON object (dict)")

    return payload


def send_frame(sock: socket.socket, payload: dict[str, Any]) -> None:
    """Đóng khung và gửi ``payload`` qua socket.

    Raises
    ------
    FrameTooLargeError
        Payload đã mã hoá vượt MAX_FRAME_BYTES.
    OSError / TimeoutError
        Truyền thẳng từ socket.
    """
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    if len(body) > MAX_FRAME_BYTES:
        raise FrameTooLargeError(len(body))

    header = struct.pack(_HEADER_FMT, len(body))
    # sendall đảm bảo gửi toàn bộ dữ liệu dù TCP phân mảnh
    sock.sendall(header + body)


# ── Helpers xây dựng gói tin ─────────────────────────────────────────────────

def build_request(
    action: str,
    payload: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Tạo gói tin request chuẩn."""
    return {
        "request_id": request_id or str(uuid.uuid4()),
        "action": action,
        "payload": payload or {},
    }


def build_response(
    request_id: str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tạo gói tin response thành công."""
    return {
        "request_id": request_id,
        "success": True,
        "data": data or {},
        "error": None,
    }


def build_error_response(
    request_id: str,
    error_message: str,
) -> dict[str, Any]:
    """Tạo gói tin response lỗi."""
    return {
        "request_id": request_id,
        "success": False,
        "data": {},
        "error": error_message,
    }
