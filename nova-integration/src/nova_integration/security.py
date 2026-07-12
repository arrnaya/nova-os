"""Security utilities for the NOVA OS integration configuration module.

Implements defense-in-depth primitives: filesystem permission hardening,
secret masking, path traversal prevention, and integrity verification.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import stat
from pathlib import Path
from typing import Any

logger = logging.getLogger("nova_integration.security")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SAFE_FILE_MODE = 0o600  # rw-------
SAFE_DIR_MODE = 0o700   # rwx------
MAX_PATH_LENGTH = 4096
SECRET_MASK = "***MASKED***"


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------

def resolve_safe_path(base_dir: Path, relative_path: str) -> Path:
    """Resolve *relative_path* under *base_dir*, preventing traversal attacks.

    Args:
        base_dir: The allowed root directory.
        relative_path: A relative path component provided by user input.

    Returns:
        Absolute path guaranteed to reside under *base_dir*.

    Raises:
        ValueError: If the resolved path escapes *base_dir* or exceeds length limits.
    """
    if len(relative_path) > MAX_PATH_LENGTH:
        raise ValueError(f"Path exceeds maximum length of {MAX_PATH_LENGTH} characters.")

    # Reject absolute paths and obvious traversal patterns.
    if relative_path.startswith("/") or relative_path.startswith("\\"):
        raise ValueError("Absolute paths are not allowed.")

    if ".." in relative_path.split("/"):
        raise ValueError("Path traversal sequences ('..') are not allowed.")

    base = base_dir.resolve()
    target = (base / relative_path).resolve()

    # Final guard: resolved path must be a child of base.
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"Resolved path escapes base directory: {target}") from exc

    return target


def ensure_safe_dir(path: Path) -> Path:
    """Create directory with restrictive permissions if it does not exist.

    Args:
        path: Directory path to ensure.

    Returns:
        The resolved path.
    """
    path = path.expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, SAFE_DIR_MODE)
    return path


def ensure_safe_file(path: Path) -> Path:
    """Create parent directory with restrictive permissions and set file mode.

    Args:
        path: File path to prepare.

    Returns:
        The resolved path.
    """
    path = path.expanduser().resolve()
    ensure_safe_dir(path.parent)
    if path.exists():
        os.chmod(path, SAFE_FILE_MODE)
    return path


# ---------------------------------------------------------------------------
# Secret masking
# ---------------------------------------------------------------------------

def mask_secret(data: Any) -> Any:
    """Recursively replace secret-looking values with a mask string.

    Traverses dicts and lists. Any string key containing 'token', 'secret',
    'password', 'key', 'auth', or 'credential' has its value masked.

    Args:
        data: Arbitrary JSON-serializable data structure.

    Returns:
        A deep copy with sensitive fields masked.
    """
    if isinstance(data, dict):
        return {
            k: SECRET_MASK if _is_secret_key(k) else mask_secret(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [mask_secret(item) for item in data]
    return data


def _is_secret_key(key: str) -> bool:
    """Return True if *key* indicates a sensitive field."""
    lower = key.lower()
    return any(
        term in lower
        for term in ("token", "secret", "password", "passwd", "api_key", "apikey",
                     "auth", "credential", "private_key", "certificate", "bearer")
    )


# ---------------------------------------------------------------------------
# Integrity
# ---------------------------------------------------------------------------

def compute_integrity(payload: bytes) -> str:
    """Compute SHA-256 HMAC of *payload* for tamper detection.

    Uses a secret key derived from ``NOVA_INTEGRITY_SECRET`` environment variable
    if available; falls back to a deterministic but less secure hash-only mode
    (still useful for accidental corruption detection).

    Args:
        payload: Raw bytes to sign.

    Returns:
        Hex-encoded integrity token.
    """
    secret = os.environ.get("NOVA_INTEGRITY_SECRET", "").encode()
    if secret:
        return hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return hashlib.sha256(payload).hexdigest()


def verify_integrity(payload: bytes, token: str) -> bool:
    """Verify *payload* against *token*.

    Args:
        payload: Raw bytes.
        token: Expected integrity token.

    Returns:
        True if integrity is valid.
    """
    expected = compute_integrity(payload)
    return hmac.compare_digest(expected, token)


# ---------------------------------------------------------------------------
# Permission enforcement helpers
# ---------------------------------------------------------------------------

def check_file_permissions(path: Path, expected_mode: int = SAFE_FILE_MODE) -> bool:
    """Check that *path* has at most *expected_mode* permissions.

    Args:
        path: Filesystem path.
        expected_mode: Maximum allowed permission bits.

    Returns:
        True if permissions are acceptable.
    """
    if not path.exists():
        return False
    mode = stat.S_IMODE(path.stat().st_mode)
    return (mode | expected_mode) == expected_mode


def harden_file(path: Path) -> None:
    """Set restrictive permissions on *path* and log a warning if it was world-readable.

    Args:
        path: File to harden.
    """
    if not path.exists():
        return

    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        logger.warning(
            "Integration config file %s had overly permissive mode %04o; "
            "restricting to %04o.",
            path,
            mode,
            SAFE_FILE_MODE,
        )
    os.chmod(path, SAFE_FILE_MODE)
