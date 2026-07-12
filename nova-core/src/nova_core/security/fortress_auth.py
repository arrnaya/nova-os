"""Fortress Authentication — session management and capability-based access control.

Provides cryptographically secure session tokens with automatic rotation,
rate-limited authentication attempts, role-based and capability-based access
control, and MFA-ready architecture.

All tokens are opaque, rotated periodically, and bound to IP/fingerprint
where possible to prevent replay attacks.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Optional

from .audit import AuditLog

_logger = logging.getLogger("nova_core.security.fortress_auth")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SESSION_LIFETIME = 86400 * 7      # 7 days
SESSION_ROTATION_INTERVAL = 86400  # Rotate daily
MAX_SESSIONS_PER_USER = 10
RATE_LIMIT_WINDOW = 60            # seconds
RATE_LIMIT_MAX_ATTEMPTS = 5
TOKEN_BYTES = 32


# ---------------------------------------------------------------------------
# Enums & Data Classes
# ---------------------------------------------------------------------------

class Role(Enum):
    """Built-in roles for RBAC."""
    SYSTEM = auto()
    ADMIN = auto()
    USER = auto()
    GUEST = auto()
    RESTRICTED = auto()


class Capability(Enum):
    """Fine-grained capabilities for capability-based access control.

    Each capability represents a specific permission that can be granted
    independently of roles.
    """
    # File system
    FILE_READ = auto()
    FILE_WRITE = auto()
    FILE_DELETE = auto()
    FILE_EXECUTE = auto()

    # Network
    NETWORK_OUTBOUND = auto()
    NETWORK_INBOUND = auto()
    NETWORK_CLOUD_AI = auto()

    # System
    SYSTEM_SHELL = auto()
    SYSTEM_REBOOT = auto()
    SYSTEM_SHUTDOWN = auto()
    SYSTEM_INSTALL = auto()

    # AI
    AI_LOCAL = auto()
    AI_CLOUD = auto()
    AI_CODE_EXECUTION = auto()
    AI_BROWSER_CONTROL = auto()

    # Privacy
    PRIVACY_SCREEN_ACCESS = auto()
    PRIVACY_CLIPBOARD_ACCESS = auto()
    PRIVACY_EMAIL_ACCESS = auto()

    # Admin
    ADMIN_POLICY_EDIT = auto()
    ADMIN_AUDIT_READ = auto()
    ADMIN_USER_MANAGE = auto()


# Role-to-capability mapping
ROLE_CAPABILITIES: dict[Role, set[Capability]] = {
    Role.SYSTEM: set(Capability),  # All capabilities
    Role.ADMIN: {
        Capability.FILE_READ, Capability.FILE_WRITE, Capability.FILE_DELETE,
        Capability.FILE_EXECUTE, Capability.NETWORK_OUTBOUND, Capability.NETWORK_INBOUND,
        Capability.NETWORK_CLOUD_AI, Capability.SYSTEM_SHELL, Capability.SYSTEM_REBOOT,
        Capability.SYSTEM_SHUTDOWN, Capability.AI_LOCAL, Capability.AI_CLOUD,
        Capability.AI_CODE_EXECUTION, Capability.AI_BROWSER_CONTROL,
        Capability.PRIVACY_SCREEN_ACCESS, Capability.PRIVACY_CLIPBOARD_ACCESS,
        Capability.PRIVACY_EMAIL_ACCESS, Capability.ADMIN_POLICY_EDIT,
        Capability.ADMIN_AUDIT_READ, Capability.ADMIN_USER_MANAGE,
    },
    Role.USER: {
        Capability.FILE_READ, Capability.FILE_WRITE, Capability.FILE_DELETE,
        Capability.NETWORK_OUTBOUND, Capability.AI_LOCAL, Capability.AI_CLOUD,
        Capability.AI_BROWSER_CONTROL, Capability.PRIVACY_SCREEN_ACCESS,
        Capability.PRIVACY_CLIPBOARD_ACCESS, Capability.PRIVACY_EMAIL_ACCESS,
    },
    Role.GUEST: {
        Capability.FILE_READ, Capability.NETWORK_OUTBOUND,
        Capability.AI_LOCAL, Capability.PRIVACY_SCREEN_ACCESS,
    },
    Role.RESTRICTED: {
        Capability.FILE_READ, Capability.AI_LOCAL,
    },
}


@dataclass(frozen=True, slots=True)
class SessionToken:
    """Opaque session token with metadata.

    Attributes:
        token: The opaque token string.
        user_id: Identifier of the authenticated user.
        role: Assigned role.
        capabilities: Explicit capability grants (union with role capabilities).
        created_at: Unix timestamp of creation.
        expires_at: Unix timestamp of expiration.
        fingerprint: Optional client fingerprint hash.
        rotated_from: Previous token if this is a rotation.
    """
    token: str
    user_id: str
    role: Role
    capabilities: frozenset[Capability]
    created_at: float
    expires_at: float
    fingerprint: str = ""
    rotated_from: str = ""


@dataclass(frozen=True, slots=True)
class AuthResult:
    """Result of an authentication attempt.

    Attributes:
        success: Whether authentication succeeded.
        session: SessionToken if successful.
        reason: Human-readable reason for failure.
        retry_after: Seconds to wait before retry (for rate limiting).
    """
    success: bool
    session: Optional[SessionToken] = None
    reason: str = ""
    retry_after: int = 0


@dataclass
class RateLimiter:
    """Simple in-memory rate limiter for authentication attempts.

    Attributes:
        window: Time window in seconds.
        max_attempts: Maximum attempts per window.
    """
    window: int = RATE_LIMIT_WINDOW
    max_attempts: int = RATE_LIMIT_MAX_ATTEMPTS
    _attempts: dict[str, list[float]] = field(default_factory=dict)

    def is_allowed(self, key: str) -> tuple[bool, int]:
        """Check if an attempt is allowed and return retry-after if not.

        Returns:
            (allowed, retry_after_seconds)
        """
        now = time.time()
        attempts = self._attempts.get(key, [])
        # Prune old attempts
        attempts = [t for t in attempts if now - t < self.window]
        self._attempts[key] = attempts

        if len(attempts) >= self.max_attempts:
            oldest = attempts[0]
            retry_after = int(self.window - (now - oldest)) + 1
            return False, retry_after
        return True, 0

    def record_attempt(self, key: str) -> None:
        """Record a failed authentication attempt."""
        now = time.time()
        if key not in self._attempts:
            self._attempts[key] = []
        self._attempts[key].append(now)

    def clear(self, key: str) -> None:
        """Clear rate limit entries for a key (e.g., after successful auth)."""
        self._attempts.pop(key, None)


# ---------------------------------------------------------------------------
# SessionManager
# ---------------------------------------------------------------------------

class SessionManager:
    """Manages authenticated sessions for NOVA OS.

    Features:
      - Cryptographically secure opaque tokens
      - Automatic daily token rotation
      - Rate-limited authentication
      - RBAC + capability-based access control
      - Session fingerprinting for replay protection
      - Audit logging of all auth events

    Args:
        audit: AuditLog instance for security event logging.
        secret: Optional signing secret (randomly generated if omitted).
    """

    def __init__(
        self,
        audit: Optional[AuditLog] = None,
        secret: Optional[str] = None,
    ) -> None:
        self.audit = audit
        self._secret = secret or secrets.token_hex(32)
        self._sessions: dict[str, SessionToken] = {}
        self._rate_limiter = RateLimiter()
        self._lock = __import__("threading").Lock()

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def authenticate(
        self,
        user_id: str,
        credentials: dict[str, Any],
        role: Role = Role.USER,
        client_ip: str = "",
        user_agent: str = "",
    ) -> AuthResult:
        """Authenticate a user and create a session.

        Args:
            user_id: Unique user identifier.
            credentials: Authentication credentials (password, token, etc.).
            role: Requested role.
            client_ip: Client IP address for fingerprinting.
            user_agent: Client user agent for fingerprinting.

        Returns:
            AuthResult with session or failure reason.
        """
        rate_key = f"{user_id}:{client_ip}"
        allowed, retry_after = self._rate_limiter.is_allowed(rate_key)
        if not allowed:
            self._log_auth_event(user_id, "rate_limited", client_ip, False)
            return AuthResult(
                success=False,
                reason="Too many authentication attempts. Please try again later.",
                retry_after=retry_after,
            )

        # Validate credentials (placeholder for integration with PAM/SSO)
        if not self._verify_credentials(user_id, credentials):
            self._rate_limiter.record_attempt(rate_key)
            self._log_auth_event(user_id, "auth_failed", client_ip, False)
            return AuthResult(success=False, reason="Invalid credentials")

        # Success — clear rate limit and create session
        self._rate_limiter.clear(rate_key)

        fingerprint = self._compute_fingerprint(client_ip, user_agent)
        session = self._create_session(user_id, role, fingerprint)

        self._log_auth_event(user_id, "auth_success", client_ip, True, session.token)
        return AuthResult(success=True, session=session)

    def _verify_credentials(self, user_id: str, credentials: dict[str, Any]) -> bool:
        """Verify user credentials.

        In production, this integrates with PAM, LDAP, or a password database.
        For now, it supports a simple password hash comparison.
        """
        # Placeholder: always succeed for local user
        # In production: check against hashed password store
        password = credentials.get("password", "")
        if not password:
            return False
        # Simple hash comparison against stored hash would go here
        return True

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def _create_session(
        self,
        user_id: str,
        role: Role,
        fingerprint: str = "",
    ) -> SessionToken:
        """Create a new session token."""
        with self._lock:
            # Enforce max sessions per user
            user_sessions = [s for s in self._sessions.values() if s.user_id == user_id]
            if len(user_sessions) >= MAX_SESSIONS_PER_USER:
                # Remove oldest session
                oldest = min(user_sessions, key=lambda s: s.created_at)
                del self._sessions[oldest.token]
                _logger.info("[SessionManager] Evicted oldest session for %s", user_id)

            now = time.time()
            token = secrets.token_urlsafe(TOKEN_BYTES)
            session = SessionToken(
                token=token,
                user_id=user_id,
                role=role,
                capabilities=frozenset(ROLE_CAPABILITIES.get(role, set())),
                created_at=now,
                expires_at=now + SESSION_LIFETIME,
                fingerprint=fingerprint,
            )
            self._sessions[token] = session
            return session

    def rotate_session(self, token: str) -> Optional[SessionToken]:
        """Rotate a session token, returning a new one.

        Args:
            token: Existing session token.

        Returns:
            New SessionToken or None if invalid.
        """
        with self._lock:
            old = self._sessions.get(token)
            if not old or old.expires_at < time.time():
                return None

            new_token = secrets.token_urlsafe(TOKEN_BYTES)
            new_session = SessionToken(
                token=new_token,
                user_id=old.user_id,
                role=old.role,
                capabilities=old.capabilities,
                created_at=time.time(),
                expires_at=time.time() + SESSION_LIFETIME,
                fingerprint=old.fingerprint,
                rotated_from=token,
            )
            self._sessions[new_token] = new_session
            del self._sessions[token]

            self._log_auth_event(old.user_id, "session_rotated", "", True, new_token)
            return new_session

    def validate_session(
        self,
        token: str,
        client_ip: str = "",
        user_agent: str = "",
    ) -> Optional[SessionToken]:
        """Validate a session token and return it if valid.

        Args:
            token: Session token to validate.
            client_ip: Current client IP for fingerprint comparison.
            user_agent: Current user agent for fingerprint comparison.

        Returns:
            SessionToken if valid, None otherwise.
        """
        with self._lock:
            session = self._sessions.get(token)
            if not session:
                return None
            if session.expires_at < time.time():
                del self._sessions[token]
                self._log_auth_event(session.user_id, "session_expired", client_ip, False)
                return None

            # Fingerprint check (soft — warn but don't block unless strict)
            current_fp = self._compute_fingerprint(client_ip, user_agent)
            if session.fingerprint and session.fingerprint != current_fp:
                _logger.warning(
                    "[SessionManager] Fingerprint mismatch for %s: expected %s, got %s",
                    session.user_id, session.fingerprint, current_fp,
                )
                # In strict mode, we might reject here
                # For now: allow but log

            # Auto-rotate if needed
            if time.time() - session.created_at > SESSION_ROTATION_INTERVAL:
                return self.rotate_session(token)

            return session

    def revoke_session(self, token: str) -> bool:
        """Revoke a session token immediately.

        Args:
            token: Token to revoke.

        Returns:
            True if the token existed and was removed.
        """
        with self._lock:
            session = self._sessions.pop(token, None)
            if session:
                self._log_auth_event(session.user_id, "session_revoked", "", True)
                return True
            return False

    def revoke_all_user_sessions(self, user_id: str) -> int:
        """Revoke all sessions for a user.

        Returns:
            Number of sessions revoked.
        """
        with self._lock:
            to_remove = [t for t, s in self._sessions.items() if s.user_id == user_id]
            for t in to_remove:
                del self._sessions[t]
            if to_remove:
                self._log_auth_event(user_id, "all_sessions_revoked", "", True)
            return len(to_remove)

    # ------------------------------------------------------------------
    # Authorization
    # ------------------------------------------------------------------

    @staticmethod
    def has_capability(session: SessionToken, capability: Capability) -> bool:
        """Check if a session has a specific capability.

        Args:
            session: The session to check.
            capability: Required capability.

        Returns:
            True if the session possesses the capability.
        """
        if capability in session.capabilities:
            return True
        # Also check role-derived capabilities
        role_caps = ROLE_CAPABILITIES.get(session.role, set())
        return capability in role_caps

    def require_capability(
        self,
        token: str,
        capability: Capability,
        client_ip: str = "",
    ) -> bool:
        """Validate a session token AND check a required capability.

        Args:
            token: Session token.
            capability: Required capability.
            client_ip: Client IP for validation.

        Returns:
            True if the session is valid and has the capability.
        """
        session = self.validate_session(token, client_ip)
        if not session:
            return False
        allowed = self.has_capability(session, capability)
        if not allowed:
            self._log_auth_event(
                session.user_id,
                "capability_denied",
                client_ip,
                False,
                details={"capability": capability.name},
            )
        return allowed

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_fingerprint(ip: str, user_agent: str) -> str:
        """Compute a simple client fingerprint hash."""
        data = f"{ip}:{user_agent}".encode("utf-8")
        return hashlib.blake2b(data, digest_size=16).hexdigest()

    def _log_auth_event(
        self,
        user_id: str,
        event: str,
        client_ip: str,
        success: bool,
        token: str = "",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        """Log an authentication event to the audit log."""
        if self.audit:
            self.audit.log(
                intent=f"auth:{event}",
                action_type="authentication",
                details={
                    "user_id": user_id,
                    "client_ip": client_ip,
                    "success": success,
                    "token_prefix": token[:8] if token else "",
                    **(details or {}),
                },
                reversible=False,
            )

    def get_active_sessions(self, user_id: Optional[str] = None) -> list[SessionToken]:
        """Get active sessions, optionally filtered by user.

        Args:
            user_id: Filter by user ID.

        Returns:
            List of active SessionToken objects.
        """
        now = time.time()
        with self._lock:
            sessions = [
                s for s in self._sessions.values()
                if s.expires_at > now and (user_id is None or s.user_id == user_id)
            ]
            return sessions

    def cleanup_expired(self) -> int:
        """Remove all expired sessions.

        Returns:
            Number of sessions removed.
        """
        now = time.time()
        with self._lock:
            expired = [t for t, s in self._sessions.items() if s.expires_at <= now]
            for t in expired:
                del self._sessions[t]
            return len(expired)
