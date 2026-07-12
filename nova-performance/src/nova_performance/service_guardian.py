"""Service guardian — monitors NOVA service health and manages recovery.

Tracks the health of all NOVA systemd services, detects failures, and
coordinates restart with rate limiting to prevent restart loops.

Security notes:
    - Only interacts with user-level systemd (systemctl --user)
    - Restart rate is strictly limited
    - Never modifies service definitions
    - Only targets explicitly configured service names
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from .config import perf_settings
from .exceptions import OptimizationError, ResourceAccessError, ServiceNotFoundError
from .models import OptimizationAction, ServiceStatus, Severity, ActionType

logger: Final = logging.getLogger("nova_performance.guardian")

_ALLOWLISTED_SYSTEMCTL: Final[frozenset[str]] = frozenset({
    "/usr/bin/systemctl",
    "/bin/systemctl",
})


class ServiceGuardian:
    """Monitors and manages NOVA service health.

    Periodically checks configured systemd services and records their
    status. Applies rate-limited restarts for failed services.
    """

    def __init__(self) -> None:
        """Initialize the service guardian."""
        self._services = perf_settings.nova_services
        self._restart_history: dict[str, deque[datetime]] = defaultdict(
            lambda: deque(maxlen=perf_settings.service_restart_max_attempts)
        )
        self._last_status: dict[str, ServiceStatus] = {}

    # ── Health Checks ─────────────────────────────────────────────────

    async def check_all_services(self) -> list[ServiceStatus]:
        """Check the health of all configured NOVA services.

        Returns:
            List of ServiceStatus for each configured service.
        """
        results = await asyncio.gather(
            *(self._check_service(name) for name in self._services),
            return_exceptions=True,
        )
        statuses: list[ServiceStatus] = []
        for name, result in zip(self._services, results):
            if isinstance(result, Exception):
                logger.error("Health check failed for %s: %s", name, result)
                statuses.append(
                    ServiceStatus(
                        name=name,
                        is_active=False,
                        is_enabled=False,
                        state="unknown",
                        uptime_sec=None,
                        restart_count=0,
                        last_exit_code=None,
                        memory_usage_mb=None,
                        cpu_usage_pct=None,
                    )
                )
            else:
                statuses.append(result)
                self._last_status[name] = result
        return statuses

    async def _check_service(self, name: str) -> ServiceStatus:
        """Check the status of a single systemd service.

        Args:
            name: Systemd service name (e.g., "nova-core.service").

        Returns:
            ServiceStatus with current state information.
        """
        systemctl = self._resolve_systemctl()

        # Check active state
        active_proc = await asyncio.create_subprocess_exec(
            systemctl,
            "--user",
            "is-active",
            name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        active_stdout, _ = await asyncio.wait_for(active_proc.communicate(), timeout=5.0)
        active_str = active_stdout.decode("utf-8", errors="replace").strip()
        is_active = active_str == "active"

        # Check enabled state
        enabled_proc = await asyncio.create_subprocess_exec(
            systemctl,
            "--user",
            "is-enabled",
            name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        enabled_stdout, _ = await asyncio.wait_for(enabled_proc.communicate(), timeout=5.0)
        enabled_str = enabled_stdout.decode("utf-8", errors="replace").strip()
        is_enabled = enabled_str in ("enabled", "static")

        # Get detailed status for uptime and memory
        show_proc = await asyncio.create_subprocess_exec(
            systemctl,
            "--user",
            "show",
            name,
            "--property=ActiveState,SubState,ActiveEnterTimestampMonotonic,MemoryCurrent,CPUUsageNSec,NRestarts,ExecMainStatus",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        show_stdout, _ = await asyncio.wait_for(show_proc.communicate(), timeout=5.0)
        show_text = show_stdout.decode("utf-8", errors="replace")

        props: dict[str, str] = {}
        for line in show_text.strip().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                props[key] = value

        # Parse uptime from monotonic timestamp (microseconds since boot)
        uptime_sec: int | None = None
        if "ActiveEnterTimestampMonotonic" in props:
            try:
                enter_usec = int(props["ActiveEnterTimestampMonotonic"])
                if enter_usec > 0:
                    uptime_sec = int(enter_usec / 1_000_000)
            except ValueError:
                pass

        memory_mb: int | None = None
        if "MemoryCurrent" in props:
            try:
                mem_bytes = int(props["MemoryCurrent"])
                if mem_bytes > 0:
                    memory_mb = mem_bytes // (1024 * 1024)
            except ValueError:
                pass

        cpu_pct: float | None = None
        if "CPUUsageNSec" in props:
            try:
                cpu_nsec = int(props["CPUUsageNSec"])
                if uptime_sec and uptime_sec > 0:
                    # Rough approximation: CPU-seconds / wall-seconds across all cores
                    cpu_sec = cpu_nsec / 1_000_000_000
                    cpu_pct = min(100.0, (cpu_sec / uptime_sec) * 100)
            except ValueError:
                pass

        restarts = 0
        if "NRestarts" in props:
            try:
                restarts = int(props["NRestarts"])
            except ValueError:
                pass

        exit_code: int | None = None
        if "ExecMainStatus" in props:
            try:
                code = int(props["ExecMainStatus"])
                if code >= 0:
                    exit_code = code
            except ValueError:
                pass

        return ServiceStatus(
            name=name,
            is_active=is_active,
            is_enabled=is_enabled,
            state=props.get("SubState", active_str),
            uptime_sec=uptime_sec,
            restart_count=restarts,
            last_exit_code=exit_code,
            memory_usage_mb=memory_mb,
            cpu_usage_pct=cpu_pct,
        )

    # ── Recovery Actions ──────────────────────────────────────────────

    async def restart_service(self, name: str) -> OptimizationAction:
        """Restart a systemd service with rate limiting.

        Args:
            name: Service name to restart.

        Returns:
            OptimizationAction record.

        Raises:
            ServiceNotFoundError: If the service is not in the configured list.
            OptimizationError: If restart is rate-limited.
        """
        timestamp = datetime.utcnow()

        if name not in self._services:
            raise ServiceNotFoundError(
                f"Service {name} not in monitored list",
                details={"allowed": self._services},
            )

        # Rate limit check
        if not self._can_restart(name, timestamp):
            window = perf_settings.service_restart_window_sec
            raise OptimizationError(
                f"Restart rate limit exceeded for {name}",
                details={"max_attempts": perf_settings.service_restart_max_attempts, "window_sec": window},
            )

        if perf_settings.dry_run:
            logger.info("[DRY-RUN] Would restart service: %s", name)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.RESTART_SERVICE,
                severity=Severity.CRITICAL,
                target=name,
                description=f"Restart service {name} (dry-run)",
                success=True,
            )

        systemctl = self._resolve_systemctl()
        try:
            proc = await asyncio.create_subprocess_exec(
                systemctl,
                "--user",
                "restart",
                name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)

            if proc.returncode == 0:
                self._restart_history[name].append(timestamp)
                logger.info("Restarted service: %s", name)
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.RESTART_SERVICE,
                    severity=Severity.CRITICAL,
                    target=name,
                    description=f"Restarted service {name}",
                    success=True,
                )
            else:
                err = stderr.decode("utf-8", errors="replace").strip()
                logger.error("Failed to restart %s: %s", name, err)
                return OptimizationAction(
                    timestamp=timestamp,
                    action_type=ActionType.RESTART_SERVICE,
                    severity=Severity.CRITICAL,
                    target=name,
                    description=f"Failed to restart {name}",
                    success=False,
                    error_message=err,
                )
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.RESTART_SERVICE,
                severity=Severity.CRITICAL,
                target=name,
                description=f"Restart timeout for {name}",
                success=False,
                error_message="systemctl restart timed out",
            )
        except Exception as exc:
            logger.error("Exception restarting %s: %s", name, exc)
            return OptimizationAction(
                timestamp=timestamp,
                action_type=ActionType.RESTART_SERVICE,
                severity=Severity.CRITICAL,
                target=name,
                description=f"Exception restarting {name}",
                success=False,
                error_message=str(exc),
            )

    def _can_restart(self, name: str, now: datetime) -> bool:
        """Check if a service restart is within rate limits.

        Args:
            name: Service name.
            now: Current timestamp.

        Returns:
            True if restart is allowed.
        """
        history = self._restart_history[name]
        if len(history) < perf_settings.service_restart_max_attempts:
            return True

        # Check if the oldest restart is outside the window
        window_start = now - timedelta(seconds=perf_settings.service_restart_window_sec)
        return history[0] < window_start

    # ── Utilities ─────────────────────────────────────────────────────

    def _resolve_systemctl(self) -> str:
        """Resolve the systemctl binary path with security validation.

        Returns:
            Absolute path to systemctl.

        Raises:
            ResourceAccessError: If systemctl cannot be found.
            SecurityViolationError: If the resolved path is not allow-listed.
        """
        for path in _ALLOWLISTED_SYSTEMCTL:
            if Path(path).exists():
                return path
        raise ResourceAccessError("systemctl not found in allow-listed paths")
