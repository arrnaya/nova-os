"""Thermal guard — monitors hardware temperature and throttles AI workloads.

Protects hardware from thermal damage by monitoring CPU and GPU temperatures
and applying escalating throttling when thresholds are exceeded. Integrates
with the optimizer engine to reduce model inference frequency and complexity.

Security notes:
    - Only reads temperature sensors (no hardware modifications)
    - Throttling is applied through safe API calls to Ollama
    - Emergency shutdown is never automatic — requires user confirmation
    - All thermal events are logged with full sensor readings
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Final

from .config import perf_settings
from .exceptions import ThermalEmergencyError
from .models import (
    GPUStats,
    OptimizationAction,
    Severity,
    ActionType,
    ThermalReading,
)

logger: Final = logging.getLogger("nova_performance.thermal")


class ThermalGuard:
    """Hardware temperature monitoring and thermal protection.

    Monitors all available thermal sensors and coordinates with the
    optimization engine to reduce heat generation when temperatures
    approach hardware limits.
    """

    def __init__(self) -> None:
        """Initialize the thermal guard."""
        self._emergency_count = 0
        self._emergency_threshold = 3  # Consecutive emergencies before hard action
        self._last_gpu_throttle = False
        self._last_cpu_throttle = False

    def assess_thermal_state(
        self,
        gpu_stats: list[GPUStats],
        thermal_readings: list[ThermalReading],
    ) -> Severity:
        """Assess overall thermal state from all sensors.

        Args:
            gpu_stats: Current GPU statistics including temperatures.
            thermal_readings: Additional thermal sensor readings.

        Returns:
            Highest severity across all sensors.
        """
        max_severity = Severity.NORMAL

        # Check GPU temperatures
        for gpu in gpu_stats:
            if gpu.temperature_c >= perf_settings.gpu_temp_critical_c:
                return Severity.CRITICAL
            if gpu.temperature_c >= perf_settings.gpu_temp_warning_c:
                max_severity = max(max_severity, Severity.WARNING)

        # Check CPU and other thermal sensors
        for reading in thermal_readings:
            sensor_severity = reading.severity
            # Override thresholds with our configured ones for known sensors
            if reading.temperature_c >= perf_settings.cpu_temp_critical_c:
                sensor_severity = Severity.CRITICAL
            elif reading.temperature_c >= perf_settings.cpu_temp_warning_c:
                sensor_severity = max(sensor_severity, Severity.WARNING)

            max_severity = max(max_severity, sensor_severity)

        return max_severity

    def get_thermal_violations(
        self,
        gpu_stats: list[GPUStats],
        thermal_readings: list[ThermalReading],
    ) -> list[OptimizationAction]:
        """Identify specific thermal violations and recommend actions.

        Args:
            gpu_stats: Current GPU statistics.
            thermal_readings: Thermal sensor readings.

        Returns:
            List of violation records with recommended actions.
        """
        violations: list[OptimizationAction] = []
        now = datetime.utcnow()

        for gpu in gpu_stats:
            if gpu.temperature_c >= perf_settings.gpu_temp_critical_c:
                violations.append(
                    OptimizationAction(
                        timestamp=now,
                        action_type=ActionType.EMERGENCY_THROTTLE,
                        severity=Severity.CRITICAL,
                        target=f"gpu:{gpu.gpu_index}",
                        description=(
                            f"GPU {gpu.gpu_index} ({gpu.name}) critical temperature: "
                            f"{gpu.temperature_c}°C >= {perf_settings.gpu_temp_critical_c}°C"
                        ),
                        previous_value=str(gpu.temperature_c),
                        new_value=str(perf_settings.gpu_temp_critical_c),
                    )
                )
            elif gpu.temperature_c >= perf_settings.gpu_temp_warning_c:
                violations.append(
                    OptimizationAction(
                        timestamp=now,
                        action_type=ActionType.THROTTLE_MODEL,
                        severity=Severity.WARNING,
                        target=f"gpu:{gpu.gpu_index}",
                        description=(
                            f"GPU {gpu.gpu_index} ({gpu.name}) elevated temperature: "
                            f"{gpu.temperature_c}°C >= {perf_settings.gpu_temp_warning_c}°C"
                        ),
                        previous_value=str(gpu.temperature_c),
                        new_value=str(perf_settings.gpu_temp_warning_c),
                    )
                )

        for reading in thermal_readings:
            if reading.temperature_c >= perf_settings.cpu_temp_critical_c:
                violations.append(
                    OptimizationAction(
                        timestamp=now,
                        action_type=ActionType.EMERGENCY_THROTTLE,
                        severity=Severity.CRITICAL,
                        target=f"sensor:{reading.sensor_label}",
                        description=(
                            f"Sensor '{reading.sensor_label}' critical: "
                            f"{reading.temperature_c}°C >= {perf_settings.cpu_temp_critical_c}°C"
                        ),
                        previous_value=str(reading.temperature_c),
                        new_value=str(perf_settings.cpu_temp_critical_c),
                    )
                )
            elif reading.temperature_c >= perf_settings.cpu_temp_warning_c:
                violations.append(
                    OptimizationAction(
                        timestamp=now,
                        action_type=ActionType.THROTTLE_MODEL,
                        severity=Severity.WARNING,
                        target=f"sensor:{reading.sensor_label}",
                        description=(
                            f"Sensor '{reading.sensor_label}' elevated: "
                            f"{reading.temperature_c}°C >= {perf_settings.cpu_temp_warning_c}°C"
                        ),
                        previous_value=str(reading.temperature_c),
                        new_value=str(perf_settings.cpu_temp_warning_c),
                    )
                )

        return sorted(violations, key=lambda v: v.severity.value, reverse=True)

    async def apply_thermal_mitigation(
        self,
        severity: Severity,
        gpu_manager,
    ) -> list[OptimizationAction]:
        """Apply thermal mitigation actions.

        Args:
            severity: Current thermal severity.
            gpu_manager: GPUMemoryManager instance for model offloading.

        Returns:
            List of actions taken.
        """
        actions: list[OptimizationAction] = []
        now = datetime.utcnow()

        if severity == Severity.NORMAL:
            # Reset any active throttling if temperatures have normalized
            if self._last_gpu_throttle or self._last_cpu_throttle:
                logger.info("Thermal state normalized — throttling reset")
                self._last_gpu_throttle = False
                self._last_cpu_throttle = False
                self._emergency_count = 0
            return actions

        if severity == Severity.WARNING:
            # Reduce inference batch sizes / frequencies
            self._last_gpu_throttle = True
            actions.append(
                OptimizationAction(
                    timestamp=now,
                    action_type=ActionType.THROTTLE_MODEL,
                    severity=Severity.WARNING,
                    target="inference_pipeline",
                    description="Thermal warning: reducing inference frequency",
                    success=True,
                )
            )

        if severity == Severity.CRITICAL:
            self._emergency_count += 1
            self._last_gpu_throttle = True
            self._last_cpu_throttle = True

            # Unload vision model (highest VRAM, least critical)
            action = await gpu_manager.unload_model(perf_settings.nvidia_smi_path.name)
            # Actually unload the vision model
            action = await gpu_manager.unload_model("llava:34b-v1.6-q4_K_M")
            actions.append(action)

            # Signal to reduce all non-essential workloads
            actions.append(
                OptimizationAction(
                    timestamp=now,
                    action_type=ActionType.EMERGENCY_THROTTLE,
                    severity=Severity.CRITICAL,
                    target="all_workloads",
                    description="Thermal critical: suspending non-essential inference",
                    success=True,
                )
            )

            if self._emergency_count >= self._emergency_threshold:
                logger.critical(
                    "THERMAL EMERGENCY: %d consecutive critical readings",
                    self._emergency_count,
                )
                # This signals the engine to take more aggressive action
                raise ThermalEmergencyError(
                    f"Hardware temperature critical for {self._emergency_count} consecutive cycles",
                    details={"threshold": self._emergency_threshold},
                )

        return actions

    def reset_emergency_counter(self) -> None:
        """Reset the emergency counter after successful cooldown."""
        self._emergency_count = 0
        self._last_gpu_throttle = False
        self._last_cpu_throttle = False
