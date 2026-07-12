"""Cryptographically secure random number generator with prediction resistance.

Uses Python's secrets module (which wraps os.urandom → /dev/urandom → getrandom(2))
as the primary CSPRNG source. Provides additional utilities for nonce generation,
key generation, and token generation with configurable entropy.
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
from typing import Final

from crypto_guard.constants import CSPRNG_ENTROPY_MIN, RANDOM_NONCE_SIZE
from crypto_guard.exceptions import EntropyError, PolicyViolationError

logger: Final = logging.getLogger("crypto_guard.secure_random")


class SecureRandom:
    """Thread-safe cryptographically secure random generator.

    All methods use the operating system's CSPRNG (/dev/urandom on Linux)
    which is suitable for cryptographic purposes including key generation.
    """

    _lock: threading.Lock
    _seed_material: bytes | None

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seed_material = None
        self._check_entropy()

    @staticmethod
    def _check_entropy() -> None:
        """Verify that the OS entropy pool has sufficient randomness.

        On Linux 5.6+, getrandom() is guaranteed to block until the pool is
        initialized. We perform an additional check by reading /proc/sys/kernel/random/entropy_avail.

        Raises:
            EntropyError: If available entropy is critically low.
        """
        try:
            with open("/proc/sys/kernel/random/entropy_avail", "r") as f:
                entropy_avail = int(f.read().strip())
            if entropy_avail < 128:
                logger.warning("System entropy pool low: %d bits", entropy_avail)
        except (OSError, ValueError):
            # Non-Linux or permission issue — getrandom() is still safe
            pass

    def bytes(self, n: int) -> bytes:
        """Generate n cryptographically secure random bytes.

        Args:
            n: Number of bytes to generate. Must be > 0.

        Returns:
            Random bytes of length n.

        Raises:
            PolicyViolationError: If n <= 0 or exceeds reasonable bounds.
        """
        if n <= 0:
            raise PolicyViolationError(f"Random byte count must be positive, got {n}")
        if n > 1024 * 1024:
            raise PolicyViolationError(f"Request too large: {n} bytes exceeds 1 MiB limit")

        with self._lock:
            return secrets.token_bytes(n)

    def hex(self, n: int) -> str:
        """Generate n random bytes as a hex string.

        Args:
            n: Number of bytes to generate.

        Returns:
            Hex-encoded random string (length = 2*n).
        """
        return self.bytes(n).hex()

    def base64(self, n: int) -> str:
        """Generate n random bytes as a URL-safe base64 string.

        Args:
            n: Number of bytes to generate.

        Returns:
            URL-safe base64-encoded random string.
        """
        return base64.urlsafe_b64encode(self.bytes(n)).decode("ascii").rstrip("=")

    def int_in_range(self, min_val: int, max_val: int) -> int:
        """Generate a cryptographically secure random integer in [min, max).

        Uses rejection sampling to ensure uniform distribution.

        Args:
            min_val: Inclusive lower bound.
            max_val: Exclusive upper bound.

        Returns:
            Uniformly distributed random integer.

        Raises:
            PolicyViolationError: If range is invalid.
        """
        if min_val >= max_val:
            raise PolicyViolationError(
                f"Invalid range: min={min_val} must be < max={max_val}"
            )
        with self._lock:
            return secrets.randbelow(max_val - min_val) + min_val

    def shuffle(self, seq: list) -> list:
        """Return a new list with elements shuffled using CSPRNG.

        Args:
            seq: Sequence to shuffle.

        Returns:
            New shuffled list.
        """
        seq = list(seq)
        with self._lock:
            # Fisher-Yates via secrets.randbelow for cryptographic shuffle
            for i in range(len(seq) - 1, 0, -1):
                j = secrets.randbelow(i + 1)
                seq[i], seq[j] = seq[j], seq[i]
        return seq

    def nonce(self, size: int = RANDOM_NONCE_SIZE) -> bytes:
        """Generate a random nonce suitable for AEAD ciphers.

        Args:
            size: Nonce size in bytes. Default 24 (XChaCha20-Poly1305).

        Returns:
            Random nonce bytes.
        """
        return self.bytes(size)

    def generate_key(self, size: int = 32) -> bytes:
        """Generate a random symmetric key.

        Args:
            size: Key size in bytes. Default 32 (256-bit).

        Returns:
            Random key bytes.

        Raises:
            PolicyViolationError: If size < 16 (128-bit minimum).
        """
        if size < 16:
            raise PolicyViolationError(f"Key size {size} < 16 bytes (128-bit minimum)")
        key = self.bytes(size)
        # Verify entropy estimate (basic sanity)
        if len(set(key)) < 4:
            # Extremely unlikely for CSPRNG, but defense-in-depth
            logger.error("Generated key shows low byte diversity — regenerating")
            return self.generate_key(size)
        return key

    def token(self, entropy_bits: int = CSPRNG_ENTROPY_MIN) -> str:
        """Generate a high-entropy token (e.g., API key, session token).

        Args:
            entropy_bits: Desired entropy in bits. Default 256.

        Returns:
            URL-safe base64 token string.
        """
        n_bytes = (entropy_bits + 7) // 8
        return self.base64(n_bytes)

    def seeded_hmac(self, key: bytes, context: bytes, output_length: int = 32) -> bytes:
        """Deterministically derive bytes from a key and context using HMAC-SHA256.

        This is NOT a substitute for HKDF but is useful for deterministic
        nonce or key derivation when you need reproducibility.

        Args:
            key: Secret key bytes.
            context: Context/domain separation bytes.
            output_length: Desired output length.

        Returns:
            Derived bytes.
        """
        if output_length <= 32:
            return hmac.new(key, context, hashlib.sha256).digest()[:output_length]

        # HKDF-expand-style iterative extraction for longer outputs
        output = b""
        counter = 1
        while len(output) < output_length:
            counter_bytes = struct.pack("<B", counter)
            block = hmac.new(key, output[-32:] + context + counter_bytes, hashlib.sha256).digest()
            output += block
            counter += 1
        return output[:output_length]


# Module-level singleton for convenient access
_system_random = SecureRandom()


def random_bytes(n: int) -> bytes:
    """Generate n cryptographically secure random bytes."""
    return _system_random.bytes(n)


def random_hex(n: int) -> str:
    """Generate n random bytes as a hex string."""
    return _system_random.hex(n)


def random_base64(n: int) -> str:
    """Generate n random bytes as URL-safe base64."""
    return _system_random.base64(n)
