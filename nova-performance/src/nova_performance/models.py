"""Shared data models and type definitions for the performance optimizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, auto
from typing import Any


class Severity(Enum):
    """Alert severity levels ordered by urgency."""

    NORMAL = auto()
    WARNING = auto()
    CRITICAL = auto()
    EMERGENCY = auto()


class ActionType(Enum):
    """Types of optimization actions that can be taken."""

    THROTTLE_MODEL = auto()
    OFFLOAD_LAYERS = auto()
    KILL_PROCESS = auto()
    RESTART_SERVICE = auto()
    CLEAR_CACHE = auto()
    REDUCE_POLLING = auto()
    INCREASE_RESERVED = auto()
    ADJUST_PRIORITY = auto()
    EMERGENCY_THROTTLE = auto()


@dataclass(frozen=True)
class GPUStats:
    """Immutable snapshot of GPU metrics."""

    timestamp: datetime
    gpu_index: int
    name: str
    temperature_c: float
    utilization_gpu_pct: float
    utilization_memory_pct: float
    vram_total_mb: int
    vram_used_mb: int
    vram_free_mb: int
    power_draw_w: float
    power_limit_w: float
    fan_speed_pct: float | None = None
    clocks_sm_mhz: int | None = None
    clocks_memory_mhz: int | None = None
    pstate: str | None = None

    @property
    def vram_usage_pct(self) -> float:
        """Calculate VRAM usage percentage."""
        if self.vram_total_mb == 0:
            return 0.0
        return (self.vram_used_mb / self.vram_total_mb) * 100.0


@dataclass(frozen=True)
class CPUStats:
    """Immutable snapshot of CPU metrics."""

    timestamp: datetime
    core_count_physical: int
    core_count_logical: int
    load_avg_1m: float
    load_avg_5m: float
    load_avg_15m: float
    per_core_usage_pct: list[float]
    temperature_c: float | None = None
    frequency_mhz: float | None = None
    context_switches: int | None = None
    interrupts: int | None = None

    @property
    def overall_usage_pct(self) -> float:
        """Average CPU usage across all cores."""
        if not self.per_core_usage_pct:
            return 0.0
        return sum(self.per_core_usage_pct) / len(self.per_core_usage_pct)


@dataclass(frozen=True)
class MemoryStats:
    """Immutable snapshot of system memory metrics."""

    timestamp: datetime
    total_mb: int
    available_mb: int
    used_mb: int
    free_mb: int
    buffers_mb: int
    cached_mb: int
    swap_total_mb: int
    swap_used_mb: int
    swap_free_mb: int
    swap_in_rate_mbps: float | None = None
    swap_out_rate_mbps: float | None = None

    @property
    def usage_pct(self) -> float:
        """Calculate RAM usage percentage (excluding caches/buffers)."""
        if self.total_mb == 0:
            return 0.0
        return ((self.total_mb - self.available_mb) / self.total_mb) * 100.0

    @property
    def swap_usage_pct(self) -> float:
        """Calculate swap usage percentage."""
        if self.swap_total_mb == 0:
            return 0.0
        return (self.swap_used_mb / self.swap_total_mb) * 100.0


@dataclass(frozen=True)
class ProcessInfo:
    """Information about a running process."""

    pid: int
    name: str
    cmdline: str
    cpu_percent: float
    memory_percent: float
    memory_rss_mb: int
    num_threads: int
    status: str
    create_time: datetime | None = None
    gpu_memory_mb: int | None = None
    gpu_utilization_pct: float | None = None


@dataclass(frozen=True)
class ServiceStatus:
    """Health status of a NOVA systemd service."""

    name: str
    is_active: bool
    is_enabled: bool
    state: str
    uptime_sec: int | None
    restart_count: int
    last_exit_code: int | None
    memory_usage_mb: int | None
    cpu_usage_pct: float | None


@dataclass(frozen=True)
class OptimizationAction:
    """Record of an optimization action taken by the engine."""

    timestamp: datetime
    action_type: ActionType
    severity: Severity
    target: str
    description: str
    previous_value: str | None = None
    new_value: str | None = None
    success: bool = False
    error_message: str | None = None


@dataclass(frozen=True)
class PerformanceSnapshot:
    """Complete system performance snapshot."""

    timestamp: datetime = field(default_factory=datetime.utcnow)
    gpu: list[GPUStats] = field(default_factory=list)
    cpu: CPUStats | None = None
    memory: MemoryStats | None = None
    top_processes: list[ProcessInfo] = field(default_factory=list)
    services: list[ServiceStatus] = field(default_factory=list)
    overall_severity: Severity = Severity.NORMAL


@dataclass(frozen=True)
class ThermalReading:
    """Temperature reading from a hardware sensor."""

    timestamp: datetime
    sensor_label: str
    temperature_c: float
    critical_threshold_c: float | None = None
    high_threshold_c: float | None = None

    @property
    def severity(self) -> Severity:
        """Determine severity based on thresholds."""
        if self.critical_threshold_c and self.temperature_c >= self.critical_threshold_c:
            return Severity.CRITICAL
        if self.high_threshold_c and self.temperature_c >= self.high_threshold_c:
            return Severity.WARNING
        return Severity.NORMAL


@dataclass(frozen=True)
class ModelAllocation:
    """GPU/CPU allocation strategy for an AI model."""

    model_name: str
    gpu_layers: int
    main_gpu: int
    tensor_split: list[float] | None = None
    numa: bool = False
    estimated_vram_mb: int = 0
    estimated_cpu_ram_mb: int = 0
    inference_latency_ms: float | None = None
