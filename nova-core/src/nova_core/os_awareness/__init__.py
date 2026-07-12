"""OS Awareness package for NOVA Core.

Provides real-time system monitoring capabilities including resource usage,
process tracking, security posture assessment, and hardware health monitoring.
All data is collected locally with defense-in-depth security principles.
"""

from .hardware import HardwareMonitor, HardwareSnapshot
from .processes import ProcessMonitor, ServiceStatus
from .resources import ResourceMonitor, ResourceSnapshot
from .security import SecurityMonitor, SecuritySnapshot
from .state import SystemState, SystemStateSnapshot

__all__ = [
    "HardwareMonitor",
    "HardwareSnapshot",
    "ProcessMonitor",
    "ServiceStatus",
    "ResourceMonitor",
    "ResourceSnapshot",
    "SecurityMonitor",
    "SecuritySnapshot",
    "SystemState",
    "SystemStateSnapshot",
]
