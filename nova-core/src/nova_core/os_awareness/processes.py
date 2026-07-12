"""Process and service monitoring for NOVA OS.

Tracks running processes, systemd service status, and NOVA-specific services.
Uses safe subprocess calls with command whitelisting. No direct process
manipulation is performed — this module is read-only for security.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Final

from .utils import safe_run

logger = logging.getLogger("nova_core.os_awareness.processes")

# NOVA-specific services we care about
_NOVA_SERVICES: Final[frozenset[str]] = frozenset({
    "nova-core",
    "nova-voice",
    "nova-screen",
    "nova-exec",
    "ollama",
})

# Maximum number of processes to report
_MAX_PROCESSES: Final[int] = 50


class ServiceState(Enum):
    """Systemd service state enumeration."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    FAILED = "failed"
    ACTIVATING = "activating"
    DEACTIVATING = "deactivating"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ServiceStatus:
    """Status of a systemd service.

    Attributes:
        name: Service name (e.g., "nova-core").
        state: Current service state.
        sub_state: Sub-state string from systemd (e.g., "running").
        enabled: Whether the service is enabled to start on boot.
        uptime_seconds: How long the service has been running.
        pid: Main process ID if running.
        memory_mb: Estimated memory usage in MiB.
    """

    name: str = ""
    state: ServiceState = ServiceState.UNKNOWN
    sub_state: str = ""
    enabled: bool = False
    uptime_seconds: int = 0
    pid: int = 0
    memory_mb: float = 0.0


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    """Information about a running process.

    Attributes:
        pid: Process ID.
        name: Process name.
        user: Username owning the process.
        cpu_percent: CPU utilization percentage.
        memory_mb: Resident memory in MiB.
        command: Full command line (truncated for safety).
    """

    pid: int = 0
    name: str = ""
    user: str = ""
    cpu_percent: float = 0.0
    memory_mb: float = 0.0
    command: str = ""


@dataclass(frozen=True, slots=True)
class ProcessSnapshot:
    """Aggregated process and service state.

    Attributes:
        total_processes: Total number of running processes.
        nova_services: List of NOVA service statuses.
        top_cpu_processes: Top processes by CPU usage.
        top_memory_processes: Top processes by memory usage.
        zombie_count: Number of zombie processes.
        timestamp_iso: ISO-8601 timestamp.
    """

    total_processes: int = 0
    nova_services: list[ServiceStatus] = field(default_factory=list)
    top_cpu_processes: list[ProcessInfo] = field(default_factory=list)
    top_memory_processes: list[ProcessInfo] = field(default_factory=list)
    zombie_count: int = 0
    timestamp_iso: str = ""


class ProcessMonitor:
    """Read-only process and service monitor.

    Provides visibility into system processes and NOVA service health without
    the ability to manipulate processes. All operations use safe subprocess calls.

    Example:
        monitor = ProcessMonitor()
        snapshot = await monitor.snapshot()
        for svc in snapshot.nova_services:
            print(f"{svc.name}: {svc.state.value}")
    """

    async def snapshot(self) -> ProcessSnapshot:
        """Capture a complete process and service snapshot.

        Returns:
            ProcessSnapshot with current process and service state.
        """
        from datetime import datetime, timezone

        timestamp = datetime.now(timezone.utc).isoformat()

        # Gather data concurrently
        services_task = asyncio.create_task(self._read_nova_services())
        processes_task = asyncio.create_task(self._read_processes())
        zombie_task = asyncio.create_task(self._count_zombies())

        nova_services, (top_cpu, top_mem, total), zombie_count = await asyncio.gather(
            services_task, processes_task, zombie_task
        )

        return ProcessSnapshot(
            total_processes=total,
            nova_services=nova_services,
            top_cpu_processes=top_cpu,
            top_memory_processes=top_mem,
            zombie_count=zombie_count,
            timestamp_iso=timestamp,
        )

    async def _read_nova_services(self) -> list[ServiceStatus]:
        """Read status of NOVA-related systemd services.

        Returns:
            List of ServiceStatus for each NOVA service.
        """
        services: list[ServiceStatus] = []

        for service_name in _NOVA_SERVICES:
            # Query service state
            state_result = await safe_run(
                ["systemctl", "show", f"{service_name}.service", "--property=ActiveState,SubState,MainPID"],
                timeout=5.0,
            )

            state = ServiceState.UNKNOWN
            sub_state = ""
            pid = 0

            if state_result.success:
                for line in state_result.stdout.splitlines():
                    if line.startswith("ActiveState="):
                        raw = line.split("=", 1)[1].strip().lower()
                        try:
                            state = ServiceState(raw)
                        except ValueError:
                            state = ServiceState.UNKNOWN
                    elif line.startswith("SubState="):
                        sub_state = line.split("=", 1)[1].strip()
                    elif line.startswith("MainPID="):
                        try:
                            pid = int(line.split("=", 1)[1].strip())
                        except ValueError:
                            pid = 0

            # Check if enabled
            enabled_result = await safe_run(
                ["systemctl", "is-enabled", f"{service_name}.service"],
                timeout=5.0,
            )
            enabled = enabled_result.success and "enabled" in enabled_result.stdout

            # Get uptime via PID if running
            uptime_seconds = 0
            if pid > 0:
                uptime_result = await safe_run(
                    ["ps", "-p", str(pid), "-o", "etime="],
                    timeout=5.0,
                )
                if uptime_result.success:
                    uptime_seconds = self._parse_ps_etime(uptime_result.stdout.strip())

            # Memory estimate via PID
            memory_mb = 0.0
            if pid > 0:
                mem_result = await safe_run(
                    ["ps", "-p", str(pid), "-o", "rss="],
                    timeout=5.0,
                )
                if mem_result.success:
                    try:
                        memory_mb = int(mem_result.stdout.strip()) / 1024
                    except ValueError:
                        memory_mb = 0.0

            services.append(
                ServiceStatus(
                    name=service_name,
                    state=state,
                    sub_state=sub_state,
                    enabled=enabled,
                    uptime_seconds=uptime_seconds,
                    pid=pid,
                    memory_mb=round(memory_mb, 1),
                )
            )

        return services

    async def _read_processes(self) -> tuple[list[ProcessInfo], list[ProcessInfo], int]:
        """Read process list sorted by CPU and memory.

        Returns:
            Tuple of (top_cpu_processes, top_memory_processes, total_process_count).
        """
        result = await safe_run(
            ["ps", "ax", "-o", "pid,comm,user,%cpu,rss,args", "--no-headers"],
            timeout=5.0,
        )

        if not result.success:
            logger.debug("ps command failed: %s", result.stderr)
            return [], [], 0

        processes: list[ProcessInfo] = []
        for line in result.stdout.strip().splitlines():
            parts = line.split(None, 5)
            if len(parts) < 6:
                continue
            try:
                pid = int(parts[0])
                name = parts[1]
                user = parts[2]
                cpu = float(parts[3])
                mem_kb = int(parts[4])
                command = parts[5]

                # Truncate command for safety
                if len(command) > 200:
                    command = command[:197] + "..."

                processes.append(
                    ProcessInfo(
                        pid=pid,
                        name=name,
                        user=user,
                        cpu_percent=round(cpu, 1),
                        memory_mb=round(mem_kb / 1024, 1),
                        command=command,
                    )
                )
            except (ValueError, IndexError) as exc:
                logger.debug("Failed to parse ps line: %s", exc)
                continue

        total = len(processes)
        top_cpu = sorted(processes, key=lambda p: p.cpu_percent, reverse=True)[:_MAX_PROCESSES]
        top_mem = sorted(processes, key=lambda p: p.memory_mb, reverse=True)[:_MAX_PROCESSES]

        return top_cpu, top_mem, total

    async def _count_zombies(self) -> int:
        """Count zombie processes.

        Returns:
            Number of zombie (Z state) processes.
        """
        result = await safe_run(["ps", "ax", "-o", "stat=", "--no-headers"], timeout=5.0)
        if not result.success:
            return 0

        count = 0
        for line in result.stdout.strip().splitlines():
            stat = line.strip()
            if stat.startswith("Z"):
                count += 1
        return count

    @staticmethod
    def _parse_ps_etime(etime: str) -> int:
        """Parse ps etime format into seconds.

        Handles formats like:
        - "MM:SS"
        - "HH:MM:SS"
        - "DD-HH:MM:SS"

        Args:
            etime: Elapsed time string from ps.

        Returns:
            Elapsed time in seconds.
        """
        etime = etime.strip()
        if not etime:
            return 0

        try:
            if "-" in etime:
                days_part, time_part = etime.split("-", 1)
                days = int(days_part)
            else:
                days = 0
                time_part = etime

            parts = time_part.split(":")
            if len(parts) == 2:
                minutes, seconds = int(parts[0]), int(parts[1])
                return days * 86400 + minutes * 60 + seconds
            elif len(parts) == 3:
                hours, minutes, seconds = int(parts[0]), int(parts[1]), int(parts[2])
                return days * 86400 + hours * 3600 + minutes * 60 + seconds
            else:
                return 0
        except (ValueError, IndexError) as exc:
            logger.debug("Failed to parse etime '%s': %s", etime, exc)
            return 0
