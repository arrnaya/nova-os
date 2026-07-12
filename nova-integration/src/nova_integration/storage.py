"""Encrypted persistent storage for NOVA OS integration configurations.

Uses SQLite for structured metadata and a Fernet-encrypted JSON sidecar for
secrets. This separation ensures that:

1. Non-sensitive fields remain queryable in SQLite.
2. All secrets are encrypted at rest with a key stored in the system keyring.
3. File permissions are hardened to owner-only read/write.

Defense-in-depth layers:
    - Schema validation (Pydantic)
    - Input sanitization (validators module)
    - Path traversal prevention (security module)
    - Encryption at rest (cryptography.Fernet)
    - Permission hardening (0o600)
    - Integrity verification (HMAC-SHA256)
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from nova_integration.security import (
    compute_integrity,
    ensure_safe_dir,
    ensure_safe_file,
    harden_file,
    verify_integrity,
)

logger = logging.getLogger("nova_integration.storage")

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_DB_PATH = Path.home() / ".nova" / "integrations.db"
DEFAULT_SECRETS_DIR = Path.home() / ".nova" / "integration_secrets"
KEYRING_SERVICE = "nova-os-integration"
KEYRING_USERNAME = "encryption_key"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class StorageError(Exception):
    """Base exception for storage operations."""


class IntegrityError(StorageError):
    """Raised when stored data fails integrity verification."""


class DecryptionError(StorageError):
    """Raised when secret decryption fails."""


# ---------------------------------------------------------------------------
# Key management
# ---------------------------------------------------------------------------

def _load_or_create_key() -> bytes:
    """Retrieve encryption key from system keyring, or generate a new one.

    Returns:
        32-byte Fernet key.

    Raises:
        StorageError: If keyring is unavailable and NOVA_INTEGRATION_KEY env var
                      is not set.
    """
    env_key = os.environ.get("NOVA_INTEGRATION_KEY", "")
    if env_key:
        return env_key.encode()

    try:
        import keyring

        existing = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
        if existing:
            return existing.encode()

        new_key = Fernet.generate_key()
        keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, new_key.decode())
        return new_key
    except Exception as exc:
        logger.critical(
            "Keyring unavailable and NOVA_INTEGRATION_KEY not set. "
            "Integration secrets will be lost on restart. "
            "Set NOVA_INTEGRATION_KEY to a 32-byte base64-encoded Fernet key."
        )
        raise StorageError(
            "Cannot initialize encrypted storage without keyring or NOVA_INTEGRATION_KEY"
        ) from exc


# ---------------------------------------------------------------------------
# Storage backend
# ---------------------------------------------------------------------------

class EncryptedStorage:
    """Encrypted, permission-hardened storage for integration configs.

    Public data (non-secrets) lives in SQLite. Secrets live in Fernet-encrypted
    JSON sidecar files with HMAC integrity verification.
    """

    def __init__(
        self,
        db_path: Path | None = None,
        secrets_dir: Path | None = None,
    ) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self.secrets_dir = secrets_dir or DEFAULT_SECRETS_DIR
        self._key = _load_or_create_key()
        self._fernet = Fernet(self._key)
        self._lock = threading.RLock()
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Initialize SQLite schema and secrets directory."""
        ensure_safe_dir(self.db_path.parent)
        ensure_safe_dir(self.secrets_dir)

        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS integrations (
                    id TEXT PRIMARY KEY,
                    integration_type TEXT NOT NULL,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    public_config TEXT NOT NULL,
                    secrets_path TEXT,
                    integrity_tag TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_type ON integrations(integration_type)"
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Secret sidecar I/O
    # ------------------------------------------------------------------

    def _secrets_path(self, integration_id: str) -> Path:
        """Return the encrypted secrets file path for *integration_id*.

        The filename is derived from the integration ID with a fixed suffix.
        Path traversal is prevented by the ID validation in schemas.
        """
        safe_id = integration_id.replace("/", "_").replace("\\", "_")
        return self.secrets_dir / f"{safe_id}.secrets.enc"

    def _write_secrets(self, integration_id: str, secrets: dict[str, str]) -> str:
        """Encrypt and write secrets to sidecar. Returns integrity tag.

        Args:
            integration_id: Integration identifier.
            secrets: Plaintext secrets dictionary.

        Returns:
            HMAC integrity tag.
        """
        payload = json.dumps(secrets, separators=(",", ":")).encode("utf-8")
        encrypted = self._fernet.encrypt(payload)
        tag = compute_integrity(encrypted)

        path = ensure_safe_file(self._secrets_path(integration_id))
        path.write_bytes(encrypted)
        harden_file(path)

        return tag

    def _read_secrets(self, integration_id: str, expected_tag: str | None) -> dict[str, str]:
        """Read and decrypt secrets from sidecar.

        Args:
            integration_id: Integration identifier.
            expected_tag: Expected HMAC integrity tag.

        Returns:
            Decrypted secrets dictionary.

        Raises:
            IntegrityError: If integrity verification fails.
            DecryptionError: If decryption fails.
        """
        path = self._secrets_path(integration_id)
        if not path.exists():
            return {}

        encrypted = path.read_bytes()

        if expected_tag and not verify_integrity(encrypted, expected_tag):
            raise IntegrityError(
                f"Secret file for '{integration_id}' failed integrity verification. "
                f"Possible tampering or corruption."
            )

        try:
            decrypted = self._fernet.decrypt(encrypted)
        except InvalidToken as exc:
            raise DecryptionError(
                f"Failed to decrypt secrets for '{integration_id}'. "
                f"Key may have been rotated or data corrupted."
            ) from exc

        return json.loads(decrypted.decode("utf-8"))

    def _delete_secrets(self, integration_id: str) -> None:
        """Securely delete secrets sidecar."""
        path = self._secrets_path(integration_id)
        if path.exists():
            # Overwrite with zeros before deletion (best-effort).
            try:
                size = path.stat().st_size
                with open(path, "wb") as f:
                    f.write(b"\x00" * size)
            except OSError:
                pass
            path.unlink()

    # ------------------------------------------------------------------
    # Public CRUD
    # ------------------------------------------------------------------

    def save(
        self,
        integration_id: str,
        integration_type: str,
        name: str,
        enabled: bool,
        public_config: dict[str, Any],
        secrets: dict[str, str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Upsert an integration record.

        Args:
            integration_id: Unique identifier.
            integration_type: Integration category.
            name: Display name.
            enabled: Whether the integration is active.
            public_config: Non-sensitive configuration dict.
            secrets: Sensitive key/value pairs to encrypt.
            metadata: Arbitrary metadata.
        """
        secrets = secrets or {}
        metadata = metadata or {}

        tag: str | None = None
        secrets_path: str | None = None

        if secrets:
            tag = self._write_secrets(integration_id, secrets)
            secrets_path = str(self._secrets_path(integration_id))

        public_json = json.dumps(public_config, separators=(",", ":"))
        metadata_json = json.dumps(metadata, separators=(",", ":"))
        now = datetime.now(timezone.utc).isoformat()

        with self._lock:
            with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
                conn.execute(
                    """
                    INSERT INTO integrations
                    (id, integration_type, name, enabled, created_at, updated_at, metadata, public_config, secrets_path, integrity_tag)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        integration_type=excluded.integration_type,
                        name=excluded.name,
                        enabled=excluded.enabled,
                        updated_at=excluded.updated_at,
                        metadata=excluded.metadata,
                        public_config=excluded.public_config,
                        secrets_path=excluded.secrets_path,
                        integrity_tag=excluded.integrity_tag
                    """,
                    (
                        integration_id,
                        integration_type,
                        name,
                        int(enabled),
                        now,
                        now,
                        metadata_json,
                        public_json,
                        secrets_path,
                        tag,
                    ),
                )
                conn.commit()

    def get(self, integration_id: str) -> dict[str, Any] | None:
        """Retrieve a single integration record including decrypted secrets.

        Args:
            integration_id: Integration identifier.

        Returns:
            Full record dict or None if not found.
        """
        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM integrations WHERE id = ?", (integration_id,)
            ).fetchone()

        if row is None:
            return None

        record = dict(row)
        record["enabled"] = bool(record["enabled"])
        record["public_config"] = json.loads(record["public_config"])
        record["metadata"] = json.loads(record["metadata"])

        if record.get("secrets_path"):
            try:
                secrets = self._read_secrets(
                    integration_id, record.get("integrity_tag")
                )
            except (IntegrityError, DecryptionError):
                logger.exception("Failed to read secrets for '%s'", integration_id)
                secrets = {}
            record["secrets"] = secrets
        else:
            record["secrets"] = {}

        return record

    def list_all(self) -> list[dict[str, Any]]:
        """List all integration records without decrypting secrets.

        Returns:
            List of public records.
        """
        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, integration_type, name, enabled, created_at, updated_at, metadata, public_config FROM integrations ORDER BY updated_at DESC"
            ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            record = dict(row)
            record["enabled"] = bool(record["enabled"])
            record["public_config"] = json.loads(record["public_config"])
            record["metadata"] = json.loads(record["metadata"])
            results.append(record)
        return results

    def list_by_type(self, integration_type: str) -> list[dict[str, Any]]:
        """List integrations filtered by type (no secrets)."""
        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, integration_type, name, enabled, created_at, updated_at, metadata, public_config FROM integrations WHERE integration_type = ? ORDER BY updated_at DESC",
                (integration_type,),
            ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            record = dict(row)
            record["enabled"] = bool(record["enabled"])
            record["public_config"] = json.loads(record["public_config"])
            record["metadata"] = json.loads(record["metadata"])
            results.append(record)
        return results

    def delete(self, integration_id: str) -> bool:
        """Delete an integration and its secrets.

        Args:
            integration_id: Integration to delete.

        Returns:
            True if a record was removed.
        """
        self._delete_secrets(integration_id)

        with self._lock:
            with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
                cursor = conn.execute(
                    "DELETE FROM integrations WHERE id = ?", (integration_id,)
                )
                conn.commit()
                return cursor.rowcount > 0

    def rotate_key(self) -> None:
        """Re-encrypt all secrets with a fresh encryption key.

        This is a destructive operation that requires the current key to be
        valid. A new key is generated and stored in the keyring. All sidecar
        files are re-encrypted.

        Raises:
            StorageError: If any secret cannot be decrypted with the current key.
        """
        # Collect all secrets first.
        all_records: list[tuple[str, dict[str, str]]] = []

        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT id, integrity_tag FROM integrations WHERE secrets_path IS NOT NULL").fetchall()

        for row in rows:
            integration_id = row["id"]
            tag = row["integrity_tag"]
            try:
                secrets = self._read_secrets(integration_id, tag)
            except (IntegrityError, DecryptionError) as exc:
                raise StorageError(
                    f"Cannot rotate key: failed to decrypt secrets for '{integration_id}'. "
                    f"Resolve corruption before rotating."
                ) from exc
            all_records.append((integration_id, secrets))

        # Generate new key.
        new_key = Fernet.generate_key()
        try:
            import keyring

            keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, new_key.decode())
        except Exception as exc:
            raise StorageError("Failed to persist new encryption key to keyring.") from exc

        self._key = new_key
        self._fernet = Fernet(new_key)

        # Re-encrypt all sidecars.
        for integration_id, secrets in all_records:
            tag = self._write_secrets(integration_id, secrets)
            with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
                conn.execute(
                    "UPDATE integrations SET integrity_tag = ? WHERE id = ?",
                    (tag, integration_id),
                )
                conn.commit()

        logger.info("Encryption key rotated successfully; %d secret stores re-encrypted.", len(all_records))

    def verify_all(self) -> list[tuple[str, bool, str | None]]:
        """Verify integrity of all stored secrets.

        Returns:
            List of tuples: (integration_id, is_valid, error_message).
        """
        results: list[tuple[str, bool, str | None]] = []

        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, integrity_tag FROM integrations WHERE secrets_path IS NOT NULL"
            ).fetchall()

        for row in rows:
            integration_id = row["id"]
            tag = row["integrity_tag"]
            try:
                self._read_secrets(integration_id, tag)
                results.append((integration_id, True, None))
            except (IntegrityError, DecryptionError) as exc:
                results.append((integration_id, False, str(exc)))

        return results
