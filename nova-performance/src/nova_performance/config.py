"""Pydantic configuration for the NOVA Performance Optimizer."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PerformanceSettings(BaseSettings):
    """Performance optimizer configuration with security-hardened defaults.

    All thresholds are conservative to prevent system instability.
    Values can be overridden via environment variables prefixed with NOVA_PERF_.
    """

    model_config = SettingsConfigDict(
        env_prefix="NOVA_PERF_",
        env_file=".env",
        extra="ignore",
    )

    # ── Service settings ──────────────────────────────────────────────
    service_port: int = Field(default=8769, description="Performance service FastAPI port")
    poll_interval_sec: float = Field(default=2.0, ge=0.5, le=60.0, description="Resource polling interval")
    enable_optimizer: bool = Field(default=True, description="Enable automatic optimization")
    dry_run: bool = Field(default=False, description="Log actions without executing them")

    # ── GPU thresholds ────────────────────────────────────────────────
    gpu_vram_warning_mb: int = Field(default=14336, ge=1024, description="VRAM warning threshold (MB) — 14GB on 16GB card")
    gpu_vram_critical_mb: int = Field(default=15360, ge=1024, description="VRAM critical threshold (MB)")
    gpu_util_max_pct: int = Field(default=95, ge=50, le=100, description="Max GPU utilization before throttling")
    gpu_temp_warning_c: int = Field(default=78, ge=40, le=95, description="GPU temperature warning (°C)")
    gpu_temp_critical_c: int = Field(default=85, ge=50, le=100, description="GPU temperature critical (°C)")
    nvidia_smi_path: Path = Field(default=Path("/usr/bin/nvidia-smi"), description="Path to nvidia-smi executable")

    # ── CPU thresholds ────────────────────────────────────────────────
    cpu_load_warning_pct: int = Field(default=85, ge=50, le=100, description="CPU load warning threshold")
    cpu_load_critical_pct: int = Field(default=95, ge=60, le=100, description="CPU load critical threshold")
    cpu_temp_warning_c: int = Field(default=75, ge=40, le=95, description="CPU temperature warning (°C)")
    cpu_temp_critical_c: int = Field(default=85, ge=50, le=100, description="CPU temperature critical (°C)")
    reserved_cpu_cores: int = Field(default=2, ge=0, le=8, description="CPU cores reserved for OS baseline")

    # ── Memory thresholds ─────────────────────────────────────────────
    ram_warning_pct: int = Field(default=80, ge=50, le=100, description="RAM usage warning threshold")
    ram_critical_pct: int = Field(default=92, ge=60, le=100, description="RAM usage critical threshold")
    ram_min_free_mb: int = Field(default=4096, ge=512, description="Minimum free RAM to maintain (MB)")
    swap_warning_pct: int = Field(default=50, ge=0, le=100, description="Swap usage warning threshold")

    # ── Model offloading ──────────────────────────────────────────────
    model_offload_threshold_mb: int = Field(
        default=1024, ge=0, description="Free VRAM target before offloading model layers to CPU"
    )
    preferred_gpu_layers: int = Field(
        default=-1, ge=-1, description="Preferred GPU layers for Ollama (-1 = auto)"
    )

    # ── Cache management ──────────────────────────────────────────────
    vector_cache_max_mb: int = Field(default=2048, ge=256, description="Max vector store cache size (MB)")
    screenshot_buffer_max_mb: int = Field(default=512, ge=64, description="Max screenshot buffer size (MB)")
    interaction_history_max: int = Field(default=10000, ge=1000, description="Max interaction history entries")
    cache_trim_interval_sec: int = Field(default=300, ge=60, description="Cache trim interval")

    # ── Service guardian ──────────────────────────────────────────────
    service_health_check_interval_sec: int = Field(default=30, ge=5, description="Health check interval")
    service_restart_max_attempts: int = Field(default=3, ge=1, le=10, description="Max restart attempts per window")
    service_restart_window_sec: int = Field(default=300, ge=60, description="Restart tracking window")
    nova_services: list[str] = Field(
        default_factory=lambda: [
            "nova-core.service",
            "nova-voice.service",
            "nova-screen.service",
            "nova-exec.service",
        ],
        description="Systemd service names to monitor",
    )

    # ── Audit & logging ───────────────────────────────────────────────
    audit_log_path: Path = Field(default=Path.home() / ".nova" / "perf_audit.db", description="Performance audit DB path")
    log_level: str = Field(default="INFO", description="Logging level")
    metrics_retention_hours: int = Field(default=72, ge=1, description="Metrics retention period")

    @field_validator("nvidia_smi_path", mode="before")
    @classmethod
    def _resolve_nvidia_smi(cls, value: str | Path) -> Path:
        """Ensure nvidia-smi path is absolute and validated."""
        path = Path(value)
        if not path.is_absolute():
            # Try to resolve from PATH if relative
            for prefix in ("/usr/bin", "/usr/local/bin", "/bin"):
                candidate = Path(prefix) / path.name
                if candidate.exists():
                    return candidate
        return path

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        """Restrict log level to known values."""
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {allowed}, got {value}")
        return upper


# Global singleton — imported by all submodules
perf_settings: Final = PerformanceSettings()
