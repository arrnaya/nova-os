"""Tests for nova_core.upgrade.health_check module."""

from __future__ import annotations

from pathlib import Path

import pytest

from nova_core.upgrade.health_check import HealthChecker, HealthStatus, HealthReport


class TestHealthChecker:
    """Tests for HealthChecker battery."""

    @pytest.fixture
    def checker(self, tmp_path: Path) -> HealthChecker:
        return HealthChecker(
            core_port=8765,
            nova_home=tmp_path,
            check_timeout=2.0,
        )

    @pytest.mark.asyncio
    async def test_disk_space_check(self, checker: HealthChecker) -> None:
        result = await checker._check_disk_space()
        assert result.name == "disk_space"
        assert result.status in (HealthStatus.PASS, HealthStatus.WARN, HealthStatus.FAIL)
        assert result.details is not None

    @pytest.mark.asyncio
    async def test_services_running_check(self, checker: HealthChecker) -> None:
        result = await checker._check_services_running()
        assert result.name == "services_running"
        # In test environment systemd is likely not managing these
        assert result.status in (HealthStatus.FAIL, HealthStatus.PASS)

    @pytest.mark.asyncio
    async def test_api_health_check_fails_without_server(self, checker: HealthChecker) -> None:
        result = await checker._check_api_health()
        assert result.name == "api_health"
        assert result.status == HealthStatus.FAIL
        assert "attempt" in result.message or "failed" in result.message.lower()

    @pytest.mark.asyncio
    async def test_database_integrity_skipped_without_db(self, checker: HealthChecker) -> None:
        result = await checker._check_database_integrity()
        assert result.name == "database_integrity"
        assert result.status == HealthStatus.SKIPPED

    @pytest.mark.asyncio
    async def test_database_integrity_passes_with_valid_db(self, checker: HealthChecker) -> None:
        import sqlite3
        db_path = checker.nova_home / "audit.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE actions (
                id INTEGER PRIMARY KEY,
                timestamp TEXT,
                intent TEXT,
                action_type TEXT,
                action_details TEXT
            )
        """)
        conn.commit()
        conn.close()

        result = await checker._check_database_integrity()
        assert result.status == HealthStatus.PASS

    @pytest.mark.asyncio
    async def test_permissions_check(self, checker: HealthChecker) -> None:
        result = await checker._check_permissions()
        assert result.name == "permissions"
        assert result.status in (HealthStatus.PASS, HealthStatus.WARN)

    @pytest.mark.asyncio
    async def test_run_all_returns_report(self, checker: HealthChecker) -> None:
        report = await checker.run_all()
        assert isinstance(report, HealthReport)
        assert report.overall in (HealthStatus.PASS, HealthStatus.WARN, HealthStatus.FAIL)
        assert len(report.checks) > 0
        assert report.duration_seconds >= 0

    @pytest.mark.asyncio
    async def test_custom_check_can_be_added(self, checker: HealthChecker) -> None:
        async def custom_check():
            from nova_core.upgrade.health_check import CheckResult
            return CheckResult(
                name="custom",
                status=HealthStatus.PASS,
                message="Custom OK",
                duration_ms=1.0,
            )

        checker.add_check(custom_check)
        report = await checker.run_all()
        names = [c.name for c in report.checks]
        assert "custom" in names
