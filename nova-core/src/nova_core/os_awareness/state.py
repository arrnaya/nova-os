"""Aggregated system state for NOVA OS.

Combines resource, process, security, and hardware monitors into a single
SystemState object that can be queried by the context engine. Includes a
background refresh loop with configurable intervals and security-aware
data retention policies.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Final

from .hardware import HardwareMonitor, HardwareSnapshot
from .processes import ProcessMonitor, ProcessSnapshot
from .resources import ResourceMonitor, ResourceSnapshot
from .security import SecurityMonitor, SecuritySnapshot

logger = logging.getLogger("nova_core.os_awareness.state")

# Default refresh intervals (seconds)
_DEFAULT_RESOURCE_INTERVAL: Final[float] = 5.0
_DEFAULT_PROCESS_INTERVAL: Final[float] = 30.0
_DEFAULT_SECURITY_INTERVAL: Final[float] = 300.0
_DEFAULT_HARDWARE_INTERVAL: Final[float] = 15.0


@dataclass(frozen=True, slots=True)
class SystemStateSnapshot:
    """Complete system state snapshot.

    Attributes:
        resources: Resource utilization snapshot.
        processes: Process and service snapshot.
        security: Security posture snapshot.
        hardware: Hardware health snapshot.
        summary: Human-readable summary string for LLM consumption.
    """

    resources: ResourceSnapshot = field(default_factory=ResourceSnapshot)
    processes: ProcessSnapshot = field(default_factory=ProcessSnapshot)
    security: SecuritySnapshot = field(default_factory=SecuritySnapshot)
    hardware: HardwareSnapshot = field(default_factory=HardwareSnapshot)
    summary: str = ""


class SystemState:
    """Aggregated system state monitor with background refresh.

    Coordinates all OS awareness monitors and provides a unified snapshot
    interface. The background loop refreshes each monitor at its own cadence
    to balance freshness against system load.

    All monitors are read-only and use safe subprocess calls. No system
    modifications are performed.

    Example:
        state = SystemState()
        await state.start()
        # ... later ...
        snapshot = state.latest_snapshot
        print(snapshot.summary)
        await state.stop()
    """

    def __init__(
        self,
        resource_interval: float = _DEFAULT_RESOURCE_INTERVAL,
        process_interval: float = _DEFAULT_PROCESS_INTERVAL,
        security_interval: float = _DEFAULT_SECURITY_INTERVAL,
        hardware_interval: float = _DEFAULT_HARDWARE_INTERVAL,
    ) -> None:
        self._resource_monitor = ResourceMonitor()
        self._process_monitor = ProcessMonitor()
        self._security_monitor = SecurityMonitor()
        self._hardware_monitor = HardwareMonitor()

        self._resource_interval = max(1.0, resource_interval)
        self._process_interval = max(1.0, process_interval)
        self._security_interval = max(1.0, security_interval)
        self._hardware_interval = max(1.0, hardware_interval)

        self._latest: SystemStateSnapshot = SystemStateSnapshot()
        self._running = False
        self._tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()

    @property
    def latest_snapshot(self) -> SystemStateSnapshot:
        """Return the most recent system state snapshot.

        This property is safe to call from any thread or coroutine.
        The returned snapshot is immutable.

        Returns:
            The latest SystemStateSnapshot.
        """
        return self._latest

    async def start(self) -> None:
        """Start the background refresh loops.

        Idempotent — calling start() multiple times has no effect.
        """
        if self._running:
            return

        self._running = True
        logger.info("Starting OS awareness state monitor")

        self._tasks.add(
            asyncio.create_task(
                self._refresh_loop("resource", self._resource_monitor.snapshot, self._resource_interval),
                name="os-awareness-resource",
            )
        )
        self._tasks.add(
            asyncio.create_task(
                self._refresh_loop("process", self._process_monitor.snapshot, self._process_interval),
                name="os-awareness-process",
            )
        )
        self._tasks.add(
            asyncio.create_task(
                self._refresh_loop("security", self._security_monitor.snapshot, self._security_interval),
                name="os-awareness-security",
            )
        )
        self._tasks.add(
            asyncio.create_task(
                self._refresh_loop("hardware", self._hardware_monitor.snapshot, self._hardware_interval),
                name="os-awareness-hardware",
            )
        )

    async def stop(self) -> None:
        """Stop all background refresh loops.

        Idempotent — calling stop() multiple times has no effect.
        """
        if not self._running:
            return

        self._running = False
        logger.info("Stopping OS awareness state monitor")

        for task in self._tasks:
            task.cancel()

        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def refresh_now(self) -> SystemStateSnapshot:
        """Force an immediate refresh of all monitors.

        Returns:
            Fresh SystemStateSnapshot.
        """
        resources = await self._resource_monitor.snapshot()
        processes = await self._process_monitor.snapshot()
        security = await self._security_monitor.snapshot()
        hardware = await self._hardware_monitor.snapshot()

        snapshot = SystemStateSnapshot(
            resources=resources,
            processes=processes,
            security=security,
            hardware=hardware,
            summary=self._generate_summary(resources, processes, security, hardware),
        )

        async with self._lock:
            self._latest = snapshot

        return snapshot

    async def _refresh_loop(
        self,
        name: str,
        coro_factory: Callable[[], Awaitable[object]],
        interval: float,
    ) -> None:
        """Background loop that refreshes a single monitor.

        Args:
            name: Monitor name for logging.
            coro_factory: Async callable that returns a snapshot.
            interval: Refresh interval in seconds.
        """
        logger.debug("Starting %s refresh loop (interval=%.1fs)", name, interval)

        while self._running:
            try:
                snapshot = await coro_factory()
                async with self._lock:
                    current = self._latest
                    kwargs = {name: snapshot}
                    new_snapshot = SystemStateSnapshot(
                        resources=kwargs.get("resource", current.resources),
                        processes=kwargs.get("process", current.processes),
                        security=kwargs.get("security", current.security),
                        hardware=kwargs.get("hardware", current.hardware),
                    )
                    if name == "resource":
                        new_snapshot = SystemStateSnapshot(
                            resources=new_snapshot.resources,
                            processes=new_snapshot.processes,
                            security=new_snapshot.security,
                            hardware=new_snapshot.hardware,
                            summary=self._generate_summary(
                                new_snapshot.resources,
                                new_snapshot.processes,
                                new_snapshot.security,
                                new_snapshot.hardware,
                            ),
                        )
                    else:
                        new_snapshot = SystemStateSnapshot(
                            resources=new_snapshot.resources,
                            processes=new_snapshot.processes,
                            security=new_snapshot.security,
                            hardware=new_snapshot.hardware,
                            summary=current.summary,
                        )
                    self._latest = new_snapshot

            except asyncio.CancelledError:
                logger.debug("%s refresh loop cancelled", name)
                raise
            except Exception as exc:
                logger.error("%s refresh loop error: %s", name, exc)

            slept = 0.0
            while slept < interval and self._running:
                await asyncio.sleep(min(1.0, interval - slept))
                slept += 1.0

    @staticmethod
    def _generate_summary(
        resources: ResourceSnapshot,
        processes: ProcessSnapshot,
        security: SecuritySnapshot,
        hardware: HardwareSnapshot,
    ) -> str:
        """Generate a concise human-readable summary for LLM consumption.

        Args:
            resources: Current resource snapshot.
            processes: Current process snapshot.
            security: Current security snapshot.
            hardware: Current hardware snapshot.

        Returns:
            Summary string describing system state.
        """
        parts: list[str] = []

        cpu = resources.cpu
        mem = resources.memory
        parts.append(
            f"CPU: {cpu.percent}% load, "
            f"load avg: {cpu.load_average_1m:.2f}/{cpu.load_average_5m:.2f}/{cpu.load_average_15m:.2f}"
        )
        parts.append(
            f"Memory: {mem.used_mb}/{mem.total_mb} MiB used ({mem.percent}%)"
        )

        for gpu in resources.gpus:
            parts.append(
                f"GPU {gpu.index} ({gpu.name}): {gpu.utilization_percent}% util, "
                f"{gpu.memory_used_mb}/{gpu.memory_total_mb} MiB VRAM, "
                f"{gpu.temperature_c}C"
            )

        for disk in resources.disks:
            if disk.percent >= 90:
                parts.append(f"DISK WARNING: {disk.mount} is {disk.percent}% full")

        failed_services = [s.name for s in processes.nova_services if s.state.value == "failed"]
        if failed_services:
            parts.append(f"Failed services: {', '.join(failed_services)}")

        if security.firewall.state.value != "active":
            parts.append(f"SECURITY: Firewall is {security.firewall.state.value}")
        if security.failed_login_count > 0:
            parts.append(f"SECURITY: {security.failed_login_count} failed logins detected")
        if security.mac_state.value not in ("enforcing", "permissive"):
            parts.append(f"SECURITY: MAC ({security.mac_type}) is {security.mac_state.value}")
        if security.ssh_root_login:
            parts.append("SECURITY: SSH root login is enabled")

        if not hardware.overall_healthy:
            parts.append("HARDWARE: Thermal warning detected")
        if hardware.cpu.throttled:
            parts.append("HARDWARE: CPU thermal throttling active")

        return "\n".join(parts) if parts else "System state nominal."
