"""Custom exceptions for the NOVA Performance Optimizer.

All exceptions inherit from NovaPerformanceError for unified handling.
Security-sensitive operations raise specific subclasses to enable
granular error handling and logging.
"""

from __future__ import annotations


class NovaPerformanceError(Exception):
    """Base exception for all performance optimizer errors."""

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ResourceAccessError(NovaPerformanceError):
    """Failed to access or read system resource information.

    This is typically raised when sysfs, /proc, or nvidia-smi
    cannot be accessed due to permissions or missing hardware.
    """


class InvalidConfigurationError(NovaPerformanceError):
    """Configuration validation failed or values are inconsistent."""


class OptimizationError(NovaPerformanceError):
    """An optimization action failed to execute.

    The action may have partially succeeded or been rolled back.
    Check details for the specific subsystem that failed.
    """


class SecurityViolationError(NovaPerformanceError):
    """A requested operation violates the security policy.

    This is raised when an action would:
    - Exceed hard resource caps
    - Attempt to modify protected system processes
    - Require privilege escalation
    - Access disallowed paths or commands
    """


class ServiceNotFoundError(NovaPerformanceError):
    """The requested systemd service was not found."""


class ThermalEmergencyError(NovaPerformanceError):
    """Hardware temperature exceeded emergency threshold.

    All non-essential AI workloads should be suspended immediately.
    """


class MemoryExhaustedError(NovaPerformanceError):
    """System memory is critically low and optimizations failed."""
