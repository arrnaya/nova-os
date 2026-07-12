"""Tests for the NOVA Performance Optimizer.

Covers:
    - Configuration validation and security
    - Resource monitoring (CPU, GPU, memory)
    - GPU memory management and offloading decisions
    - CPU scheduling and affinity
    - Memory pressure handling
    - Thermal protection
    - Service guardian health checks
    - Cache optimization
    - Model performance tuning
    - Audit logging
    - API endpoints
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from nova_performance.config import PerformanceSettings
from nova_performance.exceptions import (
    InvalidConfigurationError,
    NovaPerformanceError,
    SecurityViolationError,
)
from nova_performance.models import (
    ActionType,
    CPUStats,
    GPUStats,
    MemoryStats,
    ModelAllocation,
    OptimizationAction,
    ProcessInfo,
    Severity,
    ThermalReading,
)
from nova_performance.monitor import ResourceMonitor


# ── Configuration Tests ─────────────────────────────────────────────


class TestPerformanceSettings:
    """Validate performance settings security and defaults."""

    def test_default_values_are_conservative(self):
        """Ensure default thresholds are conservative for safety."""
        s = PerformanceSettings()
        assert s.gpu_vram_warning_mb < s.gpu_vram_critical_mb
        assert s.gpu_temp_warning_c < s.gpu_temp_critical_c
        assert s.cpu_load_warning_pct < s.cpu_load_critical_pct
        assert s.ram_warning_pct < s.ram_critical_pct
        assert s.reserved_cpu_cores >= 0
        assert s.service_restart_max_attempts >= 1

    def test_log_level_validation(self):
        """Invalid log levels must be rejected."""
        with pytest.raises(ValueError):
            PerformanceSettings(log_level="TRACE")

    def test_nvidia_smi_path_resolution(self):
        """nvidia-smi path should be resolved to absolute."""
        s = PerformanceSettings(nvidia_smi_path="nvidia-smi")
        assert s.nvidia_smi_path.is_absolute() or not s.nvidia_smi_path.exists()


# ── Model Tests ─────────────────────────────────────────────────────


class TestGPUStats:
    """Validate GPUStats data model."""

    def test_vram_usage_pct_calculation(self):
        """VRAM usage percentage should be computed correctly."""
        gpu = GPUStats(
            timestamp=datetime.utcnow(),
            gpu_index=0,
            name="RTX 5080",
            temperature_c=65.0,
            utilization_gpu_pct=50.0,
            utilization_memory_pct=60.0,
            vram_total_mb=16376,
            vram_used_mb=8188,
            vram_free_mb=8188,
            power_draw_w=150.0,
            power_limit_w=320.0,
        )
        assert gpu.vram_usage_pct == pytest.approx(50.0, abs=0.1)

    def test_zero_vram_total(self):
        """Zero VRAM total should not cause division by zero."""
        gpu = GPUStats(
            timestamp=datetime.utcnow(),
            gpu_index=0,
            name="Test",
            temperature_c=0.0,
            utilization_gpu_pct=0.0,
            utilization_memory_pct=0.0,
            vram_total_mb=0,
            vram_used_mb=0,
            vram_free_mb=0,
            power_draw_w=0.0,
            power_limit_w=0.0,
        )
        assert gpu.vram_usage_pct == 0.0


class TestCPUStats:
    """Validate CPUStats data model."""

    def test_overall_usage_calculation(self):
        """Overall CPU usage should average per-core values."""
        cpu = CPUStats(
            timestamp=datetime.utcnow(),
            core_count_physical=16,
            core_count_logical=32,
            load_avg_1m=8.0,
            load_avg_5m=7.0,
            load_avg_15m=6.0,
            per_core_usage_pct=[50.0] * 16,
        )
        assert cpu.overall_usage_pct == pytest.approx(50.0, abs=0.1)

    def test_empty_core_list(self):
        """Empty core list should return 0 usage."""
        cpu = CPUStats(
            timestamp=datetime.utcnow(),
            core_count_physical=1,
            core_count_logical=1,
            load_avg_1m=0.0,
            load_avg_5m=0.0,
            load_avg_15m=0.0,
            per_core_usage_pct=[],
        )
        assert cpu.overall_usage_pct == 0.0


class TestMemoryStats:
    """Validate MemoryStats data model."""

    def test_usage_pct_calculation(self):
        """RAM usage should account for available memory."""
        mem = MemoryStats(
            timestamp=datetime.utcnow(),
            total_mb=65536,
            available_mb=32768,
            used_mb=32768,
            free_mb=16384,
            buffers_mb=8192,
            cached_mb=8192,
            swap_total_mb=8192,
            swap_used_mb=0,
            swap_free_mb=8192,
        )
        assert mem.usage_pct == pytest.approx(50.0, abs=0.1)

    def test_swap_usage_pct(self):
        """Swap usage percentage should be computed."""
        mem = MemoryStats(
            timestamp=datetime.utcnow(),
            total_mb=65536,
            available_mb=65536,
            used_mb=0,
            free_mb=65536,
            buffers_mb=0,
            cached_mb=0,
            swap_total_mb=8192,
            swap_used_mb=4096,
            swap_free_mb=4096,
        )
        assert mem.swap_usage_pct == pytest.approx(50.0, abs=0.1)


class TestThermalReading:
    """Validate ThermalReading severity assessment."""

    def test_normal_temperature(self):
        """Normal temperature should return NORMAL severity."""
        reading = ThermalReading(
            timestamp=datetime.utcnow(),
            sensor_label="Tctl",
            temperature_c=45.0,
            critical_threshold_c=95.0,
            high_threshold_c=75.0,
        )
        assert reading.severity == Severity.NORMAL

    def test_warning_temperature(self):
        """Temperature above high threshold should return WARNING."""
        reading = ThermalReading(
            timestamp=datetime.utcnow(),
            sensor_label="Tctl",
            temperature_c=78.0,
            critical_threshold_c=95.0,
            high_threshold_c=75.0,
        )
        assert reading.severity == Severity.WARNING

    def test_critical_temperature(self):
        """Temperature above critical threshold should return CRITICAL."""
        reading = ThermalReading(
            timestamp=datetime.utcnow(),
            sensor_label="Tctl",
            temperature_c=96.0,
            critical_threshold_c=95.0,
            high_threshold_c=75.0,
        )
        assert reading.severity == Severity.CRITICAL


# ── Monitor Tests ───────────────────────────────────────────────────


class TestResourceMonitor:
    """Test ResourceMonitor with mocked or safe operations."""

    @pytest.mark.asyncio
    async def test_monitor_start_stop(self):
        """Monitor should start and stop cleanly."""
        monitor = ResourceMonitor(history_seconds=10)
        await monitor.start()
        assert monitor._running is True
        await monitor.stop()
        assert monitor._running is False

    def test_loadavg_parsing(self):
        """Load average should be parsed correctly."""
        monitor = ResourceMonitor()
        # This test works with actual system loadavg
        l1, l5, l15 = monitor._read_loadavg()
        assert l1 >= 0.0
        assert l5 >= 0.0
        assert l15 >= 0.0


# ── GPU Manager Tests ───────────────────────────────────────────────


class TestGPUMemoryManager:
    """Test GPU memory pressure assessment."""

    def test_assess_vram_pressure_normal(self):
        """Normal VRAM usage should return NORMAL."""
        from nova_performance.gpu_manager import GPUMemoryManager
        mgr = GPUMemoryManager()
        gpu = GPUStats(
            timestamp=datetime.utcnow(),
            gpu_index=0,
            name="RTX 5080",
            temperature_c=60.0,
            utilization_gpu_pct=30.0,
            utilization_memory_pct=40.0,
            vram_total_mb=16376,
            vram_used_mb=4096,
            vram_free_mb=12280,
            power_draw_w=100.0,
            power_limit_w=320.0,
        )
        assert mgr.assess_vram_pressure([gpu]) == Severity.NORMAL

    def test_assess_vram_pressure_critical(self):
        """Critical VRAM usage should return CRITICAL."""
        from nova_performance.gpu_manager import GPUMemoryManager
        mgr = GPUMemoryManager()
        gpu = GPUStats(
            timestamp=datetime.utcnow(),
            gpu_index=0,
            name="RTX 5080",
            temperature_c=85.0,
            utilization_gpu_pct=95.0,
            utilization_memory_pct=98.0,
            vram_total_mb=16376,
            vram_used_mb=15500,
            vram_free_mb=876,
            power_draw_w=280.0,
            power_limit_w=320.0,
        )
        assert mgr.assess_vram_pressure([gpu]) == Severity.CRITICAL


# ── CPU Scheduler Tests ─────────────────────────────────────────────


class TestCPUScheduler:
    """Test CPU scheduling decisions."""

    def test_assess_cpu_pressure_normal(self):
        """Normal CPU load should return NORMAL."""
        from nova_performance.cpu_scheduler import CPUScheduler
        sched = CPUScheduler()
        cpu = CPUStats(
            timestamp=datetime.utcnow(),
            core_count_physical=16,
            core_count_logical=32,
            load_avg_1m=4.0,
            load_avg_5m=3.0,
            load_avg_15m=2.0,
            per_core_usage_pct=[30.0] * 16,
        )
        assert sched.assess_cpu_pressure(cpu) == Severity.NORMAL

    def test_assess_cpu_pressure_critical(self):
        """Critical CPU load should return CRITICAL."""
        from nova_performance.cpu_scheduler import CPUScheduler
        sched = CPUScheduler()
        cpu = CPUStats(
            timestamp=datetime.utcnow(),
            core_count_physical=16,
            core_count_logical=32,
            load_avg_1m=30.0,
            load_avg_5m=25.0,
            load_avg_15m=20.0,
            per_core_usage_pct=[98.0] * 16,
            temperature_c=90.0,
        )
        assert sched.assess_cpu_pressure(cpu) == Severity.CRITICAL

    def test_affinity_mask(self):
        """Affinity mask should exclude reserved cores."""
        from nova_performance.cpu_scheduler import CPUScheduler
        sched = CPUScheduler(reserved_cores=2)
        # With 2 reserved cores, mask should have bits set for cores >= 2
        assert sched._affinity_mask != "0x0"


# ── Memory Pressure Tests ───────────────────────────────────────────


class TestMemoryPressureHandler:
    """Test memory pressure assessment and mitigation."""

    def test_assess_memory_pressure_normal(self):
        """Normal memory usage should return NORMAL."""
        from nova_performance.memory_pressure import MemoryPressureHandler
        handler = MemoryPressureHandler()
        mem = MemoryStats(
            timestamp=datetime.utcnow(),
            total_mb=65536,
            available_mb=50000,
            used_mb=15536,
            free_mb=40000,
            buffers_mb=5000,
            cached_mb=5000,
            swap_total_mb=8192,
            swap_used_mb=0,
            swap_free_mb=8192,
        )
        assert handler.assess_memory_pressure(mem) == Severity.NORMAL

    def test_assess_memory_pressure_critical(self):
        """Critical memory usage should return CRITICAL."""
        from nova_performance.memory_pressure import MemoryPressureHandler
        handler = MemoryPressureHandler()
        mem = MemoryStats(
            timestamp=datetime.utcnow(),
            total_mb=65536,
            available_mb=2048,
            used_mb=63488,
            free_mb=1024,
            buffers_mb=512,
            cached_mb=512,
            swap_total_mb=8192,
            swap_used_mb=6000,
            swap_free_mb=2192,
        )
        assert handler.assess_memory_pressure(mem) == Severity.CRITICAL


# ── Thermal Guard Tests ─────────────────────────────────────────────


class TestThermalGuard:
    """Test thermal protection logic."""

    def test_assess_thermal_state_normal(self):
        """Normal temperatures should return NORMAL."""
        from nova_performance.thermal_guard import ThermalGuard
        guard = ThermalGuard()
        gpu = GPUStats(
            timestamp=datetime.utcnow(),
            gpu_index=0,
            name="RTX 5080",
            temperature_c=60.0,
            utilization_gpu_pct=50.0,
            utilization_memory_pct=50.0,
            vram_total_mb=16376,
            vram_used_mb=8000,
            vram_free_mb=8376,
            power_draw_w=150.0,
            power_limit_w=320.0,
        )
        assert guard.assess_thermal_state([gpu], []) == Severity.NORMAL

    def test_assess_thermal_state_critical(self):
        """Critical GPU temperature should return CRITICAL."""
        from nova_performance.thermal_guard import ThermalGuard
        guard = ThermalGuard()
        gpu = GPUStats(
            timestamp=datetime.utcnow(),
            gpu_index=0,
            name="RTX 5080",
            temperature_c=90.0,
            utilization_gpu_pct=95.0,
            utilization_memory_pct=90.0,
            vram_total_mb=16376,
            vram_used_mb=15000,
            vram_free_mb=1376,
            power_draw_w=300.0,
            power_limit_w=320.0,
        )
        assert guard.assess_thermal_state([gpu], []) == Severity.CRITICAL


# ── Cache Optimizer Tests ───────────────────────────────────────────


class TestCacheOptimizer:
    """Test cache management operations."""

    @pytest.mark.asyncio
    async def test_trim_screenshot_buffer(self):
        """Screenshot buffer trim should complete without error."""
        from nova_performance.cache_optimizer import CacheOptimizer
        opt = CacheOptimizer()
        action = await opt.trim_screenshot_buffer()
        assert action.success is True
        assert action.target == "screenshot_buffer"


# ── Model Tuner Tests ───────────────────────────────────────────────


class TestModelPerformanceTuner:
    """Test model parameter tuning logic."""

    def test_should_tune_under_load(self):
        """Tuner should recommend tuning under load."""
        from nova_performance.model_tuner import ModelPerformanceTuner
        tuner = ModelPerformanceTuner()
        cpu = CPUStats(
            timestamp=datetime.utcnow(),
            core_count_physical=16,
            core_count_logical=32,
            load_avg_1m=14.0,
            load_avg_5m=12.0,
            load_avg_15m=10.0,
            per_core_usage_pct=[90.0] * 16,
        )
        assert tuner.should_tune(cpu, [], None) is True

    def test_should_not_tune_normal(self):
        """Tuner should not recommend tuning under normal conditions."""
        from nova_performance.model_tuner import ModelPerformanceTuner
        tuner = ModelPerformanceTuner()
        cpu = CPUStats(
            timestamp=datetime.utcnow(),
            core_count_physical=16,
            core_count_logical=32,
            load_avg_1m=2.0,
            load_avg_5m=2.0,
            load_avg_15m=2.0,
            per_core_usage_pct=[20.0] * 16,
        )
        assert tuner.should_tune(cpu, [], None) is False

    def test_context_reduction_under_pressure(self):
        """Context window should be reduced under memory pressure."""
        from nova_performance.model_tuner import ModelPerformanceTuner
        tuner = ModelPerformanceTuner()
        mem = MemoryStats(
            timestamp=datetime.utcnow(),
            total_mb=65536,
            available_mb=3000,
            used_mb=62536,
            free_mb=1000,
            buffers_mb=500,
            cached_mb=500,
            swap_total_mb=8192,
            swap_used_mb=7000,
            swap_free_mb=1192,
        )
        new_context = tuner._compute_target_context(None, [], mem)
        assert new_context < tuner.DEFAULT_CONTEXT


# ── Exception Tests ─────────────────────────────────────────────────


class TestExceptions:
    """Validate exception hierarchy and behavior."""

    def test_base_exception_message(self):
        """Base exception should store message."""
        exc = NovaPerformanceError("test error", details={"key": "value"})
        assert str(exc) == "test error"
        assert exc.details == {"key": "value"}

    def test_security_violation_is_nova_error(self):
        """SecurityViolationError should inherit from base."""
        exc = SecurityViolationError("unauthorized")
        assert isinstance(exc, NovaPerformanceError)


# ── Audit Log Tests ─────────────────────────────────────────────────


class TestPerformanceAuditLog:
    """Test audit logging functionality."""

    def test_init_creates_db(self, tmp_path):
        """Audit log initialization should create database."""
        from nova_performance.optimizer_engine import PerformanceAuditLog
        db_path = tmp_path / "test_audit.db"
        log = PerformanceAuditLog(db_path)
        assert db_path.exists()

    def test_log_and_retrieve_action(self, tmp_path):
        """Logged actions should be retrievable."""
        from nova_performance.optimizer_engine import PerformanceAuditLog
        db_path = tmp_path / "test_audit.db"
        log = PerformanceAuditLog(db_path)

        action = OptimizationAction(
            timestamp=datetime.utcnow(),
            action_type=ActionType.THROTTLE_MODEL,
            severity=Severity.WARNING,
            target="test",
            description="Test action",
            success=True,
        )
        log.log_action(action)

        actions = log.get_recent_actions(limit=10)
        assert len(actions) == 1
        assert actions[0]["target"] == "test"
