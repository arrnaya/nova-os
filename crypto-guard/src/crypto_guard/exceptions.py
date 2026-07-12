"""Custom exceptions for the crypto-guard module."""

from __future__ import annotations


class CryptoGuardError(Exception):
    """Base exception for all crypto-guard errors."""

    def __init__(self, message: str, *, error_code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code or "CRYPTO_GUARD_ERROR"

    def __str__(self) -> str:
        return f"[{self.error_code}] {self.message}"


class KeyVaultError(CryptoGuardError):
    """Raised when key vault operations fail."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="KEY_VAULT_ERROR")


class DecryptionError(CryptoGuardError):
    """Raised when decryption fails (bad key, tampered ciphertext, etc.)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="DECRYPTION_ERROR")


class SigningError(CryptoGuardError):
    """Raised when signing or verification fails."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="SIGNING_ERROR")


class RotationError(CryptoGuardError):
    """Raised when key rotation fails."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="ROTATION_ERROR")


class PolicyViolationError(CryptoGuardError):
    """Raised when a cryptographic policy is violated."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="POLICY_VIOLATION")


class HardwareBindingError(CryptoGuardError):
    """Raised when TPM/YubiKey hardware binding fails."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="HARDWARE_BINDING_ERROR")


class EntropyError(CryptoGuardError):
    """Raised when insufficient entropy is available."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="ENTROPY_ERROR")
