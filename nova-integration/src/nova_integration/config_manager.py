"""NOVA OS Integration Configuration Manager.

The ``ConfigManager`` is the single entrypoint for all integration configuration
operations. It orchestrates:

- **Schema validation** via Pydantic (``schemas`` + ``registry``)
- **Input sanitization** via dedicated validators (``validators``)
- **Encrypted storage** with SQLite + Fernet sidecars (``storage``)
- **Audit logging** for every operation (``audit``)
- **Security hardening** including permission enforcement and path traversal prevention (``security``)

Usage::

    from nova_integration.config_manager import ConfigManager

    manager = ConfigManager()

    # Create
    config = manager.create({
        "id": "github_main",
        "name": "GitHub Primary",
        "integration_type": "version_control",
        "provider": "github",
        "base_url": "https://api.github.com",
        "token": "ghp_xxxxxxxxxxxx",
    })

    # Read
    cfg = manager.get("github_main")

    # Update
    manager.update("github_main", {"enabled": False})

    # Delete
    manager.delete("github_main")

    # List
    all_integrations = manager.list_all()

    # Verify integrity
    manager.verify_integrity()
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from nova_integration.audit import AuditAction, AuditSeverity, IntegrationAuditLog
from nova_integration.registry import IntegrationRegistry
from nova_integration.schemas import (
    IntegrationConfig,
    IntegrationType,
    redact_for_audit,
)
from nova_integration.security import mask_secret
from nova_integration.storage import EncryptedStorage, StorageError

logger = logging.getLogger("nova_integration.config_manager")


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ConfigManagerError(Exception):
    """Base exception for ConfigManager operations."""


class ConfigNotFoundError(ConfigManagerError):
    """Raised when a requested integration does not exist."""


class ConfigValidationError(ConfigManagerError):
    """Raised when configuration data fails schema validation."""


class ConfigSecurityError(ConfigManagerError):
    """Raised when a security policy is violated."""


# ---------------------------------------------------------------------------
# ConfigManager
# ---------------------------------------------------------------------------

class ConfigManager:
    """Secure, audited manager for NOVA OS integration configurations.

    Args:
        storage: ``EncryptedStorage`` instance. If None, a default instance is created.
        audit_log: ``IntegrationAuditLog`` instance. If None, a default instance is created.
        actor: Default actor identifier for audit log entries (default "system").
    """

    def __init__(
        self,
        storage: EncryptedStorage | None = None,
        audit_log: IntegrationAuditLog | None = None,
        actor: str = "system",
    ) -> None:
        self.storage = storage or EncryptedStorage()
        self.audit = audit_log or IntegrationAuditLog()
        self.actor = actor

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _split_config(config: IntegrationConfig) -> tuple[dict[str, Any], dict[str, str]]:
        """Separate a validated model into public config and plaintext secrets.

        Any field of type ``SecretStr`` is extracted into the secrets dict.
        All other fields go into the public config dict.

        Returns:
            Tuple of (public_dict, secrets_dict).
        """
        public: dict[str, Any] = {}
        secrets: dict[str, str] = {}

        for key, value in config.model_dump(mode="json").items():
            field_info = type(config).model_fields.get(key)
            annotation = field_info.annotation if field_info else None

            is_secret = False
            if annotation is not None:
                origin = getattr(annotation, "__origin__", None)
                args = getattr(annotation, "__args__", ())
                if origin is not None:
                    is_secret = any(arg is SecretStr for arg in args if arg is not type(None))
                else:
                    is_secret = annotation is SecretStr

            if is_secret:
                secret_value = getattr(config, key, None)
                if secret_value is not None and secret_value.get_secret_value():
                    secrets[key] = secret_value.get_secret_value()
            else:
                public[key] = value

        return public, secrets

    @staticmethod
    def _fill_missing_secrets(data: dict[str, Any], integration_type: IntegrationType) -> dict[str, Any]:
        """Populate missing SecretStr fields with placeholders so validation passes.

        This is used when reconstructing a model without real secrets (e.g. list view).
        The placeholder value ``***MASKED***`` is truthy so model validators that check
        for presence of secrets will not fail.
        """
        schema_class = IntegrationRegistry.get_schema(integration_type)
        filled = dict(data)
        for key, field_info in schema_class.model_fields.items():
            if key in filled:
                continue
            annotation = field_info.annotation
            if annotation is None:
                continue
            origin = getattr(annotation, "__origin__", None)
            args = getattr(annotation, "__args__", ())
            is_secret = False
            if origin is not None:
                is_secret = any(arg is SecretStr for arg in args if arg is not type(None))
            else:
                is_secret = annotation is SecretStr
            if is_secret:
                filled[key] = "***MASKED***"
        return filled

    # ------------------------------------------------------------------
    # CRUD operations
    # ------------------------------------------------------------------

    def create(self, data: dict[str, Any]) -> IntegrationConfig:
        """Create a new integration configuration.

        Steps:
            1. Parse and validate via Pydantic (registry + schema).
            2. Split into public config and secrets.
            3. Apply environment variable overrides for secrets.
            4. Persist to encrypted storage.
            5. Audit log the creation.

        Args:
            data: Raw configuration dictionary.

        Returns:
            Validated integration config model.

        Raises:
            ConfigValidationError: If validation fails.
            ConfigSecurityError: If a security policy is violated.
        """
        try:
            config = IntegrationRegistry.parse(data)
        except Exception as exc:
            logger.warning("Integration validation failed: %s", exc)
            self.audit.log(
                action=AuditAction.CREATE,
                severity=AuditSeverity.WARNING,
                integration_id=data.get("id", "<unknown>"),
                integration_type=data.get("integration_type", "<unknown>"),
                actor=self.actor,
                details={"error": str(exc), "input": mask_secret(data)},
                success=False,
            )
            raise ConfigValidationError(f"Invalid integration configuration: {exc}") from exc

        public, secrets = self._split_config(config)

        # Environment variable override: NOVA_INTEGRATION_{ID}_{FIELD}
        env_prefix = f"NOVA_INTEGRATION_{config.id.upper().replace('-', '_').replace('.', '_')}_"
        for key in list(secrets.keys()):
            env_key = f"{env_prefix}{key.upper()}"
            env_value = os.environ.get(env_key)
            if env_value:
                secrets[key] = env_value
                logger.debug("Applied env override for %s.%s", config.id, key)

        # Prevent overwriting existing config without explicit intent.
        existing = self.storage.get(config.id)
        if existing is not None:
            self.audit.log(
                action=AuditAction.CREATE,
                severity=AuditSeverity.WARNING,
                integration_id=config.id,
                integration_type=config.integration_type.value,
                actor=self.actor,
                details={"error": "Integration ID already exists"},
                success=False,
            )
            raise ConfigManagerError(f"Integration '{config.id}' already exists. Use update() to modify.")

        self.storage.save(
            integration_id=config.id,
            integration_type=config.integration_type.value,
            name=config.name,
            enabled=config.enabled,
            public_config=public,
            secrets=secrets,
            metadata=config.metadata,
        )

        self.audit.log(
            action=AuditAction.CREATE,
            severity=AuditSeverity.INFO,
            integration_id=config.id,
            integration_type=config.integration_type.value,
            actor=self.actor,
            details={"config": redact_for_audit(config)},
            success=True,
        )

        logger.info("Created integration config: %s (%s)", config.id, config.integration_type.value)
        return config

    def get(self, integration_id: str, include_secrets: bool = False) -> IntegrationConfig:
        """Retrieve an integration configuration by ID.

        Args:
            integration_id: Unique integration identifier.
            include_secrets: If True, decrypt and attach secrets to the returned model.

        Returns:
            Validated integration config model.

        Raises:
            ConfigNotFoundError: If the integration does not exist.
            ConfigSecurityError: If secrets cannot be decrypted.
        """
        record = self.storage.get(integration_id)
        if record is None:
            self.audit.log(
                action=AuditAction.READ,
                severity=AuditSeverity.WARNING,
                integration_id=integration_id,
                integration_type="<unknown>",
                actor=self.actor,
                details={"error": "Integration not found"},
                success=False,
            )
            raise ConfigNotFoundError(f"Integration '{integration_id}' not found.")

        # Merge public + secrets back into a single dict for model reconstruction.
        merged = dict(record["public_config"])
        merged.update(record.get("secrets", {}) if include_secrets else {})
        merged["id"] = record["id"]
        merged["name"] = record["name"]
        merged["integration_type"] = record["integration_type"]
        merged["enabled"] = record["enabled"]
        merged["created_at"] = record["created_at"]
        merged["updated_at"] = record["updated_at"]
        merged["metadata"] = record["metadata"]

        if not include_secrets:
            merged = self._fill_missing_secrets(merged, IntegrationType(record["integration_type"]))

        try:
            config = IntegrationRegistry.parse(merged)
        except Exception as exc:
            raise ConfigManagerError(
                f"Stored configuration for '{integration_id}' is corrupted or schema has changed."
            ) from exc

        self.audit.log(
            action=AuditAction.READ,
            severity=AuditSeverity.INFO,
            integration_id=integration_id,
            integration_type=record["integration_type"],
            actor=self.actor,
            details={"include_secrets": include_secrets},
            success=True,
        )

        return config

    def update(self, integration_id: str, updates: dict[str, Any]) -> IntegrationConfig:
        """Partially update an existing integration configuration.

        Args:
            integration_id: Integration to update.
            updates: Dictionary of fields to change. Use ``None`` values to remove optional fields.

        Returns:
            Updated integration config model.

        Raises:
            ConfigNotFoundError: If the integration does not exist.
            ConfigValidationError: If the updated config fails validation.
        """
        existing_record = self.storage.get(integration_id)
        if existing_record is None:
            self.audit.log(
                action=AuditAction.UPDATE,
                severity=AuditSeverity.WARNING,
                integration_id=integration_id,
                integration_type="<unknown>",
                actor=self.actor,
                details={"error": "Integration not found"},
                success=False,
            )
            raise ConfigNotFoundError(f"Integration '{integration_id}' not found.")

        # Reconstruct current full config.
        current = dict(existing_record["public_config"])
        current.update(existing_record.get("secrets", {}))
        current["id"] = existing_record["id"]
        current["name"] = existing_record["name"]
        current["integration_type"] = existing_record["integration_type"]
        current["enabled"] = existing_record["enabled"]
        current["created_at"] = existing_record["created_at"]
        current["updated_at"] = existing_record["updated_at"]
        current["metadata"] = existing_record["metadata"]

        # Apply updates.
        for key, value in updates.items():
            if value is None and key in current:
                del current[key]
            else:
                current[key] = value

        current["updated_at"] = self._now_iso()

        try:
            config = IntegrationRegistry.parse(current)
        except Exception as exc:
            self.audit.log(
                action=AuditAction.UPDATE,
                severity=AuditSeverity.WARNING,
                integration_id=integration_id,
                integration_type=existing_record["integration_type"],
                actor=self.actor,
                details={"error": str(exc), "updates": mask_secret(updates)},
                success=False,
            )
            raise ConfigValidationError(f"Updated configuration is invalid: {exc}") from exc

        public, secrets = self._split_config(config)

        self.storage.save(
            integration_id=config.id,
            integration_type=config.integration_type.value,
            name=config.name,
            enabled=config.enabled,
            public_config=public,
            secrets=secrets,
            metadata=config.metadata,
        )

        self.audit.log(
            action=AuditAction.UPDATE,
            severity=AuditSeverity.INFO,
            integration_id=integration_id,
            integration_type=config.integration_type.value,
            actor=self.actor,
            details={"updates": mask_secret(updates)},
            success=True,
        )

        logger.info("Updated integration config: %s", integration_id)
        return config

    def delete(self, integration_id: str) -> None:
        """Delete an integration and its secrets.

        Args:
            integration_id: Integration to delete.

        Raises:
            ConfigNotFoundError: If the integration does not exist.
        """
        record = self.storage.get(integration_id)
        if record is None:
            self.audit.log(
                action=AuditAction.DELETE,
                severity=AuditSeverity.WARNING,
                integration_id=integration_id,
                integration_type="<unknown>",
                actor=self.actor,
                details={"error": "Integration not found"},
                success=False,
            )
            raise ConfigNotFoundError(f"Integration '{integration_id}' not found.")

        self.storage.delete(integration_id)

        self.audit.log(
            action=AuditAction.DELETE,
            severity=AuditSeverity.CRITICAL,
            integration_id=integration_id,
            integration_type=record["integration_type"],
            actor=self.actor,
            details={},
            success=True,
        )

        logger.info("Deleted integration config: %s", integration_id)

    def list_all(self, include_secrets: bool = False) -> list[IntegrationConfig]:
        """List all integration configurations.

        Args:
            include_secrets: If True, decrypt secrets for each config.

        Returns:
            List of validated integration models.
        """
        records = self.storage.list_all()
        results: list[IntegrationConfig] = []

        for record in records:
            merged = dict(record["public_config"])
            if include_secrets:
                full = self.storage.get(record["id"])
                if full:
                    merged.update(full.get("secrets", {}))
            merged["id"] = record["id"]
            merged["name"] = record["name"]
            merged["integration_type"] = record["integration_type"]
            merged["enabled"] = record["enabled"]
            merged["created_at"] = record["created_at"]
            merged["updated_at"] = record["updated_at"]
            merged["metadata"] = record["metadata"]

            if not include_secrets:
                merged = self._fill_missing_secrets(merged, IntegrationType(record["integration_type"]))

            try:
                config = IntegrationRegistry.parse(merged)
            except Exception as exc:
                logger.warning("Skipping corrupted config '%s': %s", record["id"], exc)
                continue

            results.append(config)

        self.audit.log(
            action=AuditAction.READ,
            severity=AuditSeverity.INFO,
            integration_id="*",
            integration_type="*",
            actor=self.actor,
            details={"count": len(results), "include_secrets": include_secrets},
            success=True,
        )

        return results

    def list_by_type(self, integration_type: IntegrationType) -> list[IntegrationConfig]:
        """List integrations filtered by type (no secrets)."""
        records = self.storage.list_by_type(integration_type.value)
        results: list[IntegrationConfig] = []

        for record in records:
            merged = dict(record["public_config"])
            merged["id"] = record["id"]
            merged["name"] = record["name"]
            merged["integration_type"] = record["integration_type"]
            merged["enabled"] = record["enabled"]
            merged["created_at"] = record["created_at"]
            merged["updated_at"] = record["updated_at"]
            merged["metadata"] = record["metadata"]
            merged = self._fill_missing_secrets(merged, IntegrationType(record["integration_type"]))

            try:
                config = IntegrationRegistry.parse(merged)
            except Exception as exc:
                logger.warning("Skipping corrupted config '%s': %s", record["id"], exc)
                continue

            results.append(config)

        return results

    # ------------------------------------------------------------------
    # Security operations
    # ------------------------------------------------------------------

    def rotate_encryption_key(self) -> None:
        """Rotate the master encryption key and re-encrypt all secrets.

        Raises:
            ConfigSecurityError: If any secret cannot be decrypted.
        """
        try:
            self.storage.rotate_key()
        except StorageError as exc:
            self.audit.log(
                action=AuditAction.ROTATE,
                severity=AuditSeverity.CRITICAL,
                integration_id="*",
                integration_type="*",
                actor=self.actor,
                details={"error": str(exc)},
                success=False,
            )
            raise ConfigSecurityError(f"Key rotation failed: {exc}") from exc

        self.audit.log(
            action=AuditAction.ROTATE,
            severity=AuditSeverity.CRITICAL,
            integration_id="*",
            integration_type="*",
            actor=self.actor,
            details={},
            success=True,
        )
        logger.info("Encryption key rotated successfully.")

    def verify_integrity(self) -> dict[str, Any]:
        """Verify integrity of all stored secrets.

        Returns:
            Dict with ``verified_count``, ``failed_count``, and ``failures`` list.
        """
        results = self.storage.verify_all()
        failures = [(iid, err) for iid, ok, err in results if not ok]

        self.audit.log(
            action=AuditAction.VERIFY,
            severity=AuditSeverity.INFO if not failures else AuditSeverity.WARNING,
            integration_id="*",
            integration_type="*",
            actor=self.actor,
            details={
                "verified": len(results),
                "failed": len(failures),
            },
            success=len(failures) == 0,
        )

        return {
            "verified_count": len(results),
            "failed_count": len(failures),
            "failures": [{"id": iid, "error": err} for iid, err in failures],
        }

    def export_config(self, integration_id: str, include_secrets: bool = False) -> str:
        """Export an integration configuration as JSON string.

        Args:
            integration_id: Integration to export.
            include_secrets: Whether to include decrypted secrets.

        Returns:
            JSON-encoded configuration string.

        Raises:
            ConfigNotFoundError: If the integration does not exist.
        """
        config = self.get(integration_id, include_secrets=include_secrets)
        payload = config.model_dump_json(indent=2)

        self.audit.log(
            action=AuditAction.EXPORT,
            severity=AuditSeverity.WARNING if include_secrets else AuditSeverity.INFO,
            integration_id=integration_id,
            integration_type=config.integration_type.value,
            actor=self.actor,
            details={"include_secrets": include_secrets},
            success=True,
        )

        return payload

    def import_config(self, json_payload: str) -> IntegrationConfig:
        """Import an integration configuration from JSON string.

        Args:
            json_payload: JSON string containing integration config.

        Returns:
            Created integration config model.

        Raises:
            ConfigValidationError: If the payload is invalid JSON or fails schema validation.
        """
        try:
            data = json.loads(json_payload)
        except json.JSONDecodeError as exc:
            raise ConfigValidationError(f"Invalid JSON: {exc}") from exc

        return self.create(data)
