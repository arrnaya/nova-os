"""Self-upgrade module for NOVA OS.

Provides cryptographically verified, atomic, rollback-capable system updates
with defense-in-depth security controls.

Architecture:
    1. Manifest validation — Ed25519-signed update descriptors
    2. Secure download — HTTPS with hash-streaming verification
    3. Atomic snapshot — btrfs/ZFS snapshot or overlayfs fallback
    4. Staged installation — Install to staging, verify, then atomically swap
    5. Health verification — Post-update health checks before committing
    6. Audit logging — Immutable log of every upgrade action
"""

from .manager import UpgradeManager, UpgradeResult
from .manifest import UpdateManifest, UpdateChannel, HashAlgorithm
from .crypto import SignatureVerifier

__all__ = [
    "UpgradeManager",
    "UpgradeResult",
    "UpdateManifest",
    "UpdateChannel",
    "SignatureVerifier",
    "HashAlgorithm",
]
