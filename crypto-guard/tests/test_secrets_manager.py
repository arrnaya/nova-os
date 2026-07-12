"""Tests for crypto_guard.secrets_manager module."""

from __future__ import annotations

from pathlib import Path

import pytest

from crypto_guard.exceptions import KeyVaultError, PolicyViolationError
from crypto_guard.key_vault import KeyVault
from crypto_guard.secrets_manager import SecretMetadata, SecretsManager


class TestSecretsManager:
    @pytest.fixture(autouse=True)
    def temp_vault(self, tmp_path: Path) -> None:
        KeyVault.VAULT_FILE = tmp_path / "test_vault.db"
        SecretsManager.DB_PATH = tmp_path / "test_secrets.db"
        yield
        for p in [KeyVault.VAULT_FILE, SecretsManager.DB_PATH]:
            if p.exists():
                p.unlink()

    def test_store_and_retrieve(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        meta = sm.store("api_key", "sk-test-12345", scope="cloud")
        assert meta.secret_id == "api_key"
        assert meta.scope == "cloud"
        value = sm.retrieve_string("api_key", expected_scope="cloud")
        assert value == "sk-test-12345"

    def test_retrieve_bytes(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("bin_secret", b"\x00\x01\x02\xff")
        value = sm.retrieve("bin_secret")
        assert value == b"\x00\x01\x02\xff"

    def test_scope_mismatch(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("key", "value", scope="local")
        with pytest.raises(PolicyViolationError):
            sm.retrieve("key", expected_scope="cloud")

    def test_not_found(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        with pytest.raises(KeyVaultError):
            sm.retrieve("nonexistent")

    def test_delete(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("to_delete", "value")
        assert sm.delete("to_delete") is True
        with pytest.raises(KeyVaultError):
            sm.retrieve("to_delete")

    def test_list_secrets(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("a", "1", scope="local")
        sm.store("b", "2", scope="cloud")
        all_secrets = sm.list_secrets()
        assert len(all_secrets) == 2
        local_secrets = sm.list_secrets(scope="local")
        assert len(local_secrets) == 1
        assert local_secrets[0].secret_id == "a"

    def test_expired_secret(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("short", "lived", expires_in_seconds=-1)
        with pytest.raises(PolicyViolationError):
            sm.retrieve("short")

    def test_purge_expired(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("old", "value", expires_in_seconds=-1)
        count = sm.purge_expired()
        assert count >= 1

    def test_secret_too_large(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        huge = "x" * (1024 * 1024 + 1)
        with pytest.raises(PolicyViolationError):
            sm.store("huge", huge)

    def test_access_count(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("counter", "value")
        sm.retrieve("counter")
        sm.retrieve("counter")
        secrets = sm.list_secrets()
        assert secrets[0].accessed_count == 2

    def test_rotate_all_secrets(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.store("k1", "v1")
        sm.store("k2", "v2")
        count = sm.rotate_all_secrets()
        assert count == 2
        # Verify still readable after rotation
        assert sm.retrieve_string("k1") == "v1"
        assert sm.retrieve_string("k2") == "v2"

    def test_close(self) -> None:
        kv = KeyVault()
        sm = SecretsManager(kv)
        sm.close()
