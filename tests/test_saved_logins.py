"""Saved-login tests: account isolation and encrypted persistence."""
import os

import pytest

from client.network import saved_logins
from client.network.saved_logins import SavedLogins


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(SavedLogins, "available", property(lambda self: True))
    # Fake DPAPI only for portable tests; native Windows round trip below.
    monkeypatch.setattr(saved_logins, "_dpapi",
                        lambda data, decrypt=False: bytes(b ^ 0xA5 for b in data))
    return SavedLogins(tmp_path)


def test_multiple_accounts_and_endpoint_isolation(vault):
    vault.save("127.0.0.1", 5055, "FPT@example.test", "password-one")
    vault.save("127.0.0.1", 5055, "an@example.test", "password-two")
    vault.save("192.168.1.1", 5055, "an@example.test", "different")
    assert vault.accounts("127.0.0.1", 5055) == ["an@example.test", "fpt@example.test"]
    assert vault.accounts("127.0.0.1", 5056) == []
    assert vault.load("127.0.0.1", 5055, "FPT@example.test") == "password-one"
    assert vault.load("192.168.1.1", 5055, "an@example.test") == "different"
    with pytest.raises(FileNotFoundError):
        vault.load("127.0.0.1", 5056, "an@example.test")
    assert all(b"password-one" not in f.read_bytes() for f in vault.directory.glob("*.bin"))


def test_replace_and_delete_one_account(vault):
    vault.save("localhost", 5055, "a@test", "old")
    vault.save("localhost", 5055, "b@test", "other")
    vault.save("localhost", 5055, "a@test", "new")
    assert vault.load("localhost", 5055, "a@test") == "new"
    vault.forget("localhost", 5055, "a@test")
    assert vault.accounts("localhost", 5055) == ["b@test"]
    assert vault.load("localhost", 5055, "b@test") == "other"


def test_encryption_failure_does_not_write_plaintext(vault, monkeypatch):
    def fail(data, decrypt=False):
        raise OSError("DPAPI unavailable")
    monkeypatch.setattr(saved_logins, "_dpapi", fail)
    with pytest.raises(OSError):
        vault.save("localhost", 5055, "a@test", "secret")
    assert not list(vault.directory.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Native Windows DPAPI")
def test_native_windows_dpapi(tmp_path):
    vault = SavedLogins(tmp_path)
    password = "Mật khẩu!2026"
    vault.save("localhost", 5055, "user@test", password)
    assert SavedLogins(tmp_path).load("localhost", 5055, "user@test") == password
    assert password.encode("utf-8") not in next(tmp_path.glob("*.bin")).read_bytes()
