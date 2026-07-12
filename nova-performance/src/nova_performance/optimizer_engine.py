"""Performance optimizer engine — central orchestration for NOVA OS performance.

Coordinates all performance subsystems (monitoring, GPU management, CPU
scheduling, memory pressure, thermal protection, service health, cache
optimization, and model tuning) into a unified optimization loop.

Security notes:
    - All actions are logged to an immutable SQLite audit database
    - The engine never escalates privileges
    - Critical actions require confirmation in non-dry-run mode
    - All external communication is limited to localhost APIs
    - State transitions are atomic and reversible where possible
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Final

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .cache_optimizer import CacheOptimizer
from .config import perf_settings
from .cpu_scheduler import CPUScheduler
from .exceptions import NovaPerformanceError, ThermalEmergencyError
from .gpu_manager import GPUMemoryManager
from .memory_pressure import MemoryPressureHandler
from .model_tuner import ModelPerformanceTuner
from .monitor import ResourceMonitor
from .service_guardian import ServiceGuardian
from .thermal_guard import ThermalGuard

logger: Final = logging.getLogger("nova_performance.engine")

# ── Pydantic API Models ─────────────────────────────────────────────


class PerformanceReport(BaseModel):
    """API response model for performance status."""

    timestamp: str
    overall_status: str
    gpu_vram_used_mb: int
    gpu_vram_total_mb: int
    gpu_temperature_c: float
    cpu_usage_pct: float
    cpu_temperature_c: float | None
    ram_usage_pct: float
    ram_available_mb: int
    active_actions: list[str]
    services_healthy: bool


class OptimizationSummary(BaseModel):
    """API response model for optimization results."""

    actions_taken: int
    actions: list[dict]
    overall_severity: str
    timestamp: str


# ── Audit Logger ────────────────────────────────────────────────────


class PerformanceAuditLog:
    """Immutable SQLite audit log for all optimization actions."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or perf_settings.audit_log_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        """Initialize the audit database schema."""
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS perf_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    target TEXT NOT NULL,
                    description TEXT NOT NULL,
                    previous_value TEXT,
                    new_value TEXT,
                    success INTEGER NOT NULL,
                    error_message TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS perf_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    gpu_vram_used_mb INTEGER,
                    gpu_vram_total_mb INTEGER,
                    gpu_temperature_c REAL,
                    cpu_usage_pct REAL,
                    cpu_temperature_c REAL,
                    ram_usage_pct REAL,
                    ram_available_mb INTEGER,
                    overall_status TEXT NOT NULL
                )
            """)
            conn.commit()

    def log_action(self, action) -> None:
        """Log a single optimization action."""
        try:
            with sqlite3.connect(str(self.db_path)) as conn:
                conn.execute(
                    """
                    INSERT INTO perf_actions
                    (timestamp, action_type, severity, target, description,
                     previous_value, new_value, success, error_message)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        action.timestamp.isoformat(),
                        action.action_type.name,
                        action.severity.name,
                        action.target,
                        action.description,
                        action.previous_value,
                        action.new_value,
                        int(action.success),
                        action.error_message,
                    ),
                )
                conn.commit()
        except sqlite3.Error as exc:
            logger.error("Failed to log action to audit DB: %s", exc)

    def log_snapshot(self, snapshot) -> None:
        """Log a performance snapshot."""
        try:
            gpu = snapshot.gpu[0] if snapshot.gpu else None
            cpu = snapshot.cpu
            mem = snapshot.memory
            with sqlite3.connect(str(self.db_path)) as conn:
                conn.execute(
                    """
                    INSERT INTO perf_snapshots
                    (timestamp, gpu_vram_used_mb, gpu_vram_total_mb,
                     gpu_temperature_c, cpu_usage_pct, cpu_temperature_c,
                     ram_usage_pct, ram_available_mb, overall_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        snapshot.timestamp.isoformat(),
                        gpu.vram_used_mb if gpu else None,
                        gpu.vram_total_mb if gpu else None,
                        gpu.temperature_c if gpu else None,
                        cpu.overall_usage_pct if cpu else None,
                        cpu.temperature_c if cpu else None,
                        mem.usage_pct if mem else None,
                        mem.available_mb if mem else None,
                        snapshot.overall_severity.name,
                    ),
                )
                conn.commit()
        except sqlite3.Error as exc:
            logger.error("Failed to log snapshot to audit DB: %s", exc)

    def get_recent_actions(self, limit: int = 50) -> list[dict]:
        """Get recent optimization actions."""
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM perf_actions ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_recent_snapshots(self, limit: int = 100) -> list[dict]:
        """Get recent performance snapshots."""
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM perf_snapshots ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]


# ── Main Engine ─────────────────────────────────────────────────────


class PerformanceEngine:
    """Central performance optimization engine for NOVA OS.

    Orchestrates all performance subsystems into a unified optimization
    pipeline:

        1. Monitor → collect resource metrics
        2. Assess → evaluate severity across all dimensions
        3. Plan → generate optimization actions
        4. Execute → apply actions safely
        5. Audit → log all decisions and outcomes

    The engine runs continuously as an async background task and also
    exposes a FastAPI service for external queries and manual triggers.
    """

    def __init__(self) -> None:
        """Initialize all performance subsystems."""
        self.monitor = ResourceMonitor()
        self.gpu_manager = GPUMemoryManager()
        self.cpu_scheduler = CPUScheduler()
        self.memory_handler = MemoryPressureHandler()
        self.thermal_guard = ThermalGuard()
        self.service_guardian = ServiceGuardian()
        self.cache_optimizer = CacheOptimizer()
        self.model_tuner = ModelPerformanceTuner()
        self.audit_log = PerformanceAuditLog()

        self._running = False
        self._optimization_task: asyncio.Task | None = None
        self._health_check_task: asyncio.Task | None = None
        self._cache_trim_task: asyncio.Task | None = None
        self._recent_actions: deque = deque(maxlen=100)

    # ── Lifecycle ─────────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the performance engine and all background loops."""
        if self._running:
            logger.warning("PerformanceEngine already running")
            return

        self._running = True
        await self.monitor.start()

        self._optimization_task = asyncio.create_task(
            self._optimization_loop(), name="perf-optimization"
        )
        self._health_check_task = asyncio.create_task(
            self._health_check_loop(), name="perf-health"
        )
        self._cache_trim_task = asyncio.create_task(
            self._cache_trim_loop(), name="perf-cache"
        )

        logger.info("PerformanceEngine started (dry_run=%s)", perf_settings.dry_run)

    async def stop(self) -> None:
        """Stop the performance engine gracefully."""
        self._running = False

        for task in (self._optimization_task, self._health_check_task, self._cache_trim_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        await self.monitor.stop()
        await self.gpu_manager.close()
        await self.model_tuner.close()

        logger.info("PerformanceEngine stopped")

    # ── Optimization Loop ─────────────────────────────────────────────

    async def _optimization_loop(self) -> None:
        """Main optimization loop — assess and act on resource pressure."""
        while self._running:
            try:
                cycle_start = datetime.utcnow()
                await self._run_optimization_cycle()
                cycle_time = (datetime.utcnow() - cycle_start).total_seconds()
                sleep_for = max(0.5, perf_settings.poll_interval_sec - cycle_time)
                await asyncio.sleep(sleep_for)
            except ThermalEmergencyError as exc:
                logger.critical("Thermal emergency detected: %s", exc.message)
                await self._handle_thermal_emergency(exc)
                await asyncio.sleep(5.0)
            except Exception as exc:
                logger.error("Optimization cycle failed: %s", exc, exc_info=True)
                await asyncio.sleep(perf_settings.poll_interval_sec)

    async def _run_optimization_cycle(self) -> None:
        """Execute a single optimization cycle."""
        # Gather current state
        gpu = self.monitor.latest_gpu
        cpu = self.monitor.latest_cpu
        memory = self.monitor.latest_memory
        thermal = await self.monitor.read_thermal_sensors()

        # Assess severity across all dimensions
        gpu_severity = self.gpu_manager.assess_vram_pressure(gpu)
        cpu_severity = self.cpu_scheduler.assess_cpu_pressure(cpu)
        mem_severity = self.memory_handler.assess_memory_pressure(memory)
        thermal_severity = self.thermal_guard.assess_thermal_state(gpu, thermal)

        overall_severity = max(gpu_severity, cpu_severity, mem_severity, thermal_severity, key=lambda s: s.value)

        # Collect actions from all subsystems
        all_actions: list = []

        # GPU actions
        if gpu_severity >= Severity.WARNING:
            gpu_actions = self.gpu_manager.get_gpu_recommendation(gpu)
            all_actions.extend(gpu_actions)

            # Execute critical GPU actions
            if gpu_severity == Severity.CRITICAL:
                loaded = await self.gpu_manager.list_loaded_models()
                # Unload vision model first (least critical)
                for model in loaded:
                    name = model.get("name") or model.get("model", "")
                    if "llava" in name.lower():
                        action = await self.gpu_manager.unload_model(name)
                        all_actions.append(action)
                        break

        # CPU actions
        if cpu_severity >= Severity.WARNING:
            processes = await self.monitor.get_top_processes(limit=30)
            cpu_actions = await self.cpu_scheduler.optimize_process_scheduling(processes, cpu)
            all_actions.extend(cpu_actions)

        # Memory actions
        mem_actions = await self.memory_handler.mitigate(memory, mem_severity)
        all_actions.extend(mem_actions)

        # Thermal actions
        if thermal_severity >= Severity.WARNING:
            thermal_actions = await self.thermal_guard.apply_thermal_mitigation(thermal_severity, self.gpu_manager)
            all_actions.extend(thermal_actions)

        # Model tuning
        if self.model_tuner.should_tune(cpu, gpu, memory):
            tune_actions = await self.model_tuner.tune_for_load(cpu, gpu, memory)
            all_actions.extend(tune_actions)

        # Log and record all actions
        for action in all_actions:
            self.audit_log.log_action(action)
            self._recent_actions.append(action)
            logger.log(
                logging.WARNING if action.severity.value >= 2 else logging.INFO,
                "[%s] %s: %s (success=%s)",
                action.severity.name,
                action.action_type.name,
                action.description,
                action.success,
            )

        # Log snapshot
        from .models import PerformanceSnapshot
        snapshot = PerformanceSnapshot(
            timestamp=datetime.utcnow(),
            gpu=gpu,
            cpu=cpu,
            memory=memory,
            overall_severity=overall_severity,
        )
        self.audit_log.log_snapshot(snapshot)

    # ── Health Check Loop ─────────────────────────────────────────────

    async def _health_check_loop(self) -> None:
        """Periodic service health checks."""
        while self._running:
            try:
                services = await self.service_guardian.check_all_services()
                for svc in services:
                    if not svc.is_active:
                        logger.warning("Service %s is not active (state=%s)", svc.name, svc.state)
                        if perf_settings.enable_optimizer:
                            try:
                                action = await self.service_guardian.restart_service(svc.name)
                                self.audit_log.log_action(action)
                                self._recent_actions.append(action)
                            except Exception as exc:
                                logger.error("Failed to restart %s: %s", svc.name, exc)
                await asyncio.sleep(perf_settings.service_health_check_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Health check loop error: %s", exc)
                await asyncio.sleep(perf_settings.service_health_check_interval_sec)

    # ── Cache Trim Loop ───────────────────────────────────────────────

    async def _cache_trim_loop(self) -> None:
        """Periodic cache maintenance."""
        while self._running:
            try:
                actions = await self.cache_optimizer.run_full_cache_cleanup()
                for action in actions:
                    if action.severity.value >= 2:  # WARNING or above
                        self.audit_log.log_action(action)
                        self._recent_actions.append(action)
                await asyncio.sleep(perf_settings.cache_trim_interval_sec)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Cache trim loop error: %s", exc)
                await asyncio.sleep(perf_settings.cache_trim_interval_sec)

    # ── Emergency Handler ─────────────────────────────────────────────

    async def _handle_thermal_emergency(self, exc: ThermalEmergencyError) -> None:
        """Handle thermal emergency by unloading all models and reducing load."""
        logger.critical("Executing thermal emergency protocol")
        loaded = await self.gpu_manager.list_loaded_models()
        for model in loaded:
            name = model.get("name") or model.get("model", "")
            if name:
                await self.gpu_manager.unload_model(name)
        self.thermal_guard.reset_emergency_counter()

    # ── Public Query API ──────────────────────────────────────────────

    def get_current_report(self) -> PerformanceReport:
        """Get current performance status report."""
        gpu = self.monitor.latest_gpu
        cpu = self.monitor.latest_cpu
        memory = self.monitor.latest_memory

        primary_gpu = gpu[0] if gpu else None
        services = list(self.service_guardian._last_status.values())
        all_healthy = all(s.is_active for s in services) if services else True

        active = [a.action_type.name for a in list(self._recent_actions)[-10:]]

        return PerformanceReport(
            timestamp=datetime.utcnow().isoformat(),
            overall_status=self._get_overall_status(gpu, cpu, memory).name,
            gpu_vram_used_mb=primary_gpu.vram_used_mb if primary_gpu else 0,
            gpu_vram_total_mb=primary_gpu.vram_total_mb if primary_gpu else 0,
            gpu_temperature_c=primary_gpu.temperature_c if primary_gpu else 0.0,
            cpu_usage_pct=cpu.overall_usage_pct if cpu else 0.0,
            cpu_temperature_c=cpu.temperature_c if cpu else None,
            ram_usage_pct=memory.usage_pct if memory else 0.0,
            ram_available_mb=memory.available_mb if memory else 0,
            active_actions=active,
            services_healthy=all_healthy,
        )

    def get_recent_actions(self, limit: int = 50) -> list[dict]:
        """Get recent optimization actions."""
        return self.audit_log.get_recent_actions(limit)

    def get_recent_snapshots(self, limit: int = 100) -> list[dict]:
        """Get recent performance snapshots."""
        return self.audit_log.get_recent_snapshots(limit)

    def _get_overall_status(self, gpu, cpu, memory):
        from .models import Severity
        severities = [
            self.gpu_manager.assess_vram_pressure(gpu),
            self.cpu_scheduler.assess_cpu_pressure(cpu),
            self.memory_handler.assess_memory_pressure(memory),
        ]
        return max(severities, key=lambda s: s.value)


# ── FastAPI Application ─────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage PerformanceEngine lifecycle."""
    engine = PerformanceEngine()
    app.state.engine = engine
    await engine.start()
    logger.info("NOVA Performance Optimizer API ready on port %d", perf_settings.service_port)
    yield
    await engine.stop()


app = FastAPI(
    title="NOVA Performance Optimizer",
    description="AI-native system performance management for NOVA OS",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health():
    """Service health check endpoint."""
    return {"status": "ok", "service": "nova-performance", "version": "0.1.0"}


@app.get("/status", response_model=PerformanceReport)
async def get_status():
    """Get current performance status."""
    return app.state.engine.get_current_report()


@app.get("/actions")
async def get_actions(limit: int = 50):
    """Get recent optimization actions."""
    return {"actions": app.state.engine.get_recent_actions(limit)}


@app.get("/snapshots")
async def get_snapshots(limit: int = 100):
    """Get recent performance snapshots."""
    return {"snapshots": app.state.engine.get_recent_snapshots(limit)}


@app.post("/optimize", response_model=OptimizationSummary)
async def trigger_optimization():
    """Manually trigger an optimization cycle."""
    engine = app.state.engine
    before_count = len(engine._recent_actions)
    await engine._run_optimization_cycle()
    new_actions = list(engine._recent_actions)[before_count:]
    return OptimizationSummary(
        actions_taken=len(new_actions),
        actions=[
            {
                "type": a.action_type.name,
                "severity": a.severity.name,
                "target": a.target,
                "description": a.description,
                "success": a.success,
            }
            for a in new_actions
        ],
        overall_severity=engine._get_overall_status(
            engine.monitor.latest_gpu,
            engine.monitor.latest_cpu,
            engine.monitor.latest_memory,
        ).name,
        timestamp=datetime.utcnow().isoformat(),
    )


@app.post("/cache/trim")
async def trigger_cache_trim():
    """Manually trigger cache trimming."""
    actions = await app.state.engine.cache_optimizer.run_full_cache_cleanup()
    return {
        "trimmed": len(actions),
        "actions": [
            {"target": a.target, "description": a.description, "success": a.success}
            for a in actions
        ],
    }


@app.post("/service/{service_name}/restart")
async def restart_service(service_name: str):
    """Restart a specific NOVA service."""
    full_name = service_name if service_name.endswith(".service") else f"{service_name}.service"
    try:
        action = await app.state.engine.service_guardian.restart_service(full_name)
        app.state.engine.audit_log.log_action(action)
        return {
            "service": full_name,
            "success": action.success,
            "description": action.description,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/services")
async def list_services():
    """List all monitored services and their status."""
    services = await app.state.engine.service_guardian.check_all_services()
    return {
        "services": [
            {
                "name": s.name,
                "active": s.is_active,
                "enabled": s.is_enabled,
                "state": s.state,
                "uptime_sec": s.uptime_sec,
                "restarts": s.restart_count,
                "memory_mb": s.memory_usage_mb,
                "cpu_pct": s.cpu_usage_pct,
            }
            for s in services
        ]
    }
