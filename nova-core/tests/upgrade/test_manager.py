"""Tests for nova_core.upgrade.manager module."""

from __future__ import annotations

from pathlib import Path

import pytest

from nova_core.upgrade.manager import (
    CompatibilityError,
    ConsentRequired,
    UpgradeManager,
    UpgradePhase,
    UpgradeResult,
)
from nova_core.upgrade.manifest import UpdateManifest
from nova_core.security.audit import AuditLog


class TestUpgradeManager:
    """Tests for UpgradeManager orchestration."""

    @pytest.fixture
    def manager(self, tmp_path: Path) -> UpgradeManager:
        audit = AuditLog()
        audit.LOG_PATH = tmp_path / "audit.db"
        audit.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        return UpgradeManager(
            nova_home=tmp_path / "nova",
            download_dir=tmp_path / "downloads",
            audit_log=audit,
        )

    @pytest.fixture
    def minimal_manifest(self) -> UpdateManifest:
        return UpdateManifest(
            id="test-manifest-001",
            version="0.1.1",
            release_date="2026-07-12T00:00:00+00:00",
            title="Patch Update",
            source_version="0.0.0",
            target_version="0.1.1",
            total_size=100,
            packages=[
                {
                    "name": "test.tar.gz",
                    "url": "https://example.com/test.tar.gz",
                    "size": 100,
                    "hash_value": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    "install_path": ".",
                }
            ],
            signature="a" * 128,
            public_key_id="nova-release-2026",
        )

    def test_phase_starts_idle(self, manager: UpgradeManager) -> None:
        assert manager.phase == UpgradePhase.IDLE

    def test_get_current_version_fallback(self, manager: UpgradeManager) -> None:
        # When nova_core has no __version__, fallback to "0.0.0"
        version = manager._get_current_version()
        assert isinstance(version, str)
        assert len(version.split(".")) >= 2

    def test_check_consent_required_for_critical(self, manager: UpgradeManager, minimal_manifest: UpdateManifest) -> None:
        critical_manifest = minimal_manifest.model_copy(update={"severity": "critical"})
        with pytest.raises(ConsentRequired):
            manager._check_consent(critical_manifest, consent_granted=False)

    def test_check_consent_passes_when_granted(self, manager: UpgradeManager, minimal_manifest: UpdateManifest) -> None:
        critical_manifest = minimal_manifest.model_copy(update={"severity": "critical"})
        # Should not raise when consent is granted
        manager._check_consent(critical_manifest, consent_granted=True)

    def test_check_consent_required_for_major_version(self, manager: UpgradeManager, minimal_manifest: UpdateManifest) -> None:
        major_manifest = minimal_manifest.model_copy(update={"target_version": "1.0.0"})
        with pytest.raises(ConsentRequired):
            manager._check_consent(major_manifest, consent_granted=False)

    def test_list_snapshots_empty(self, manager: UpgradeManager) -> None:
        assert manager.list_snapshots() == []

    def test_cleanup_old_snapshots(self, manager: UpgradeManager) -> None:
        # Create some fake snapshots
        for i in range(5):
            manager._snapshot_mgr.create_snapshot(f"snap-{i}", nova_version="0.1.0")

        deleted = manager.cleanup_old_snapshots(keep=2)
        assert deleted == 3
        assert len(manager.list_snapshots()) == 2

    @pytest.mark.asyncio
    async def test_rollback_to_snapshot(self, manager: UpgradeManager) -> None:
        # Create a snapshot
        manager._snapshot_mgr.create_snapshot("manual-rollback", nova_version="0.1.0")
        result = await manager.rollback_to_snapshot("manual-rollback")
        assert isinstance(result, UpgradeResult)
        assert result.success is True
        assert "Rolled back" in result.message

    @pytest.mark.asyncio
    async def test_rollback_to_missing_snapshot(self, manager: UpgradeManager) -> None:
        result = await manager.rollback_to_snapshot("missing")
        assert result.success is False
        assert "not found" in result.message or "failed" in result.message.lower()
