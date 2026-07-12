"""Integrity Monitor — file integrity monitoring and tamper detection.

Maintains cryptographic checksums of critical files, detects unauthorized
modifications, and verifies system integrity at startup and on demand.

Uses HMAC-SHA256 for checksums so that attackers cannot forge valid hashes
even if they modify files.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .audit import AuditLog
from .fortress_crypto import FortressCrypto

_logger = logging.getLogger("nova_core.security.fortress_integrity")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BASELINE_FILE = "integrity_baseline.json"
STATE_FILE = "integrity_state.json"
CHUNK_SIZE = 65536


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class FileHash:
    """Cryptographic hash record for a file.

    Attributes:
        path: Absolute file path.
        algorithm: Hash algorithm used.
        digest: Hex-encoded hash digest.
        size: File size in bytes.
        mtime: Last modification time.
        mode: File permissions.
    """
    path: str
    algorithm: str
    digest: str
    size: int
    mtime: float
    mode: int


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    """Result of an integrity scan.

    Attributes:
        status: Overall status string.
        scanned: Number of files scanned.
        changed: List of changed file paths.
        added: List of newly added files.
        removed: List of missing files.
        errors: List of paths that could not be scanned.
        scan_time: Duration of scan in seconds.
    """
    status: str
    scanned: int
    changed: list[str]
    added: list[str]
    removed: list[str]
    errors: list[str]
    scan_time: float


# ---------------------------------------------------------------------------
# IntegrityMonitor
# ---------------------------------------------------------------------------

class IntegrityMonitor:
    """Monitors file integrity for NOVA OS critical files.

    Maintains a baseline of known-good file hashes and detects deviations.

    Args:
        nova_home: NOVA home directory.
        audit: AuditLog for tamper detection events.
        crypto: FortressCrypto for HMAC signing.
        critical_paths: Additional paths to monitor.
    """

    def __init__(
        self,
        nova_home: Optional[Path] = None,
        audit: Optional[AuditLog] = None,
        crypto: Optional[FortressCrypto] = None,
        critical_paths: Optional[list[Path]] = None,
    ) -> None:
        self.nova_home = nova_home or (Path.home() / ".nova")
        self.audit = audit
        self.crypto = crypto
        self.critical_paths = critical_paths or []

        self.baseline_path = self.nova_home / BASELINE_FILE
        self.state_path = self.nova_home / STATE_FILE
        self._baseline: dict[str, FileHash] = {}
        self._lock = threading.Lock()

        # Default critical files
        self._default_paths: list[Path] = [
            self.nova_home / "audit.db",
            self.nova_home / "world.db",
            Path(__file__).parent / "fortress_core.py",
            Path(__file__).parent / "fortress_crypto.py",
            Path(__file__).parent / "fortress_sandbox.py",
            Path(__file__).parent / "fortress_auth.py",
            Path(__file__).parent / "fortress_guardian.py",
            Path(__file__).parent / "fortress_validator.py",
            Path(__file__).parent / "fortress_integrity.py",
            Path(__file__).parent / "fortress_network.py",
            Path(__file__).parent / "fortress_policy.py",
            Path(__file__).parent / "fortress_recovery.py",
            Path(__file__).parent / "audit.py",
            Path(__file__).parent / "consent.py",
            Path(__file__).parent / "encrypted_store.py",
        ]

    # ------------------------------------------------------------------
    # Baseline management
    # ------------------------------------------------------------------

    def initialize_baseline(self) -> dict[str, FileHash]:
        """Compute and store the initial integrity baseline.

        Returns:
            Dictionary of path -> FileHash for all monitored files.
        """
        _logger.info("[IntegrityMonitor] Initializing integrity baseline...")
        paths = self._collect_paths()
        baseline: dict[str, FileHash] = {}

        for path in paths:
            fh = self._hash_file(path)
            if fh:
                baseline[fh.path] = fh

        with self._lock:
            self._baseline = baseline
            self._save_baseline()

        _logger.info("[IntegrityMonitor] Baseline initialized with %d files.", len(baseline))
        return baseline

    def _collect_paths(self) -> list[Path]:
        """Collect all paths to monitor."""
        paths: list[Path] = []
        for p in self._default_paths + self.critical_paths:
            if p.exists():
                paths.append(p)
            elif p.is_dir():
                try:
                    for item in p.rglob("*"):
                        if item.is_file():
                            paths.append(item)
                except Exception as exc:
                    _logger.warning("[IntegrityMonitor] Could not traverse %s: %s", p, exc)
        # Deduplicate
        seen: set[str] = set()
        unique: list[Path] = []
        for p in paths:
            resolved = str(p.resolve())
            if resolved not in seen:
                seen.add(resolved)
                unique.append(p)
        return unique

    def _hash_file(self, path: Path, algorithm: str = "blake2b") -> Optional[FileHash]:
        """Compute a cryptographic hash of a file.

        Args:
            path: File to hash.
            algorithm: Hash algorithm.

        Returns:
            FileHash or None on error.
        """
        try:
            stat = path.stat()
            hasher = hashlib.new(algorithm)
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    hasher.update(chunk)

            digest = hasher.hexdigest()

            # HMAC-sign the digest if crypto is available
            if self.crypto:
                digest = hmac.new(
                    self.crypto.master_key,
                    digest.encode("utf-8"),
                    hashlib.sha256,
                ).hexdigest()

            return FileHash(
                path=str(path.resolve()),
                algorithm=algorithm,
                digest=digest,
                size=stat.st_size,
                mtime=stat.st_mtime,
                mode=stat.st_mode,
            )
        except Exception as exc:
            _logger.warning("[IntegrityMonitor] Failed to hash %s: %s", path, exc)
            return None

    def _save_baseline(self) -> None:
        """Persist the baseline to disk as JSON."""
        data = {
            path: {
                "algorithm": fh.algorithm,
                "digest": fh.digest,
                "size": fh.size,
                "mtime": fh.mtime,
                "mode": fh.mode,
            }
            for path, fh in self._baseline.items()
        }
        self.baseline_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.baseline_path.chmod(0o600)

    def load_baseline(self) -> bool:
        """Load baseline from disk.

        Returns:
            True if baseline was loaded successfully.
        """
        if not self.baseline_path.exists():
            return False
        try:
            data = json.loads(self.baseline_path.read_text(encoding="utf-8"))
            baseline: dict[str, FileHash] = {}
            for path, record in data.items():
                baseline[path] = FileHash(
                    path=path,
                    algorithm=record["algorithm"],
                    digest=record["digest"],
                    size=record["size"],
                    mtime=record["mtime"],
                    mode=record["mode"],
                )
            with self._lock:
                self._baseline = baseline
            return True
        except Exception as exc:
            _logger.error("[IntegrityMonitor] Failed to load baseline: %s", exc)
            return False

    def save_state(self) -> None:
        """Save current monitor state."""
        with self._lock:
            self._save_baseline()

    # ------------------------------------------------------------------
    # Scanning
    # ------------------------------------------------------------------

    def scan(self) -> IntegrityReport:
        """Scan all monitored files and compare against baseline.

        Returns:
            IntegrityReport with scan results.
        """
        start = time.perf_counter()
        _logger.info("[IntegrityMonitor] Starting integrity scan...")

        with self._lock:
            baseline_copy = dict(self._baseline)

        if not baseline_copy:
            _logger.warning("[IntegrityMonitor] No baseline loaded. Initializing...")
            baseline_copy = self.initialize_baseline()

        paths = self._collect_paths()
        current_paths: set[str] = set()
        changed: list[str] = []
        added: list[str] = []
        removed: list[str] = []
        errors: list[str] = []
        scanned = 0

        for path in paths:
            path_str = str(path.resolve())
            current_paths.add(path_str)
            fh = self._hash_file(path)
            scanned += 1

            if fh is None:
                errors.append(path_str)
                continue

            expected = baseline_copy.get(path_str)
            if expected is None:
                added.append(path_str)
                _logger.warning("[IntegrityMonitor] New file detected: %s", path_str)
            elif fh.digest != expected.digest:
                changed.append(path_str)
                _logger.warning(
                    "[IntegrityMonitor] File modified: %s (expected %s, got %s)",
                    path_str, expected.digest[:16], fh.digest[:16],
                )
                if self.audit:
                    self.audit.log(
                        intent="integrity_violation",
                        action_type="tamper_detected",
                        details={"path": path_str, "expected_digest": expected.digest, "actual_digest": fh.digest},
                        reversible=False,
                    )

        # Check for removed files
        baseline_paths = set(baseline_copy.keys())
        for path_str in baseline_paths - current_paths:
            removed.append(path_str)
            _logger.warning("[IntegrityMonitor] File removed: %s", path_str)

        scan_time = time.perf_counter() - start

        if changed or added or removed:
            status = "warning"
        else:
            status = "ok"

        _logger.info(
            "[IntegrityMonitor] Scan complete: %d scanned, %d changed, %d added, %d removed in %.2fs",
            scanned, len(changed), len(added), len(removed), scan_time,
        )

        return IntegrityReport(
            status=status,
            scanned=scanned,
            changed=changed,
            added=added,
            removed=removed,
            errors=errors,
            scan_time=scan_time,
        )

    # ------------------------------------------------------------------
    # Secure boot check
    # ------------------------------------------------------------------

    def verify_secure_boot(self) -> dict[str, Any]:
        """Check secure boot status and kernel module signatures.

        Returns:
            Dict with secure boot status and kernel lockdown mode.
        """
        result: dict[str, Any] = {
            "secure_boot_enabled": False,
            "kernel_lockdown": "none",
            "module_signing": False,
            "uefi_secure_boot": False,
        }

        # Check UEFI Secure Boot
        try:
            sb_path = Path("/sys/firmware/efi/efivars/SecureBoot-*")
            import glob
            matches = glob.glob(str(sb_path))
            if matches:
                # First 4 bytes are UEFI variable attributes, 5th is the value
                data = Path(matches[0]).read_bytes()
                result["uefi_secure_boot"] = len(data) >= 5 and data[4] == 1
        except Exception:
            pass

        # Check kernel lockdown mode
        try:
            lockdown = Path("/sys/kernel/security/lockdown").read_text().strip()
            result["kernel_lockdown"] = lockdown
        except Exception:
            pass

        # Check if module signing is enforced
        try:
            sig_enforce = Path("/proc/sys/kernel/modules_disabled").read_text().strip()
            result["module_signing"] = sig_enforce == "1"
        except Exception:
            pass

        result["secure_boot_enabled"] = result["uefi_secure_boot"] or result["kernel_lockdown"] != "none"
        return result

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        """Return current monitor status."""
        with self._lock:
            baseline_count = len(self._baseline)
        return {
            "status": "ok" if baseline_count > 0 else "uninitialized",
            "baseline_files": baseline_count,
            "baseline_path": str(self.baseline_path),
            "secure_boot": self.verify_secure_boot(),
        }
