from __future__ import annotations

from pathlib import Path

from vaultconfig.secrets import (
    DEFAULT_MIN_PASSPHRASE_LENGTH,
    FileVault,
    KeyringVault,
    SecretBackendInfo,
    SecretExistsError,
    SecretNotFoundError,
    SecretStoreUnavailableError,
    VaultConflictError,
    VaultError,
    VaultFormatError,
    VaultPassphrasePolicyError,
    VaultPermissionError,
    VaultUnlockError,
)


def test_supported_vaultconfig_public_contract(tmp_path: Path) -> None:
    assert DEFAULT_MIN_PASSPHRASE_LENGTH > 0
    assert all(
        symbol is not None
        for symbol in (
            FileVault,
            KeyringVault,
            SecretBackendInfo,
            SecretExistsError,
            SecretNotFoundError,
            SecretStoreUnavailableError,
            VaultConflictError,
            VaultError,
            VaultFormatError,
            VaultPassphrasePolicyError,
            VaultPermissionError,
            VaultUnlockError,
        )
    )

    passphrase = "a sufficiently long test passphrase"
    vault = FileVault(
        tmp_path / "credentials.vault",
        min_passphrase_length=DEFAULT_MIN_PASSPHRASE_LENGTH,
    )
    vault.initialize(passphrase)

    with vault.open(passphrase) as store:
        store.create_secret("mail:test", "secret-value")
        assert store.get_secret("mail:test") == "secret-value"
        store.set_secret("mail:test", "replacement")
        assert store.get_secret("mail:test") == "replacement"

    info = vault.inspect()
    assert info.entry_count == 1
    assert all(hasattr(info, field) for field in ("format", "kdf_name", "memlimit_bytes", "opslimit"))

    with vault.open(passphrase) as store:
        assert store.delete_secret("mail:test") is True
