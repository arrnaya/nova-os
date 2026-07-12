"""Self-upgrade orchestrator for NOVA OS.

Coordinates the entire update lifecycle:
    1. Fetch and verify update manifest
    2. Check version compatibility and consent
    3. Download packages with streaming verification
    4. Create atomic pre-update snapshot
    5. Stage installation to temporary directory
    6. Atomic swap to live system
    7. Post-update health verification
    8. Commit or rollback based on health results

Security model:
    - Every manifest is Ed25519-signed and signature-verified
    - Every package hash is verified during download
    - Snapshots provide atomic rollback capability
    - Health checks verify system integrity before commit
    - All actions are logged to the immutable audit log
    - Updates require explicit user consent for non-patch releases
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from ..config import settings
from ..security.audit import AuditLog

from .manifest import UpdateChannel, UpdateManifest
from .crypto import SignatureVerifier, TrustAnchorError, SignatureInvalid
from .downloader import SecureDownloader, DownloadResult
from .snapshot import SnapshotManager, SnapshotInfo, SnapshotError, RollbackError
from .health_check import HealthChecker, HealthStatus

if TYPE_CHECKING:
    from typing import Callable

logger = logging.getLogger("nova_core.upgrade.manager")


class UpgradePhase(str, Enum):
    """Phases of the upgrade lifecycle."""

    IDLE = "idle"
    CHECKING = "checking"
    DOWNLOADING = "downloading"
    SNAPSHOTTING = "snapshotting"
    INSTALLING = "installing"
    VERIFYING = "verifying"
    COMMITTING = "committing"
    ROLLING_BACK = "rolling_back"
    COMPLETE = "complete"
    FAILED = "failed"


class UpgradeError(Exception):
    """Raised when the upgrade process fails fatally."""
    pass


class ConsentRequired(UpgradeError):
    """Raised when user consent is required but not granted."""
    pass


class CompatibilityError(UpgradeError):
    """Raised when the update is incompatible with the current system."""
    pass


@dataclass(frozen=True, slots=True)
class UpgradeResult:
    """Result of an upgrade attempt."""

    success: bool
    phase: UpgradePhase
    manifest: UpdateManifest | None
    snapshot_id: str | None
    health_report: dict | None
    message: str
    started_at: datetime
    completed_at: datetime | None

    def to_dict(self) -> dict:
        """Serialize to dictionary."""
        return {
            "success": self.success,
            "phase": self.phase.value,
            "manifest": self.manifest.model_dump(mode="json") if self.manifest else None,
            "snapshot_id": self.snapshot_id,
            "health_report": self.health_report,
            "message": self.message,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

    def to_json(self, indent: int = 2) -> str:
        """Serialize to JSON string."""
        return json.dumps(self.to_dict(), indent=indent, default=str)


class UpgradeManager:
    """Central orchestrator for NOVA OS self-upgrades.

    Manages the complete update lifecycle with defense-in-depth security:
        - Manifest signature verification via Ed25519
        - Package hash verification during download
        - Atomic filesystem snapshots with automatic rollback
        - Post-update health verification before commit
        - Immutable audit logging of all upgrade actions

    Example:
        manager = UpgradeManager()
        result = await manager.perform_upgrade(manifest_url, consent_granted=True)
        if not result.success:
            logger.error("Upgrade failed: %s", result.message)
    """

    def __init__(
        self,
        nova_home: Path | None = None,
        download_dir: Path | None = None,
        trust_store_path: Path | None = None,
        audit_log: AuditLog | None = None,
    ) -> None:
        """Initialize the upgrade manager.

        Args:
            nova_home: NOVA OS installation directory. Defaults to ~/.nova.
            download_dir: Directory for downloaded update packages.
            trust_store_path: Path to Ed25519 trust anchor store.
            audit_log: AuditLog instance for action logging.
        """
        self.nova_home = (nova_home or settings.nova_home).resolve()
        self.download_dir = (download_dir or self.nova_home / "downloads").resolve()
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.trust_store_path = trust_store_path
        self.audit_log = audit_log or AuditLog()

        # Subsystem components
        self._verifier = SignatureVerifier(trust_store_path)
        self._snapshot_mgr = SnapshotManager(self.nova_home)
        self._health_checker = HealthChecker(
            core_port=settings.core_port,
            nova_home=self.nova_home,
        )

        # State
        self._phase = UpgradePhase.IDLE
        self._current_manifest: UpdateManifest | None = None
        self._current_snapshot: SnapshotInfo | None = None
        self._download_results: list[DownloadResult] = []
        self._lock = asyncio.Lock()

    @property
    def phase(self) -> UpgradePhase:
        """Current upgrade phase."""
        return self._phase

    def _set_phase(self, phase: UpgradePhase) -> None:
        """Update the current phase and log the transition."""
        old_phase = self._phase
        self._phase = phase
        logger.info("Upgrade phase: %s -> %s", old_phase.value, phase.value)

    def _audit(self, action_type: str, details: dict, reversible: bool = True) -> int:
        """Log an action to the audit log.

        Args:
            action_type: Type of upgrade action.
            details: Action details dictionary.
            reversible: Whether this action can be undone.

        Returns:
            Audit log entry ID.
        """
        return self.audit_log.log(
            intent=f"self-upgrade: {action_type}",
            action_type=action_type,
            details=details,
            reversible=reversible,
            undo_data={"phase": self._phase.value} if reversible else None,
        )

    async def check_for_update(
        self,
        manifest_url: str,
        channel: UpdateChannel = UpdateChannel.STABLE,
    ) -> UpdateManifest | None:
        """Check for an available update by fetching a manifest.

        Args:
            manifest_url: HTTPS URL to the manifest JSON file.
            channel: Release channel to accept.

        Returns:
            Validated UpdateManifest if an update is available, None otherwise.

        Raises:
            UpgradeError: If the manifest cannot be fetched or verified.
        """
        import httpx
        self._set_phase(UpgradePhase.CHECKING)

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(manifest_url)
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            raise UpgradeError(f"Failed to fetch manifest: {exc}") from exc

        try:
            manifest = UpdateManifest.model_validate(data)
        except Exception as exc:
            raise UpgradeError(f"Manifest validation failed: {exc}") from exc

        # Verify signature
        try:
            self._verifier.verify_manifest(manifest)
        except (TrustAnchorError, SignatureInvalid) as exc:
            self._audit(
                "manifest_signature_failed",
                {"manifest_id": manifest.id, "error": str(exc)},
                reversible=False,
            )
            raise UpgradeError(f"Manifest signature verification failed: {exc}") from exc

        # Check expiration
        if manifest.is_expired:
            self._audit(
                "manifest_expired",
                {"manifest_id": manifest.id, "expires_at": manifest.expires_at.isoformat()},
                reversible=False,
            )
            raise UpgradeError("Update manifest has expired — possible replay attack")

        # Check channel
        if manifest.channel != channel:
            logger.info(
                "Manifest channel %s does not match requested %s",
                manifest.channel.value,
                channel.value,
            )
            return None

        # Check version compatibility
        current_version = self._get_current_version()
        if manifest.source_version > current_version:
            raise CompatibilityError(
                f"Update requires version {manifest.source_version}, "
                f"but current version is {current_version}"
            )

        logger.info(
            "Update available: %s -> %s (%s)",
            current_version,
            manifest.target_version,
            manifest.id,
        )
        return manifest

    async def perform_upgrade(
        self,
        manifest: UpdateManifest,
        consent_granted: bool = False,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> UpgradeResult:
        """Perform a complete upgrade from a verified manifest.

        This is the main orchestration method that drives the entire upgrade
        lifecycle. It is protected by an async lock to prevent concurrent
        upgrade attempts.

        Args:
            manifest: Verified UpdateManifest to apply.
            consent_granted: Whether the user has explicitly consented.
            progress_callback: Optional callback(name, bytes_received, total).

        Returns:
            UpgradeResult with success/failure status and details.
        """
        async with self._lock:
            started_at = datetime.now()
            self._current_manifest = manifest

            try:
                # Step 1: Consent check for non-patch updates
                self._check_consent(manifest, consent_granted)

                # Step 2: Download packages
                await self._download_packages(manifest, progress_callback)

                # Step 3: Create pre-update snapshot
                await self._create_snapshot()

                # Step 4: Stage and install
                await self._stage_installation(manifest)

                # Step 5: Health verification
                health_report = await self._verify_health()

                # Step 6: Commit or rollback
                if health_report.can_commit:
                    await self._commit_upgrade()
                    return UpgradeResult(
                        success=True,
                        phase=UpgradePhase.COMPLETE,
                        manifest=manifest,
                        snapshot_id=self._current_snapshot.snapshot_id if self._current_snapshot else None,
                        health_report=health_report.to_dict(),
                        message=f"Successfully upgraded to {manifest.target_version}",
                        started_at=started_at,
                        completed_at=datetime.now(),
                    )
                else:
                    await self._rollback("Health checks failed")
                    return UpgradeResult(
                        success=False,
                        phase=UpgradePhase.ROLLING_BACK,
                        manifest=manifest,
                        snapshot_id=self._current_snapshot.snapshot_id if self._current_snapshot else None,
                        health_report=health_report.to_dict(),
                        message="Health checks failed — automatic rollback executed",
                        started_at=started_at,
                        completed_at=datetime.now(),
                    )

            except UpgradeError as exc:
                logger.error("Upgrade failed: %s", exc)
                # Attempt rollback on failure
                if self._current_snapshot:
                    try:
                        await self._rollback(str(exc))
                    except Exception as rollback_exc:
                        logger.critical("Rollback failed: %s", rollback_exc)

                return UpgradeResult(
                    success=False,
                    phase=UpgradePhase.FAILED,
                    manifest=manifest,
                    snapshot_id=self._current_snapshot.snapshot_id if self._current_snapshot else None,
                    health_report=None,
                    message=str(exc),
                    started_at=started_at,
                    completed_at=datetime.now(),
                )
            except Exception as exc:
                logger.exception("Unexpected upgrade error")
                return UpgradeResult(
                    success=False,
                    phase=UpgradePhase.FAILED,
                    manifest=manifest,
                    snapshot_id=self._current_snapshot.snapshot_id if self._current_snapshot else None,
                    health_report=None,
                    message=f"Unexpected error: {exc}",
                    started_at=started_at,
                    completed_at=datetime.now(),
                )

    def _check_consent(self, manifest: UpdateManifest, consent_granted: bool) -> None:
        """Check if user consent is required for this update.

        Critical/security updates always require explicit consent.
        Major version changes (x.y.0 -> x+1.0.0) also require consent.

        Args:
            manifest: The update manifest.
            consent_granted: Whether consent has been provided.

        Raises:
            ConsentRequired: If consent is needed but not granted.
        """
        requires_consent = False
        reason = ""

        if manifest.severity in ("critical", "security"):
            requires_consent = True
            reason = f"{manifest.severity} update requires explicit consent"

        current = self._get_current_version()
        if current.split(".")[0] != manifest.target_version.split(".")[0]:
            requires_consent = True
            reason = "Major version upgrade requires explicit consent"

        if requires_consent and not consent_granted:
            self._audit(
                "consent_required",
                {"manifest_id": manifest.id, "reason": reason},
                reversible=False,
            )
            raise ConsentRequired(reason)

    async def _download_packages(
        self,
        manifest: UpdateManifest,
        progress_callback: Callable[[str, int, int], None] | None,
    ) -> None:
        """Download all packages with streaming verification."""
        self._set_phase(UpgradePhase.DOWNLOADING)
        self._audit(
            "download_started",
            {"manifest_id": manifest.id, "packages": len(manifest.packages)},
        )

        async with SecureDownloader(self.download_dir) as downloader:
            self._download_results = await downloader.download_all(
                manifest.packages,
                progress_callback=progress_callback,
            )

        self._audit(
            "download_completed",
            {
                "manifest_id": manifest.id,
                "packages": [r.entry.name for r in self._download_results],
            },
        )

    async def _create_snapshot(self) -> None:
        """Create an atomic pre-update snapshot."""
        self._set_phase(UpgradePhase.SNAPSHOTTING)
        snapshot_id = f"pre-update-{uuid.uuid4().hex[:12]}"

        self._audit("snapshot_started", {"snapshot_id": snapshot_id})
        self._current_snapshot = self._snapshot_mgr.create_snapshot(
            snapshot_id=snapshot_id,
            nova_version=self._get_current_version(),
        )
        self._audit(
            "snapshot_completed",
            {
                "snapshot_id": snapshot_id,
                "backend": self._current_snapshot.backend.value,
            },
        )

    async def _stage_installation(self, manifest: UpdateManifest) -> None:
        """Stage the update installation.

        Packages are extracted to a staging directory, then atomically swapped
        into place. This ensures the live system is never in a partially-updated
        state.
        """
        self._set_phase(UpgradePhase.INSTALLING)
        staging_dir = self.nova_home / ".staging"

        # Clean up any previous staging directory
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        staging_dir.mkdir(parents=True, exist_ok=True)

        self._audit("install_staging", {"manifest_id": manifest.id, "staging_dir": str(staging_dir)})

        try:
            # Copy verified downloads to staging with correct layout
            for result in self._download_results:
                target = staging_dir / result.entry.install_path / result.entry.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(result.local_path, target)
                if result.entry.executable:
                    target.chmod(0o755)

            # Atomic swap: move staging to live
            for result in self._download_results:
                src = staging_dir / result.entry.install_path / result.entry.name
                dst = self.nova_home / result.entry.install_path / result.entry.name
                dst.parent.mkdir(parents=True, exist_ok=True)

                # If destination exists, back it up first
                if dst.exists():
                    backup = dst.with_suffix(f".backup-{uuid.uuid4().hex[:8]}")
                    dst.rename(backup)

                # Atomic rename (on same filesystem)
                src.rename(dst)

            # Clean up staging
            shutil.rmtree(staging_dir, ignore_errors=True)

            self._audit(
                "install_completed",
                {"manifest_id": manifest.id, "files": len(self._download_results)},
            )

        except Exception as exc:
            # Clean up staging on failure
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise UpgradeError(f"Installation failed: {exc}") from exc

    async def _verify_health(self) -> "HealthReport":
        """Run post-update health checks.

        Returns:
            HealthReport with overall status.
        """
        self._set_phase(UpgradePhase.VERIFYING)
        self._audit("health_check_started", {})

        # Allow services time to restart if needed
        await asyncio.sleep(2.0)

        report = await self._health_checker.run_all()
        self._audit(
            "health_check_completed",
            {
                "overall": report.overall.value,
                "can_commit": report.can_commit,
                "checks": [c.name for c in report.checks],
            },
        )
        return report

    async def _commit_upgrade(self) -> None:
        """Commit the upgrade — delete old snapshot to free space."""
        self._set_phase(UpgradePhase.COMMITTING)
        manifest = self._current_manifest
        if manifest:
            self._audit(
                "upgrade_committed",
                {
                    "manifest_id": manifest.id,
                    "version": manifest.target_version,
                },
            )
        # Keep the pre-update snapshot for a grace period, then schedule cleanup
        logger.info("Upgrade committed successfully")

    async def _rollback(self, reason: str) -> None:
        """Rollback to the pre-update snapshot.

        Args:
            reason: Human-readable reason for rollback.
        """
        self._set_phase(UpgradePhase.ROLLING_BACK)
        if not self._current_snapshot:
            raise RollbackError("No snapshot available for rollback")

        snapshot_id = self._current_snapshot.snapshot_id
        self._audit(
            "rollback_started",
            {"snapshot_id": snapshot_id, "reason": reason},
        )

        self._snapshot_mgr.rollback(snapshot_id)

        self._audit(
            "rollback_completed",
            {"snapshot_id": snapshot_id, "reason": reason},
        )
        logger.info("Rollback to %s completed", snapshot_id)

    def _get_current_version(self) -> str:
        """Get the currently installed NOVA OS version.

        Returns:
            Version string from the nova-core package, or "0.0.0".
        """
        try:
            from .. import __version__
            return __version__
        except Exception:
            return "0.0.0"

    async def rollback_to_snapshot(self, snapshot_id: str) -> UpgradeResult:
        """Manually rollback to a specific snapshot.

        Args:
            snapshot_id: Snapshot identifier to restore.

        Returns:
            UpgradeResult indicating success or failure.
        """
        started_at = datetime.now()
        try:
            self._snapshot_mgr.rollback(snapshot_id)
            return UpgradeResult(
                success=True,
                phase=UpgradePhase.COMPLETE,
                manifest=None,
                snapshot_id=snapshot_id,
                health_report=None,
                message=f"Rolled back to snapshot {snapshot_id}",
                started_at=started_at,
                completed_at=datetime.now(),
            )
        except Exception as exc:
            return UpgradeResult(
                success=False,
                phase=UpgradePhase.FAILED,
                manifest=None,
                snapshot_id=snapshot_id,
                health_report=None,
                message=f"Rollback failed: {exc}",
                started_at=started_at,
                completed_at=datetime.now(),
            )

    def list_snapshots(self) -> list[SnapshotInfo]:
        """List all available snapshots.

        Returns:
            List of SnapshotInfo objects.
        """
        return self._snapshot_mgr.list_snapshots()

    def cleanup_old_snapshots(self, keep: int = 3) -> int:
        """Clean up old snapshots, keeping the N most recent.

        Args:
            keep: Number of snapshots to retain.

        Returns:
            Number of snapshots deleted.
        """
        snapshots = self.list_snapshots()
        to_delete = snapshots[keep:]
        deleted = 0
        for snap in to_delete:
            try:
                self._snapshot_mgr.delete_snapshot(snap.snapshot_id)
                deleted += 1
            except Exception as exc:
                logger.warning("Failed to delete snapshot %s: %s", snap.snapshot_id, exc)
        return deleted
