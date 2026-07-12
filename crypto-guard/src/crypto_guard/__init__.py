"""Cryptographic Guard for NOVA OS — Defense-in-Depth Security Module.

Provides hardened cryptographic primitives, key management, secret storage,
and secure communication utilities for the NOVA OS AI-native operating system.

All operations follow defense-in-depth principles:
  • Layered encryption (AES-256-GCM + ChaCha20-Poly1305)
  • Hardware-backed key storage (TPM/YubiKey where available)
  • Automatic key rotation with forward secrecy
  • Constant-time operations to prevent timing side-channels
  • Secure memory zeroization
  • Argon2id for password hashing, Ed25519 for signing
"""

from crypto_guard.cipher_suite import CipherSuite, EncryptedPayload
from crypto_guard.key_vault import KeyVault, KeyHierarchy
from crypto_guard.secrets_manager import SecretsManager, SecretMetadata
from crypto_guard.hash_engine import HashEngine, PasswordVerifier
from crypto_guard.signing import Signer, SignatureResult
from crypto_guard.secure_random import SecureRandom
from crypto_guard.zeroize import secure_zeroize, SecureBuffer
from crypto_guard.exceptions import (
    CryptoGuardError,
    KeyVaultError,
    DecryptionError,
    SigningError,
    RotationError,
    PolicyViolationError,
)

__version__ = "0.1.0"
__all__ = [
    "CipherSuite",
    "EncryptedPayload",
    "KeyVault",
    "KeyHierarchy",
    "SecretsManager",
    "SecretMetadata",
    "HashEngine",
    "PasswordVerifier",
    "Signer",
    "SignatureResult",
    "SecureRandom",
    "secure_zeroize",
    "SecureBuffer",
    "CryptoGuardError",
    "KeyVaultError",
    "DecryptionError",
    "SigningError",
    "RotationError",
    "PolicyViolationError",
]
