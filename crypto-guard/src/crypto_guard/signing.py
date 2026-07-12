"""Cryptographic signing and verification using Ed25519.

Provides:
  • Ed25519 signatures for code integrity, artifact signing, and message auth
  • Deterministic signature generation (no randomness needed)
  • Constant-time verification
  • Key derivation from the KeyVault hierarchy
  • Signed envelope format with timestamp and metadata

Ed25519 was chosen for:
  • Fast single-signature verification (~5x faster than ECDSA)
  • Small signatures (64 bytes) and keys (32 bytes)
  • No need for randomness during signing (deterministic)
  • Side-channel resistance
  • Post-quantum security against Grover's algorithm (symmetric-equivalent)
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import struct
import time
from dataclasses import dataclass
from typing import Final

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from crypto_guard.constants import ED25519_SIGNATURE_SIZE
from crypto_guard.exceptions import KeyVaultError, PolicyViolationError, SigningError
from crypto_guard.hash_engine import HashEngine
from crypto_guard.key_vault import KeyPurpose, KeyVault
from crypto_guard.secure_random import SecureRandom

logger: Final = logging.getLogger("crypto_guard.signing")

_SIGNATURE_VERSION: int = 1


@dataclass(frozen=True, slots=True)
class SignatureResult:
    """Result of a signing operation."""

    signature_b64: str
    public_key_b64: str
    timestamp: float
    algorithm: str
    version: int
    fingerprint: str  # of the signed data

    def to_dict(self) -> dict:
        """Serialize to dictionary."""
        return {
            "signature": self.signature_b64,
            "public_key": self.public_key_b64,
            "timestamp": self.timestamp,
            "algorithm": self.algorithm,
            "version": self.version,
            "fingerprint": self.fingerprint,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SignatureResult":
        """Deserialize from dictionary."""
        return cls(
            signature_b64=str(data["signature"]),
            public_key_b64=str(data["public_key"]),
            timestamp=float(data["timestamp"]),
            algorithm=str(data.get("algorithm", "Ed25519")),
            version=int(data.get("version", 1)),
            fingerprint=str(data.get("fingerprint", "")),
        )


class Signer:
    """Ed25519 signer with key derivation from the KeyVault."""

    def __init__(self, key_vault: KeyVault | None = None) -> None:
        """Initialize signer.

        Args:
            key_vault: KeyVault for key derivation. If None, creates ephemeral key.
        """
        self._rng = SecureRandom()
        if key_vault:
            try:
                seed = key_vault.get_key(KeyPurpose.SIGNING)[:32]
                self._private_key = Ed25519PrivateKey.from_private_bytes(seed)
                self._key_source = "vault"
            except KeyVaultError:
                logger.warning("Could not derive signing key from vault, using ephemeral")
                self._private_key = Ed25519PrivateKey.generate()
                self._key_source = "ephemeral"
        else:
            self._private_key = Ed25519PrivateKey.generate()
            self._key_source = "ephemeral"

        self._public_key = self._private_key.public_key()
        self._public_key_bytes = self._public_key.public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )

    @property
    def public_key_b64(self) -> str:
        """Base64-encoded public key for distribution."""
        return base64.b64encode(self._public_key_bytes).decode("ascii")

    def sign(self, data: bytes, *, include_metadata: bool = True) -> SignatureResult:
        """Sign data with Ed25519.

        Args:
            data: Data to sign.
            include_metadata: If True, include timestamp and fingerprint.

        Returns:
            SignatureResult.
        """
        fingerprint = HashEngine.fingerprint(data, algorithm="blake2b")
        timestamp = time.time()

        if include_metadata:
            # Sign: version || timestamp || data
            to_sign = struct.pack("<B", _SIGNATURE_VERSION)
            to_sign += struct.pack("<d", timestamp)
            to_sign += data
        else:
            to_sign = data

        signature = self._private_key.sign(to_sign)

        return SignatureResult(
            signature_b64=base64.b64encode(signature).decode("ascii"),
            public_key_b64=self.public_key_b64,
            timestamp=timestamp,
            algorithm="Ed25519",
            version=_SIGNATURE_VERSION,
            fingerprint=fingerprint,
        )

    def sign_string(self, text: str, **kwargs) -> SignatureResult:
        """Convenience method to sign a string."""
        return self.sign(text.encode("utf-8"), **kwargs)

    def verify(
        self,
        data: bytes,
        signature_result: SignatureResult,
        *,
        max_age_seconds: float | None = None,
    ) -> bool:
        """Verify a signature.

        Args:
            data: Original data that was signed.
            signature_result: SignatureResult from sign().
            max_age_seconds: If provided, reject signatures older than this.

        Returns:
            True if signature is valid.

        Raises:
            SigningError: If verification fails with details.
        """
        try:
            if max_age_seconds is not None:
                age = time.time() - signature_result.timestamp
                if age > max_age_seconds:
                    raise SigningError(
                        f"Signature expired: age={age:.1f}s > max={max_age_seconds}s"
                    )

            public_key = Ed25519PublicKey.from_public_bytes(
                base64.b64decode(signature_result.public_key_b64)
            )

            # Reconstruct what was signed
            to_verify = struct.pack("<B", signature_result.version)
            to_verify += struct.pack("<d", signature_result.timestamp)
            to_verify += data

            signature = base64.b64decode(signature_result.signature_b64)
            public_key.verify(signature, to_verify)

            # Also verify fingerprint matches
            expected_fp = HashEngine.fingerprint(data, algorithm="blake2b")
            if expected_fp != signature_result.fingerprint:
                raise SigningError("Data fingerprint mismatch — data was modified")

            return True

        except Exception as exc:
            if isinstance(exc, SigningError):
                raise
            raise SigningError(f"Signature verification failed: {exc}") from exc

    def verify_dict(self, data: dict, signature_result: SignatureResult, **kwargs) -> bool:
        """Verify a signature over a canonical JSON representation of a dict."""
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return self.verify(canonical.encode("utf-8"), signature_result, **kwargs)

    def create_signed_envelope(
        self,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> dict:
        """Create a signed envelope with metadata.

        Args:
            data: Payload data.
            content_type: MIME type of the data.

        Returns:
            Dictionary with payload, signature, and metadata.
        """
        sig = self.sign(data)
        return {
            "version": _SIGNATURE_VERSION,
            "content_type": content_type,
            "payload_b64": base64.b64encode(data).decode("ascii"),
            "signature": sig.to_dict(),
            "created_at": time.time(),
        }

    def verify_envelope(self, envelope: dict, *, max_age_seconds: float | None = None) -> bytes:
        """Verify a signed envelope and return the payload.

        Args:
            envelope: Envelope dictionary.
            max_age_seconds: Optional max age.

        Returns:
            Decoded payload bytes.

        Raises:
            SigningError: If verification fails.
        """
        payload = base64.b64decode(envelope["payload_b64"])
        sig = SignatureResult.from_dict(envelope["signature"])
        if not self.verify(payload, sig, max_age_seconds=max_age_seconds):
            raise SigningError("Envelope signature verification failed")
        return payload
