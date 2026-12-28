from __future__ import annotations

import os

import pytest

from arcanum.core.password_vault import (
    AutoUnlockError,
    InvalidMasterPassword,
    PasswordVault,
    PasswordVaultError,
    normalize_secure_origin,
)
from arcanum.ui.password_manager_dialog import unlock_vault_at_startup


def test_vault_encrypts_and_round_trips_credentials(tmp_path) -> None:
    path = tmp_path / "passwords.vault"
    vault = PasswordVault(path)
    vault.create("master-password")
    vault.save("https://Example.com/login", "alice", "secret-value")

    encrypted_file = path.read_text(encoding="utf-8")
    assert "secret-value" not in encrypted_file
    assert "alice" not in encrypted_file

    reopened = PasswordVault(path)
    with pytest.raises(InvalidMasterPassword):
        reopened.unlock("incorrect-password")
    reopened.unlock("master-password")
    assert reopened.entries_for_origin("https://example.com/another-page") == [
        vault.entries()[0]
    ]


def test_vault_replaces_and_deletes_credentials_by_exact_origin(tmp_path) -> None:
    vault = PasswordVault(tmp_path / "passwords.vault")
    vault.create("master-password")
    vault.save("https://example.com", "alice", "first")
    vault.save("https://example.com:8443", "alice", "other-origin")
    vault.save("https://example.com", "alice", "updated")

    assert [(entry.origin, entry.password) for entry in vault.entries()] == [
        ("https://example.com", "updated"),
        ("https://example.com:8443", "other-origin"),
    ]
    vault.delete("https://example.com", "alice")
    assert [entry.origin for entry in vault.entries()] == ["https://example.com:8443"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://Example.com:443/path?q=1", "https://example.com"),
        ("https://example.com:8443/login", "https://example.com:8443"),
        ("http://example.com", ""),
        ("https://user@example.com", ""),
    ],
)
def test_normalize_secure_origin(raw: str, expected: str) -> None:
    assert normalize_secure_origin(raw) == expected


def test_vault_rejects_short_master_password(tmp_path) -> None:
    vault = PasswordVault(tmp_path / "passwords.vault")

    with pytest.raises(PasswordVaultError, match="8 caractères"):
        vault.create("short")


@pytest.mark.skipif(os.name != "nt", reason="Le déverrouillage automatique utilise Windows DPAPI.")
def test_vault_auto_unlocks_with_current_windows_account(tmp_path) -> None:
    path = tmp_path / "passwords.vault"
    vault = PasswordVault(path)
    vault.create("master-password")
    vault.save("https://example.com", "alice", "secret-value")
    vault.enable_windows_auto_unlock()
    vault.lock()

    reopened = PasswordVault(path)
    assert reopened.auto_unlock_enabled is True
    assert unlock_vault_at_startup(reopened) is True
    assert reopened.entries_for_origin("https://example.com")[0].password == "secret-value"

    reopened.lock()
    reopened.auto_unlock_path.write_bytes(b"corrupted")
    with pytest.raises(AutoUnlockError):
        reopened.unlock_with_windows_account()
    assert reopened.unlocked is False
