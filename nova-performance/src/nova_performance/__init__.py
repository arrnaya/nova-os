"""NOVA Performance Optimizer — AI-native system performance management.

This module provides defense-in-depth performance optimization for NOVA OS,
monitoring CPU, GPU, memory, and thermal resources while ensuring the AI
runtime layer maintains optimal inference performance without compromising
system stability.

Security model:
    - All subprocess calls use allow-listed commands only
    - Resource limits are enforced with hard caps
    - Privilege escalation is never used — operates within user bounds
    - All state mutations are logged to the audit system
    - Configuration is immutable after initialization
"""

__version__ = "0.1.0"
__all__ = [
    "PerformanceEngine",
    "ResourceMonitor",
    "GPUMemoryManager",
    "CPUScheduler",
    "MemoryPressureHandler",
    "ThermalGuard",
    "ServiceGuardian",
    "CacheOptimizer",
    "ModelPerformanceTuner",
]

from .optimizer_engine import PerformanceEngine
from .monitor import ResourceMonitor
from .gpu_manager import GPUMemoryManager
from .cpu_scheduler import CPUScheduler
from .memory_pressure import MemoryPressureHandler
from .thermal_guard import ThermalGuard
from .service_guardian import ServiceGuardian
from .cache_optimizer import CacheOptimizer
from .model_tuner import ModelPerformanceTuner
