"""Memory pressure handler — detects and mitigates RAM exhaustion.

Monitors system memory usage and takes escalating actions when pressure
is detected: cache trimming, service notification, and as a last resort,
graceful degradation of non-essential services.

Security notes:
    - Never kills arbitrary processes
    - Only targets caches and buffers that can be safely reclaimed
    - All mitigations are reversible
    - Memory thresholds are hard-capped by configuration
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Final

from .config import perf_settings
from .exceptions import MemoryExhaustedError, OptimizationError
from .models import MemoryStats, OptimizationAction, Severity, ActionType

logger: Final = logging.getLogger("nova_performance.memory")

# Safe caches that can be dropped without data loss
_SAFE_DROP_CACHES: Final[tuple[int, ...]] = (
    1,   # Page cache
    2,   # Dentries and inodes
    3,   # Page cache, dentries and inodes
)


class MemoryPressureHandler:
    """Handles system memory pressure with escalating mitigation.

    The handler operates on a severity ladder:
        NORMAL    → No action
        WARNING   → Trim caches, notify nova-core
        CRITICAL  → Drop caches, reduce capture frequency
        EMERGENCY → Request model offloading, emergency throttling
    """

    def __init__(self) -> None:
        """Initialize the memory pressure handler."""
        self._last_trim_time: datetime | None = None
        self._trim_cooldown_sec = 30.0
        self._consecutive_critical = 0
        self._max_consecutive_critical = 5

    def assess_memory_pressure(self, stats: MemoryStats | None) -> Severity:
        """Assess memory pressure from current statistics.

        Args:
            stats: Current memory statistics.

        Returns:
            Severity level based on RAM and swap usage.
        """
        if stats is None:
            return Severity.NORMAL

        ram_pct = stats.usage_pct
        swap_pct = stats.swap_usage_pct
        free_mb = stats.free_mb + stats.buffers_mb + stats.cached_mb

        # Check for emergency conditions first
        if ram_pct >= perf_settings.ram_critical_pct and free_mb < perf_settings.ram_min_free_mb:
            self._consecutive_critical += 1
            if self._consecutive_critical >= self._max_consecutive_critical:
                return Severity.EMERGENCY
            return Severity.CRITICAL

        if ram_pct >= perf_settings.ram_critical_pct or swap_pct >= perf_settings.swap_warning_pct:
            self._consecutive_critical += 1
            return Severity.CRITICAL

        self._consecutive_critical = 0

        if ram_pct >= perf_settings.ram_warning_pct:
            return Severity.WARNING

        return Severity.NORMAL

    async def mitigate(
        self, stats: MemoryStats | None, severity: Severity
    ) -> list[OptimizationAction]:
        """Apply memory pressure mitigations based on severity.

        Args:
            stats: Current memory statistics.
            severity: Assessed severity level.

        Returns:
            List of mitigation actions taken.
        """
        actions: list[OptimizationAction] = []
        now = datetime.utcnow()

        if severity == Severity.NORMAL:
            return actions

        if severity in (Severity.WARNING, Severity.CRITICAL, Severity.EMERGENCY):
            # Action 1: Trim caches if cooldown has elapsed
            if self._can_trim(now):
                action = await self._trim_caches(aggressive=(severity != Severity.WARNING))
                actions.append(action)
                self._last_trim_time = now

        if severity in (Severity.CRITICAL, Severity.EMERGENCY):
            # Action 2: Request nova-core to reduce screen capture frequency
            action = await self._notify_capture_reduction()
            actions.append(action)

        if severity == Severity.EMERGENCY:
            # Action 3: Emergency — signal need for model offloading
            action = OptimizationAction(
                timestamp=now,
                action_type=ActionType.OFFLOAD_LAYERS,
                severity=Severity.EMERGENCY,
                target="all_models",
                description="Emergency: system RAM critically low, offloading models required",
                success=True,  # This is a signal, not a direct action
            )
            actions.append(action)
            logger.critical("MEMORY EMERGENCY: System RAM critically low")

        return actions

    def _can_trim(self, now: datetime) -> bool:
        """Check if enough time has passed since last cache trim."""
        if self._last_trim_time is None:
            return True
        elapsed = (now - self._last_trim_time).total_seconds()
        return elapsed >= self._trim_cooldown_sec

    async def _trim_caches(self, aggressive: bool = False) -> OptimizationAction:
        """Request Linux to drop caches via /proc/sys/vm/drop_caches.

        Args:
            aggressive: If True, drop all page cache and inodes.

        Returns:
            OptimizationAction record.
        """
        timestamp = datetime.utcnow()
        drop_level = 3 if aggressive else 1

        if perf_settings.dry_run:
            logger.info("[DRY-RUN] Would drop caches level %d", drop_level)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.CLEAR_CACHE,
                severity=Severity.CRITICAL if aggressive else Severity.WARNING,
                target="page_cache",
                description=f"Drop caches level {drop_level} (dry-run)",
                previous_value="cached",
                new_value=f"drop_{drop_level}",
                success=True,
            )

        try:
            # Write to drop_caches requires root; we attempt anyway since
            # systemd service may run with CAP_SYS_ADMIN
            path = Path("/proc/sys/vm/drop_caches")
            if not path.exists():
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.CLEAR_CACHE,
                    severity=Severity.WARNING,
                    target="page_cache",
                    description="drop_caches not available",
                    success=False,
                    error_message="/proc/sys/vm/drop_caches not accessible",
                )

            path.write_text(str(drop_level))
            logger.info("Dropped caches level %d", drop_level)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.CLEAR_CACHE,
                severity=Severity.CRITICAL if aggressive else Severity.WARNING,
                target="page_cache",
                description=f"Dropped caches level {drop_level}",
                previous_value="cached",
                new_value=f"drop_{drop_level}",
                success=True,
            )
        except PermissionError as exc:
            logger.warning("Cannot drop caches without privileges: %s", exc)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.CLEAR_CACHE,
                severity=Severity.WARNING,
                target="page_cache",
                description="Permission denied dropping caches",
                success=False,
                error_message=str(exc),
            )
        except Exception as exc:
            logger.error("Failed to drop caches: %s", exc)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.CLEAR_CACHE,
                severity=Severity.WARNING,
                target="page_cache",
                description="Failed to drop caches",
                success=False,
                error_message=str(exc),
            )

    async def _notify_capture_reduction(self) -> OptimizationAction:
        """Create an action record requesting reduced screen capture frequency.

        This is a signal action — the actual reduction is handled by
        nova-core responding to the performance service's API.

        Returns:
            OptimizationAction signaling the request.
        """
        return OptimizationAction(
            timestamp=datetime.utcnow(),
            action_type=ActionType.REDUCE_POLLING,
            severity=Severity.CRITICAL,
            target="nova-screen",
            description="Request screen capture frequency reduction due to memory pressure",
            success=True,
        )

    async def check_oom_risk(self, stats: MemoryStats | None) -> bool:
        """Check if the system is at risk of OOM killer activation.

        Args:
            stats: Current memory statistics.

        Returns:
            True if OOM risk is elevated.
        """
        if stats is None:
            return False
        # OOM risk is elevated when available memory is below 2x the min free
        return stats.available_mb < (perf_settings.ram_min_free_mb * 2)
