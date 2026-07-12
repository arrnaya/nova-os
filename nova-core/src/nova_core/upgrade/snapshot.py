"""Atomic filesystem snapshot and rollback for NOVA OS updates.

Implements copy-on-write snapshots using btrfs subvolumes, ZFS snapshots,
or an overlayfs-based fallback for systems without advanced filesystems.
All operations are atomic or have well-defined rollback semantics.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Final

logger = logging.getLogger("nova_core.upgrade.snapshot")

# Directories that are part of the NOVA OS installation and can be snapshotted
NOVA_SYSTEM_DIRS: Final[list[str]] = [
    "nova-core",
    "nova-voice",
    "nova-screen",
    "nova-shell",
    "nova-exec",
    "config",
    "scripts",
]

SNAPSHOT_METADATA_FILE: Final[str] = ".nova-snapshot-meta.json"


class SnapshotBackend(str, Enum):
    """Available snapshot backends."""

    BTRFS = "btrfs"
    ZFS = "zfs"
    OVERLAY = "overlay"
    COPY = "copy"  # Full copy fallback (slowest but most compatible)


class SnapshotError(Exception):
    """Raised when snapshot operations fail."""
    pass


class RollbackError(Exception):
    """Raised when rollback operations fail."""
    pass


@dataclass(frozen=True, slots=True)
class SnapshotInfo:
    """Metadata about a created snapshot."""

    snapshot_id: str
    backend: SnapshotBackend
    source_paths: list[Path]
    snapshot_path: Path
    created_at: datetime
    nova_version: str


class SnapshotManager:
    """Manages atomic snapshots of NOVA OS installation.

    Automatically detects the best available backend:
        1. btrfs — if /opt/nova or nova_home is on btrfs
        2. zfs — if on ZFS
        3. overlay — if overlayfs is available (Linux)
        4. copy — full recursive copy (universal fallback)

    All snapshots include metadata for rollback verification.
    """

    def __init__(
        self,
        nova_home: Path,
        snapshot_dir: Path | None = None,
    ) -> None:
        """Initialize the snapshot manager.

        Args:
            nova_home: Path to the NOVA OS installation directory.
            snapshot_dir: Directory to store snapshots. Defaults to
                nova_home / ".snapshots".
        """
        self.nova_home = nova_home.resolve()
        self.snapshot_dir = (snapshot_dir or self.nova_home / ".snapshots").resolve()
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        self._backend = self._detect_backend()
        logger.info("Snapshot backend: %s (dir=%s)", self._backend.value, self.snapshot_dir)

    def _detect_backend(self) -> SnapshotBackend:
        """Detect the best available snapshot backend."""
        # Check btrfs
        if self._is_btrfs(self.nova_home):
            if shutil.which("btrfs"):
                return SnapshotBackend.BTRFS
        # Check ZFS
        if self._is_zfs(self.nova_home):
            if shutil.which("zfs"):
                return SnapshotBackend.ZFS
        # Check overlayfs
        if self._overlayfs_available():
            return SnapshotBackend.OVERLAY
        # Fallback
        return SnapshotBackend.COPY

    @staticmethod
    def _is_btrfs(path: Path) -> bool:
        """Check if a path resides on a btrfs filesystem."""
        try:
            result = subprocess.run(
                ["stat", "-f", "-c", "%T", str(path)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return result.returncode == 0 and "btrfs" in result.stdout.lower()
        except Exception:
            return False

    @staticmethod
    def _is_zfs(path: Path) -> bool:
        """Check if a path resides on a ZFS filesystem."""
        try:
            result = subprocess.run(
                ["stat", "-f", "-c", "%T", str(path)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return result.returncode == 0 and "zfs" in result.stdout.lower()
        except Exception:
            return False

    @staticmethod
    def _overlayfs_available() -> bool:
        """Check if overlayfs is available on this system."""
        try:
            result = subprocess.run(
                ["modprobe", "overlay"],
                capture_output=True,
                timeout=5,
            )
            return result.returncode == 0 or os.path.ismount("/proc")
        except Exception:
            return False

    def create_snapshot(
        self,
        snapshot_id: str,
        nova_version: str = "unknown",
    ) -> SnapshotInfo:
        """Create a snapshot of the current NOVA OS installation.

        Args:
            snapshot_id: Unique identifier for this snapshot.
            nova_version: Current NOVA version string.

        Returns:
            SnapshotInfo with metadata.

        Raises:
            SnapshotError: If snapshot creation fails.
        """
        snapshot_path = self.snapshot_dir / snapshot_id
        if snapshot_path.exists():
            raise SnapshotError(f"Snapshot already exists: {snapshot_id}")

        source_paths = self._collect_source_paths()
        created_at = datetime.now()

        try:
            if self._backend == SnapshotBackend.BTRFS:
                self._snapshot_btrfs(source_paths, snapshot_path)
            elif self._backend == SnapshotBackend.ZFS:
                self._snapshot_zfs(source_paths, snapshot_path)
            elif self._backend == SnapshotBackend.OVERLAY:
                self._snapshot_overlay(source_paths, snapshot_path)
            else:
                self._snapshot_copy(source_paths, snapshot_path)
        except Exception as exc:
            # Clean up partial snapshot on failure
            if snapshot_path.exists():
                shutil.rmtree(snapshot_path, ignore_errors=True)
            raise SnapshotError(f"Snapshot creation failed: {exc}") from exc

        # Ensure snapshot path exists
        snapshot_path.mkdir(parents=True, exist_ok=True)

        # Write metadata
        import json
        meta = {
            "snapshot_id": snapshot_id,
            "backend": self._backend.value,
            "source_paths": [str(p) for p in source_paths],
            "snapshot_path": str(snapshot_path),
            "created_at": created_at.isoformat(),
            "nova_version": nova_version,
        }
        meta_path = snapshot_path / SNAPSHOT_METADATA_FILE
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        info = SnapshotInfo(
            snapshot_id=snapshot_id,
            backend=self._backend,
            source_paths=source_paths,
            snapshot_path=snapshot_path,
            created_at=created_at,
            nova_version=nova_version,
        )
        logger.info("Created snapshot %s using %s", snapshot_id, self._backend.value)
        return info

    def _collect_source_paths(self) -> list[Path]:
        """Collect paths to snapshot within nova_home."""
        paths = []
        for dirname in NOVA_SYSTEM_DIRS:
            p = self.nova_home / dirname
            if p.exists():
                paths.append(p)
        return paths

    def _snapshot_btrfs(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Create btrfs subvolume snapshot."""
        for src in source_paths:
            dst = snapshot_path / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["btrfs", "subvolume", "snapshot", "-r", str(src), str(dst)],
                check=True,
                capture_output=True,
                text=True,
            )

    def _snapshot_zfs(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Create ZFS snapshot."""
        # ZFS snapshots are dataset-level; we create a copy for per-directory
        # granularity using ZFS send/recv or simple copy as fallback
        self._snapshot_copy(source_paths, snapshot_path)

    def _snapshot_overlay(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Create overlayfs-based snapshot."""
        workdir = snapshot_path / ".work"
        upperdir = snapshot_path / ".upper"
        mergedir = snapshot_path / ".merged"
        workdir.mkdir(parents=True, exist_ok=True)
        upperdir.mkdir(parents=True, exist_ok=True)
        mergedir.mkdir(parents=True, exist_ok=True)

        # Mount overlay for each source path
        for src in source_paths:
            mountpoint = mergedir / src.name
            mountpoint.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    "mount", "-t", "overlay", "overlay",
                    "-o",
                    f"lowerdir={src},upperdir={upperdir / src.name},workdir={workdir / src.name}",
                    str(mountpoint),
                ],
                check=True,
                capture_output=True,
            )

    def _snapshot_copy(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Create full recursive copy snapshot."""
        for src in source_paths:
            dst = snapshot_path / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, symlinks=True, ignore_dangling_symlinks=True)
            else:
                shutil.copy2(src, dst)

    def rollback(self, snapshot_id: str) -> SnapshotInfo:
        """Rollback to a previous snapshot.

        Args:
            snapshot_id: Snapshot to restore.

        Returns:
            SnapshotInfo for the restored snapshot.

        Raises:
            RollbackError: If rollback fails.
        """
        snapshot_path = self.snapshot_dir / snapshot_id
        if not snapshot_path.exists():
            raise RollbackError(f"Snapshot not found: {snapshot_id}")

        import json
        meta_path = snapshot_path / SNAPSHOT_METADATA_FILE
        if not meta_path.exists():
            raise RollbackError(f"Snapshot metadata missing: {snapshot_id}")

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        backend = SnapshotBackend(meta["backend"])
        source_paths = [Path(p) for p in meta["source_paths"]]

        logger.warning("Rolling back to snapshot %s (%s)", snapshot_id, backend.value)

        try:
            if backend == SnapshotBackend.BTRFS:
                self._rollback_btrfs(source_paths, snapshot_path)
            elif backend == SnapshotBackend.OVERLAY:
                self._rollback_overlay(source_paths, snapshot_path)
            else:
                self._rollback_copy(source_paths, snapshot_path)
        except Exception as exc:
            raise RollbackError(f"Rollback failed: {exc}") from exc

        return SnapshotInfo(
            snapshot_id=snapshot_id,
            backend=backend,
            source_paths=source_paths,
            snapshot_path=snapshot_path,
            created_at=datetime.fromisoformat(meta["created_at"]),
            nova_version=meta["nova_version"],
        )

    def _rollback_btrfs(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Rollback btrfs subvolume snapshot."""
        for src in source_paths:
            snap = snapshot_path / src.name
            if not snap.exists():
                continue
            # Delete current, then restore snapshot
            subprocess.run(
                ["btrfs", "subvolume", "delete", str(src)],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["btrfs", "subvolume", "snapshot", str(snap), str(src)],
                check=True,
                capture_output=True,
            )

    def _rollback_overlay(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Rollback overlay snapshot."""
        mergedir = snapshot_path / ".merged"
        for src in source_paths:
            mountpoint = mergedir / src.name
            if mountpoint.exists():
                subprocess.run(
                    ["umount", str(mountpoint)],
                    check=False,
                    capture_output=True,
                )
        # For overlay, the upperdir contains the delta — just copy it back
        upperdir = snapshot_path / ".upper"
        for src in source_paths:
            delta = upperdir / src.name
            if delta.exists():
                self._mirror_tree(delta, src)

    def _rollback_copy(self, source_paths: list[Path], snapshot_path: Path) -> None:
        """Rollback full copy snapshot."""
        for src in source_paths:
            snap = snapshot_path / src.name
            if not snap.exists():
                continue
            if src.exists():
                if src.is_dir():
                    shutil.rmtree(src)
                else:
                    src.unlink()
            if snap.is_dir():
                shutil.copytree(snap, src, symlinks=True)
            else:
                shutil.copy2(snap, src.parent)

    @staticmethod
    def _mirror_tree(src: Path, dst: Path) -> None:
        """Mirror a source tree onto a destination, replacing existing files."""
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
            for item in src.iterdir():
                SnapshotManager._mirror_tree(item, dst / item.name)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def delete_snapshot(self, snapshot_id: str) -> None:
        """Delete a snapshot to free disk space.

        Args:
            snapshot_id: Snapshot to delete.

        Raises:
            SnapshotError: If the snapshot cannot be deleted.
        """
        snapshot_path = self.snapshot_dir / snapshot_id
        if not snapshot_path.exists():
            return

        import json
        meta_path = snapshot_path / SNAPSHOT_METADATA_FILE
        backend = SnapshotBackend.COPY
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            backend = SnapshotBackend(meta.get("backend", "copy"))

        try:
            if backend == SnapshotBackend.BTRFS:
                for subvol in snapshot_path.iterdir():
                    if subvol.is_dir() and not subvol.name.startswith("."):
                        subprocess.run(
                            ["btrfs", "subvolume", "delete", str(subvol)],
                            check=True,
                            capture_output=True,
                        )
            shutil.rmtree(snapshot_path, ignore_errors=True)
            logger.info("Deleted snapshot: %s", snapshot_id)
        except Exception as exc:
            raise SnapshotError(f"Failed to delete snapshot: {exc}") from exc

    def list_snapshots(self) -> list[SnapshotInfo]:
        """List all available snapshots.

        Returns:
            List of SnapshotInfo for each available snapshot.
        """
        snapshots = []
        import json
        for entry in self.snapshot_dir.iterdir():
            if not entry.is_dir():
                continue
            meta_path = entry / SNAPSHOT_METADATA_FILE
            if not meta_path.exists():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                snapshots.append(SnapshotInfo(
                    snapshot_id=meta["snapshot_id"],
                    backend=SnapshotBackend(meta["backend"]),
                    source_paths=[Path(p) for p in meta["source_paths"]],
                    snapshot_path=Path(meta["snapshot_path"]),
                    created_at=datetime.fromisoformat(meta["created_at"]),
                    nova_version=meta["nova_version"],
                ))
            except Exception as exc:
                logger.warning("Failed to read snapshot metadata %s: %s", entry.name, exc)
        return sorted(snapshots, key=lambda s: s.created_at, reverse=True)
