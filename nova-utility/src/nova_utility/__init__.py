"""NOVA OS Utility Generator.

Provides secure dynamic generation of system utilities, shell scripts,
Python scripts, systemd services, cron jobs, and desktop entries.

All generated artifacts pass through a defense-in-depth validation pipeline:
1. Syntactic validation (AST parsing, shellcheck)
2. Static security analysis (dangerous pattern detection)
3. Capability restriction (seccomp, namespace sandboxing)
4. Sandboxed execution testing
5. Audit logging

Example:
    >>> from nova_utility.generator import UtilityGenerator
    >>> gen = UtilityGenerator()
    >>> result = await gen.generate_shell_script(
    ...     name="backup_photos",
    ...     description="Backup Photos to external drive",
    ...     intent="backup ~/Photos to /mnt/external/Photos daily",
    ... )
"""

from .generator import UtilityGenerator
from .validator import SecurityValidator, ValidationResult
from .sandbox import SandboxExecutor
from .audit import UtilityAuditLog
from .templates import TemplateLibrary, UtilityType

__all__ = [
    "UtilityGenerator",
    "SecurityValidator",
    "ValidationResult",
    "SandboxExecutor",
    "UtilityAuditLog",
    "TemplateLibrary",
    "UtilityType",
]

__version__ = "0.1.0"
