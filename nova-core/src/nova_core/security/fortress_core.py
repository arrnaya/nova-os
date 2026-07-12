"""Security Fortress — defense-in-depth security module for NOVA OS.

The fortress provides layered security controls spanning cryptography, sandboxing,
authentication, threat detection, input validation, integrity monitoring, network
security, policy enforcement, and disaster recovery.

Layers (outer to inner):
  1. Network Guard       — TLS pinning, egress filtering, connection policies
  2. Threat Guardian     — Behavioral anomaly detection, rate limiting
  3. Authentication      — Session management, capability-based access control
  4. Policy Engine       — Configurable security rule evaluation
  5. Input Validator     — Schema validation, sanitization, injection prevention
  6. Integrity Monitor   — File integrity, secure boot checks, tamper detection
  7. Hardened Sandbox    — seccomp, namespaces, cgroups, resource limits
  8. Cryptography        — Argon2, AES-256-GCM, HMAC, secure entropy
  9. Audit & Recovery    — Tamper-resistant audit logging, secure backup

Usage:
    from nova_core.security import SecurityFortress
    fortress = SecurityFortress()
    async with fortress.guard():
        result = await fortress.sandbox.execute(command)
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from nova_core.config import settings

from .audit import AuditLog
from .consent import ConsentManager, DataType
from .encrypted_store import EncryptedStore

# Fortress modules (import lazily to avoid circular deps at module load)
_logger = logging.getLogger("nova_core.security.fortress")


class SecurityFortress:
    """Unified security orchestrator for NOVA OS.

    Initializes and coordinates all security subsystems. Provides a single
    entrypoint for security operations across the entire OS.

    Args:
        nova_home: Base directory for NOVA data (default: ~/.nova).
        policy_file: Optional path to a custom security policy JSON/TOML.
    """

    def __init__(
        self,
        nova_home: Optional[Path] = None,
        policy_file: Optional[Path] = None,
    ) -> None:
        self.nova_home = nova_home or settings.nova_home
        self.policy_file = policy_file

        # Core subsystems (always available)
        self.audit: AuditLog = AuditLog()
        self.store: EncryptedStore = EncryptedStore()
        self.consent: ConsentManager = ConsentManager()

        # Lazy-loaded fortress subsystems
        self._sandbox: Optional[Any] = None
        self._crypto: Optional[Any] = None
        self._auth: Optional[Any] = None
        self._guardian: Optional[Any] = None
        self._validator: Optional[Any] = None
        self._integrity: Optional[Any] = None
        self._network: Optional[Any] = None
        self._policy: Optional[Any] = None
        self._recovery: Optional[Any] = None

        self._initialized: bool = False
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Lazy property accessors
    # ------------------------------------------------------------------

    @property
    def sandbox(self) -> "HardenedSandbox":
        """Hardened process sandbox with seccomp and namespace isolation."""
        if self._sandbox is None:
            from .fortress_sandbox import HardenedSandbox
            self._sandbox = HardenedSandbox(nova_home=self.nova_home)
        return self._sandbox

    @property
    def crypto(self) -> "FortressCrypto":
        """Enhanced cryptographic primitives."""
        if self._crypto is None:
            from .fortress_crypto import FortressCrypto
            self._crypto = FortressCrypto(store=self.store)
        return self._crypto

    @property
    def auth(self) -> "SessionManager":
        """Session and capability-based authentication."""
        if self._auth is None:
            from .fortress_auth import SessionManager
            self._auth = SessionManager(audit=self.audit)
        return self._auth

    @property
    def guardian(self) -> "ThreatGuardian":
        """Behavioral threat detection and anomaly monitoring."""
        if self._guardian is None:
            from .fortress_guardian import ThreatGuardian
            self._guardian = ThreatGuardian(audit=self.audit)
        return self._guardian

    @property
    def validator(self) -> "InputValidator":
        """Input validation and sanitization engine."""
        if self._validator is None:
            from .fortress_validator import InputValidator
            self._validator = InputValidator()
        return self._validator

    @property
    def integrity(self) -> "IntegrityMonitor":
        """File integrity and tamper detection monitor."""
        if self._integrity is None:
            from .fortress_integrity import IntegrityMonitor
            self._integrity = IntegrityMonitor(nova_home=self.nova_home, audit=self.audit)
        return self._integrity

    @property
    def network(self) -> "NetworkGuard":
        """Network security guard with TLS enforcement and egress filtering."""
        if self._network is None:
            from .fortress_network import NetworkGuard
            self._network = NetworkGuard(policy_file=self.policy_file)
        return self._network

    @property
    def policy(self) -> "SecurityPolicyEngine":
        """Configurable security policy engine."""
        if self._policy is None:
            from .fortress_policy import SecurityPolicyEngine
            self._policy = SecurityPolicyEngine(policy_file=self.policy_file)
        return self._policy

    @property
    def recovery(self) -> "DisasterRecovery":
        """Secure backup and disaster recovery."""
        if self._recovery is None:
            from .fortress_recovery import DisasterRecovery
            self._recovery = DisasterRecovery(nova_home=self.nova_home, crypto=self.crypto)
        return self._recovery

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Asynchronously initialize all security subsystems.

        Safe to call multiple times — subsequent calls are no-ops.
        """
        async with self._lock:
            if self._initialized:
                return
            _logger.info("[SecurityFortress] Initializing defense-in-depth layers...")

            # Initialize in dependency order
            await asyncio.to_thread(self.integrity.initialize_baseline)
            self.guardian.start_monitoring()
            self.network.load_policies()
            self.policy.load_rules()

            self._initialized = True
            _logger.info("[SecurityFortress] All layers initialized.")

    async def shutdown(self) -> None:
        """Gracefully shut down all security subsystems."""
        async with self._lock:
            _logger.info("[SecurityFortress] Shutting down security layers...")
            if self._guardian is not None:
                self.guardian.stop_monitoring()
            if self._integrity is not None:
                await asyncio.to_thread(self._integrity.save_state)
            if self._network is not None:
                self._network.close()
            self.audit.close()
            self._initialized = False
            _logger.info("[SecurityFortress] Shutdown complete.")

    # ------------------------------------------------------------------
    # Convenience guards
    # ------------------------------------------------------------------

    @asynccontextmanager
    async def guard(self) -> AsyncIterator["SecurityFortress"]:
        """Async context manager that initializes and cleanly shuts down.

        Usage:
            async with fortress.guard():
                await fortress.sandbox.execute(...)
        """
        await self.initialize()
        try:
            yield self
        finally:
            await self.shutdown()

    def require_consent(self, data_type: DataType) -> bool:
        """Check if user has granted consent for a data type.

        Logs access attempts to the audit log.
        """
        allowed = self.consent.can_send_to_cloud(data_type)
        self.audit.log(
            intent=f"consent_check:{data_type.value}",
            action_type="consent_query",
            details={"data_type": data_type.value, "allowed": allowed},
            reversible=False,
        )
        return allowed

    def check_safety(self, action_description: str) -> dict[str, Any]:
        """Quick safety check for a single action description.

        Returns a dict with 'safe', 'risk_level', and 'reason'.
        """
        from .fortress_policy import RiskLevel

        result = self.policy.evaluate_action(action_description)
        self.audit.log(
            intent="safety_check",
            action_type="safety_screen",
            details={
                "action": action_description,
                "risk_level": result["risk_level"],
                "blocked": result["blocked"],
            },
            reversible=False,
        )
        return result

    # ------------------------------------------------------------------
    # Bulk operations
    # ------------------------------------------------------------------

    async def full_system_scan(self) -> dict[str, Any]:
        """Run a comprehensive security scan across all layers.

        Returns a structured report suitable for display in the NOVA shell.
        """
        _logger.info("[SecurityFortress] Starting full system security scan...")
        report: dict[str, Any] = {
            "scan_time": __import__("datetime").datetime.now().isoformat(),
            "overall_status": "unknown",
            "layers": {},
        }

        # Layer scans
        report["layers"]["integrity"] = await asyncio.to_thread(self.integrity.scan)
        report["layers"]["guardian"] = self.guardian.get_status()
        report["layers"]["network"] = self.network.get_status()
        report["layers"]["policy"] = self.policy.get_status()

        # Determine overall status
        statuses = [v.get("status", "ok") for v in report["layers"].values()]
        if any(s == "critical" for s in statuses):
            report["overall_status"] = "critical"
        elif any(s == "warning" for s in statuses):
            report["overall_status"] = "warning"
        else:
            report["overall_status"] = "ok"

        self.audit.log(
            intent="full_system_scan",
            action_type="security_scan",
            details={"overall_status": report["overall_status"]},
            reversible=False,
        )
        return report
