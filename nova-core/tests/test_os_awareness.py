"""Tests for the NOVA OS os-awareness module.

Covers safe subprocess execution, resource parsing, security checks,
and the aggregated state monitor. Tests use asyncio and mock subprocess
outputs where possible to avoid real system calls.
"""

from __future__ import annotations

import asyncio
import pytest
from unittest.mock import AsyncMock, patch

from nova_core.os_awareness.utils import SafeCommandResult, _validate_command_args, safe_run
from nova_core.os_awareness.resources import ResourceMonitor, _read_proc_file
from nova_core.os_awareness.processes import ProcessMonitor, ServiceState
from nova_core.os_awareness.security import SecurityMonitor, FirewallState, MacState, FirewallStatus
from nova_core.os_awareness.hardware import HardwareMonitor
from nova_core.os_awareness.state import SystemState


# ───────────────────────────────
# Utils tests
# ───────────────────────────────

class TestValidateCommandArgs:
    """Test command argument validation."""

    def test_empty_list_raises(self):
        with pytest.raises(ValueError, match="non-empty"):
            _validate_command_args([])

    def test_disallowed_command_raises(self):
        with pytest.raises(ValueError, match="not in the allowed command whitelist"):
            _validate_command_args(["rm", "-rf", "/"])

    def test_shell_injection_detected(self):
        with pytest.raises(ValueError, match="dangerous characters"):
            _validate_command_args(["cat", "file; rm -rf /"])

    def test_long_argument_raises(self):
        with pytest.raises(ValueError, match="exceeds maximum length"):
            _validate_command_args(["cat", "x" * 5000])

    def test_valid_command_passes(self):
        # Should not raise
        _validate_command_args(["cat", "/proc/cpuinfo"])
        _validate_command_args(["ps", "ax"])
        _validate_command_args(["nvidia-smi", "--query-gpu=name"])


class TestSafeRun:
    """Test safe subprocess execution."""

    @pytest.mark.asyncio
    async def test_invalid_command_returns_error(self):
        result = await safe_run(["badcommand"])
        assert not result.success
        assert "not in the allowed command whitelist" in result.error

    @pytest.mark.asyncio
    async def test_command_not_found_returns_error(self):
        result = await safe_run(["cat", "/nonexistent/file/12345"])
        # cat is allowed but file doesn't exist
        assert not result.success
        assert result.returncode != 0

    @pytest.mark.asyncio
    async def test_timeout_returns_error(self):
        result = await safe_run(["sleep", "10"], timeout=0.1)
        assert not result.success
        assert "timed out" in result.error


# ───────────────────────────────
# Resources tests
# ───────────────────────────────

class TestReadProcFile:
    """Test /proc file reading safety."""

    def test_reads_valid_proc_file(self):
        content = _read_proc_file("/proc/uptime")
        assert isinstance(content, str)

    def test_blocks_non_proc_path(self, tmp_path, monkeypatch):
        # Create a fake file outside /proc
        fake_file = tmp_path / "secret.txt"
        fake_file.write_text("secret")
        # _read_proc_file resolves and checks prefix, so it should return ""
        content = _read_proc_file(fake_file)
        assert content == ""


class TestResourceMonitor:
    """Test resource monitor snapshot."""

    @pytest.mark.asyncio
    async def test_snapshot_structure(self):
        monitor = ResourceMonitor()
        snapshot = await monitor.snapshot()
        assert snapshot.timestamp_iso != ""
        assert snapshot.uptime_seconds >= 0
        assert snapshot.cpu is not None
        assert snapshot.memory is not None

    @pytest.mark.asyncio
    async def test_cpu_loadavg_parsed(self):
        monitor = ResourceMonitor()
        cpu = await monitor._read_cpu()
        assert cpu.load_average_1m >= 0
        assert cpu.load_average_5m >= 0
        assert cpu.load_average_15m >= 0

    @pytest.mark.asyncio
    async def test_memory_non_negative(self):
        monitor = ResourceMonitor()
        mem = await monitor._read_memory()
        assert mem.total_mb >= 0
        assert mem.available_mb >= 0
        assert mem.used_mb >= 0
        assert 0 <= mem.percent <= 100


# ───────────────────────────────
# Processes tests
# ───────────────────────────────

class TestProcessMonitor:
    """Test process monitor."""

    @pytest.mark.asyncio
    async def test_snapshot_structure(self):
        monitor = ProcessMonitor()
        snapshot = await monitor.snapshot()
        assert snapshot.total_processes >= 0
        assert snapshot.zombie_count >= 0
        assert isinstance(snapshot.nova_services, list)
        assert isinstance(snapshot.top_cpu_processes, list)

    def test_parse_etime_formats(self):
        assert ProcessMonitor._parse_ps_etime("05:30") == 330
        assert ProcessMonitor._parse_ps_etime("1:05:30") == 3930
        assert ProcessMonitor._parse_ps_etime("2-05:30:00") == 190200
        assert ProcessMonitor._parse_ps_etime("") == 0


# ───────────────────────────────
# Security tests
# ───────────────────────────────

class TestSecurityMonitor:
    """Test security posture monitor."""

    @pytest.mark.asyncio
    async def test_snapshot_structure(self):
        monitor = SecurityMonitor()
        snapshot = await monitor.snapshot()
        assert snapshot.timestamp_iso != ""
        assert isinstance(snapshot.firewall, FirewallStatus)
        assert isinstance(snapshot.mac_state, MacState)
        assert snapshot.failed_login_count >= 0
        assert 0 <= snapshot.kernel_ptr_restrict <= 4
        assert 0 <= snapshot.kernel_kptr_restrict <= 4

    @pytest.mark.asyncio
    async def test_ssh_config_reads_file(self):
        monitor = SecurityMonitor()
        root, passwd = await monitor._check_ssh_config()
        assert isinstance(root, bool)
        assert isinstance(passwd, bool)


# ───────────────────────────────
# Hardware tests
# ───────────────────────────────

class TestHardwareMonitor:
    """Test hardware monitor."""

    @pytest.mark.asyncio
    async def test_snapshot_structure(self):
        monitor = HardwareMonitor()
        snapshot = await monitor.snapshot()
        assert snapshot.timestamp_iso != ""
        assert isinstance(snapshot.overall_healthy, bool)
        assert snapshot.cpu.package_temp_c >= 0


# ───────────────────────────────
# SystemState tests
# ───────────────────────────────

class TestSystemState:
    """Test aggregated system state."""

    @pytest.mark.asyncio
    async def test_start_stop_idempotent(self):
        state = SystemState()
        await state.start()
        assert state._running
        await state.start()  # idempotent
        assert state._running
        await state.stop()
        assert not state._running
        await state.stop()  # idempotent
        assert not state._running

    @pytest.mark.asyncio
    async def test_refresh_now(self):
        state = SystemState()
        snapshot = await state.refresh_now()
        assert snapshot.summary != ""
        assert snapshot.resources.timestamp_iso != ""

    def test_generate_summary_includes_warnings(self):
        from nova_core.os_awareness.resources import ResourceSnapshot, CpuMetrics, MemoryMetrics, DiskMetrics
        from nova_core.os_awareness.processes import ProcessSnapshot
        from nova_core.os_awareness.security import SecuritySnapshot, FirewallStatus
        from nova_core.os_awareness.hardware import HardwareSnapshot

        resources = ResourceSnapshot(
            cpu=CpuMetrics(percent=95.0),
            memory=MemoryMetrics(total_mb=64000, used_mb=63000, percent=98.5),
            disks=[DiskMetrics(mount="/", percent=95.0)],
        )
        processes = ProcessSnapshot()
        security = SecuritySnapshot(
            firewall=FirewallStatus(state=FirewallState.INACTIVE),
        )
        hardware = HardwareSnapshot()

        summary = SystemState._generate_summary(resources, processes, security, hardware)
        assert "CPU: 95.0%" in summary
        assert "DISK WARNING" in summary
        assert "SECURITY: Firewall is inactive" in summary
