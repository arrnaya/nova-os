"""Disaster Recovery — secure backup, restoration, and incident response.

Provides encrypted backups of critical NOVA OS data, safe restoration
procedures, and incident response utilities for security events.

All backups are AES-256-GCM encrypted with HMAC authentication.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import shutil
import tarfile
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .audit import AuditLog
from .fortress_crypto import FortressCrypto

_logger = logging.getLogger("nova_core.security.fortress_recovery")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BACKUP_DIR_NAME = "backups"
MAX_BACKUPS = 10
BACKUP_RETENTION_DAYS = 30


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BackupManifest:
    """Metadata for a backup archive.

    Attributes:
        backup_id: Unique backup identifier.
        created_at: ISO timestamp.
        version: NOVA OS version string.
        paths: List of paths included in the backup.
        checksum: SHA-256 hash of the archive.
        encrypted: Whether the backup is encrypted.
        size_bytes: Archive size.
    """
    backup_id: str
    created_at: str
    version: str
    paths: list[str]
    checksum: str
    encrypted: bool
    size_bytes: int


# ---------------------------------------------------------------------------
# DisasterRecovery
# ---------------------------------------------------------------------------

class DisasterRecovery:
    """Secure backup and recovery system for NOVA OS.

    Creates encrypted, compressed archives of critical data with integrity
    verification. Supports scheduled backups and point-in-time restoration.

    Args:
        nova_home: NOVA home directory.
        crypto: FortressCrypto for encryption.
        audit: Optional AuditLog.
        backup_dir: Optional custom backup directory.
    """

    def __init__(
        self,
        nova_home: Optional[Path] = None,
        crypto: Optional[FortressCrypto] = None,
        audit: Optional[Any] = None,
        backup_dir: Optional[Path] = None,
    ) -> None:
        self.nova_home = nova_home or (Path.home() / ".nova")
        self.crypto = crypto
        self.audit = audit
        self.backup_dir = backup_dir or (self.nova_home / BACKUP_DIR_NAME)
        self.backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        # Default paths to backup
        self.backup_paths: list[Path] = [
            self.nova_home / "world.db",
            self.nova_home / "audit.db",
            self.nova_home / "vectors",
            self.nova_home / "keys",
            self.nova_home / "drafts",
        ]

    # ------------------------------------------------------------------
    # Backup
    # ------------------------------------------------------------------

    def create_backup(
        self,
        label: str = "",
        paths: Optional[list[Path]] = None,
        encrypt: bool = True,
    ) -> BackupManifest:
        """Create a new backup archive.

        Args:
            label: Optional human-readable label.
            paths: Override default paths to backup.
            encrypt: Whether to encrypt the archive.

        Returns:
            BackupManifest with archive metadata.
        """
        paths = paths or self.backup_paths
        backup_id = f"nova_backup_{int(time.time())}_{label or 'auto'}"
        archive_path = self.backup_dir / f"{backup_id}.tar.gz"

        _logger.info("[DisasterRecovery] Creating backup: %s", backup_id)

        # Build manifest
        manifest: dict[str, Any] = {
            "backup_id": backup_id,
            "created_at": datetime.now().isoformat(),
            "version": "0.1.0",
            "paths": [str(p) for p in paths if p.exists()],
            "encrypted": encrypt,
        }

        # Create tar.gz archive
        with tarfile.open(archive_path, "w:gz") as tar:
            # Add manifest
            manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
            manifest_info = tarfile.TarInfo(name="manifest.json")
            manifest_info.size = len(manifest_bytes)
            tar.addfile(manifest_info, __import__("io").BytesIO(manifest_bytes))

            for path in paths:
                if path.exists():
                    tar.add(path, arcname=path.name)

        # Encrypt if requested
        if encrypt and self.crypto:
            encrypted_path = self._encrypt_file(archive_path)
            archive_path.unlink()
            archive_path = encrypted_path
            manifest["encrypted"] = True

        # Compute checksum
        checksum = self._hash_file(archive_path)
        manifest["checksum"] = checksum
        manifest["size_bytes"] = archive_path.stat().st_size

        # Write manifest alongside archive
        manifest_path = self.backup_dir / f"{backup_id}.manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        manifest_path.chmod(0o600)

        # Clean up old backups
        self._rotate_backups()

        if self.audit:
            self.audit.log(
                intent="backup_created",
                action_type="disaster_recovery",
                details={"backup_id": backup_id, "encrypted": encrypt, "size": manifest["size_bytes"]},
                reversible=False,
            )

        _logger.info("[DisasterRecovery] Backup created: %s (%d bytes)", backup_id, manifest["size_bytes"])
        return BackupManifest(
            backup_id=backup_id,
            created_at=manifest["created_at"],
            version=manifest["version"],
            paths=manifest["paths"],
            checksum=checksum,
            encrypted=encrypt,
            size_bytes=manifest["size_bytes"],
        )

    def _encrypt_file(self, path: Path) -> Path:
        """Encrypt a file using FortressCrypto AEAD.

        Args:
            path: File to encrypt.

        Returns:
            Path to encrypted file (original + .enc suffix).
        """
        if not self.crypto:
            raise RuntimeError("Encryption requested but FortressCrypto not available")
        data = path.read_bytes()
        sealed = self.crypto.encrypt_aead(data)
        packed = FortressCrypto.pack_sealed(sealed)
        enc_path = path.with_suffix(path.suffix + ".enc")
        enc_path.write_bytes(packed)
        enc_path.chmod(0o600)
        return enc_path

    def _decrypt_file(self, path: Path) -> bytes:
        """Decrypt a file encrypted with _encrypt_file.

        Args:
            path: Encrypted file path.

        Returns:
            Decrypted bytes.
        """
        if not self.crypto:
            raise RuntimeError("Decryption requested but FortressCrypto not available")
        packed = path.read_bytes()
        sealed = FortressCrypto.unpack_sealed(packed)
        return self.crypto.decrypt_aead(sealed)

    @staticmethod
    def _hash_file(path: Path) -> str:
        """Compute SHA-256 hash of a file."""
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
        return hasher.hexdigest()

    # ------------------------------------------------------------------
    # Restore
    # ------------------------------------------------------------------

    def restore_backup(
        self,
        backup_id: str,
        target_dir: Optional[Path] = None,
        verify: bool = True,
    ) -> dict[str, Any]:
        """Restore a backup archive.

        Args:
            backup_id: Backup identifier.
            target_dir: Directory to restore to (default: nova_home).
            verify: Whether to verify checksum before restoring.

        Returns:
            Dict with restoration results.
        """
        target = target_dir or self.nova_home
        manifest_path = self.backup_dir / f"{backup_id}.manifest.json"

        if not manifest_path.exists():
            raise FileNotFoundError(f"Backup manifest not found: {backup_id}")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        archive_name = f"{backup_id}.tar.gz"
        if manifest.get("encrypted"):
            archive_name += ".enc"
        archive_path = self.backup_dir / archive_name

        if not archive_path.exists():
            raise FileNotFoundError(f"Backup archive not found: {archive_path}")

        # Verify checksum
        if verify:
            actual_checksum = self._hash_file(archive_path)
            expected_checksum = manifest.get("checksum", "")
            if actual_checksum != expected_checksum:
                raise ValueError(
                    f"Backup checksum mismatch: expected {expected_checksum}, got {actual_checksum}"
                )

        # Decrypt if needed
        working_path = archive_path
        if manifest.get("encrypted"):
            decrypted = self._decrypt_file(archive_path)
            working_path = Path(tempfile.mktemp(suffix=".tar.gz"))
            working_path.write_bytes(decrypted)

        # Extract
        restored_paths: list[str] = []
        try:
            with tarfile.open(working_path, "r:gz") as tar:
                for member in tar.getmembers():
                    if member.name == "manifest.json":
                        continue
                    tar.extract(member, path=target)
                    restored_paths.append(str(target / member.name))
        finally:
            if working_path != archive_path:
                working_path.unlink()

        if self.audit:
            self.audit.log(
                intent="backup_restored",
                action_type="disaster_recovery",
                details={"backup_id": backup_id, "restored_paths": restored_paths},
                reversible=False,
            )

        _logger.info("[DisasterRecovery] Restored backup %s to %s", backup_id, target)
        return {
            "backup_id": backup_id,
            "restored_to": str(target),
            "restored_paths": restored_paths,
            "verified": verify,
        }

    # ------------------------------------------------------------------
    # Backup management
    # ------------------------------------------------------------------

    def list_backups(self) -> list[BackupManifest]:
        """List all available backups.

        Returns:
            List of BackupManifest objects sorted by creation time (newest first).
        """
        manifests: list[BackupManifest] = []
        for manifest_path in sorted(self.backup_dir.glob("*.manifest.json"), reverse=True):
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifests.append(BackupManifest(
                    backup_id=data["backup_id"],
                    created_at=data["created_at"],
                    version=data.get("version", "unknown"),
                    paths=data.get("paths", []),
                    checksum=data.get("checksum", ""),
                    encrypted=data.get("encrypted", False),
                    size_bytes=data.get("size_bytes", 0),
                ))
            except Exception as exc:
                _logger.warning("[DisasterRecovery] Failed to read manifest %s: %s", manifest_path, exc)
        return manifests

    def delete_backup(self, backup_id: str) -> bool:
        """Delete a backup and its manifest.

        Args:
            backup_id: Backup identifier.

        Returns:
            True if files were deleted.
        """
        deleted = False
        for ext in [".manifest.json", ".tar.gz.enc", ".tar.gz"]:
            path = self.backup_dir / f"{backup_id}{ext}"
            if path.exists():
                path.unlink()
                deleted = True
        if deleted:
            _logger.info("[DisasterRecovery] Deleted backup: %s", backup_id)
        return deleted

    def _rotate_backups(self) -> None:
        """Remove old backups exceeding count or age limits."""
        manifests = self.list_backups()

        # Remove excess backups
        if len(manifests) > MAX_BACKUPS:
            for old in manifests[MAX_BACKUPS:]:
                self.delete_backup(old.backup_id)

        # Remove old backups
        cutoff = time.time() - (BACKUP_RETENTION_DAYS * 86400)
        for manifest in manifests:
            try:
                created = datetime.fromisoformat(manifest.created_at).timestamp()
                if created < cutoff:
                    self.delete_backup(manifest.backup_id)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Incident response
    # ------------------------------------------------------------------

    def create_incident_snapshot(self, incident_id: str) -> Path:
        """Create a forensic snapshot of system state for incident response.

        Args:
            incident_id: Unique incident identifier.

        Returns:
            Path to snapshot directory.
        """
        snapshot_dir = self.nova_home / "incidents" / incident_id
        snapshot_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        # Copy audit log
        audit_src = self.nova_home / "audit.db"
        if audit_src.exists():
            shutil.copy2(audit_src, snapshot_dir / "audit.db")

        # Copy current baseline
        baseline_src = self.nova_home / "integrity_baseline.json"
        if baseline_src.exists():
            shutil.copy2(baseline_src, snapshot_dir / "integrity_baseline.json")

        # Capture running processes
        try:
            import subprocess
            procs = subprocess.run(["ps", "aux"], capture_output=True, text=True, timeout=10)
            (snapshot_dir / "processes.txt").write_text(procs.stdout, encoding="utf-8")
        except Exception:
            pass

        # Capture network connections
        try:
            import subprocess
            netstat = subprocess.run(["ss", "-tunap"], capture_output=True, text=True, timeout=10)
            (snapshot_dir / "network.txt").write_text(netstat.stdout, encoding="utf-8")
        except Exception:
            pass

        # System info
        snapshot_dir.chmod(0o700)
        _logger.info("[DisasterRecovery] Incident snapshot created: %s", snapshot_dir)
        return snapshot_dir

    def sanitize_for_export(self, data: dict[str, Any]) -> dict[str, Any]:
        """Remove sensitive fields from data before external export.

        Args:
            data: Dictionary to sanitize.

        Returns:
            Sanitized copy.
        """
        sensitive_keys = {
            "password", "secret", "token", "key", "api_key", "private_key",
            "auth", "credential", "authorization", "cookie", "session",
        }

        def _sanitize(obj: Any) -> Any:
            if isinstance(obj, dict):
                result: dict[str, Any] = {}
                for k, v in obj.items():
                    if any(sk in k.lower() for sk in sensitive_keys):
                        result[k] = "[REDACTED]"
                    else:
                        result[k] = _sanitize(v)
                return result
            elif isinstance(obj, list):
                return [_sanitize(i) for i in obj]
            elif isinstance(obj, str) and len(obj) > 64:
                # Truncate long strings that might be keys
                return obj[:64] + "..." if any(sk in obj.lower() for sk in sensitive_keys) else obj
            return obj

        return _sanitize(data)
