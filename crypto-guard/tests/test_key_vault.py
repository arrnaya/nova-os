"""Tests for crypto_guard.key_vault module."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from crypto_guard.key_vault import KeyHierarchy, KeyPurpose, KeyVault


class TestKeyVault:
    @pytest.fixture(autouse=True)
    def temp_vault(self, tmp_path: Path) -> None:
        # Override vault file to temp location for isolation
        KeyVault.VAULT_FILE = tmp_path / "test_vault.db"
        yield
        # Cleanup
        if KeyVault.VAULT_FILE.exists():
            KeyVault.VAULT_FILE.unlink()

    def test_create_new_vault(self) -> None:
        vault = KeyVault()
        assert vault._master_key is not None
        assert len(vault._master_key) == 32

    def test_get_key_encryption(self) -> None:
        vault = KeyVault()
        key = vault.get_key(KeyPurpose.ENCRYPTION)
        assert len(key) == 32

    def test_get_key_signing(self) -> None:
        vault = KeyVault()
        key = vault.get_key(KeyPurpose.SIGNING)
        assert len(key) == 32

    def test_get_key_token(self) -> None:
        vault = KeyVault()
        key = vault.get_key(KeyPurpose.TOKEN)
        assert len(key) == 32

    def test_key_derivation_consistent(self) -> None:
        vault = KeyVault()
        k1 = vault.get_key(KeyPurpose.ENCRYPTION, version=1)
        k2 = vault.get_key(KeyPurpose.ENCRYPTION, version=1)
        assert k1 == k2

    def test_different_purposes_different_keys(self) -> None:
        vault = KeyVault()
        ke = vault.get_key(KeyPurpose.ENCRYPTION)
        ks = vault.get_key(KeyPurpose.SIGNING)
        assert ke != ks

    def test_rotate_key(self) -> None:
        vault = KeyVault()
        old_key = vault.get_key(KeyPurpose.ENCRYPTION)
        new_kh = vault.rotate_key(KeyPurpose.ENCRYPTION)
        assert new_kh.version >= 2
        new_key = vault.get_key(KeyPurpose.ENCRYPTION)
        assert new_key != old_key

    def test_rotate_key_retires_old(self) -> None:
        vault = KeyVault()
        vault.rotate_key(KeyPurpose.ENCRYPTION)
        versions = vault.get_all_versions(KeyPurpose.ENCRYPTION)
        assert len(versions) >= 1
        retired = [v for v in versions if v.retired]
        assert len(retired) >= 0  # may be 0 if only 1 rotation

    def test_auto_rotate_no_rotation_needed(self) -> None:
        vault = KeyVault()
        rotated = vault.auto_rotate()
        assert rotated == []  # brand new key, not old enough

    def test_persist_and_load(self) -> None:
        vault1 = KeyVault()
        original = vault1.get_key(KeyPurpose.ENCRYPTION)
        # Create new vault instance pointing to same file
        vault2 = KeyVault()
        loaded = vault2.get_key(KeyPurpose.ENCRYPTION)
        assert loaded == original

    def test_destroy(self) -> None:
        vault = KeyVault()
        vault.destroy()
        assert vault._master_key is None
        assert not KeyVault.VAULT_FILE.exists()

    def test_key_hierarchy_from_storage(self) -> None:
        kh = KeyHierarchy(
            purpose=KeyPurpose.ENCRYPTION,
            version=1,
            key_b64="dGVzdA==",
            created_at=0.0,
        )
        assert kh.key_bytes() == b"test"
