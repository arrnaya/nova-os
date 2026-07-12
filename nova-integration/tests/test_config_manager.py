"""Tests for nova_integration.config_manager module."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from nova_integration.audit import IntegrationAuditLog
from nova_integration.config_manager import (
    ConfigManager,
    ConfigNotFoundError,
    ConfigValidationError,
)
from nova_integration.schemas import IntegrationType
from nova_integration.storage import EncryptedStorage


@pytest.fixture
def tmp_storage(tmp_path: Path) -> EncryptedStorage:
    db = tmp_path / "integrations.db"
    secrets = tmp_path / "secrets"
    os.environ["NOVA_INTEGRATION_KEY"] = Fernet.generate_key().decode()
    return EncryptedStorage(db_path=db, secrets_dir=secrets)


@pytest.fixture
def tmp_audit(tmp_path: Path) -> IntegrationAuditLog:
    db = tmp_path / "audit.db"
    return IntegrationAuditLog(db_path=db)


@pytest.fixture
def manager(tmp_storage: EncryptedStorage, tmp_audit: IntegrationAuditLog) -> ConfigManager:
    return ConfigManager(storage=tmp_storage, audit_log=tmp_audit, actor="test")


class TestCreate:
    def test_create_email_integration(self, manager: ConfigManager) -> None:
        cfg = manager.create({
            "id": "email_main",
            "name": "Primary Email",
            "integration_type": "email",
            "protocol": "smtp",
            "host": "smtp.example.com",
            "port": 587,
            "username": "user@example.com",
            "password": "secret123",
            "from_address": "user@example.com",
        })
        assert cfg.id == "email_main"
        assert cfg.integration_type == IntegrationType.EMAIL

    def test_create_duplicate_raises(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "dup",
            "name": "Duplicate",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "tok",
        })
        with pytest.raises(Exception):
            manager.create({
                "id": "dup",
                "name": "Duplicate",
                "integration_type": "api",
                "base_url": "https://api.example.com",
                "auth_type": "bearer",
                "token": "tok2",
            })

    def test_invalid_data_raises_validation_error(self, manager: ConfigManager) -> None:
        with pytest.raises(ConfigValidationError):
            manager.create({"id": "bad", "name": "Bad", "integration_type": "unknown_type"})


class TestGet:
    def test_get_without_secrets(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "api_test",
            "name": "API Test",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "secrettoken",
        })
        cfg = manager.get("api_test", include_secrets=False)
        assert cfg.id == "api_test"

    def test_get_with_secrets(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "api_test",
            "name": "API Test",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "secrettoken",
        })
        cfg = manager.get("api_test", include_secrets=True)
        # SecretStr should contain the actual token when loaded with secrets.
        assert cfg.token is not None
        assert cfg.token.get_secret_value() == "secrettoken"

    def test_get_missing_raises(self, manager: ConfigManager) -> None:
        with pytest.raises(ConfigNotFoundError):
            manager.get("nonexistent")


class TestUpdate:
    def test_update_field(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "vc_test",
            "name": "GitHub",
            "integration_type": "version_control",
            "provider": "github",
            "base_url": "https://api.github.com",
            "token": "ghp_old",
        })
        updated = manager.update("vc_test", {"name": "GitHub Updated"})
        assert updated.name == "GitHub Updated"

    def test_update_secrets(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "vc_test",
            "name": "GitHub",
            "integration_type": "version_control",
            "provider": "github",
            "base_url": "https://api.github.com",
            "token": "ghp_old",
        })
        updated = manager.update("vc_test", {"token": "ghp_new"})
        cfg = manager.get("vc_test", include_secrets=True)
        assert cfg.token is not None
        assert cfg.token.get_secret_value() == "ghp_new"


class TestDelete:
    def test_delete_removes_integration(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "del_test",
            "name": "To Delete",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "tok",
        })
        manager.delete("del_test")
        with pytest.raises(ConfigNotFoundError):
            manager.get("del_test")


class TestList:
    def test_list_all(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "a",
            "name": "A",
            "integration_type": "api",
            "base_url": "https://a.example.com",
            "auth_type": "bearer",
            "token": "tok",
        })
        manager.create({
            "id": "b",
            "name": "B",
            "integration_type": "api",
            "base_url": "https://b.example.com",
            "auth_type": "bearer",
            "token": "tok",
        })
        all_items = manager.list_all()
        assert len(all_items) == 2

    def test_list_by_type(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "email_1",
            "name": "E1",
            "integration_type": "email",
            "protocol": "smtp",
            "host": "smtp.example.com",
            "port": 587,
            "username": "u",
            "password": "p",
            "from_address": "u@e.com",
        })
        manager.create({
            "id": "api_1",
            "name": "A1",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "t",
        })
        emails = manager.list_by_type(IntegrationType.EMAIL)
        assert len(emails) == 1
        assert emails[0].id == "email_1"


class TestExportImport:
    def test_export_import_roundtrip(self, manager: ConfigManager) -> None:
        original = manager.create({
            "id": "exp_test",
            "name": "Export Test",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "tok",
        })
        exported = manager.export_config("exp_test")
        data = json.loads(exported)
        assert data["id"] == "exp_test"

        # Delete and re-import
        manager.delete("exp_test")
        imported = manager.import_config(exported)
        assert imported.id == "exp_test"


class TestVerifyIntegrity:
    def test_empty_store_passes(self, manager: ConfigManager) -> None:
        result = manager.verify_integrity()
        assert result["verified_count"] == 0
        assert result["failed_count"] == 0

    def test_with_integrations_passes(self, manager: ConfigManager) -> None:
        manager.create({
            "id": "int_test",
            "name": "Integrity Test",
            "integration_type": "api",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "token": "tok",
        })
        result = manager.verify_integrity()
        assert result["verified_count"] == 1
        assert result["failed_count"] == 0
