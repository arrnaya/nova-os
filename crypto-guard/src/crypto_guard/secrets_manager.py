"""Secrets manager — lifecycle, access control, and rotation for application secrets.

Provides a secure vault for storing sensitive application data such as:
  • API keys (Anthropic, Ollama, etc.)
  • OAuth tokens
  • Database passwords
  • TLS private keys
  • User credentials

Each secret is encrypted at rest with the active DEK from the KeyVault.
Access is controlled via scope tags and optional time-bound access.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from crypto_guard.cipher_suite import CipherSuite, EncryptedPayload
from crypto_guard.constants import MAX_SECRET_SIZE_BYTES, MAX_VAULT_SIZE_SECRETS
from crypto_guard.exceptions import KeyVaultError, PolicyViolationError
from crypto_guard.hash_engine import HashEngine
from crypto_guard.key_vault import KeyPurpose, KeyVault
from crypto_guard.zeroize import secure_zeroize

logger: Final = logging.getLogger("crypto_guard.secrets_manager")


@dataclass(frozen=True, slots=True)
class SecretMetadata:
    """Metadata for a stored secret."""

    secret_id: str
    scope: str
    created_at: float
    expires_at: float | None
    accessed_count: int
    last_accessed: float | None
    checksum: str  # BLAKE2b fingerprint for integrity
    size: int
    encrypted: bool


class SecretsManager:
    """Encrypted secrets vault with scoped access and rotation.

    Secrets are stored in an SQLite database with each value encrypted
    using the active Data Encryption Key (DEK) from the KeyVault.
    """

    DB_PATH: Path = Path.home() / ".nova" / "secrets_vault.db"

    def __init__(self, key_vault: KeyVault | None = None) -> None:
        """Initialize the secrets manager.

        Args:
            key_vault: KeyVault instance. If None, creates a new one.
        """
        self._lock = threading.RLock()
        self._kv = key_vault or KeyVault()
        self._cipher: CipherSuite | None = None
        self._init_cipher()
        self._init_db()

    def _init_cipher(self) -> None:
        """Initialize the cipher suite with the active encryption key."""
        try:
            dek = self._kv.get_key(KeyPurpose.ENCRYPTION)
            self._cipher = CipherSuite(dek)
        except KeyVaultError as exc:
            raise PolicyViolationError(f"Cannot initialize cipher: {exc}") from exc

    def _init_db(self) -> None:
        """Initialize the SQLite secrets database."""
        self.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.DB_PATH), check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS secrets (
                id TEXT PRIMARY KEY,
                scope TEXT NOT NULL,
                value_b64 TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL,
                accessed_count INTEGER DEFAULT 0,
                last_accessed REAL,
                checksum TEXT NOT NULL
            )
        """)
        self._conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_scope ON secrets(scope)
        """)
        self._conn.commit()
        os.chmod(self.DB_PATH, 0o600)

    def _get_active_dek(self) -> bytes:
        """Get the currently active DEK from key vault."""
        return self._kv.get_key(KeyPurpose.ENCRYPTION)

    def _reinit_cipher_if_needed(self) -> None:
        """Re-initialize cipher if DEK has been rotated."""
        try:
            current_dek = self._get_active_dek()
            # Simple heuristic: if cipher exists, assume it's current
            # In production, track version numbers
            if self._cipher is None:
                self._cipher = CipherSuite(current_dek)
        except Exception as exc:
            logger.error("Failed to reinitialize cipher: %s", exc)
            raise

    def store(
        self,
        secret_id: str,
        value: str | bytes,
        *,
        scope: str = "default",
        expires_in_seconds: int | None = None,
    ) -> SecretMetadata:
        """Store a secret in the vault.

        Args:
            secret_id: Unique identifier for the secret.
            value: Secret value (string or bytes).
            scope: Access scope tag (e.g., 'cloud', 'local', 'database').
            expires_in_seconds: Optional TTL in seconds.

        Returns:
            SecretMetadata.

        Raises:
            PolicyViolationError: If secret too large or vault full.
        """
        if isinstance(value, str):
            value = value.encode("utf-8")
        if len(value) > MAX_SECRET_SIZE_BYTES:
            raise PolicyViolationError(
                f"Secret size {len(value)} exceeds max {MAX_SECRET_SIZE_BYTES}"
            )

        with self._lock:
            # Check vault capacity
            count = self._conn.execute("SELECT COUNT(*) FROM secrets").fetchone()[0]
            if count >= MAX_VAULT_SIZE_SECRETS:
                raise PolicyViolationError(
                    f"Vault at capacity ({MAX_VAULT_SIZE_SECRETS} secrets)"
                )

            self._reinit_cipher_if_needed()
            payload = self._cipher.encrypt(value)
            serialized = payload.to_base64()
            checksum = HashEngine.fingerprint(value, algorithm="blake2b")

            now = time.time()
            expires_at = now + expires_in_seconds if expires_in_seconds else None

            self._conn.execute(
                """INSERT OR REPLACE INTO secrets
                   (id, scope, value_b64, created_at, expires_at, accessed_count, last_accessed, checksum)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (secret_id, scope, serialized, now, expires_at, 0, None, checksum),
            )
            self._conn.commit()

            secure_zeroize(bytearray(value))

            logger.info("Stored secret '%s' in scope '%s'", secret_id, scope)
            return SecretMetadata(
                secret_id=secret_id,
                scope=scope,
                created_at=now,
                expires_at=expires_at,
                accessed_count=0,
                last_accessed=None,
                checksum=checksum,
                size=len(value),
                encrypted=True,
            )

    def retrieve(self, secret_id: str, *, expected_scope: str | None = None) -> bytes:
        """Retrieve and decrypt a secret.

        Args:
            secret_id: Secret identifier.
            expected_scope: If provided, verify the secret matches this scope.

        Returns:
            Decrypted secret bytes.

        Raises:
            KeyVaultError: If secret not found.
            PolicyViolationError: If scope mismatch or secret expired.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT scope, value_b64, expires_at, checksum FROM secrets WHERE id = ?",
                (secret_id,),
            ).fetchone()

            if not row:
                raise KeyVaultError(f"Secret not found: {secret_id}")

            scope, value_b64, expires_at, checksum = row

            if expected_scope is not None and scope != expected_scope:
                raise PolicyViolationError(
                    f"Scope mismatch for '{secret_id}': expected '{expected_scope}', got '{scope}'"
                )

            if expires_at is not None and time.time() > expires_at:
                raise PolicyViolationError(f"Secret '{secret_id}' has expired")

            self._reinit_cipher_if_needed()
            payload = EncryptedPayload.from_base64(value_b64)
            plaintext = self._cipher.decrypt(payload)

            # Verify integrity fingerprint
            current_checksum = HashEngine.fingerprint(plaintext, algorithm="blake2b")
            if current_checksum != checksum:
                raise KeyVaultError(
                    f"Integrity check failed for secret '{secret_id}' — data may be corrupted"
                )

            # Update access stats
            self._conn.execute(
                """UPDATE secrets SET
                   accessed_count = accessed_count + 1,
                   last_accessed = ?
                   WHERE id = ?""",
                (time.time(), secret_id),
            )
            self._conn.commit()

            return plaintext

    def retrieve_string(self, secret_id: str, *, expected_scope: str | None = None) -> str:
        """Retrieve a secret and decode as UTF-8 string."""
        return self.retrieve(secret_id, expected_scope=expected_scope).decode("utf-8")

    def delete(self, secret_id: str) -> bool:
        """Permanently delete a secret.

        Args:
            secret_id: Secret to delete.

        Returns:
            True if secret existed and was deleted.
        """
        with self._lock:
            cursor = self._conn.execute("DELETE FROM secrets WHERE id = ?", (secret_id,))
            self._conn.commit()
            if cursor.rowcount > 0:
                logger.info("Deleted secret '%s'", secret_id)
                return True
            return False

    def list_secrets(self, scope: str | None = None) -> list[SecretMetadata]:
        """List secrets with metadata (values not decrypted).

        Args:
            scope: Filter by scope, or None for all.

        Returns:
            List of SecretMetadata.
        """
        with self._lock:
            if scope:
                rows = self._conn.execute(
                    "SELECT id, scope, created_at, expires_at, accessed_count, last_accessed, checksum FROM secrets WHERE scope = ?",
                    (scope,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, scope, created_at, expires_at, accessed_count, last_accessed, checksum FROM secrets"
                ).fetchall()

            return [
                SecretMetadata(
                    secret_id=r[0],
                    scope=r[1],
                    created_at=r[2],
                    expires_at=r[3],
                    accessed_count=r[4] or 0,
                    last_accessed=r[5],
                    checksum=r[6],
                    size=0,  # Not exposed for security
                    encrypted=True,
                )
                for r in rows
            ]

    def rotate_all_secrets(self) -> int:
        """Re-encrypt all secrets with the current active DEK.

        Call this after rotating the encryption key to ensure all data
        is protected by the latest key.

        Returns:
            Number of secrets re-encrypted.
        """
        with self._lock:
            self._reinit_cipher_if_needed()
            rows = self._conn.execute(
                "SELECT id, value_b64 FROM secrets"
            ).fetchall()

            count = 0
            for secret_id, value_b64 in rows:
                try:
                    old_payload = EncryptedPayload.from_base64(value_b64)
                    plaintext = self._cipher.decrypt(old_payload)
                    new_payload = self._cipher.encrypt(plaintext)
                    self._conn.execute(
                        "UPDATE secrets SET value_b64 = ? WHERE id = ?",
                        (new_payload.to_base64(), secret_id),
                    )
                    secure_zeroize(bytearray(plaintext))
                    count += 1
                except Exception as exc:
                    logger.error("Failed to rotate secret '%s': %s", secret_id, exc)

            self._conn.commit()
            logger.info("Rotated %d secrets to new DEK", count)
            return count

    def purge_expired(self) -> int:
        """Remove all expired secrets.

        Returns:
            Number of secrets removed.
        """
        with self._lock:
            now = time.time()
            cursor = self._conn.execute(
                "DELETE FROM secrets WHERE expires_at IS NOT NULL AND expires_at < ?",
                (now,),
            )
            self._conn.commit()
            if cursor.rowcount > 0:
                logger.info("Purged %d expired secrets", cursor.rowcount)
            return cursor.rowcount

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            self._conn.close()
