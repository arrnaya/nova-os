"""System resource monitoring — CPU, memory, disk, network, GPU.

Collects real-time and aggregated resource metrics using only safe subprocess
calls and /proc filesystem reads. All data stays local. GPU metrics require
nvidia-smi for NVIDIA GPUs.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from .utils import SafeCommandResult, safe_run

logger = logging.getLogger("nova_core.os_awareness.resources")

# /proc filesystem paths (read-only, no execution)
_PROC_STAT: Final[Path] = Path("/proc/stat")
_PROC_MEMINFO: Final[Path] = Path("/proc/meminfo")
_PROC_NET_DEV: Final[Path] = Path("/proc/net/dev")
_PROC_UPTIME: Final[Path] = Path("/proc/uptime")
_PROC_LOADAVG: Final[Path] = Path("/proc/loadavg")

# Pattern to parse /proc/stat CPU lines
_CPU_LINE_RE: Final[re.Pattern] = re.compile(
    r"^cpu(\d*)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)"
)

# Pattern to parse nvidia-smi output
_NVIDIA_SMI_RE: Final[re.Pattern] = re.compile(
    r"(\d+)\s+([\w\s\-]+)\s+(\d+)C\s+.*?(\d+)W\s+/\s+(\d+)W.*?(\d+)MiB\s+/\s+(\d+)MiB.*?(\d+)%"
)


def _read_proc_file(path: Path) -> str:
    """Safely read a /proc file, returning empty string on any error.

    Args:
        path: Path to the /proc file.

    Returns:
        File contents as string, or empty string on error.
    """
    try:
        # Validate the path is under /proc to prevent traversal
        resolved = path.resolve()
        if not str(resolved).startswith("/proc/"):
            logger.warning("Blocked attempt to read non-/proc path: %s", path)
            return ""
        return resolved.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.debug("Failed to read %s: %s", path, exc)
        return ""


@dataclass(frozen=True, slots=True)
class CpuMetrics:
    """CPU utilization metrics.

    Attributes:
        percent: Overall CPU utilization percentage (0.0–100.0).
        per_core: List of per-core utilization percentages.
        load_average_1m: System load average over 1 minute.
        load_average_5m: System load average over 5 minutes.
        load_average_15m: System load average over 15 minutes.
    """

    percent: float = 0.0
    per_core: list[float] = field(default_factory=list)
    load_average_1m: float = 0.0
    load_average_5m: float = 0.0
    load_average_15m: float = 0.0


@dataclass(frozen=True, slots=True)
class MemoryMetrics:
    """Memory utilization metrics.

    Attributes:
        total_mb: Total physical memory in MiB.
        available_mb: Available memory in MiB.
        used_mb: Used memory in MiB.
        percent: Memory utilization percentage (0.0–100.0).
        swap_total_mb: Total swap space in MiB.
        swap_used_mb: Used swap space in MiB.
    """

    total_mb: int = 0
    available_mb: int = 0
    used_mb: int = 0
    percent: float = 0.0
    swap_total_mb: int = 0
    swap_used_mb: int = 0


@dataclass(frozen=True, slots=True)
class DiskMetrics:
    """Disk utilization metrics for a single mount point.

    Attributes:
        mount: Mount point path.
        filesystem: Filesystem type.
        total_gb: Total capacity in GiB.
        used_gb: Used capacity in GiB.
        free_gb: Free capacity in GiB.
        percent: Utilization percentage (0.0–100.0).
    """

    mount: str = ""
    filesystem: str = ""
    total_gb: float = 0.0
    used_gb: float = 0.0
    free_gb: float = 0.0
    percent: float = 0.0


@dataclass(frozen=True, slots=True)
class NetworkMetrics:
    """Network interface metrics.

    Attributes:
        interface: Interface name.
        rx_mb: Megabytes received since boot.
        tx_mb: Megabytes transmitted since boot.
        rx_errors: Receive errors.
        tx_errors: Transmit errors.
    """

    interface: str = ""
    rx_mb: float = 0.0
    tx_mb: float = 0.0
    rx_errors: int = 0
    tx_errors: int = 0


@dataclass(frozen=True, slots=True)
class GpuMetrics:
    """GPU metrics from nvidia-smi.

    Attributes:
        index: GPU index.
        name: GPU name.
        temperature_c: Temperature in Celsius.
        power_draw_w: Current power draw in Watts.
        power_limit_w: Power limit in Watts.
        memory_used_mb: Used VRAM in MiB.
        memory_total_mb: Total VRAM in MiB.
        utilization_percent: GPU compute utilization percentage.
        driver_version: NVIDIA driver version.
    """

    index: int = 0
    name: str = ""
    temperature_c: int = 0
    power_draw_w: int = 0
    power_limit_w: int = 0
    memory_used_mb: int = 0
    memory_total_mb: int = 0
    utilization_percent: int = 0
    driver_version: str = ""


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    """Complete resource snapshot at a point in time.

    Attributes:
        uptime_seconds: System uptime in seconds.
        cpu: CPU metrics.
        memory: Memory metrics.
        disks: List of disk metrics per mount point.
        networks: List of network interface metrics.
        gpus: List of GPU metrics.
        timestamp_iso: ISO-8601 timestamp of the snapshot.
    """

    uptime_seconds: float = 0.0
    cpu: CpuMetrics = field(default_factory=CpuMetrics)
    memory: MemoryMetrics = field(default_factory=MemoryMetrics)
    disks: list[DiskMetrics] = field(default_factory=list)
    networks: list[NetworkMetrics] = field(default_factory=list)
    gpus: list[GpuMetrics] = field(default_factory=list)
    timestamp_iso: str = ""


class ResourceMonitor:
    """Monitors system resource usage in real time.

    Uses /proc filesystem reads for lightweight CPU and memory metrics,
    and safe subprocess calls for disk, network, and GPU information.

    Example:
        monitor = ResourceMonitor()
        snapshot = await monitor.snapshot()
        print(f"CPU: {snapshot.cpu.percent}%")
    """

    # Previous CPU stat values for calculating deltas
    _prev_cpu_total: int = 0
    _prev_cpu_idle: int = 0
    _prev_per_core_total: dict[int, int] = field(default_factory=dict, repr=False)
    _prev_per_core_idle: dict[int, int] = field(default_factory=dict, repr=False)

    def __init__(self) -> None:
        self._prev_cpu_total = 0
        self._prev_cpu_idle = 0
        self._prev_per_core_total: dict[int, int] = {}
        self._prev_per_core_idle: dict[int, int] = {}

    async def snapshot(self) -> ResourceSnapshot:
        """Capture a complete resource snapshot.

        Gathers metrics concurrently where possible for minimal latency.

        Returns:
            ResourceSnapshot with all current resource metrics.
        """
        from datetime import datetime, timezone

        timestamp = datetime.now(timezone.utc).isoformat()

        # Gather independent metrics concurrently
        cpu_task = asyncio.create_task(self._read_cpu())
        mem_task = asyncio.create_task(self._read_memory())
        disk_task = asyncio.create_task(self._read_disks())
        net_task = asyncio.create_task(self._read_network())
        gpu_task = asyncio.create_task(self._read_gpu())
        uptime_task = asyncio.create_task(self._read_uptime())

        cpu, memory, disks, networks, gpus, uptime_seconds = await asyncio.gather(
            cpu_task, mem_task, disk_task, net_task, gpu_task, uptime_task
        )

        return ResourceSnapshot(
            uptime_seconds=uptime_seconds,
            cpu=cpu,
            memory=memory,
            disks=disks,
            networks=networks,
            gpus=gpus,
            timestamp_iso=timestamp,
        )

    async def _read_uptime(self) -> float:
        """Read system uptime from /proc/uptime.

        Returns:
            Uptime in seconds.
        """
        content = _read_proc_file(_PROC_UPTIME)
        if not content:
            return 0.0
        try:
            return float(content.split()[0])
        except (IndexError, ValueError) as exc:
            logger.debug("Failed to parse uptime: %s", exc)
            return 0.0

    async def _read_cpu(self) -> CpuMetrics:
        """Read CPU utilization from /proc/stat and /proc/loadavg.

        Calculates CPU percentage from jiffies delta. First call returns 0%
        because no previous baseline exists.

        Returns:
            CpuMetrics with current utilization.
        """
        content = _read_proc_file(_PROC_STAT)
        load_content = _read_proc_file(_PROC_LOADAVG)

        # Parse load average
        load_1m = load_5m = load_15m = 0.0
        if load_content:
            parts = load_content.split()
            if len(parts) >= 3:
                try:
                    load_1m = float(parts[0])
                    load_5m = float(parts[1])
                    load_15m = float(parts[2])
                except ValueError as exc:
                    logger.debug("Failed to parse loadavg: %s", exc)

        if not content:
            return CpuMetrics(
                load_average_1m=load_1m,
                load_average_5m=load_5m,
                load_average_15m=load_15m,
            )

        total_jiffies = 0
        idle_jiffies = 0
        per_core: list[float] = []

        for line in content.splitlines():
            match = _CPU_LINE_RE.match(line)
            if not match:
                continue

            core_str = match.group(1)
            values = [int(match.group(i)) for i in range(2, 9)]
            user, nice, system, idle, iowait, irq, softirq = values
            core_total = sum(values)
            core_idle = idle + iowait

            if core_str == "":
                # Aggregate CPU line
                total_jiffies = core_total
                idle_jiffies = core_idle
            else:
                core_idx = int(core_str)
                prev_total = self._prev_per_core_total.get(core_idx, 0)
                prev_idle = self._prev_per_core_idle.get(core_idx, 0)

                delta_total = core_total - prev_total
                delta_idle = core_idle - prev_idle

                if delta_total > 0:
                    pct = 100.0 * (1.0 - delta_idle / delta_total)
                    per_core.append(round(pct, 1))
                else:
                    per_core.append(0.0)

                self._prev_per_core_total[core_idx] = core_total
                self._prev_per_core_idle[core_idx] = core_idle

        # Calculate overall CPU percent
        cpu_percent = 0.0
        delta_total = total_jiffies - self._prev_cpu_total
        delta_idle = idle_jiffies - self._prev_cpu_idle

        if delta_total > 0:
            cpu_percent = 100.0 * (1.0 - delta_idle / delta_total)

        self._prev_cpu_total = total_jiffies
        self._prev_cpu_idle = idle_jiffies

        return CpuMetrics(
            percent=round(cpu_percent, 1),
            per_core=per_core,
            load_average_1m=load_1m,
            load_average_5m=load_5m,
            load_average_15m=load_15m,
        )

    async def _read_memory(self) -> MemoryMetrics:
        """Read memory metrics from /proc/meminfo.

        Returns:
            MemoryMetrics with current memory utilization.
        """
        content = _read_proc_file(_PROC_MEMINFO)
        if not content:
            return MemoryMetrics()

        mem: dict[str, int] = {}
        for line in content.splitlines():
            parts = line.split(":")
            if len(parts) == 2:
                key = parts[0].strip()
                try:
                    value_kb = int(parts[1].strip().split()[0])
                    mem[key] = value_kb
                except (ValueError, IndexError):
                    continue

        total_kb = mem.get("MemTotal", 0)
        available_kb = mem.get("MemAvailable", mem.get("MemFree", 0))
        used_kb = total_kb - available_kb
        total_mb = total_kb // 1024
        available_mb = available_kb // 1024
        used_mb = used_kb // 1024

        percent = 0.0
        if total_kb > 0:
            percent = round(100.0 * used_kb / total_kb, 1)

        swap_total_kb = mem.get("SwapTotal", 0)
        swap_free_kb = mem.get("SwapFree", 0)

        return MemoryMetrics(
            total_mb=total_mb,
            available_mb=available_mb,
            used_mb=used_mb,
            percent=percent,
            swap_total_mb=swap_total_kb // 1024,
            swap_used_mb=(swap_total_kb - swap_free_kb) // 1024,
        )

    async def _read_disks(self) -> list[DiskMetrics]:
        """Read disk usage metrics using df.

        Returns:
            List of DiskMetrics for each mounted filesystem.
        """
        result = await safe_run(["df", "-T", "-P"])
        if not result.success:
            logger.debug("df command failed: %s", result.stderr)
            return []

        disks: list[DiskMetrics] = []
        lines = result.stdout.strip().splitlines()
        if len(lines) < 2:
            return []

        # Skip header line
        for line in lines[1:]:
            parts = line.split()
            if len(parts) < 7:
                continue
            try:
                filesystem = parts[1]
                total_kb = int(parts[2])
                used_kb = int(parts[3])
                free_kb = int(parts[4])
                percent_str = parts[5].rstrip("%")
                mount = parts[6]

                total_gb = round(total_kb / (1024 * 1024), 2)
                used_gb = round(used_kb / (1024 * 1024), 2)
                free_gb = round(free_kb / (1024 * 1024), 2)
                percent = float(percent_str)

                disks.append(
                    DiskMetrics(
                        mount=mount,
                        filesystem=filesystem,
                        total_gb=total_gb,
                        used_gb=used_gb,
                        free_gb=free_gb,
                        percent=percent,
                    )
                )
            except (ValueError, IndexError) as exc:
                logger.debug("Failed to parse df line: %s", exc)
                continue

        return disks

    async def _read_network(self) -> list[NetworkMetrics]:
        """Read network interface metrics from /proc/net/dev.

        Returns:
            List of NetworkMetrics for each interface.
        """
        content = _read_proc_file(_PROC_NET_DEV)
        if not content:
            return []

        interfaces: list[NetworkMetrics] = []
        for line in content.splitlines()[2:]:  # Skip header lines
            parts = line.split(":")
            if len(parts) != 2:
                continue
            iface = parts[0].strip()
            if iface in ("lo",):
                continue  # Skip loopback
            values = parts[1].split()
            if len(values) < 16:
                continue
            try:
                rx_bytes = int(values[0])
                rx_errs = int(values[2])
                tx_bytes = int(values[8])
                tx_errs = int(values[10])

                interfaces.append(
                    NetworkMetrics(
                        interface=iface,
                        rx_mb=round(rx_bytes / (1024 * 1024), 2),
                        tx_mb=round(tx_bytes / (1024 * 1024), 2),
                        rx_errors=rx_errs,
                        tx_errors=tx_errs,
                    )
                )
            except (ValueError, IndexError) as exc:
                logger.debug("Failed to parse net dev line: %s", exc)
                continue

        return interfaces

    async def _read_gpu(self) -> list[GpuMetrics]:
        """Read GPU metrics via nvidia-smi.

        Returns:
            List of GpuMetrics. Empty if nvidia-smi is unavailable.
        """
        # First get driver version
        driver_result = await safe_run(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"]
        )
        driver_version = ""
        if driver_result.success:
            driver_version = driver_result.stdout.strip().splitlines()[0].strip()

        # Get full GPU metrics
        result = await safe_run([
            "nvidia-smi",
            "--query-gpu=index,name,temperature.gpu,power.draw,power.limit,memory.used,memory.total,utilization.gpu",
            "--format=csv,noheader,nounits",
        ])

        if not result.success:
            logger.debug("nvidia-smi unavailable or failed: %s", result.stderr)
            return []

        gpus: list[GpuMetrics] = []
        for line in result.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 8:
                continue
            try:
                gpus.append(
                    GpuMetrics(
                        index=int(parts[0]),
                        name=parts[1],
                        temperature_c=int(float(parts[2])) if parts[2] else 0,
                        power_draw_w=int(float(parts[3])) if parts[3] else 0,
                        power_limit_w=int(float(parts[4])) if parts[4] else 0,
                        memory_used_mb=int(float(parts[5])) if parts[5] else 0,
                        memory_total_mb=int(float(parts[6])) if parts[6] else 0,
                        utilization_percent=int(float(parts[7])) if parts[7] else 0,
                        driver_version=driver_version,
                    )
                )
            except (ValueError, IndexError) as exc:
                logger.debug("Failed to parse nvidia-smi line: %s", exc)
                continue

        return gpus
