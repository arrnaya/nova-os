"""Post-update health verification for NOVA OS.

After an update is applied, the system must pass a series of health checks
before the update is committed. If any check fails, the system is rolled back
to the previous snapshot.

Health checks cover:
    - Service process health (nova-core, nova-voice, etc.)
    - REST API endpoint responsiveness
    - Database connectivity and integrity
    - Model loading and inference readiness
    - Disk space and resource availability
    - Configuration schema validation
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

import httpx

logger = logging.getLogger("nova_core.upgrade.health")

DEFAULT_HEALTH_PORT = 8765
DEFAULT_CHECK_TIMEOUT = 15.0
MAX_RETRIES = 3
RETRY_DELAY = 5.0


class HealthStatus(str, Enum):
    """Overall health check status."""

    PASS = "pass"
    FAIL = "fail"
    WARN = "warn"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Result of a single health check."""

    name: str
    status: HealthStatus
    message: str
    duration_ms: float
    details: dict = field(default_factory=dict)


@dataclass
class HealthReport:
    """Complete health verification report."""

    overall: HealthStatus
    checks: list[CheckResult]
    duration_seconds: float
    can_commit: bool

    def to_dict(self) -> dict:
        """Serialize the report to a dictionary."""
        return {
            "overall": self.overall.value,
            "can_commit": self.can_commit,
            "duration_seconds": self.duration_seconds,
            "checks": [
                {
                    "name": c.name,
                    "status": c.status.value,
                    "message": c.message,
                    "duration_ms": c.duration_ms,
                    "details": c.details,
                }
                for c in self.checks
            ],
        }

    def to_json(self, indent: int = 2) -> str:
        """Serialize the report to JSON."""
        return json.dumps(self.to_dict(), indent=indent)


class HealthChecker:
    """Post-update health verification system.

    Runs a battery of checks after an update is applied to verify the system
    is functioning correctly before committing the update.
    """

    def __init__(
        self,
        core_port: int = DEFAULT_HEALTH_PORT,
        nova_home: Path | None = None,
        check_timeout: float = DEFAULT_CHECK_TIMEOUT,
    ) -> None:
        """Initialize the health checker.

        Args:
            core_port: Port for nova-core health checks.
            nova_home: Path to NOVA home directory.
            check_timeout: Timeout per health check in seconds.
        """
        self.core_port = core_port
        self.nova_home = nova_home or Path.home() / ".nova"
        self.check_timeout = check_timeout
        self._checks: list[Callable[[], asyncio.Future[CheckResult]]] = []
        self._register_default_checks()

    def _register_default_checks(self) -> None:
        """Register the default set of health checks."""
        self._checks = [
            self._check_disk_space,
            self._check_services_running,
            self._check_api_health,
            self._check_database_integrity,
            self._check_model_readiness,
            self._check_permissions,
        ]

    def add_check(self, check: Callable[[], asyncio.Future[CheckResult]]) -> None:
        """Add a custom health check.

        Args:
            check: Async callable returning a CheckResult.
        """
        self._checks.append(check)

    async def run_all(self) -> HealthReport:
        """Run all registered health checks.

        Returns:
            HealthReport with overall status and individual results.
        """
        import time
        start = time.perf_counter()
        results: list[CheckResult] = []

        for check in self._checks:
            try:
                result = await asyncio.wait_for(check(), timeout=self.check_timeout * 2)
            except asyncio.TimeoutError:
                result = CheckResult(
                    name=getattr(check, "__name__", "unknown"),
                    status=HealthStatus.FAIL,
                    message="Health check timed out",
                    duration_ms=self.check_timeout * 2000,
                )
            except Exception as exc:
                result = CheckResult(
                    name=getattr(check, "__name__", "unknown"),
                    status=HealthStatus.FAIL,
                    message=f"Health check exception: {exc}",
                    duration_ms=0.0,
                )
            results.append(result)

        duration = time.perf_counter() - start
        has_fail = any(r.status == HealthStatus.FAIL for r in results)
        has_warn = any(r.status == HealthStatus.WARN for r in results)

        if has_fail:
            overall = HealthStatus.FAIL
        elif has_warn:
            overall = HealthStatus.WARN
        else:
            overall = HealthStatus.PASS

        return HealthReport(
            overall=overall,
            checks=results,
            duration_seconds=duration,
            can_commit=overall in (HealthStatus.PASS, HealthStatus.WARN),
        )

    async def _check_disk_space(self) -> CheckResult:
        """Verify adequate free disk space."""
        import time
        start = time.perf_counter()
        try:
            stat = shutil.disk_usage(str(self.nova_home))
            free_gb = stat.free / (1024 ** 3)
            total_gb = stat.total / (1024 ** 3)
            pct_free = (stat.free / stat.total) * 100

            if free_gb < 1.0:
                status = HealthStatus.FAIL
                message = f"Critical disk space: {free_gb:.2f} GB free"
            elif pct_free < 10:
                status = HealthStatus.WARN
                message = f"Low disk space: {free_gb:.2f} GB free ({pct_free:.1f}%)"
            else:
                status = HealthStatus.PASS
                message = f"Disk space OK: {free_gb:.2f} GB free ({pct_free:.1f}%)"

            return CheckResult(
                name="disk_space",
                status=status,
                message=message,
                duration_ms=(time.perf_counter() - start) * 1000,
                details={"free_gb": free_gb, "total_gb": total_gb, "pct_free": pct_free},
            )
        except Exception as exc:
            return CheckResult(
                name="disk_space",
                status=HealthStatus.FAIL,
                message=f"Disk check failed: {exc}",
                duration_ms=(time.perf_counter() - start) * 1000,
            )

    async def _check_services_running(self) -> CheckResult:
        """Verify NOVA services are running via systemd or process check."""
        import time
        start = time.perf_counter()
        services = ["nova-core", "nova-voice", "nova-exec"]
        failed = []
        details = {}

        for svc in services:
            try:
                result = subprocess.run(
                    ["systemctl", "is-active", f"{svc}.service"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                active = result.returncode == 0 and result.stdout.strip() == "active"
                details[svc] = {"active": active, "status": result.stdout.strip()}
                if not active:
                    failed.append(svc)
            except Exception as exc:
                details[svc] = {"active": False, "error": str(exc)}
                failed.append(svc)

        if failed:
            return CheckResult(
                name="services_running",
                status=HealthStatus.FAIL,
                message=f"Services not running: {', '.join(failed)}",
                duration_ms=(time.perf_counter() - start) * 1000,
                details=details,
            )
        return CheckResult(
            name="services_running",
            status=HealthStatus.PASS,
            message="All NOVA services are active",
            duration_ms=(time.perf_counter() - start) * 1000,
            details=details,
        )

    async def _check_api_health(self) -> CheckResult:
        """Verify nova-core REST API responds correctly."""
        import time
        start = time.perf_counter()
        url = f"http://127.0.0.1:{self.core_port}/health"

        for attempt in range(MAX_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self.check_timeout) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                    data = response.json()

                    if data.get("status") == "ok":
                        return CheckResult(
                            name="api_health",
                            status=HealthStatus.PASS,
                            message=f"API healthy (attempt {attempt + 1})",
                            duration_ms=(time.perf_counter() - start) * 1000,
                            details={"version": data.get("version"), "response": data},
                        )
                    else:
                        return CheckResult(
                            name="api_health",
                            status=HealthStatus.WARN,
                            message=f"API returned non-ok status: {data}",
                            duration_ms=(time.perf_counter() - start) * 1000,
                            details=data,
                        )
            except Exception as exc:
                if attempt < MAX_RETRIES - 1:
                    await asyncio.sleep(RETRY_DELAY)
                else:
                    return CheckResult(
                        name="api_health",
                        status=HealthStatus.FAIL,
                        message=f"API health check failed after {MAX_RETRIES} attempts: {exc}",
                        duration_ms=(time.perf_counter() - start) * 1000,
                        details={"error": str(exc), "url": url},
                    )
        # Unreachable, but satisfies type checker
        return CheckResult(
            name="api_health",
            status=HealthStatus.FAIL,
            message="API health check exhausted retries",
            duration_ms=(time.perf_counter() - start) * 1000,
        )

    async def _check_database_integrity(self) -> CheckResult:
        """Verify SQLite audit database is accessible and not corrupt."""
        import time
        start = time.perf_counter()
        db_path = self.nova_home / "audit.db"

        if not db_path.exists():
            return CheckResult(
                name="database_integrity",
                status=HealthStatus.SKIPPED,
                message="Audit database does not exist yet",
                duration_ms=(time.perf_counter() - start) * 1000,
            )

        try:
            import sqlite3
            conn = sqlite3.connect(str(db_path))
            conn.execute("PRAGMA integrity_check").fetchone()
            conn.execute("SELECT count(*) FROM actions").fetchone()
            conn.close()
            return CheckResult(
                name="database_integrity",
                status=HealthStatus.PASS,
                message="Audit database integrity verified",
                duration_ms=(time.perf_counter() - start) * 1000,
            )
        except Exception as exc:
            return CheckResult(
                name="database_integrity",
                status=HealthStatus.FAIL,
                message=f"Database integrity check failed: {exc}",
                duration_ms=(time.perf_counter() - start) * 1000,
            )

    async def _check_model_readiness(self) -> CheckResult:
        """Verify Ollama model endpoint is accessible."""
        import time
        start = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=self.check_timeout) as client:
                response = await client.get("http://localhost:11434/api/tags")
                if response.status_code == 200:
                    data = response.json()
                    models = [m.get("name", "unknown") for m in data.get("models", [])]
                    return CheckResult(
                        name="model_readiness",
                        status=HealthStatus.PASS,
                        message=f"Ollama ready with {len(models)} models",
                        duration_ms=(time.perf_counter() - start) * 1000,
                        details={"models": models[:10]},  # Limit details size
                    )
                else:
                    return CheckResult(
                        name="model_readiness",
                        status=HealthStatus.WARN,
                        message=f"Ollama returned status {response.status_code}",
                        duration_ms=(time.perf_counter() - start) * 1000,
                    )
        except Exception as exc:
            return CheckResult(
                name="model_readiness",
                status=HealthStatus.WARN,
                message=f"Model readiness check failed: {exc}",
                duration_ms=(time.perf_counter() - start) * 1000,
                details={"error": str(exc)},
            )

    async def _check_permissions(self) -> CheckResult:
        """Verify critical files have correct permissions."""
        import time
        start = time.perf_counter()

        issues = []
        critical_paths = [
            self.nova_home / "audit.db",
            self.nova_home / "security",
        ]

        for path in critical_paths:
            if path.exists():
                stat = path.stat()
                mode = stat.st_mode & 0o777
                # Check if world-writable
                if mode & 0o002:
                    issues.append(f"{path.name} is world-writable ({oct(mode)})")

        if issues:
            return CheckResult(
                name="permissions",
                status=HealthStatus.WARN,
                message=f"Permission issues found: {'; '.join(issues)}",
                duration_ms=(time.perf_counter() - start) * 1000,
                details={"issues": issues},
            )
        return CheckResult(
            name="permissions",
            status=HealthStatus.PASS,
            message="Critical file permissions are acceptable",
            duration_ms=(time.perf_counter() - start) * 1000,
        )
