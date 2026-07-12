"""Cryptographic constants and security parameters for crypto-guard.

All parameters are chosen based on NIST SP 800-57, OWASP, and libsodium
recommendations for 2026+ security levels (≥128-bit security margin).
"""

from __future__ import annotations

# ── Symmetric Encryption ──
AES_KEY_SIZE: int = 32          # AES-256
AES_NONCE_SIZE: int = 12        # 96-bit GCM nonce
AES_TAG_SIZE: int = 16          # 128-bit GCM authentication tag
CHACHA_KEY_SIZE: int = 32       # ChaCha20-Poly1305
CHACHA_NONCE_SIZE: int = 12     # ChaCha20-Poly1305 nonce (cryptography v49 compat)
CHACHA_TAG_SIZE: int = 16       # Poly1305 tag

# ── Key Derivation ──
ARGON2_TIME_COST: int = 3       # Iterations
ARGON2_MEMORY_COST: int = 65536 # 64 MiB
ARGON2_PARALLELISM: int = 4     # Parallel lanes
ARGON2_HASH_LENGTH: int = 32    # 256-bit derived key
ARGON2_SALT_LENGTH: int = 32    # 256-bit salt

# ── PBKDF2 (fallback for FIPS compliance) ──
PBKDF2_ITERATIONS: int = 600_000  # OWASP 2023 recommendation
PBKDF2_HASH_ALGO: str = "sha256"

# ── Asymmetric Signing ──
ED25519_SEED_SIZE: int = 32
ED25519_SIGNATURE_SIZE: int = 64

# ── Hashing ──
BLAKE2B_DIGEST_SIZE: int = 64   # 512-bit
SHA3_512_DIGEST_SIZE: int = 64  # 512-bit

# ── Random ──
CSPRNG_ENTROPY_MIN: int = 256   # Minimum entropy bits for keygen
RANDOM_NONCE_SIZE: int = 24

# ── Key Rotation ──
KEY_ROTATION_INTERVAL_DAYS: int = 90
MAX_KEY_VERSIONS_RETAINED: int = 5

# ─# Secure Memory ──
ZEROIZE_PATTERN: bytes = b"\x00\xff\x00\xff\x00\xff\x00\xff"  # Multi-pass
SECURE_BUFFER_ALIGNMENT: int = 64  # Cache-line alignment

# ─# Policy ──
MIN_PASSWORD_LENGTH: int = 16
MAX_SECRET_SIZE_BYTES: int = 1024 * 1024  # 1 MiB per secret
MAX_VAULT_SIZE_SECRETS: int = 10_000
KEY_DERIVATION_CONTEXT: bytes = b"nova-os-crypto-guard-v1"
