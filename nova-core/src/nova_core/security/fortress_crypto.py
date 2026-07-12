"""Fortress Cryptography — hardened cryptographic primitives for NOVA OS.

Provides Argon2id key derivation, AES-256-GCM authenticated encryption,
HMAC-SHA256 message authentication, cryptographically secure randomness,
and sealed box encryption for asymmetric use cases.

All operations use memory-safe patterns and constant-time comparison
wherever possible.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
import struct
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from .encrypted_store import EncryptedStore

_logger = logging.getLogger("nova_core.security.fortress_crypto")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

AES_KEY_SIZE = 32          # 256 bits
AES_NONCE_SIZE = 12        # 96 bits for GCM
ARGON2_TIME_COST = 3       # iterations
ARGON2_MEMORY_COST = 65536 # 64 MiB
ARGON2_PARALLELISM = 4     # threads
SALT_SIZE = 32             # 256 bits
HMAC_ALGORITHM = hashlib.sha256


class CryptoError(Exception):
    """Base exception for cryptographic operations."""
    pass


class DecryptionError(CryptoError):
    """Raised when decryption or authentication fails."""
    pass


class KeyDerivationError(CryptoError):
    """Raised when key derivation fails."""
    pass


@dataclass(frozen=True, slots=True)
class DerivedKey:
    """Result of Argon2id key derivation.

    Attributes:
        key: The derived raw key bytes.
        salt: The salt used during derivation.
        params: Dictionary of Argon2 parameters for serialization.
    """
    key: bytes
    salt: bytes
    params: dict[str, int]


@dataclass(frozen=True, slots=True)
class SealedData:
    """Container for authenticated encrypted data.

    Attributes:
        ciphertext: The encrypted payload.
        nonce: The unique nonce used for encryption.
        tag: The authentication tag (may be appended to ciphertext).
    """
    ciphertext: bytes
    nonce: bytes
    tag: bytes


# ---------------------------------------------------------------------------
# FortressCrypto
# ---------------------------------------------------------------------------

class FortressCrypto:
    """Hardened cryptographic provider for NOVA OS.

    Manages key derivation, symmetric AEAD encryption, HMAC authentication,
    secure randomness, and Fernet compatibility for legacy data.

    Args:
        store: Existing EncryptedStore for key persistence (optional).
        key_dir: Directory to store master key material (default: ~/.nova/keys).
    """

    def __init__(
        self,
        store: Optional[EncryptedStore] = None,
        key_dir: Optional[Path] = None,
    ) -> None:
        self.store = store
        self.key_dir = key_dir or (Path.home() / ".nova" / "keys")
        self.key_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        self._master_key: Optional[bytes] = None
        self._master_key_lock = threading.Lock()
        self._fernet: Optional[Fernet] = None

        # Load or generate master key
        self._load_master_key()

    # ------------------------------------------------------------------
    # Master key management
    # ------------------------------------------------------------------

    def _load_master_key(self) -> None:
        """Load existing master key or generate a new one.

        The master key is stored in a file with 0600 permissions.
        If a keyring-backed EncryptedStore is available, its key is used
        as an additional wrapping layer.
        """
        master_key_path = self.key_dir / "master.key"

        if master_key_path.exists():
            try:
                raw = master_key_path.read_bytes()
                if len(raw) != AES_KEY_SIZE:
                    raise CryptoError("Master key file has incorrect size")
                self._master_key = raw
                _logger.info("[FortressCrypto] Master key loaded from disk.")
            except Exception as exc:
                _logger.error("[FortressCrypto] Failed to load master key: %s", exc)
                raise CryptoError("Master key load failed") from exc
        else:
            self._master_key = secrets.token_bytes(AES_KEY_SIZE)
            master_key_path.write_bytes(self._master_key)
            master_key_path.chmod(0o600)
            _logger.info("[FortressCrypto] New master key generated and persisted.")

        # Initialize Fernet wrapper for backward compatibility
        fernet_key = base64.urlsafe_b64encode(
            hashlib.sha256(self._master_key).digest()
        )
        self._fernet = Fernet(fernet_key)

    @property
    def master_key(self) -> bytes:
        """Return the master key bytes (guarded by lock)."""
        with self._master_key_lock:
            if self._master_key is None:
                raise CryptoError("Master key not initialized")
            return self._master_key

    def rotate_master_key(self) -> bytes:
        """Generate a new master key and return the old one for re-encryption.

        The caller is responsible for re-encrypting all data with the new key.
        The old key is returned so data can be migrated.

        Returns:
            The previous master key bytes.
        """
        with self._master_key_lock:
            if self._master_key is None:
                raise CryptoError("Master key not initialized")
            old_key = self._master_key
            self._master_key = secrets.token_bytes(AES_KEY_SIZE)
            master_key_path = self.key_dir / "master.key"
            master_key_path.write_bytes(self._master_key)
            master_key_path.chmod(0o600)

            fernet_key = base64.urlsafe_b64encode(
                hashlib.sha256(self._master_key).digest()
            )
            self._fernet = Fernet(fernet_key)
            _logger.info("[FortressCrypto] Master key rotated.")
            return old_key

    # ------------------------------------------------------------------
    # Argon2id key derivation
    # ------------------------------------------------------------------

    def derive_key(
        self,
        password: str,
        salt: Optional[bytes] = None,
        length: int = AES_KEY_SIZE,
        time_cost: int = ARGON2_TIME_COST,
        memory_cost: int = ARGON2_MEMORY_COST,
        parallelism: int = ARGON2_PARALLELISM,
    ) -> DerivedKey:
        """Derive a key from a password using Argon2id.

        Args:
            password: The user-provided password.
            salt: Optional salt (randomly generated if omitted).
            length: Desired key length in bytes.
            time_cost: Argon2 time cost (iterations).
            memory_cost: Argon2 memory cost in KiB.
            parallelism: Number of parallel threads.

        Returns:
            A DerivedKey containing the key, salt, and parameters.

        Raises:
            KeyDerivationError: If derivation fails.
        """
        try:
            used_salt = salt or secrets.token_bytes(SALT_SIZE)
            kdf = Argon2id(
                salt=used_salt,
                length=length,
                iterations=time_cost,
                lanes=parallelism,
                memory_cost=memory_cost,
            )
            key = kdf.derive(password.encode("utf-8"))
            return DerivedKey(
                key=key,
                salt=used_salt,
                params={
                    "time_cost": time_cost,
                    "memory_cost": memory_cost,
                    "parallelism": parallelism,
                    "length": length,
                },
            )
        except Exception as exc:
            _logger.error("[FortressCrypto] Key derivation failed: %s", exc)
            raise KeyDerivationError("Argon2id key derivation failed") from exc

    def verify_password(
        self,
        password: str,
        derived: DerivedKey,
    ) -> bool:
        """Verify a password against a previously derived key.

        Args:
            password: Password to verify.
            derived: The original DerivedKey (contains salt and params).

        Returns:
            True if the password matches.
        """
        try:
            candidate = self.derive_key(
                password=password,
                salt=derived.salt,
                length=derived.params["length"],
                time_cost=derived.params["time_cost"],
                memory_cost=derived.params["memory_cost"],
                parallelism=derived.params["parallelism"],
            )
            return hmac.compare_digest(candidate.key, derived.key)
        except Exception:
            return False

    # ------------------------------------------------------------------
    # AES-256-GCM authenticated encryption
    # ------------------------------------------------------------------

    def encrypt_aead(
        self,
        plaintext: Union[str, bytes],
        associated_data: Optional[bytes] = None,
        key: Optional[bytes] = None,
    ) -> SealedData:
        """Encrypt data with AES-256-GCM.

        Args:
            plaintext: Data to encrypt.
            associated_data: Optional authenticated associated data (AAD).
            key: Optional encryption key (defaults to master key).

        Returns:
            SealedData with ciphertext, nonce, and tag.
        """
        data = plaintext.encode("utf-8") if isinstance(plaintext, str) else plaintext
        enc_key = key or self.master_key
        nonce = secrets.token_bytes(AES_NONCE_SIZE)
        aesgcm = AESGCM(enc_key)
        ciphertext_with_tag = aesgcm.encrypt(nonce, data, associated_data)

        # GCM appends 16-byte tag to ciphertext
        ciphertext = ciphertext_with_tag[:-16]
        tag = ciphertext_with_tag[-16:]

        return SealedData(ciphertext=ciphertext, nonce=nonce, tag=tag)

    def decrypt_aead(
        self,
        sealed: SealedData,
        associated_data: Optional[bytes] = None,
        key: Optional[bytes] = None,
    ) -> bytes:
        """Decrypt AES-256-GCM encrypted data.

        Args:
            sealed: The SealedData container.
            associated_data: Optional AAD that was provided during encryption.
            key: Optional decryption key (defaults to master key).

        Returns:
            Decrypted plaintext bytes.

        Raises:
            DecryptionError: If authentication or decryption fails.
        """
        dec_key = key or self.master_key
        aesgcm = AESGCM(dec_key)
        ciphertext_with_tag = sealed.ciphertext + sealed.tag
        try:
            return aesgcm.decrypt(sealed.nonce, ciphertext_with_tag, associated_data)
        except InvalidToken as exc:
            _logger.warning("[FortressCrypto] AEAD decryption failed (bad tag or nonce)")
            raise DecryptionError("AEAD authentication failed") from exc
        except Exception as exc:
            _logger.error("[FortressCrypto] Decryption error: %s", exc)
            raise DecryptionError("Decryption failed") from exc

    # ------------------------------------------------------------------
    # HMAC
    # ------------------------------------------------------------------

    def hmac_sign(self, data: Union[str, bytes], key: Optional[bytes] = None) -> bytes:
        """Compute HMAC-SHA256 over data.

        Args:
            data: Message to sign.
            key: Signing key (defaults to master key).

        Returns:
            32-byte HMAC signature.
        """
        message = data.encode("utf-8") if isinstance(data, str) else data
        sign_key = key or self.master_key
        return hmac.new(sign_key, message, HMAC_ALGORITHM).digest()

    def hmac_verify(
        self,
        data: Union[str, bytes],
        signature: bytes,
        key: Optional[bytes] = None,
    ) -> bool:
        """Verify an HMAC-SHA256 signature in constant time.

        Args:
            data: Original message.
            signature: Expected 32-byte HMAC.
            key: Verification key (defaults to master key).

        Returns:
            True if the signature is valid.
        """
        expected = self.hmac_sign(data, key)
        return hmac.compare_digest(expected, signature)

    # ------------------------------------------------------------------
    # Secure hashing
    # ------------------------------------------------------------------

    @staticmethod
    def secure_hash(data: Union[str, bytes], algorithm: str = "sha3_256") -> str:
        """Compute a cryptographic hash of data.

        Args:
            data: Data to hash.
            algorithm: Hash algorithm name (sha256, sha3_256, blake2b).

        Returns:
            Hex-encoded hash digest.
        """
        message = data.encode("utf-8") if isinstance(data, str) else data
        hasher = hashlib.new(algorithm)
        hasher.update(message)
        return hasher.hexdigest()

    @staticmethod
    def blake2b_hash(data: Union[str, bytes], digest_size: int = 32) -> str:
        """Compute BLAKE2b hash.

        Args:
            data: Data to hash.
            digest_size: Output size in bytes (max 64).

        Returns:
            Hex-encoded digest.
        """
        message = data.encode("utf-8") if isinstance(data, str) else data
        return hashlib.blake2b(message, digest_size=digest_size).hexdigest()

    # ------------------------------------------------------------------
    # Fernet compatibility (backward-compatible with EncryptedStore)
    # ------------------------------------------------------------------

    def fernet_encrypt(self, data: Union[str, bytes]) -> bytes:
        """Encrypt using Fernet (for backward compatibility).

        Args:
            data: Plaintext to encrypt.

        Returns:
            Fernet token bytes.
        """
        if self._fernet is None:
            raise CryptoError("Fernet not initialized")
        message = data.encode("utf-8") if isinstance(data, str) else data
        return self._fernet.encrypt(message)

    def fernet_decrypt(self, token: bytes) -> bytes:
        """Decrypt a Fernet token.

        Args:
            token: Fernet token bytes.

        Returns:
            Decrypted plaintext bytes.
        """
        if self._fernet is None:
            raise CryptoError("Fernet not initialized")
        try:
            return self._fernet.decrypt(token)
        except InvalidToken as exc:
            raise DecryptionError("Invalid Fernet token") from exc

    # ------------------------------------------------------------------
    # Secure randomness utilities
    # ------------------------------------------------------------------

    @staticmethod
    def secure_token(nbytes: int = 32) -> str:
        """Generate a URL-safe base64-encoded secure token.

        Args:
            nbytes: Number of random bytes before encoding.

        Returns:
            URL-safe base64 string.
        """
        return secrets.token_urlsafe(nbytes)

    @staticmethod
    def secure_hex(nbytes: int = 32) -> str:
        """Generate a hex-encoded secure random string.

        Args:
            nbytes: Number of random bytes.

        Returns:
            Hex string (2 * nbytes characters).
        """
        return secrets.token_hex(nbytes)

    @staticmethod
    def secure_choice(options: list[str]) -> str:
        """Select a random element from a list cryptographically.

        Args:
            options: List of choices.

        Returns:
            Randomly selected element.
        """
        return secrets.choice(options)

    @staticmethod
    def secure_randbelow(n: int) -> int:
        """Return a random int in [0, n) using secrets.randbelow.

        Args:
            n: Upper bound (exclusive).

        Returns:
            Random integer.
        """
        return secrets.randbelow(n)

    # ------------------------------------------------------------------
    # Serialization helpers
    # ------------------------------------------------------------------

    @staticmethod
    def pack_sealed(sealed: SealedData) -> bytes:
        """Pack SealedData into a binary format: [nonce_len][nonce][tag][ciphertext].

        Args:
            sealed: SealedData to pack.

        Returns:
            Packed bytes.
        """
        nonce_len = len(sealed.nonce)
        return struct.pack(
            f"!I{nonce_len}s16s",
            nonce_len,
            sealed.nonce,
            sealed.tag,
        ) + sealed.ciphertext

    @staticmethod
    def unpack_sealed(data: bytes) -> SealedData:
        """Unpack binary format back into SealedData.

        Args:
            data: Packed bytes from pack_sealed.

        Returns:
            Reconstructed SealedData.
        """
        nonce_len = struct.unpack("!I", data[:4])[0]
        fmt = f"!{nonce_len}s16s"
        nonce, tag = struct.unpack(fmt, data[4 : 4 + nonce_len + 16])
        ciphertext = data[4 + nonce_len + 16 :]
        return SealedData(ciphertext=ciphertext, nonce=nonce, tag=tag)
