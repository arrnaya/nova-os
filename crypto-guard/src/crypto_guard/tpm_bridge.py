"""TPM2 bridge for hardware-backed key operations.

Provides a pluggable interface to TPM2 devices for:
  • Sealing keys to the TPM (bind to PCR values)
  • Random number generation via TPM RNG
  • RSA/EC key generation within the TPM

This is a reference stub. Full implementation requires python-tss-fapi
or tpm2-pytss which may not be available in all environments.
"""

from __future__ import annotations

import logging
import os
from typing import Final

from crypto_guard.exceptions import HardwareBindingError

logger: Final = logging.getLogger("crypto_guard.tpm_bridge")


class TPMBridge:
    """Bridge to TPM2 hardware for key sealing and cryptographic operations."""

    TPM_DEVICE_PATHS: list[str] = ["/dev/tpmrm0", "/dev/tpm0"]

    def __init__(self) -> None:
        """Initialize TPM bridge and probe for device."""
        self._available = False
        self._device: str | None = None
        self._tss = None
        self._probe_device()

    def _probe_device(self) -> None:
        """Probe for available TPM2 device."""
        for path in self.TPM_DEVICE_PATHS:
            if os.path.exists(path):
                self._device = path
                self._available = True
                logger.info("TPM2 device found at %s", path)
                break
        if not self._available:
            logger.info("No TPM2 device found")

    @property
    def available(self) -> bool:
        """True if TPM2 is available."""
        return self._available

    def get_random(self, n: int) -> bytes:
        """Get random bytes from the TPM RNG.

        Args:
            n: Number of bytes.

        Returns:
            Random bytes.

        Raises:
            HardwareBindingError: If TPM unavailable.
        """
        if not self._available:
            raise HardwareBindingError("TPM2 not available")

        # Stub: in production, call TPM2_GetRandom
        logger.warning("TPM get_random called but not yet implemented")
        return os.urandom(n)

    def seal_key(self, key: bytes, pcr_selection: list[int] | None = None) -> bytes:
        """Seal a key to the TPM bound to PCR values.

        Args:
            key: Key bytes to seal.
            pcr_selection: PCR indices to bind to (default: PCR 0-7).

        Returns:
            Sealed blob bytes.

        Raises:
            HardwareBindingError: If TPM unavailable.
        """
        if not self._available:
            raise HardwareBindingError("TPM2 not available")

        # Stub: in production, call TPM2_Create with sensitive data
        logger.warning("TPM seal_key called but not yet implemented")
        return b"SEALED_STUB_" + key

    def unseal_key(self, sealed_blob: bytes) -> bytes:
        """Unseal a key from the TPM.

        Args:
            sealed_blob: Sealed blob from seal_key().

        Returns:
            Unsealed key bytes.

        Raises:
            HardwareBindingError: If TPM unavailable or PCR mismatch.
        """
        if not self._available:
            raise HardwareBindingError("TPM2 not available")

        # Stub: in production, call TPM2_Unseal
        if sealed_blob.startswith(b"SEALED_STUB_"):
            return sealed_blob[len(b"SEALED_STUB_"):]
        raise HardwareBindingError("Invalid sealed blob format")
