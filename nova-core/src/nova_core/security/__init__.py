"""Security package for nova-core.

Provides defense-in-depth security for NOVA OS including:
  - Audit logging (audit.py)
  - Encrypted storage (encrypted_store.py)
  - Cloud consent management (consent.py)
  - Security Fortress (fortress_*.py modules)

Usage:
    from nova_core.security import SecurityFortress, AuditLog, EncryptedStore
    fortress = SecurityFortress()
    async with fortress.guard():
        await fortress.sandbox.execute(command)
"""

from .audit import AuditLog
from .consent import ConsentManager, DataType
from .encrypted_store import EncryptedStore

# Fortress modules (import lazily to avoid heavy startup)
# Use fortress_core.SecurityFortress as the primary entrypoint

__all__ = [
    "AuditLog",
    "ConsentManager",
    "DataType",
    "EncryptedStore",
    "SecurityFortress",
]

# Lazy import to avoid loading all fortress submodules at package import time
def __getattr__(name: str):
    if name == "SecurityFortress":
        from .fortress_core import SecurityFortress
        return SecurityFortress
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
