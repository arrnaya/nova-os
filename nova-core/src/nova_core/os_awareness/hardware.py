"""Hardware health monitoring for NOVA OS.

Monitors hardware sensors including CPU/GPU temperatures, fan speeds, and
voltage readings using lm-sensors (sensors command) and NVIDIA SMI.
All operations are read-only and use safe subprocess calls.
"""

from __future__ import annotations

import asyncio
import glob
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from .utils import safe_run

logger = logging.getLogger("nova_core.os_awareness.hardware")

# Regex patterns for parsing sensors output
_TEMP_RE: Final[re.Pattern] = re.compile(
    r"^(.*?):\s+\+?([\d.]+)°C\s+.*"
)
_FAN_RE: Final[re.Pattern] = re.compile(
    r"^(.*?):\s+([\d.]+)\s+RPM\s+.*"
)
_VOLTAGE_RE: Final[re.Pattern] = re.compile(
    r"^(.*?):\s+([\d.]+)\s+V\s+.*"
)

# Critical temperature thresholds (Celsius)
_CPU_TEMP_CRITICAL: Final[float] = 85.0
_CPU_TEMP_WARNING: Final[float] = 70.0
_GPU_TEMP_CRITICAL: Final[float] = 83.0
_GPU_TEMP_WARNING: Final[float] = 75.0


@dataclass(frozen=True, slots=True)
class SensorReading:
    """A single sensor reading.

    Attributes:
        name: Human-readable sensor name.
        value: Current value.
        unit: Unit of measurement ("°C", "RPM", "V", etc.).
        critical: Critical threshold if applicable.
        warning: Warning threshold if applicable.
    """

    name: str = ""
    value: float = 0.0
    unit: str = ""
    critical: float | None = None
    warning: float | None = None


@dataclass(frozen=True, slots=True)
class CpuThermal:
    """CPU thermal state.

    Attributes:
        package_temp_c: CPU package temperature in Celsius.
        core_temps_c: Per-core temperatures.
        throttled: Whether CPU thermal throttling is active.
    """

    package_temp_c: float = 0.0
    core_temps_c: dict[int, float] = field(default_factory=dict)
    throttled: bool = False


@dataclass(frozen=True, slots=True)
class GpuThermal:
    """GPU thermal state.

    Attributes:
        temperature_c: GPU temperature in Celsius.
        power_draw_w: Current power draw in Watts.
        fan_speed_percent: Fan speed as percentage.
    """

    temperature_c: float = 0.0
    power_draw_w: float = 0.0
    fan_speed_percent: int = 0


@dataclass(frozen=True, slots=True)
class HardwareSnapshot:
    """Complete hardware health snapshot.

    Attributes:
        cpu: CPU thermal state.
        gpus: List of GPU thermal states.
        fans: List of fan sensor readings.
        voltages: List of voltage sensor readings.
        other_sensors: Other miscellaneous sensor readings.
        overall_healthy: Whether all temperatures are within safe limits.
        timestamp_iso: ISO-8601 timestamp.
    """

    cpu: CpuThermal = field(default_factory=CpuThermal)
    gpus: list[GpuThermal] = field(default_factory=list)
    fans: list[SensorReading] = field(default_factory=list)
    voltages: list[SensorReading] = field(default_factory=list)
    other_sensors: list[SensorReading] = field(default_factory=list)
    overall_healthy: bool = True
    timestamp_iso: str = ""


class HardwareMonitor:
    """Hardware health monitor using lm-sensors and NVIDIA SMI.

    Collects thermal, fan, and voltage data without modifying any hardware
    settings. All operations are read-only.

    Example:
        monitor = HardwareMonitor()
        snapshot = await monitor.snapshot()
        if not snapshot.overall_healthy:
            print("Hardware thermal warning!")
    """

    async def snapshot(self) -> HardwareSnapshot:
        """Capture a complete hardware health snapshot.

        Returns:
            HardwareSnapshot with all current sensor data.
        """
        from datetime import datetime, timezone

        timestamp = datetime.now(timezone.utc).isoformat()

        # Run independent checks concurrently
        sensors_task = asyncio.create_task(self._read_lm_sensors())
        nvidia_task = asyncio.create_task(self._read_nvidia_thermal())
        throttle_task = asyncio.create_task(self._check_cpu_throttle())

        sensors_data, gpu_data, throttled = await asyncio.gather(
            sensors_task, nvidia_task, throttle_task
        )

        # Extract CPU temp from sensors data
        cpu_temp = 0.0
        core_temps: dict[int, float] = {}
        for s in sensors_data:
            if s.unit == "°C" and "package" in s.name.lower() or "tdie" in s.name.lower():
                cpu_temp = max(cpu_temp, s.value)
            elif s.unit == "°C" and "core" in s.name.lower():
                match = re.search(r"core\s*(\d+)", s.name.lower())
                if match:
                    core_temps[int(match.group(1))] = s.value

        overall_healthy = True
        if cpu_temp >= _CPU_TEMP_CRITICAL:
            overall_healthy = False
        for gpu in gpu_data:
            if gpu.temperature_c >= _GPU_TEMP_CRITICAL:
                overall_healthy = False

        # Partition sensors into categories
        fans = [s for s in sensors_data if s.unit == "RPM"]
        voltages = [s for s in sensors_data if s.unit == "V"]
        other = [s for s in sensors_data if s.unit not in ("RPM", "V", "°C")]
        temps = [s for s in sensors_data if s.unit == "°C"]
        other.extend(temps)

        return HardwareSnapshot(
            cpu=CpuThermal(
                package_temp_c=round(cpu_temp, 1),
                core_temps_c=core_temps,
                throttled=throttled,
            ),
            gpus=gpu_data,
            fans=fans,
            voltages=voltages,
            other_sensors=other,
            overall_healthy=overall_healthy,
            timestamp_iso=timestamp,
        )

    async def _read_lm_sensors(self) -> list[SensorReading]:
        """Read sensor data from lm-sensors.

        Returns:
            List of SensorReading objects.
        """
        result = await safe_run(["sensors", "-u"], timeout=10.0)
        if not result.success:
            result = await safe_run(["sensors"], timeout=10.0)

        if not result.success:
            logger.debug("sensors command unavailable: %s", result.stderr)
            return []

        readings: list[SensorReading] = []
        current_chip = ""

        for line in result.stdout.splitlines():
            line_stripped = line.strip()
            if not line_stripped:
                continue

            if not line.startswith(" ") and line_stripped.endswith(":"):
                current_chip = line_stripped[:-1]
                continue

            temp_match = _TEMP_RE.match(line)
            if temp_match:
                name = f"{current_chip} {temp_match.group(1)}".strip()
                readings.append(
                    SensorReading(
                        name=name,
                        value=float(temp_match.group(2)),
                        unit="°C",
                        critical=_CPU_TEMP_CRITICAL if "cpu" in name.lower() else None,
                        warning=_CPU_TEMP_WARNING if "cpu" in name.lower() else None,
                    )
                )
                continue

            fan_match = _FAN_RE.match(line)
            if fan_match:
                name = f"{current_chip} {fan_match.group(1)}".strip()
                readings.append(
                    SensorReading(
                        name=name,
                        value=float(fan_match.group(2)),
                        unit="RPM",
                    )
                )
                continue

            volt_match = _VOLTAGE_RE.match(line)
            if volt_match:
                name = f"{current_chip} {volt_match.group(1)}".strip()
                readings.append(
                    SensorReading(
                        name=name,
                        value=float(volt_match.group(2)),
                        unit="V",
                    )
                )
                continue

            if "_input:" in line or "_value:" in line:
                parts = line_stripped.split(":")
                if len(parts) == 2:
                    key = parts[0].strip()
                    try:
                        val = float(parts[1].strip())
                    except ValueError:
                        continue

                    if "temp" in key.lower():
                        name = f"{current_chip} {key}"
                        readings.append(
                            SensorReading(name=name, value=val, unit="°C")
                        )
                    elif "fan" in key.lower():
                        name = f"{current_chip} {key}"
                        readings.append(
                            SensorReading(name=name, value=val, unit="RPM")
                        )
                    elif "in" in key.lower():
                        name = f"{current_chip} {key}"
                        readings.append(
                            SensorReading(name=name, value=val, unit="V")
                        )

        return readings

    async def _read_nvidia_thermal(self) -> list[GpuThermal]:
        """Read NVIDIA GPU thermal data.

        Returns:
            List of GpuThermal objects. Empty if nvidia-smi is unavailable.
        """
        result = await safe_run([
            "nvidia-smi",
            "--query-gpu=temperature.gpu,power.draw,fan.speed",
            "--format=csv,noheader,nounits",
        ])

        if not result.success:
            return []

        gpu_data: list[GpuThermal] = []
        for line in result.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 3:
                continue
            try:
                temp = float(parts[0]) if parts[0] else 0.0
                power = float(parts[1]) if parts[1] else 0.0
                fan = int(float(parts[2])) if parts[2] else 0

                gpu_data.append(
                    GpuThermal(
                        temperature_c=temp,
                        power_draw_w=power,
                        fan_speed_percent=fan,
                    )
                )
            except (ValueError, IndexError) as exc:
                logger.debug("Failed to parse nvidia thermal line: %s", exc)
                continue

        return gpu_data

    async def _check_cpu_throttle(self) -> bool:
        """Check if CPU thermal throttling is active.

        Reads /sys/devices/system/cpu/cpu*/thermal_throttle/* if available.

        Returns:
            True if any core has reported thermal throttling.
        """
        throttle_files = glob.glob(
            "/sys/devices/system/cpu/cpu*/thermal_throttle/core_throttle_count"
        )
        if not throttle_files:
            return False

        try:
            for fpath in throttle_files:
                content = Path(fpath).read_text(encoding="utf-8").strip()
                if content and int(content) > 0:
                    return True
        except (OSError, ValueError) as exc:
            logger.debug("Failed to read throttle status: %s", exc)

        return False
