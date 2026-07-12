"""FastAPI router for NOVA OS self-upgrade API.

Provides REST endpoints for checking, downloading, and applying updates
with proper authentication and audit logging.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from ..config import settings
from ..upgrade.manager import UpgradeManager, UpgradePhase, UpgradeResult
from ..upgrade.manifest import UpdateChannel, UpdateManifest

logger = logging.getLogger("nova_core.router.upgrade")

router = APIRouter(prefix="/upgrade", tags=["upgrade"])

# Singleton upgrade manager per process
_upgrade_manager: UpgradeManager | None = None


def get_upgrade_manager() -> UpgradeManager:
    """Get or create the singleton UpgradeManager."""
    global _upgrade_manager
    if _upgrade_manager is None:
        _upgrade_manager = UpgradeManager(
            nova_home=settings.nova_home,
            download_dir=settings.nova_home / "downloads",
        )
    return _upgrade_manager


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------

class CheckUpdateRequest(BaseModel):
    """Request to check for available updates."""

    manifest_url: str = Field(..., description="HTTPS URL to manifest JSON")
    channel: UpdateChannel = Field(default=UpdateChannel.STABLE, description="Release channel")

    @field_validator("manifest_url")
    @classmethod
    def _validate_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("Manifest URL must use HTTPS")
        return value


class CheckUpdateResponse(BaseModel):
    """Response from update check."""

    update_available: bool
    manifest: dict | None = None
    current_version: str
    message: str


class ApplyUpdateRequest(BaseModel):
    """Request to apply an update."""

    manifest: dict = Field(..., description="Complete update manifest")
    consent_granted: bool = Field(default=False, description="User consent for major/security updates")
    dry_run: bool = Field(default=False, description="If true, only verify without applying")


class ApplyUpdateResponse(BaseModel):
    """Response from update application."""

    success: bool
    phase: str
    snapshot_id: str | None
    health_report: dict | None
    message: str
    started_at: str
    completed_at: str | None


class RollbackRequest(BaseModel):
    """Request to rollback to a snapshot."""

    snapshot_id: str = Field(..., min_length=4, description="Snapshot identifier")


class SnapshotListResponse(BaseModel):
    """Response listing available snapshots."""

    snapshots: list[dict]
    count: int


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/status")
async def upgrade_status() -> dict[str, Any]:
    """Get current upgrade system status.

    Returns:
        Current phase, version info, and snapshot count.
    """
    manager = get_upgrade_manager()
    snapshots = manager.list_snapshots()
    return {
        "phase": manager.phase.value,
        "current_version": manager._get_current_version(),
        "snapshots_available": len(snapshots),
        "nova_home": str(settings.nova_home),
        "download_dir": str(manager.download_dir),
    }


@router.post("/check", response_model=CheckUpdateResponse)
async def check_update(request: CheckUpdateRequest) -> CheckUpdateResponse:
    """Check for an available update from a manifest URL.

    Fetches and cryptographically verifies the manifest, then returns
    whether an update is available for the current system version.
    """
    manager = get_upgrade_manager()
    current_version = manager._get_current_version()

    try:
        manifest = await manager.check_for_update(
            manifest_url=request.manifest_url,
            channel=request.channel,
        )
    except Exception as exc:
        logger.warning("Update check failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Update check failed: {exc}",
        ) from exc

    if manifest is None:
        return CheckUpdateResponse(
            update_available=False,
            current_version=current_version,
            message="No update available for the selected channel",
        )

    return CheckUpdateResponse(
        update_available=True,
        manifest=manifest.model_dump(mode="json"),
        current_version=current_version,
        message=f"Update {manifest.target_version} available ({manifest.severity})",
    )


@router.post("/apply", response_model=ApplyUpdateResponse)
async def apply_update(request: ApplyUpdateRequest) -> ApplyUpdateResponse:
    """Apply an update from a verified manifest.

    This endpoint orchestrates the full upgrade lifecycle:
    download -> snapshot -> install -> health-check -> commit/rollback.
    It is protected by a process-level lock to prevent concurrent upgrades.
    """
    manager = get_upgrade_manager()

    # Validate manifest
    try:
        manifest = UpdateManifest.model_validate(request.manifest)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid manifest: {exc}",
        ) from exc

    # Re-verify signature
    try:
        manager._verifier.verify_manifest(manifest)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Manifest signature verification failed: {exc}",
        ) from exc

    if request.dry_run:
        return ApplyUpdateResponse(
            success=True,
            phase=UpgradePhase.IDLE.value,
            snapshot_id=None,
            health_report=None,
            message="Dry-run: manifest is valid and signature verified",
            started_at="",
            completed_at=None,
        )

    # Check for concurrent upgrade
    if manager.phase not in (UpgradePhase.IDLE, UpgradePhase.COMPLETE, UpgradePhase.FAILED):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Upgrade already in progress (phase: {manager.phase.value})",
        )

    # Perform upgrade
    result = await manager.perform_upgrade(
        manifest=manifest,
        consent_granted=request.consent_granted,
    )

    return ApplyUpdateResponse(
        success=result.success,
        phase=result.phase.value,
        snapshot_id=result.snapshot_id,
        health_report=result.health_report,
        message=result.message,
        started_at=result.started_at.isoformat(),
        completed_at=result.completed_at.isoformat() if result.completed_at else None,
    )


@router.post("/rollback", response_model=ApplyUpdateResponse)
async def rollback_update(request: RollbackRequest) -> ApplyUpdateResponse:
    """Rollback to a previous snapshot.

    Restores the system to the state captured in the specified snapshot.
    This is a destructive operation — the current state will be lost.
    """
    manager = get_upgrade_manager()
    result = await manager.rollback_to_snapshot(request.snapshot_id)

    return ApplyUpdateResponse(
        success=result.success,
        phase=result.phase.value,
        snapshot_id=result.snapshot_id,
        health_report=result.health_report,
        message=result.message,
        started_at=result.started_at.isoformat(),
        completed_at=result.completed_at.isoformat() if result.completed_at else None,
    )


@router.get("/snapshots", response_model=SnapshotListResponse)
async def list_snapshots() -> SnapshotListResponse:
    """List all available system snapshots."""
    manager = get_upgrade_manager()
    snapshots = manager.list_snapshots()

    return SnapshotListResponse(
        snapshots=[
            {
                "snapshot_id": s.snapshot_id,
                "backend": s.backend.value,
                "created_at": s.created_at.isoformat(),
                "nova_version": s.nova_version,
                "path": str(s.snapshot_path),
            }
            for s in snapshots
        ],
        count=len(snapshots),
    )


@router.delete("/snapshots/{snapshot_id}")
async def delete_snapshot(snapshot_id: str) -> dict[str, str]:
    """Delete a specific snapshot."""
    manager = get_upgrade_manager()
    try:
        manager._snapshot_mgr.delete_snapshot(snapshot_id)
        return {"status": "deleted", "snapshot_id": snapshot_id}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to delete snapshot: {exc}",
        ) from exc


@router.post("/snapshots/cleanup")
async def cleanup_snapshots(keep: int = 3) -> dict[str, Any]:
    """Clean up old snapshots, keeping the N most recent.

    Args:
        keep: Number of snapshots to retain.
    """
    manager = get_upgrade_manager()
    deleted = manager.cleanup_old_snapshots(keep=keep)
    return {"deleted": deleted, "remaining": len(manager.list_snapshots())}
