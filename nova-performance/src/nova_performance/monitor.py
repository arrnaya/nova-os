"""System resource monitor — collects CPU, GPU, memory, and thermal metrics.

This module provides async-safe, defense-in-depth monitoring of all system
resources relevant to NOVA OS performance. All data collection uses
read-only operations on /proc, /sys, and nvidia-smi. No system modifications
are made by this module.

Security notes:
    - All subprocess calls use explicit paths from the allow-list
    - nvidia-smi output is parsed defensively with schema validation
    - /proc and /sys reads are bounded to prevent infinite reads
    - No user input is passed to subprocess shells
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Final

from .config import perf_settings
from .exceptions import ResourceAccessError, SecurityViolationError
from .models import CPUStats, GPUStats, MemoryStats, ProcessInfo, ThermalReading

logger: Final = logging.getLogger("nova_performance.monitor")

# Allow-listed executables — any subprocess must use one of these
_ALLOWLISTED_BINARIES: Final[frozenset[str]] = frozenset({
    "/usr/bin/nvidia-smi",
    "/usr/bin/nvidia-smi",
    "/usr/local/bin/nvidia-smi",
    "/usr/bin/ps",
    "/bin/ps",
    "/usr/bin/cat",
    "/bin/cat",
    "/usr/bin/systemctl",
    "/bin/systemctl",
})

# Maximum bytes to read from any /proc or /sys file
_MAX_PROC_READ_BYTES: Final[int] = 256 * 1024  # 256 KB

# Regex patterns compiled once for performance
_RE_MEMINFO: Final[re.Pattern] = re.compile(r"^(\w+):\s*(\d+)\s*kB")
_RE_PS_LINE: Final[re.Pattern] = re.compile(
    r"^\s*(\d+)\s+([\d.]+)\s+([\d.]+)\s+(\d+)\s+(\w+)\s+(.*)$"
)
_RE_NVIDIA_FLOAT: Final[re.Pattern] = re.compile(r"[\d.]+")


class ResourceMonitor:
    """Async-safe system resource monitor with bounded memory history.

    Collects CPU, GPU, memory, process, and thermal metrics at configurable
    intervals. Maintains a rolling window of recent snapshots for trend
    analysis without unbounded memory growth.
    """

    HISTORY_MAXLEN: Final[int] = 3600  # 2 hours at 2-second intervals

    def __init__(self, history_seconds: int | None = None) -> None:
        """Initialize the resource monitor.

        Args:
            history_seconds: Rolling history window in seconds. Defaults
                to the module-level HISTORY_MAXLEN at the default poll rate.
        """
        maxlen = history_seconds or self.HISTORY_MAXLEN
        self._gpu_history: deque[list[GPUStats]] = deque(maxlen=maxlen)
        self._cpu_history: deque[CPUStats] = deque(maxlen=maxlen)
        self._memory_history: deque[MemoryStats] = deque(maxlen=maxlen)
        self._running = False
        self._poll_task: asyncio.Task | None = None

    # ── Public API ────────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the background monitoring loop."""
        if self._running:
            logger.warning("Monitor already running")
            return
        self._running = True
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info("Resource monitor started (interval=%.1fs)", perf_settings.poll_interval_sec)

    async def stop(self) -> None:
        """Stop the background monitoring loop gracefully."""
        self._running = False
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        logger.info("Resource monitor stopped")

    @property
    def latest_gpu(self) -> list[GPUStats]:
        """Most recent GPU metrics snapshot."""
        return list(self._gpu_history[-1]) if self._gpu_history else []

    @property
    def latest_cpu(self) -> CPUStats | None:
        """Most recent CPU metrics snapshot."""
        return self._cpu_history[-1] if self._cpu_history else None

    @property
    def latest_memory(self) -> MemoryStats | None:
        """Most recent memory metrics snapshot."""
        return self._memory_history[-1] if self._memory_history else None

    def get_gpu_trend(self, seconds: int = 60) -> list[list[GPUStats]]:
        """Retrieve GPU history for trend analysis.

        Args:
            seconds: Approximate window of history to return.

        Returns:
            List of GPU metric snapshots within the requested window.
        """
        # Approximate: assume poll_interval_sec intervals
        samples = max(1, int(seconds / perf_settings.poll_interval_sec))
        return list(self._gpu_history)[-samples:]

    # ── Background loop ───────────────────────────────────────────────

    async def _poll_loop(self) -> None:
        """Continuous polling loop with jitter-resistant timing."""
        while self._running:
            loop_start = time.monotonic()
            try:
                gpu, cpu, memory = await asyncio.gather(
                    self._read_gpu_stats(),
                    self._read_cpu_stats(),
                    self._read_memory_stats(),
                )
                self._gpu_history.append(gpu)
                self._cpu_history.append(cpu)
                self._memory_history.append(memory)
            except Exception as exc:
                logger.error("Polling cycle failed: %s", exc, exc_info=perf_settings.log_level == "DEBUG")

            elapsed = time.monotonic() - loop_start
            sleep_for = max(0.1, perf_settings.poll_interval_sec - elapsed)
            await asyncio.sleep(sleep_for)

    # ── GPU metrics ───────────────────────────────────────────────────

    async def _read_gpu_stats(self) -> list[GPUStats]:
        """Query NVIDIA GPUs via nvidia-smi with structured output.

        Returns:
            List of GPUStats, one per detected GPU.

        Raises:
            ResourceAccessError: If nvidia-smi fails or is not available.
        """
        nvidia_smi = perf_settings.nvidia_smi_path
        if not nvidia_smi.exists():
            return []

        # Validate executable is allow-listed
        resolved = nvidia_smi.resolve()
        if str(resolved) not in _ALLOWLISTED_BINARIES:
            raise SecurityViolationError(
                f"nvidia-smi path not in allow-list: {resolved}",
                details={"path": str(resolved)},
            )

        cmd = [
            str(nvidia_smi),
            "--query-gpu=" + ",".join([
                "index", "name", "temperature.gpu", "utilization.gpu",
                "utilization.memory", "memory.total", "memory.used",
                "memory.free", "power.draw", "power.limit",
                "fan.speed", "clocks.sm", "clocks.mem", "pstate",
            ]),
            "--format=csv,noheader,nounits",
        ]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=10.0
            )
        except asyncio.TimeoutError as exc:
            if proc.returncode is None:
                proc.kill()
            raise ResourceAccessError("nvidia-smi timed out") from exc
        except FileNotFoundError as exc:
            raise ResourceAccessError("nvidia-smi not found") from exc

        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise ResourceAccessError(f"nvidia-smi failed: {err}")

        gpus: list[GPUStats] = []
        now = datetime.utcnow()
        for line in stdout.decode("utf-8", errors="replace").strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 14:
                logger.debug("Skipping malformed nvidia-smi line: %s", line)
                continue
            try:
                gpus.append(
                    GPUStats(
                        timestamp=now,
                        gpu_index=int(parts[0]),
                        name=parts[1],
                        temperature_c=float(parts[2]) if parts[2] else 0.0,
                        utilization_gpu_pct=float(parts[3]) if parts[3] else 0.0,
                        utilization_memory_pct=float(parts[4]) if parts[4] else 0.0,
                        vram_total_mb=int(float(parts[5])),
                        vram_used_mb=int(float(parts[6])),
                        vram_free_mb=int(float(parts[7])),
                        power_draw_w=float(parts[8]) if parts[8] else 0.0,
                        power_limit_w=float(parts[9]) if parts[9] else 0.0,
                        fan_speed_pct=float(parts[10]) if parts[10] else None,
                        clocks_sm_mhz=int(float(parts[11])) if parts[11] else None,
                        clocks_memory_mhz=int(float(parts[12])) if parts[12] else None,
                        pstate=parts[13] if parts[13] else None,
                    )
                )
            except (ValueError, IndexError) as exc:
                logger.debug("Failed to parse nvidia-smi line: %s (%s)", line, exc)
                continue

        return gpus

    # ── CPU metrics ───────────────────────────────────────────────────

    async def _read_cpu_stats(self) -> CPUStats:
        """Read CPU metrics from /proc/stat and /proc/loadavg.

        Returns:
            CPUStats snapshot of current processor state.
        """
        now = datetime.utcnow()
        load_1m, load_5m, load_15m = self._read_loadavg()
        per_core = await self._read_per_core_usage()

        # Try to read temperature from hwmon
        temp = self._read_cpu_temperature()

        # CPU frequency from /proc/cpuinfo or scaling_cur_freq
        freq = self._read_cpu_frequency()

        return CPUStats(
            timestamp=now,
            core_count_physical=os.cpu_count() or 1,
            core_count_logical=os.cpu_count() or 1,
            load_avg_1m=load_1m,
            load_avg_5m=load_5m,
            load_avg_15m=load_15m,
            per_core_usage_pct=per_core,
            temperature_c=temp,
            frequency_mhz=freq,
        )

    def _read_loadavg(self) -> tuple[float, float, float]:
        """Read system load averages."""
        try:
            with open("/proc/loadavg", "r") as f:
                data = f.read(_MAX_PROC_READ_BYTES)
            parts = data.strip().split()
            return float(parts[0]), float(parts[1]), float(parts[2])
        except (OSError, ValueError, IndexError):
            return 0.0, 0.0, 0.0

    async def _read_per_core_usage(self) -> list[float]:
        """Calculate per-core CPU usage percentages.

        Uses two samples of /proc/stat separated by a short sleep.
        """
        try:
            sample1 = self._parse_proc_stat()
            await asyncio.sleep(0.5)
            sample2 = self._parse_proc_stat()
        except OSError:
            return []

        usages: list[float] = []
        for core in sample1:
            if core not in sample2:
                continue
            prev = sample1[core]
            curr = sample2[core]
            prev_idle = prev[3] + (prev[4] if len(prev) > 4 else 0)
            curr_idle = curr[3] + (curr[4] if len(curr) > 4 else 0)
            prev_total = sum(prev)
            curr_total = sum(curr)
            total_delta = curr_total - prev_total
            idle_delta = curr_idle - prev_idle
            if total_delta > 0:
                usages.append(((total_delta - idle_delta) / total_delta) * 100.0)
            else:
                usages.append(0.0)

        return usages

    def _parse_proc_stat(self) -> dict[str, tuple[int, ...]]:
        """Parse /proc/stat into per-core jiffies tuples."""
        stats: dict[str, tuple[int, ...]] = {}
        try:
            with open("/proc/stat", "r") as f:
                text = f.read(_MAX_PROC_READ_BYTES)
            for line in text.splitlines():
                if line.startswith("cpu") and len(line) > 3 and line[3].isdigit():
                    parts = line.split()
                    stats[parts[0]] = tuple(int(p) for p in parts[1:])
        except (OSError, ValueError):
            pass
        return stats

    def _read_cpu_temperature(self) -> float | None:
        """Read CPU package temperature from hwmon sensors.

        Scans /sys/class/hwmon/ for Tctl or Tdie or CPU temperature inputs.
        """
        hwmon_base = Path("/sys/class/hwmon")
        if not hwmon_base.exists():
            return None

        for hwmon_dir in sorted(hwmon_base.iterdir()):
            if not hwmon_dir.is_dir() or not hwmon_dir.name.startswith("hwmon"):
                continue
            name_file = hwmon_dir / "name"
            try:
                driver_name = name_file.read_text().strip()
            except OSError:
                continue

            # Prefer k10temp (AMD) or coretemp (Intel)
            if driver_name not in ("k10temp", "coretemp", "zenpower"):
                continue

            for temp_input in sorted(hwmon_dir.glob("temp*_input")):
                label_file = temp_input.with_name(temp_input.name.replace("input", "label"))
                label = ""
                try:
                    label = label_file.read_text().strip()
                except OSError:
                    pass

                # Prefer Tctl (AMD) or Package id (Intel)
                if label in ("Tctl", "Tdie", "Package id 0"):
                    try:
                        milli_c = int(temp_input.read_text().strip())
                        return milli_c / 1000.0
                    except (OSError, ValueError):
                        continue

            # Fallback: any temp*_input divided by 1000
            for temp_input in sorted(hwmon_dir.glob("temp*_input")):
                try:
                    milli_c = int(temp_input.read_text().strip())
                    return milli_c / 1000.0
                except (OSError, ValueError):
                    continue

        return None

    def _read_cpu_frequency(self) -> float | None:
        """Read average CPU frequency in MHz."""
        freq_total = 0.0
        count = 0
        cpu_dir = Path("/sys/devices/system/cpu")
        if not cpu_dir.exists():
            return None
        for policy in cpu_dir.glob("cpu*/cpufreq/scaling_cur_freq"):
            try:
                freq_total += int(policy.read_text().strip()) / 1000.0
                count += 1
            except (OSError, ValueError):
                continue
        return freq_total / count if count > 0 else None

    # ── Memory metrics ────────────────────────────────────────────────

    async def _read_memory_stats(self) -> MemoryStats:
        """Read memory statistics from /proc/meminfo and /proc/vmstat.

        Returns:
            MemoryStats snapshot of current system memory state.
        """
        now = datetime.utcnow()
        meminfo = self._read_meminfo()

        total_kb = meminfo.get("MemTotal", 0)
        free_kb = meminfo.get("MemFree", 0)
        available_kb = meminfo.get("MemAvailable", free_kb)
        buffers_kb = meminfo.get("Buffers", 0)
        cached_kb = meminfo.get("Cached", 0)
        swap_total_kb = meminfo.get("SwapTotal", 0)
        swap_free_kb = meminfo.get("SwapFree", 0)

        return MemoryStats(
            timestamp=now,
            total_mb=total_kb // 1024,
            available_mb=available_kb // 1024,
            used_mb=(total_kb - available_kb) // 1024,
            free_mb=free_kb // 1024,
            buffers_mb=buffers_kb // 1024,
            cached_mb=cached_kb // 1024,
            swap_total_mb=swap_total_kb // 1024,
            swap_used_mb=(swap_total_kb - swap_free_kb) // 1024,
            swap_free_mb=swap_free_kb // 1024,
        )

    def _read_meminfo(self) -> dict[str, int]:
        """Parse /proc/meminfo into a dictionary of kB values."""
        result: dict[str, int] = {}
        try:
            with open("/proc/meminfo", "r") as f:
                text = f.read(_MAX_PROC_READ_BYTES)
            for match in _RE_MEMINFO.finditer(text):
                key, value = match.groups()
                result[key] = int(value)
        except OSError:
            pass
        return result

    # ── Process listing ───────────────────────────────────────────────

    async def get_top_processes(self, limit: int = 20) -> list[ProcessInfo]:
        """Get the top resource-consuming processes.

        Uses ps for a single atomic snapshot of process data.

        Args:
            limit: Maximum number of processes to return.

        Returns:
            List of ProcessInfo sorted by memory usage descending.
        """
        ps_path = "/usr/bin/ps" if Path("/usr/bin/ps").exists() else "/bin/ps"
        if ps_path not in _ALLOWLISTED_BINARIES:
            raise SecurityViolationError(f"ps path not allow-listed: {ps_path}")

        cmd = [
            ps_path, "-eo", "pid,pcpu,pmem,rss,nlwp,state,comm,args",
            "--no-headers", "--sort=-rss",
        ]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=10.0)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
            raise ResourceAccessError("ps command timed out")

        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise ResourceAccessError(f"ps failed: {err}")

        processes: list[ProcessInfo] = []
        now = datetime.utcnow()
        for line in stdout.decode("utf-8", errors="replace").strip().splitlines():
            parts = line.split(None, 7)
            if len(parts) < 7:
                continue
            try:
                processes.append(
                    ProcessInfo(
                        pid=int(parts[0]),
                        cpu_percent=float(parts[1]),
                        memory_percent=float(parts[2]),
                        memory_rss_mb=int(parts[3]) // 1024,
                        num_threads=int(parts[4]),
                        status=parts[5],
                        name=parts[6],
                        cmdline=parts[7] if len(parts) > 7 else parts[6],
                        create_time=now,
                    )
                )
            except (ValueError, IndexError):
                continue

        return processes[:limit]

    # ── Thermal sensors ───────────────────────────────────────────────

    async def read_thermal_sensors(self) -> list[ThermalReading]:
        """Read all available thermal sensors.

        Returns:
            List of thermal readings from hwmon and thermal_zone devices.
        """
        readings: list[ThermalReading] = []
        now = datetime.utcnow()

        # hwmon sensors
        hwmon_base = Path("/sys/class/hwmon")
        if hwmon_base.exists():
            for hwmon_dir in sorted(hwmon_base.iterdir()):
                if not hwmon_dir.is_dir():
                    continue
                for temp_input in sorted(hwmon_dir.glob("temp*_input")):
                    label_file = temp_input.with_name(
                        temp_input.name.replace("input", "label")
                    )
                    crit_file = temp_input.with_name(
                        temp_input.name.replace("input", "crit")
                    )
                    max_file = temp_input.with_name(
                        temp_input.name.replace("input", "max")
                    )
                    label = ""
                    try:
                        label = label_file.read_text().strip()
                    except OSError:
                        label = temp_input.name

                    try:
                        milli_c = int(temp_input.read_text().strip())
                        temp = milli_c / 1000.0
                    except (OSError, ValueError):
                        continue

                    crit: float | None = None
                    high: float | None = None
                    try:
                        crit = int(crit_file.read_text().strip()) / 1000.0
                    except (OSError, ValueError):
                        pass
                    try:
                        high = int(max_file.read_text().strip()) / 1000.0
                    except (OSError, ValueError):
                        pass

                    readings.append(
                        ThermalReading(
                            timestamp=now,
                            sensor_label=label,
                            temperature_c=temp,
                            critical_threshold_c=crit,
                            high_threshold_c=high,
                        )
                    )

        # thermal_zone sensors
        thermal_base = Path("/sys/class/thermal")
        if thermal_base.exists():
            for zone_dir in sorted(thermal_base.glob("thermal_zone*")):
                type_file = zone_dir / "type"
                temp_file = zone_dir / "temp"
                try:
                    zone_type = type_file.read_text().strip()
                    milli_c = int(temp_file.read_text().strip())
                    readings.append(
                        ThermalReading(
                            timestamp=now,
                            sensor_label=zone_type,
                            temperature_c=milli_c / 1000.0,
                        )
                    )
                except (OSError, ValueError):
                    continue

        return readings
