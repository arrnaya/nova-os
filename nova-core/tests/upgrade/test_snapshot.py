"""Tests for nova_core.upgrade.snapshot module."""

from __future__ import annotations

from pathlib import Path

import pytest

from nova_core.upgrade.snapshot import SnapshotManager, SnapshotBackend, SnapshotError, RollbackError


class TestSnapshotManager:
    """Tests for SnapshotManager with COPY backend."""

    @pytest.fixture
    def fake_nova_home(self, tmp_path: Path) -> Path:
        """Create a fake NOVA home with some system directories."""
        home = tmp_path / "nova_home"
        for dirname in ["nova-core", "nova-voice", "config", "scripts"]:
            (home / dirname).mkdir(parents=True)
            (home / dirname / "file.txt").write_text(f"content of {dirname}")
        return home

    @pytest.fixture
    def manager(self, fake_nova_home: Path) -> SnapshotManager:
        return SnapshotManager(nova_home=fake_nova_home)

    def test_detects_copy_backend(self, manager: SnapshotManager) -> None:
        assert manager._backend == SnapshotBackend.COPY

    def test_create_and_list_snapshot(self, manager: SnapshotManager) -> None:
        info = manager.create_snapshot("snap-001", nova_version="0.1.0")
        assert info.snapshot_id == "snap-001"
        assert info.backend == SnapshotBackend.COPY
        assert info.nova_version == "0.1.0"
        assert info.snapshot_path.exists()

        snapshots = manager.list_snapshots()
        assert len(snapshots) == 1
        assert snapshots[0].snapshot_id == "snap-001"

    def test_rollback_restores_files(self, manager: SnapshotManager, fake_nova_home: Path) -> None:
        # Create snapshot
        manager.create_snapshot("snap-rollback", nova_version="0.1.0")

        # Modify a file
        (fake_nova_home / "nova-core" / "file.txt").write_text("modified")

        # Rollback
        manager.rollback("snap-rollback")

        # Verify restored
        assert (fake_nova_home / "nova-core" / "file.txt").read_text() == "content of nova-core"

    def test_duplicate_snapshot_id_raises(self, manager: SnapshotManager) -> None:
        manager.create_snapshot("dup", nova_version="0.1.0")
        with pytest.raises(SnapshotError, match="already exists"):
            manager.create_snapshot("dup", nova_version="0.1.0")

    def test_rollback_nonexistent_raises(self, manager: SnapshotManager) -> None:
        with pytest.raises(RollbackError, match="not found"):
            manager.rollback("nonexistent")

    def test_delete_snapshot(self, manager: SnapshotManager) -> None:
        manager.create_snapshot("to-delete", nova_version="0.1.0")
        assert len(manager.list_snapshots()) == 1

        manager.delete_snapshot("to-delete")
        assert len(manager.list_snapshots()) == 0

    def test_delete_nonexistent_is_noop(self, manager: SnapshotManager) -> None:
        # Should not raise
        manager.delete_snapshot("never-created")

    def test_snapshot_preserves_executable_bit(self, manager: SnapshotManager, fake_nova_home: Path) -> None:
        exe = fake_nova_home / "scripts" / "run.sh"
        exe.write_text("#!/bin/bash\necho hello")
        exe.chmod(0o755)

        manager.create_snapshot("exe-snap", nova_version="0.1.0")

        # Change perms
        exe.chmod(0o644)

        manager.rollback("exe-snap")
        assert (exe.stat().st_mode & 0o111) != 0
