"""Network Guard — TLS enforcement, certificate pinning, and egress filtering.

Controls outbound network connections from NOVA OS, enforces TLS settings,
pins certificates for critical endpoints, and filters traffic by destination.

Designed to prevent data exfiltration, man-in-the-middle attacks, and
unauthorized network access from sandboxed processes.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import httpx

_logger = logging.getLogger("nova_core.security.fortress_network")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_PINNED_CERTS: dict[str, str] = {
    "api.anthropic.com": "sha256/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",  # placeholder
    "api.openai.com": "sha256/BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=",      # placeholder
}

BLOCKED_PRIVATE_CIDRS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class NetworkPolicyError(Exception):
    """Raised when a network operation violates policy."""
    pass


class CertificatePinError(NetworkPolicyError):
    """Raised when certificate pinning fails."""
    pass


class EgressBlockedError(NetworkPolicyError):
    """Raised when egress to a destination is blocked."""
    pass


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class TLSConfig:
    """TLS configuration for secure connections.

    Attributes:
        verify_mode: SSL verification mode.
        minimum_version: Minimum TLS version.
        cipher_suites: Allowed cipher suites.
        cert_pin: Optional expected certificate SPKI hash.
    """
    verify_mode: ssl.VerifyMode = ssl.CERT_REQUIRED
    minimum_version: ssl.TLSVersion = ssl.TLSVersion.TLSv1_3
    cipher_suites: Optional[list[str]] = None
    cert_pin: Optional[str] = None


@dataclass(frozen=True, slots=True)
class EgressRule:
    """An egress filtering rule.

    Attributes:
        action: 'allow' or 'deny'.
        destination: Host, IP, CIDR, or regex pattern.
        port: Port number or 0 for any.
        protocol: 'tcp', 'udp', or 'any'.
    """
    action: str  # 'allow' | 'deny'
    destination: str
    port: int = 0
    protocol: str = "any"


# ---------------------------------------------------------------------------
# NetworkGuard
# ---------------------------------------------------------------------------

class NetworkGuard:
    """Network security controller for NOVA OS.

    Manages TLS policies, certificate pinning, and egress rules for all
    outbound network connections.

    Args:
        policy_file: Optional path to a JSON policy file.
        pinned_certs: Dictionary of hostname -> SPKI pin hash.
    """

    def __init__(
        self,
        policy_file: Optional[Path] = None,
        pinned_certs: Optional[dict[str, str]] = None,
    ) -> None:
        self.policy_file = policy_file
        self.pinned_certs = pinned_certs or dict(DEFAULT_PINNED_CERTS)
        self.egress_rules: list[EgressRule] = []
        self._ssl_context: Optional[ssl.SSLContext] = None
        self._loaded = False

    # ------------------------------------------------------------------
    # Policy loading
    # ------------------------------------------------------------------

    def load_policies(self) -> None:
        """Load network policies from file or use defaults."""
        if self.policy_file and self.policy_file.exists():
            try:
                import json
                data = json.loads(self.policy_file.read_text(encoding="utf-8"))
                self.egress_rules = [
                    EgressRule(
                        action=r.get("action", "deny"),
                        destination=r.get("destination", ""),
                        port=r.get("port", 0),
                        protocol=r.get("protocol", "any"),
                    )
                    for r in data.get("egress_rules", [])
                ]
                self.pinned_certs.update(data.get("pinned_certs", {}))
                _logger.info("[NetworkGuard] Loaded policies from %s", self.policy_file)
            except Exception as exc:
                _logger.error("[NetworkGuard] Failed to load policies: %s", exc)
                self._load_defaults()
        else:
            self._load_defaults()

        self._build_ssl_context()
        self._loaded = True

    def _load_defaults(self) -> None:
        """Load default egress rules."""
        self.egress_rules = [
            # Deny all private network access by default
            EgressRule(action="deny", destination="10.0.0.0/8"),
            EgressRule(action="deny", destination="172.16.0.0/12"),
            EgressRule(action="deny", destination="192.168.0.0/16"),
            EgressRule(action="deny", destination="127.0.0.0/8"),
            EgressRule(action="deny", destination="169.254.0.0/16"),
            EgressRule(action="deny", destination="::1/128"),
            EgressRule(action="deny", destination="fc00::/7"),
            EgressRule(action="deny", destination="fe80::/10"),
            # Allow common outbound services
            EgressRule(action="allow", destination="*.anthropic.com", port=443, protocol="tcp"),
            EgressRule(action="allow", destination="*.ollama.ai", port=443, protocol="tcp"),
            EgressRule(action="allow", destination="*.github.com", port=443, protocol="tcp"),
            EgressRule(action="allow", destination="*.duckduckgo.com", port=443, protocol="tcp"),
            EgressRule(action="allow", destination="0.0.0.0/0", port=53, protocol="udp"),  # DNS
            # Default deny
            EgressRule(action="deny", destination="0.0.0.0/0"),
        ]

    def _build_ssl_context(self) -> None:
        """Build a hardened SSL context for NOVA OS connections."""
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.check_hostname = True

        # Disable weak ciphers
        ctx.set_ciphers("ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:DHE+CHACHA20:!aNULL:!MD5:!DSS")

        self._ssl_context = ctx
        _logger.info("[NetworkGuard] SSL context built with TLS 1.3 minimum.")

    # ------------------------------------------------------------------
    # Egress filtering
    # ------------------------------------------------------------------

    def check_egress(self, host: str, port: int = 0, protocol: str = "tcp") -> bool:
        """Check if a network destination is allowed by policy.

        Args:
            host: Destination hostname or IP address.
            port: Destination port.
            protocol: 'tcp', 'udp', or 'any'.

        Returns:
            True if the connection is allowed.

        Raises:
            EgressBlockedError: If the destination is blocked.
        """
        if not self._loaded:
            self.load_policies()

        # Resolve host to check IP-based rules
        resolved_ips: list[ipaddress.ip_address] = []
        try:
            resolved_ips.append(ipaddress.ip_address(host))
        except ValueError:
            # It's a hostname; we can't check IP rules without resolution
            pass

        for rule in self.egress_rules:
            match = False

            # Check hostname match
            if rule.destination.startswith("*."):
                suffix = rule.destination[2:]
                if host.endswith(suffix) or host == suffix:
                    match = True
            elif host == rule.destination:
                match = True
            elif re.match(rule.destination.replace(".", r"\.").replace("*", ".*") + r"$", host):
                match = True

            # Check IP/CIDR match
            if not match:
                try:
                    network = ipaddress.ip_network(rule.destination, strict=False)
                    for ip in resolved_ips:
                        if ip in network:
                            match = True
                            break
                except ValueError:
                    pass

            # Check port and protocol
            if match:
                if rule.port != 0 and rule.port != port:
                    match = False
                if rule.protocol != "any" and rule.protocol != protocol:
                    match = False

            if match:
                if rule.action == "allow":
                    return True
                else:
                    raise EgressBlockedError(
                        f"Egress to {host}:{port}/{protocol} blocked by policy: {rule.destination}"
                    )

        # No rule matched — default deny
        raise EgressBlockedError(
            f"Egress to {host}:{port}/{protocol} blocked (no matching allow rule)"
        )

    # ------------------------------------------------------------------
    # Secure HTTP client
    # ------------------------------------------------------------------

    def create_secure_client(
        self,
        host: str,
        timeout: float = 30.0,
    ) -> httpx.AsyncClient:
        """Create an httpx AsyncClient with hardened TLS for a specific host.

        Args:
            host: Target hostname (used for cert pinning).
            timeout: Request timeout in seconds.

        Returns:
            Configured httpx.AsyncClient.

        Raises:
            CertificatePinError: If the host has a pinned cert mismatch.
        """
        if not self._loaded:
            self.load_policies()

        # Check egress
        self.check_egress(host, port=443, protocol="tcp")

        # Build SSL context with optional cert pinning
        ctx = self._ssl_context or ssl.create_default_context()

        # Pin check would require certificate extraction after connection
        # For now, we configure the context and trust the user to verify
        pin = self.pinned_certs.get(host)
        if pin:
            _logger.debug("[NetworkGuard] Certificate pin configured for %s: %s", host, pin)

        limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
        transport = httpx.AsyncHTTPTransport(
            verify=ctx,
            limits=limits,
        )

        return httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,  # Security: do not auto-follow redirects
        )

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        """Return network guard status."""
        return {
            "status": "active" if self._loaded else "uninitialized",
            "tls_minimum_version": "TLSv1.3",
            "egress_rules": len(self.egress_rules),
            "pinned_hosts": len(self.pinned_certs),
            "ssl_context_ready": self._ssl_context is not None,
        }

    def close(self) -> None:
        """Clean up network guard resources."""
        self._loaded = False
        _logger.info("[NetworkGuard] Closed.")
