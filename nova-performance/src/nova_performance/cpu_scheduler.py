"""CPU scheduler — manages process affinity, priorities, and core allocation.

Provides safe, non-privileged process scheduling adjustments for NOVA OS
services. Uses taskset and nice within user bounds only. Never escalates
privileges or modifies protected system processes.

Security notes:
    - Only adjusts NOVA-owned processes (identified by command line)
    - Priority adjustments are bounded: nice values 0-10 only
    - CPU affinity is constrained to non-reserved cores
    - All actions are logged and reversible
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Final

from .config import perf_settings
from .exceptions import OptimizationError, SecurityViolationError
from .models import CPUStats, OptimizationAction, ProcessInfo, Severity, ActionType

logger: Final = logging.getLogger("nova_performance.cpu")

# Commands that this module may execute
_ALLOWLISTED_COMMANDS: Final[frozenset[str]] = frozenset({
    "/usr/bin/taskset",
    "/bin/taskset",
    "/usr/bin/renice",
    "/bin/renice",
    "/usr/bin/nice",
    "/bin/nice",
})

# NOVA service process name fragments for identification
_NOVA_PROCESS_PATTERNS: Final[tuple[str, ...]] = (
    "nova-core",
    "nova_voice",
    "nova_screen",
    "nova_exec",
    "nova-shell",
    "ollama",
    "python",  # May match too broadly — verified with cmdline below
)

# Maximum nice value we will ever set (lower priority = higher number)
_MAX_NICE_VALUE: Final[int] = 10


class CPUScheduler:
    """Manages CPU scheduling for NOVA services.

    Monitors CPU load and adjusts process priorities and affinities
    to ensure the AI runtime maintains responsive inference while
    preventing system starvation.
    """

    def __init__(self, reserved_cores: int | None = None) -> None:
        """Initialize the CPU scheduler.

        Args:
            reserved_cores: Number of CPU cores to reserve for OS baseline.
                Defaults to perf_settings.reserved_cpu_cores.
        """
        self.reserved_cores = reserved_cores or perf_settings.reserved_cpu_cores
        self._total_cores = os.cpu_count() or 1
        self._nova_cores = max(1, self._total_cores - self.reserved_cores)
        self._affinity_mask = self._build_affinity_mask()
        self._adjustment_history: list[OptimizationAction] = []

    def _build_affinity_mask(self) -> str:
        """Build a taskset-compatible CPU mask for NOVA services.

        Returns:
            Hex string representing the CPU affinity mask.
        """
        # Use the highest-numbered cores for NOVA (typically physical cores)
        mask = 0
        for i in range(self.reserved_cores, self._total_cores):
            mask |= 1 << i
        return hex(mask)

    def assess_cpu_pressure(self, stats: CPUStats | None) -> Severity:
        """Assess CPU load pressure.

        Args:
            stats: Current CPU statistics.

        Returns:
            Severity level based on load and temperature.
        """
        if stats is None:
            return Severity.NORMAL

        usage = stats.overall_usage_pct
        if usage >= perf_settings.cpu_load_critical_pct:
            return Severity.CRITICAL
        if usage >= perf_settings.cpu_load_warning_pct:
            return Severity.WARNING
        if stats.temperature_c and stats.temperature_c >= perf_settings.cpu_temp_critical_c:
            return Severity.CRITICAL
        if stats.temperature_c and stats.temperature_c >= perf_settings.cpu_temp_warning_c:
            return Severity.WARNING
        return Severity.NORMAL

    async def optimize_process_scheduling(
        self, processes: list[ProcessInfo], stats: CPUStats | None
    ) -> list[OptimizationAction]:
        """Apply scheduling optimizations to NOVA processes.

        Args:
            processes: List of current processes.
            stats: Current CPU statistics.

        Returns:
            List of actions taken.
        """
        actions: list[OptimizationAction] = []
        severity = self.assess_cpu_pressure(stats)

        if severity == Severity.NORMAL:
            return actions

        nova_procs = self._identify_nova_processes(processes)

        for proc in nova_procs:
            if severity == Severity.CRITICAL:
                # Reduce priority of non-critical NOVA services
                if proc.name not in ("nova-core", "ollama"):
                    action = await self._renice_process(proc.pid, 10)
                    actions.append(action)
            elif severity == Severity.WARNING:
                # Ensure NOVA services are on appropriate cores
                action = await self._set_affinity(proc.pid)
                if action:
                    actions.append(action)

        self._adjustment_history.extend(actions)
        return actions

    def _identify_nova_processes(self, processes: list[ProcessInfo]) -> list[ProcessInfo]:
        """Filter process list to only NOVA-related processes.

        Uses command-line pattern matching to avoid false positives
        from unrelated Python processes.
        """
        nova_procs: list[ProcessInfo] = []
        for proc in processes:
            cmdline_lower = proc.cmdline.lower()
            # Must match a NOVA pattern AND contain nova-specific terms
            if any(pattern in proc.name.lower() for pattern in _NOVA_PROCESS_PATTERNS):
                if any(term in cmdline_lower for term in ("nova", "ollama")):
                    nova_procs.append(proc)
        return nova_procs

    async def _renice_process(self, pid: int, nice_value: int) -> OptimizationAction:
        """Adjust process nice value (priority) safely.

        Args:
            pid: Process ID to adjust.
            nice_value: New nice value (higher = lower priority).

        Returns:
            OptimizationAction record.
        """
        from datetime import datetime

        timestamp = datetime.utcnow()
        nice_value = min(nice_value, _MAX_NICE_VALUE)

        if perf_settings.dry_run:
            logger.info("[DRY-RUN] Would renice pid=%d to %d", pid, nice_value)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.ADJUST_PRIORITY,
                severity=Severity.WARNING,
                target=f"pid:{pid}",
                description=f"Renice process {pid} to {nice_value} (dry-run)",
                new_value=str(nice_value),
                success=True,
            )

        # Determine correct renice path
        renice_path = "/usr/bin/renice"
        if not Path(renice_path).exists():
            renice_path = "/bin/renice"
        if renice_path not in _ALLOWLISTED_COMMANDS:
            raise SecurityViolationError(f"renice not in allow-list: {renice_path}")

        try:
            proc = await asyncio.create_subprocess_exec(
                renice_path,
                str(nice_value),
                "-p",
                str(pid),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)

            if proc.returncode == 0:
                logger.info("Reniced pid=%d to %d", pid, nice_value)
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.ADJUST_PRIORITY,
                    severity=Severity.WARNING,
                    target=f"pid:{pid}",
                    description=f"Reniced process {pid} to {nice_value}",
                    new_value=str(nice_value),
                    success=True,
                )
            else:
                err = stderr.decode("utf-8", errors="replace").strip()
                logger.warning("Renice failed for pid=%d: %s", pid, err)
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.ADJUST_PRIORITY,
                    severity=Severity.WARNING,
                    target=f"pid:{pid}",
                    description=f"Failed to renice process {pid}",
                    new_value=str(nice_value),
                    success=False,
                    error_message=err,
                )
        except Exception as exc:
            logger.error("Renice exception for pid=%d: %s", pid, exc)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.ADJUST_PRIORITY,
                severity=Severity.WARNING,
                target=f"pid:{pid}",
                description=f"Exception renicing process {pid}",
                success=False,
                error_message=str(exc),
            )

    async def _set_affinity(self, pid: int) -> OptimizationAction | None:
        """Set CPU affinity for a process to non-reserved cores.

        Args:
            pid: Process ID to configure.

        Returns:
            OptimizationAction if an action was taken, None if skipped.
        """
        from datetime import datetime

        timestamp = datetime.utcnow()

        if self._total_cores <= self.reserved_cores:
            return None  # Nothing to optimize

        if perf_settings.dry_run:
            logger.info("[DRY-RUN] Would set affinity pid=%d mask=%s", pid, self._affinity_mask)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.ADJUST_PRIORITY,
                severity=Severity.NORMAL,
                target=f"pid:{pid}",
                description=f"Set CPU affinity for {pid} to {self._affinity_mask} (dry-run)",
                new_value=self._affinity_mask,
                success=True,
            )

        taskset_path = "/usr/bin/taskset"
        if not Path(taskset_path).exists():
            taskset_path = "/bin/taskset"
        if taskset_path not in _ALLOWLISTED_COMMANDS:
            raise SecurityViolationError(f"taskset not in allow-list: {taskset_path}")

        try:
            proc = await asyncio.create_subprocess_exec(
                taskset_path,
                "-p",
                self._affinity_mask,
                str(pid),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)

            if proc.returncode == 0:
                logger.info("Set affinity pid=%d mask=%s", pid, self._affinity_mask)
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.ADJUST_PRIORITY,
                    severity=Severity.NORMAL,
                    target=f"pid:{pid}",
                    description=f"Set CPU affinity for {pid} to {self._affinity_mask}",
                    new_value=self._affinity_mask,
                    success=True,
                )
            else:
                err = stderr.decode("utf-8", errors="replace").strip()
                logger.warning("Taskset failed for pid=%d: %s", pid, err)
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.ADJUST_PRIORITY,
                    severity=Severity.NORMAL,
                    target=f"pid:{pid}",
                    description=f"Failed to set affinity for {pid}",
                    success=False,
                    error_message=err,
                )
        except Exception as exc:
            logger.error("Taskset exception for pid=%d: %s", pid, exc)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.ADJUST_PRIORITY,
                severity=Severity.NORMAL,
                target=f"pid:{pid}",
                description=f"Exception setting affinity for {pid}",
                success=False,
                error_message=str(exc),
            )

    async def reset_priorities(self, processes: list[ProcessInfo]) -> list[OptimizationAction]:
        """Reset nice values to 0 for all NOVA processes.

        Args:
            processes: Current process list.

        Returns:
            List of reset actions taken.
        """
        actions: list[OptimizationAction] = []
        for proc in self._identify_nova_processes(processes):
            action = await self._renice_process(proc.pid, 0)
            actions.append(action)
        return actions
