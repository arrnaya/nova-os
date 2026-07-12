"""Tests for nova_integration.schemas module."""

from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

from nova_integration.schemas import (
    ApiAuthType,
    ApiIntegration,
    CloudStorageIntegration,
    DatabaseDriver,
    DatabaseIntegration,
    EmailIntegration,
    EmailProtocol,
    IntegrationBase,
    IntegrationType,
    MessagingIntegration,
    VersionControlIntegration,
    redact_for_audit,
)


class TestIntegrationBase:
    def test_valid_id(self) -> None:
        base = IntegrationBase(id="my_integration", name="My Integration", integration_type=IntegrationType.CUSTOM)
        assert base.id == "my_integration"

    def test_invalid_id_characters(self) -> None:
        with pytest.raises(ValidationError):
            IntegrationBase(id="my/integration", name="Bad", integration_type=IntegrationType.CUSTOM)

    def test_metadata_size_limit(self) -> None:
        with pytest.raises(ValidationError):
            IntegrationBase(
                id="test",
                name="Test",
                integration_type=IntegrationType.CUSTOM,
                metadata={f"key_{i}": "value" for i in range(101)},
            )

    def test_name_sanitization(self) -> None:
        base = IntegrationBase(id="test", name="  Hello World  ", integration_type=IntegrationType.CUSTOM)
        assert base.name == "Hello World"


class TestEmailIntegration:
    def test_valid_email_config(self) -> None:
        cfg = EmailIntegration(
            id="email_main",
            name="Primary Email",
            integration_type=IntegrationType.EMAIL,
            protocol=EmailProtocol.SMTP,
            host="smtp.example.com",
            port=587,
            username="user@example.com",
            password=SecretStr("secret123"),
            from_address="user@example.com",
        )
        assert cfg.tls is True
        assert cfg.port == 587

    def test_invalid_host_loopback(self) -> None:
        with pytest.raises(ValidationError):
            EmailIntegration(
                id="email_bad",
                name="Bad Email",
                integration_type=IntegrationType.EMAIL,
                protocol=EmailProtocol.SMTP,
                host="localhost",
                port=587,
                username="user",
                password=SecretStr("secret"),
                from_address="user@example.com",
            )

    def test_invalid_email_format(self) -> None:
        with pytest.raises(ValidationError):
            EmailIntegration(
                id="email_bad",
                name="Bad Email",
                integration_type=IntegrationType.EMAIL,
                protocol=EmailProtocol.SMTP,
                host="smtp.example.com",
                port=587,
                username="user",
                password=SecretStr("secret"),
                from_address="not-an-email",
            )


class TestDatabaseIntegration:
    def test_postgres_requires_host(self) -> None:
        with pytest.raises(ValidationError):
            DatabaseIntegration(
                id="db_bad",
                name="Bad DB",
                integration_type=IntegrationType.DATABASE,
                driver=DatabaseDriver.POSTGRESQL,
                database="app",
            )

    def test_sqlite_no_host_required(self) -> None:
        cfg = DatabaseIntegration(
            id="db_sqlite",
            name="SQLite",
            integration_type=IntegrationType.DATABASE,
            driver=DatabaseDriver.SQLITE,
            database="app.db",
        )
        assert cfg.driver == DatabaseDriver.SQLITE

    def test_sqlite_path_sanitization(self) -> None:
        cfg = DatabaseIntegration(
            id="db_sqlite",
            name="SQLite",
            integration_type=IntegrationType.DATABASE,
            driver=DatabaseDriver.SQLITE,
            database="../../../etc/passwd",
        )
        # Path traversal sequences should be removed.
        assert ".." not in cfg.database


class TestApiIntegration:
    def test_bearer_requires_token(self) -> None:
        with pytest.raises(ValidationError):
            ApiIntegration(
                id="api_bad",
                name="Bad API",
                integration_type=IntegrationType.API,
                base_url="https://api.example.com",
                auth_type=ApiAuthType.BEARER,
            )

    def test_forbidden_header(self) -> None:
        with pytest.raises(ValidationError):
            ApiIntegration(
                id="api_bad",
                name="Bad API",
                integration_type=IntegrationType.API,
                base_url="https://api.example.com",
                auth_type=ApiAuthType.API_KEY,
                api_key=SecretStr("key"),
                custom_headers={"Authorization": "Bearer xyz"},
            )

    def test_crlf_in_header_blocked(self) -> None:
        with pytest.raises(ValidationError):
            ApiIntegration(
                id="api_bad",
                name="Bad API",
                integration_type=IntegrationType.API,
                base_url="https://api.example.com",
                auth_type=ApiAuthType.API_KEY,
                api_key=SecretStr("key"),
                custom_headers={"X-Custom": "val\r\nInjected: header"},
            )


class TestRedactForAudit:
    def test_masks_secrets(self) -> None:
        cfg = EmailIntegration(
            id="email_main",
            name="Primary Email",
            integration_type=IntegrationType.EMAIL,
            protocol=EmailProtocol.SMTP,
            host="smtp.example.com",
            port=587,
            username="user@example.com",
            password=SecretStr("supersecret"),
            from_address="user@example.com",
        )
        audit = redact_for_audit(cfg)
        assert audit["password"] == "***MASKED***"
        assert audit["host"] == "smtp.example.com"
