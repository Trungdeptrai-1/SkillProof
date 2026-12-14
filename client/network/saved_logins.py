"""Optional Windows-only saved logins, protected with per-user DPAPI."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import tempfile
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, decrypt: bool = False) -> bytes:
    """Encrypt/decrypt as the current Windows user, without a system UI."""
    if os.name != "nt":
        raise OSError("Saved logins require Windows.")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = _Blob(len(data), raw)
    output = _Blob()
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [
        ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel.LocalFree(ctypes.cast(output.pbData, ctypes.c_void_p))


class SavedLogins:
    """One encrypted file per account and endpoint; never store plain passwords."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory or (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "SkillProof" / "saved-logins"
        )

    @property
    def available(self) -> bool:
        return os.name == "nt"

    @staticmethod
    def _identity(host: str, port: int, email: str) -> tuple[str, int, str]:
        return host.strip().lower(), int(port), email.strip().lower()

    def _path(self, host: str, port: int, email: str) -> Path:
        key = json.dumps(self._identity(host, port, email)).encode("utf-8")
        return self.directory / (hashlib.sha256(key).hexdigest() + ".bin")

    def save(self, host: str, port: int, email: str, password: str) -> None:
        if not self.available:
            raise OSError("Saved logins require Windows.")
        identity = self._identity(host, port, email)
        data = json.dumps([*identity, password], ensure_ascii=False).encode("utf-8")
        encrypted = _dpapi(data)
        self.directory.mkdir(parents=True, exist_ok=True)
        # Atomic replacement, including when two clients are open.
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as handle:
                temp = Path(handle.name)
                handle.write(encrypted)
            os.replace(temp, self._path(*identity))
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def _read(self, path: Path) -> tuple[str, int, str, str]:
        host, port, email, password = json.loads(_dpapi(path.read_bytes(), True))
        if not all(isinstance(v, str) for v in (host, email, password)) or not isinstance(port, int):
            raise ValueError("Invalid saved login")
        return host, port, email, password

    def accounts(self, host: str, port: int) -> list[str]:
        if not self.available:
            return []
        result = set()
        for path in self.directory.glob("*.bin"):
            try:
                h, p, email, _ = self._read(path)
                if (h, p) == (host.strip().lower(), int(port)):
                    result.add(email)
            except (OSError, ValueError, TypeError, UnicodeError):
                continue
        return sorted(result)

    def load(self, host: str, port: int, email: str) -> str:
        if not self.available:
            raise OSError("Saved logins require Windows.")
        h, p, e, password = self._read(self._path(host, port, email))
        if (h, p, e) != self._identity(host, port, email):
            raise ValueError("Invalid saved login identity")
        return password

    def forget(self, host: str, port: int, email: str) -> None:
        self._path(host, port, email).unlink(missing_ok=True)
