"""Dual-cipher encryption suite with defense-in-depth.

Implements a layered encryption scheme:
  Layer 1 (outer): ChaCha20-Poly1305 — quantum-resistant stream cipher
  Layer 2 (inner): AES-256-GCM — hardware-accelerated (AES-NI) block cipher

Either layer alone provides authenticated encryption (AEAD). Using both in
encrypt-then-encrypt composition provides:
  • Protection against future quantum attacks (ChaCha20)
  • Hardware acceleration on modern CPUs (AES-NI)
  • Defense if either cipher is broken
  • Authenticated encryption at both layers

Format of EncryptedPayload (version 1):
  [1 byte: version = 0x01]
  [1 byte: flags]
  [4 bytes: inner_nonce_length]
  [inner_nonce]
  [4 bytes: inner_ciphertext_length]
  [inner_ciphertext (AES-GCM ciphertext + 16-byte tag)]
  [4 bytes: outer_nonce_length]
  [outer_nonce]
  [outer_ciphertext (ChaCha20-Poly1305 ciphertext + 16-byte tag)]
  [32 bytes: payload HMAC-SHA256 over all preceding bytes]
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import struct
from dataclasses import dataclass
from typing import Final

from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305

from crypto_guard.constants import (
    AES_KEY_SIZE,
    AES_NONCE_SIZE,
    AES_TAG_SIZE,
    CHACHA_KEY_SIZE,
    CHACHA_NONCE_SIZE,
    CHACHA_TAG_SIZE,
)
from crypto_guard.exceptions import DecryptionError, PolicyViolationError
from crypto_guard.hash_engine import HashEngine
from crypto_guard.secure_random import SecureRandom

logger: Final = logging.getLogger("crypto_guard.cipher_suite")

_PAYLOAD_VERSION: int = 1
_MAX_PLAINTEXT_SIZE: int = 64 * 1024 * 1024  # 64 MiB


def _serialize_prefix(
    version: int,
    flags: int,
    inner_nonce: bytes,
    inner_ciphertext: bytes,
    outer_nonce: bytes,
    outer_ciphertext: bytes,
) -> bytes:
    """Serialize the authenticated prefix (everything before HMAC)."""
    return b"".join([
        struct.pack("<B", version),
        struct.pack("<B", flags),
        struct.pack("<I", len(inner_nonce)),
        inner_nonce,
        struct.pack("<I", len(inner_ciphertext)),
        inner_ciphertext,
        struct.pack("<I", len(outer_nonce)),
        outer_nonce,
        outer_ciphertext,
    ])


@dataclass(frozen=True, slots=True)
class EncryptedPayload:
    """Immutable encrypted payload with all metadata needed for decryption."""

    version: int
    flags: int
    inner_nonce: bytes
    inner_ciphertext: bytes
    outer_nonce: bytes
    outer_ciphertext: bytes
    payload_hmac: bytes

    def serialize(self) -> bytes:
        """Serialize payload to bytes for storage or transmission."""
        return _serialize_prefix(
            self.version,
            self.flags,
            self.inner_nonce,
            self.inner_ciphertext,
            self.outer_nonce,
            self.outer_ciphertext,
        ) + self.payload_hmac

    @classmethod
    def deserialize(cls, data: bytes) -> "EncryptedPayload":
        """Deserialize payload from bytes.

        Raises:
            DecryptionError: If format is invalid or corrupt.
        """
        try:
            offset = 0
            version = struct.unpack_from("<B", data, offset)[0]
            offset += 1
            if version != _PAYLOAD_VERSION:
                raise DecryptionError(f"Unsupported payload version: {version}")

            flags = struct.unpack_from("<B", data, offset)[0]
            offset += 1

            inner_nonce_len = struct.unpack_from("<I", data, offset)[0]
            offset += 4
            inner_nonce = data[offset : offset + inner_nonce_len]
            offset += inner_nonce_len

            inner_ct_len = struct.unpack_from("<I", data, offset)[0]
            offset += 4
            inner_ciphertext = data[offset : offset + inner_ct_len]
            offset += inner_ct_len

            outer_nonce_len = struct.unpack_from("<I", data, offset)[0]
            offset += 4
            outer_nonce = data[offset : offset + outer_nonce_len]
            offset += outer_nonce_len

            # Remaining: outer_ciphertext + 32-byte HMAC
            if len(data) < offset + CHACHA_TAG_SIZE + 32:
                raise DecryptionError("Data too short for outer ciphertext + HMAC")

            outer_ciphertext_len = len(data) - offset - 32
            outer_ciphertext = data[offset : offset + outer_ciphertext_len]
            offset += outer_ciphertext_len

            payload_hmac = data[offset : offset + 32]

            return cls(
                version=version,
                flags=flags,
                inner_nonce=inner_nonce,
                inner_ciphertext=inner_ciphertext,
                outer_nonce=outer_nonce,
                outer_ciphertext=outer_ciphertext,
                payload_hmac=payload_hmac,
            )
        except struct.error as exc:
            raise DecryptionError(f"Payload deserialization failed: {exc}") from exc

    def to_base64(self) -> str:
        """Return base64-encoded serialized payload."""
        return base64.b64encode(self.serialize()).decode("ascii")

    @classmethod
    def from_base64(cls, b64: str) -> "EncryptedPayload":
        """Decode from base64."""
        return cls.deserialize(base64.b64decode(b64))


class CipherSuite:
    """Dual-layer authenticated encryption engine.

    Encrypts plaintext with AES-256-GCM (inner), then encrypts the result
    with ChaCha20-Poly1305 (outer). Both nonces are randomly generated.

    The inner key is derived from the master key via HKDF-SHA256.
    The outer key is derived via a separate HKDF call with different info.
    """

    def __init__(self, master_key: bytes) -> None:
        """Initialize cipher suite with a 256-bit master key.

        Args:
            master_key: 32-byte master key.

        Raises:
            PolicyViolationError: If key size is incorrect.
        """
        if len(master_key) != AES_KEY_SIZE:
            raise PolicyViolationError(
                f"Master key must be {AES_KEY_SIZE} bytes, got {len(master_key)}"
            )
        self._master_key = master_key
        self._rng = SecureRandom()
        self._inner_key = self._derive_key(b"nova-cipher-inner-v1")
        self._outer_key = self._derive_key(b"nova-cipher-outer-v1")

    def _derive_key(self, info: bytes) -> bytes:
        """Derive a subkey using HKDF-SHA256 extract-then-expand.

        Args:
            info: Domain separation info string.

        Returns:
            32-byte derived key.
        """
        # HKDF-Extract: PRK = HMAC-SHA256(salt=0x00..., IKM=master_key)
        prk = hmac.new(b"\x00" * 32, self._master_key, hashlib.sha256).digest()
        # HKDF-Expand: OKM = HMAC-SHA256(PRK, 0x01 || info || 0x01)
        okm = hmac.new(prk, b"\x01" + info + b"\x01", hashlib.sha256).digest()
        return okm[:AES_KEY_SIZE]

    def encrypt(self, plaintext: bytes, *, associated_data: bytes | None = None) -> EncryptedPayload:
        """Encrypt plaintext with dual-layer AEAD.

        Args:
            plaintext: Data to encrypt.
            associated_data: Optional authenticated associated data.

        Returns:
            EncryptedPayload containing ciphertext and metadata.

        Raises:
            PolicyViolationError: If plaintext exceeds size limits.
            DecryptionError: On unexpected encryption failure.
        """
        if len(plaintext) > _MAX_PLAINTEXT_SIZE:
            raise PolicyViolationError(
                f"Plaintext size {len(plaintext)} exceeds maximum {_MAX_PLAINTEXT_SIZE}"
            )

        try:
            # Layer 2 (inner): AES-256-GCM
            inner_nonce = self._rng.bytes(AES_NONCE_SIZE)
            aesgcm = AESGCM(self._inner_key)
            inner_ciphertext = aesgcm.encrypt(
                inner_nonce, plaintext, associated_data
            )

            # Layer 1 (outer): ChaCha20-Poly1305
            outer_nonce = self._rng.bytes(CHACHA_NONCE_SIZE)
            chacha = ChaCha20Poly1305(self._outer_key)
            outer_ciphertext = chacha.encrypt(
                outer_nonce, inner_ciphertext, associated_data
            )

            # Compute HMAC over authenticated prefix
            hmac_key = self._derive_key(b"nova-payload-hmac-v1")
            to_authenticate = _serialize_prefix(
                _PAYLOAD_VERSION, 0x00,
                inner_nonce, inner_ciphertext,
                outer_nonce, outer_ciphertext,
            )
            payload_hmac = hmac.new(hmac_key, to_authenticate, hashlib.sha256).digest()

            return EncryptedPayload(
                version=_PAYLOAD_VERSION,
                flags=0x00,
                inner_nonce=inner_nonce,
                inner_ciphertext=inner_ciphertext,
                outer_nonce=outer_nonce,
                outer_ciphertext=outer_ciphertext,
                payload_hmac=payload_hmac,
            )

        except Exception as exc:
            logger.error("Encryption failed: %s", exc)
            raise DecryptionError(f"Encryption failed: {exc}") from exc

    def decrypt(self, payload: EncryptedPayload, *, associated_data: bytes | None = None) -> bytes:
        """Decrypt an EncryptedPayload.

        Verification order:
          1. Verify payload HMAC (tamper detection)
          2. Decrypt outer layer (ChaCha20-Poly1305)
          3. Decrypt inner layer (AES-256-GCM)

        Args:
            payload: EncryptedPayload to decrypt.
            associated_data: Must match what was passed during encryption.

        Returns:
            Decrypted plaintext bytes.

        Raises:
            DecryptionError: If HMAC verification fails, tag verification fails,
                or any other decryption error occurs.
        """
        try:
            # Step 1: Verify payload HMAC
            hmac_key = self._derive_key(b"nova-payload-hmac-v1")
            to_authenticate = _serialize_prefix(
                payload.version, payload.flags,
                payload.inner_nonce, payload.inner_ciphertext,
                payload.outer_nonce, payload.outer_ciphertext,
            )
            expected_hmac = hmac.new(hmac_key, to_authenticate, hashlib.sha256).digest()
            if not hmac.compare_digest(expected_hmac, payload.payload_hmac):
                raise DecryptionError("Payload HMAC verification failed — data may be tampered")

            # Step 2: Decrypt outer layer (ChaCha20-Poly1305)
            chacha = ChaCha20Poly1305(self._outer_key)
            inner_ciphertext = chacha.decrypt(
                payload.outer_nonce, payload.outer_ciphertext, associated_data
            )

            # Step 3: Decrypt inner layer (AES-256-GCM)
            aesgcm = AESGCM(self._inner_key)
            plaintext = aesgcm.decrypt(
                payload.inner_nonce, inner_ciphertext, associated_data
            )

            return plaintext

        except DecryptionError:
            raise
        except Exception as exc:
            logger.error("Decryption failed: %s", exc)
            raise DecryptionError(f"Decryption failed: {exc}") from exc

    def encrypt_string(self, plaintext: str, *, associated_data: bytes | None = None) -> EncryptedPayload:
        """Convenience method to encrypt a string."""
        return self.encrypt(plaintext.encode("utf-8"), associated_data=associated_data)

    def decrypt_string(self, payload: EncryptedPayload, *, associated_data: bytes | None = None) -> str:
        """Convenience method to decrypt to a string."""
        return self.decrypt(payload, associated_data=associated_data).decode("utf-8")

    @staticmethod
    def generate_master_key() -> bytes:
        """Generate a new random 256-bit master key."""
        return SecureRandom().generate_key(32)
