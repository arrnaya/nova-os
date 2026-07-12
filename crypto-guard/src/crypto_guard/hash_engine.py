"""Hash engine — password hashing, data integrity, and fingerprinting.

Provides:
  • Argon2id for password hashing (OWASP-recommended parameters)
  • BLAKE2b for fast, cryptographically strong data hashing
  • SHA3-512 for FIPS-compliant and quantum-resistant hashing
  • HMAC for keyed authentication
  • Constant-time comparison to prevent timing attacks
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import struct
from dataclasses import dataclass
from typing import Final

import argon2
from argon2 import PasswordHasher
from argon2.low_level import Type, hash_secret_raw

from crypto_guard.constants import (
    ARGON2_HASH_LENGTH,
    ARGON2_MEMORY_COST,
    ARGON2_PARALLELISM,
    ARGON2_SALT_LENGTH,
    ARGON2_TIME_COST,
    BLAKE2B_DIGEST_SIZE,
    PBKDF2_HASH_ALGO,
    PBKDF2_ITERATIONS,
    SHA3_512_DIGEST_SIZE,
)
from crypto_guard.exceptions import PolicyViolationError

logger: Final = logging.getLogger("crypto_guard.hash_engine")


@dataclass(frozen=True, slots=True)
class PasswordVerifier:
    """Result of password hashing containing hash and metadata."""

    hash_b64: str
    salt_b64: str
    version: int
    time_cost: int
    memory_cost: int
    parallelism: int

    def to_dict(self) -> dict[str, str | int]:
        """Serialize to dictionary for storage."""
        return {
            "hash": self.hash_b64,
            "salt": self.salt_b64,
            "version": self.version,
            "time_cost": self.time_cost,
            "memory_cost": self.memory_cost,
            "parallelism": self.parallelism,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PasswordVerifier":
        """Deserialize from dictionary."""
        return cls(
            hash_b64=str(data["hash"]),
            salt_b64=str(data["salt"]),
            version=int(data.get("version", 19)),
            time_cost=int(data.get("time_cost", ARGON2_TIME_COST)),
            memory_cost=int(data.get("memory_cost", ARGON2_MEMORY_COST)),
            parallelism=int(data.get("parallelism", ARGON2_PARALLELISM)),
        )


class HashEngine:
    """Cryptographic hash engine with defense-in-depth configurations."""

    def __init__(
        self,
        *,
        time_cost: int = ARGON2_TIME_COST,
        memory_cost: int = ARGON2_MEMORY_COST,
        parallelism: int = ARGON2_PARALLELISM,
    ) -> None:
        """Initialize the hash engine.

        Args:
            time_cost: Argon2 iterations.
            memory_cost: Argon2 memory in KiB.
            parallelism: Argon2 parallel lanes.
        """
        self._time_cost = time_cost
        self._memory_cost = memory_cost
        self._parallelism = parallelism
        self._ph = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
            hash_len=ARGON2_HASH_LENGTH,
            salt_len=ARGON2_SALT_LENGTH,
            type=Type.ID,
        )

    def hash_password(self, password: str | bytes) -> PasswordVerifier:
        """Hash a password using Argon2id.

        Args:
            password: Plaintext password.

        Returns:
            PasswordVerifier with hash and parameters.

        Raises:
            PolicyViolationError: If password is too short.
        """
        if isinstance(password, str):
            password = password.encode("utf-8")
        if len(password) < 1:
            raise PolicyViolationError("Password cannot be empty")

        salt = secrets.token_bytes(ARGON2_SALT_LENGTH)
        raw_hash = hash_secret_raw(
            secret=password,
            salt=salt,
            time_cost=self._time_cost,
            memory_cost=self._memory_cost,
            parallelism=self._parallelism,
            hash_len=ARGON2_HASH_LENGTH,
            type=Type.ID,
        )
        return PasswordVerifier(
            hash_b64=base64.b64encode(raw_hash).decode("ascii"),
            salt_b64=base64.b64encode(salt).decode("ascii"),
            version=19,  # Argon2 version 1.3
            time_cost=self._time_cost,
            memory_cost=self._memory_cost,
            parallelism=self._parallelism,
        )

    def verify_password(self, password: str | bytes, verifier: PasswordVerifier) -> bool:
        """Verify a password against a stored verifier.

        Uses constant-time comparison to prevent timing attacks.

        Args:
            password: Plaintext password to verify.
            verifier: Stored verifier from hash_password().

        Returns:
            True if password matches.
        """
        if isinstance(password, str):
            password = password.encode("utf-8")

        salt = base64.b64decode(verifier.salt_b64)
        expected_hash = base64.b64decode(verifier.hash_b64)

        computed_hash = hash_secret_raw(
            secret=password,
            salt=salt,
            time_cost=verifier.time_cost,
            memory_cost=verifier.memory_cost,
            parallelism=verifier.parallelism,
            hash_len=ARGON2_HASH_LENGTH,
            type=Type.ID,
        )
        return self._constant_time_compare(computed_hash, expected_hash)

    def needs_rehash(self, verifier: PasswordVerifier) -> bool:
        """Check if a password verifier needs rehashing (parameters upgraded).

        Args:
            verifier: Stored verifier.

        Returns:
            True if parameters are older than current settings.
        """
        return (
            verifier.time_cost < self._time_cost
            or verifier.memory_cost < self._memory_cost
            or verifier.parallelism < self._parallelism
        )

    @staticmethod
    def blake2b(data: bytes, *, key: bytes | None = None) -> bytes:
        """Compute a BLAKE2b hash.

        Args:
            data: Data to hash.
            key: Optional MAC key (0-64 bytes).

        Returns:
            64-byte hash digest.
        """
        return hashlib.blake2b(data, key=key or b"", digest_size=BLAKE2B_DIGEST_SIZE).digest()

    @staticmethod
    def sha3_512(data: bytes) -> bytes:
        """Compute a SHA3-512 hash.

        Args:
            data: Data to hash.

        Returns:
            64-byte hash digest.
        """
        return hashlib.sha3_512(data).digest()

    @staticmethod
    def hmac_sha256(key: bytes, data: bytes) -> bytes:
        """Compute HMAC-SHA256.

        Args:
            key: MAC key.
            data: Data to authenticate.

        Returns:
            32-byte HMAC digest.
        """
        return hmac.new(key, data, hashlib.sha256).digest()

    @staticmethod
    def hmac_sha512(key: bytes, data: bytes) -> bytes:
        """Compute HMAC-SHA512.

        Args:
            key: MAC key.
            data: Data to authenticate.

        Returns:
            64-byte HMAC digest.
        """
        return hmac.new(key, data, hashlib.sha512).digest()

    @staticmethod
    def pbkdf2(password: bytes, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
        """PBKDF2-HMAC-SHA256 for FIPS-compliant key derivation.

        Args:
            password: Password bytes.
            salt: Salt bytes (should be ≥16 bytes).
            iterations: Iteration count (OWASP 2023 recommends ≥600k).

        Returns:
            32-byte derived key.
        """
        return hashlib.pbkdf2_hmac(PBKDF2_HASH_ALGO, password, salt, iterations, dklen=32)

    @staticmethod
    def _constant_time_compare(a: bytes, b: bytes) -> bool:
        """Constant-time byte comparison to prevent timing attacks.

        Uses hmac.compare_digest for timing attack resistance.
        """
        return hmac.compare_digest(a, b)

    @staticmethod
    def fingerprint(data: bytes, algorithm: str = "blake2b") -> str:
        """Create a human-readable fingerprint of data.

        Args:
            data: Data to fingerprint.
            algorithm: 'blake2b' or 'sha3_512'.

        Returns:
            Colon-separated hex string (e.g., AB:CD:EF:12...).
        """
        if algorithm == "blake2b":
            digest = HashEngine.blake2b(data)
        elif algorithm == "sha3_512":
            digest = HashEngine.sha3_512(data)
        else:
            raise PolicyViolationError(f"Unknown fingerprint algorithm: {algorithm}")

        return ":".join(f"{b:02X}" for b in digest[:16])

    @staticmethod
    def derive_key_from_password(
        password: str | bytes,
        salt: bytes | None = None,
        output_length: int = 32,
    ) -> tuple[bytes, bytes]:
        """Derive a key from a password using Argon2id.

        Returns both the derived key and the salt used.

        Args:
            password: User password.
            salt: Optional salt (generated if not provided).
            output_length: Desired key length in bytes.

        Returns:
            Tuple of (derived_key, salt).
        """
        if isinstance(password, str):
            password = password.encode("utf-8")
        if salt is None:
            salt = secrets.token_bytes(ARGON2_SALT_LENGTH)

        key = hash_secret_raw(
            secret=password,
            salt=salt,
            time_cost=ARGON2_TIME_COST,
            memory_cost=ARGON2_MEMORY_COST,
            parallelism=ARGON2_PARALLELISM,
            hash_len=output_length,
            type=Type.ID,
        )
        return key, salt
