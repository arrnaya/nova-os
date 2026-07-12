"""Threat Guardian — behavioral anomaly detection and attack pattern recognition.

Monitors system behavior in real-time to detect:
  - Unusual execution patterns (rate spikes, command sequences)
  - Known attack signatures (injection attempts, traversal, etc.)
  - Resource exhaustion attempts
  - Privilege escalation patterns
  - Data exfiltration indicators

Operates as a background monitor that feeds into the audit system.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Optional

from .audit import AuditLog

_logger = logging.getLogger("nova_core.security.fortress_guardian")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ALERT_COOLDOWN = 300          # seconds between repeat alerts of same type
ANOMALY_WINDOW = 60           # seconds for sliding window analysis
MAX_EVENTS_PER_WINDOW = 100   # per source
PATTERN_MATCH_HISTORY = 200   # events to keep for pattern analysis


# ---------------------------------------------------------------------------
# Enums & Data Classes
# ---------------------------------------------------------------------------

class ThreatLevel(Enum):
    """Severity classification for detected threats."""
    INFO = auto()
    LOW = auto()
    MEDIUM = auto()
    HIGH = auto()
    CRITICAL = auto()


class AlertType(Enum):
    """Types of security alerts the guardian can generate."""
    RATE_LIMIT_VIOLATION = auto()
    COMMAND_INJECTION = auto()
    PATH_TRAVERSAL = auto()
    PRIVILEGE_ESCALATION = auto()
    SUSPICIOUS_NETWORK = auto()
    DATA_EXFILTRATION = auto()
    RESOURCE_EXHAUSTION = auto()
    AUTH_ANOMALY = auto()
    SANDBOX_ESCAPE_ATTEMPT = auto()
    POLICY_VIOLATION = auto()
    KNOWN_ATTACK_SIGNATURE = auto()


@dataclass(frozen=True, slots=True)
class SecurityEvent:
    """A single security-relevant event for analysis.

    Attributes:
        timestamp: Unix timestamp of the event.
        source: Source identifier (service name, user, IP).
        event_type: Classification of the event.
        payload: Event details (command, path, etc.).
        severity: Estimated severity at ingestion time.
    """
    timestamp: float
    source: str
    event_type: str
    payload: str
    severity: ThreatLevel


@dataclass(frozen=True, slots=True)
class SecurityAlert:
    """Generated when the guardian detects a threat pattern.

    Attributes:
        alert_type: Classification of the detected threat.
        threat_level: Overall severity.
        description: Human-readable explanation.
        affected_sources: Sources involved.
        triggered_at: Timestamp of detection.
        evidence: Supporting event data.
        recommended_action: Suggested response.
    """
    alert_type: AlertType
    threat_level: ThreatLevel
    description: str
    affected_sources: set[str]
    triggered_at: float
    evidence: list[SecurityEvent]
    recommended_action: str


# ---------------------------------------------------------------------------
# Attack Signatures
# ---------------------------------------------------------------------------

# Known dangerous command patterns
DANGEROUS_COMMAND_PATTERNS = [
    (r"rm\s+-rf\s+/\b", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.CRITICAL),
    (r"dd\s+if=.*of=/dev/(sd|hd|mmcblk)", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.CRITICAL),
    (r":\(\)\s*\{\s*:\|\:\&\s*\};\s*:", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.CRITICAL),  # fork bomb
    (r">\s*/dev/sda", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.CRITICAL),
    (r"mkfs\.[a-z]+\s+/dev/", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.CRITICAL),
    (r"chmod\s+-R\s+777\s+/", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.HIGH),
    (r"wget\s+.*\|\s*sh", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.HIGH),
    (r"curl\s+.*\|\s*(sh|bash|python3?)", AlertType.KNOWN_ATTACK_SIGNATURE, ThreatLevel.HIGH),
    (r"nc\s+-[e]?\s+.*\s+\d+", AlertType.SUSPICIOUS_NETWORK, ThreatLevel.HIGH),
    (r"bash\s+-i\s+>&\s+/dev/tcp/", AlertType.SUSPICIOUS_NETWORK, ThreatLevel.CRITICAL),
    (r"python3?\s+-c\s+.*socket.*connect", AlertType.SUSPICIOUS_NETWORK, ThreatLevel.HIGH),
    (r"eval\s*\(.*\)", AlertType.COMMAND_INJECTION, ThreatLevel.MEDIUM),
    (r"exec\s*\(.*\)", AlertType.COMMAND_INJECTION, ThreatLevel.MEDIUM),
    (r"\$\(.*\`.*\`.*\)", AlertType.COMMAND_INJECTION, ThreatLevel.MEDIUM),
    (r"\.\./\.\./\.\./", AlertType.PATH_TRAVERSAL, ThreatLevel.MEDIUM),
    (r"/etc/(passwd|shadow|sudoers)", AlertType.PRIVILEGE_ESCALATION, ThreatLevel.HIGH),
    (r"sudo\s+-S", AlertType.PRIVILEGE_ESCALATION, ThreatLevel.MEDIUM),
    (r"setuid\s*\(", AlertType.PRIVILEGE_ESCALATION, ThreatLevel.HIGH),
    (r"ptrace\s*\(", AlertType.SANDBOX_ESCAPE_ATTEMPT, ThreatLevel.HIGH),
]

# Suspicious sequential patterns (ordered list of event types)
SEQUENCE_PATTERNS = [
    (
        ["file_read_sensitive", "network_outbound"],
        AlertType.DATA_EXFILTRATION,
        ThreatLevel.HIGH,
    ),
    (
        ["auth_failure", "auth_failure", "auth_failure"],
        AlertType.AUTH_ANOMALY,
        ThreatLevel.MEDIUM,
    ),
    (
        ["sandbox_violation", "sandbox_violation"],
        AlertType.SANDBOX_ESCAPE_ATTEMPT,
        ThreatLevel.HIGH,
    ),
]


# ---------------------------------------------------------------------------
# ThreatGuardian
# ---------------------------------------------------------------------------

class ThreatGuardian:
    """Real-time behavioral threat detection for NOVA OS.

    Monitors security events, detects anomalies, and generates alerts.
    Designed to run as a background thread in nova-core.

    Args:
        audit: AuditLog for persisting alerts.
        alert_callback: Optional callback for real-time alert delivery.
    """

    def __init__(
        self,
        audit: Optional[AuditLog] = None,
        alert_callback: Optional[Any] = None,
    ) -> None:
        self.audit = audit
        self.alert_callback = alert_callback

        # Event history per source
        self._events: dict[str, deque[SecurityEvent]] = defaultdict(
            lambda: deque(maxlen=PATTERN_MATCH_HISTORY)
        )

        # Sliding window rate counters per source
        self._rate_windows: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=MAX_EVENTS_PER_WINDOW)
        )

        # Alert deduplication (type -> last timestamp)
        self._alert_cooldown: dict[AlertType, float] = {}

        # Sequence tracking per source
        self._sequence_state: dict[str, list[str]] = defaultdict(list)

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start_monitoring(self) -> None:
        """Start the background monitoring thread."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()
        _logger.info("[ThreatGuardian] Monitoring started.")

    def stop_monitoring(self) -> None:
        """Stop the background monitoring thread."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
        _logger.info("[ThreatGuardian] Monitoring stopped.")

    def _monitor_loop(self) -> None:
        """Background loop that periodically analyzes event streams."""
        while self._running:
            time.sleep(5)
            try:
                self._analyze_all_sources()
                self._cleanup_old_data()
            except Exception as exc:
                _logger.error("[ThreatGuardian] Analysis loop error: %s", exc)

    # ------------------------------------------------------------------
    # Event ingestion
    # ------------------------------------------------------------------

    def ingest(
        self,
        source: str,
        event_type: str,
        payload: str,
        severity: ThreatLevel = ThreatLevel.INFO,
    ) -> None:
        """Ingest a security-relevant event for analysis.

        Args:
            source: Source identifier (e.g., 'nova-exec', 'user:alice').
            event_type: Event classification string.
            payload: Event data (command, path, etc.).
            severity: Initial severity estimate.
        """
        event = SecurityEvent(
            timestamp=time.time(),
            source=source,
            event_type=event_type,
            payload=payload,
            severity=severity,
        )

        with self._lock:
            self._events[source].append(event)
            self._rate_windows[source].append(event.timestamp)
            self._sequence_state[source].append(event_type)
            # Keep sequence state bounded
            seq = self._sequence_state[source]
            if len(seq) > 20:
                self._sequence_state[source] = seq[-20:]

        # Immediate pattern checks
        self._check_signatures(event)
        self._check_rate_limits(source)

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    def _analyze_all_sources(self) -> None:
        """Run periodic analysis across all event sources."""
        with self._lock:
            sources = list(self._events.keys())

        for source in sources:
            self._check_sequences(source)

    def _check_signatures(self, event: SecurityEvent) -> None:
        """Check an event against known attack signatures."""
        payload_lower = event.payload.lower()

        for pattern, alert_type, level in DANGEROUS_COMMAND_PATTERNS:
            if re.search(pattern, payload_lower):
                self._emit_alert(
                    alert_type=alert_type,
                    level=level,
                    description=f"Signature match: {pattern} in payload from {event.source}",
                    sources={event.source},
                    evidence=[event],
                    action="Block execution and notify administrator immediately.",
                )
                return  # Only emit first match

    def _check_rate_limits(self, source: str) -> None:
        """Check if a source is exceeding normal event rates."""
        with self._lock:
            window = self._rate_windows[source]
            now = time.time()
            recent = [t for t in window if now - t < ANOMALY_WINDOW]

        if len(recent) > MAX_EVENTS_PER_WINDOW:
            self._emit_alert(
                alert_type=AlertType.RATE_LIMIT_VIOLATION,
                level=ThreatLevel.MEDIUM,
                description=f"Source '{source}' generated {len(recent)} events in {ANOMALY_WINDOW}s",
                sources={source},
                evidence=[],
                action="Rate-limit or temporarily block the source.",
            )

    def _check_sequences(self, source: str) -> None:
        """Check for suspicious event sequences from a source."""
        with self._lock:
            seq = self._sequence_state.get(source, [])

        if not seq:
            return

        for pattern, alert_type, level in SEQUENCE_PATTERNS:
            # Check if pattern is a subsequence of recent events
            if self._is_subsequence(pattern, seq):
                self._emit_alert(
                    alert_type=alert_type,
                    level=level,
                    description=f"Suspicious sequence detected from '{source}': {' -> '.join(pattern)}",
                    sources={source},
                    evidence=[],
                    action="Review recent actions and consider revoking session.",
                )
                # Clear sequence to prevent repeated alerts
                with self._lock:
                    self._sequence_state[source] = []
                return

    @staticmethod
    def _is_subsequence(small: list[str], large: list[str]) -> bool:
        """Check if small is a contiguous subsequence of large."""
        if not small:
            return True
        for i in range(len(large) - len(small) + 1):
            if large[i:i + len(small)] == small:
                return True
        return False

    def _cleanup_old_data(self) -> None:
        """Remove stale events and rate windows to prevent memory growth."""
        now = time.time()
        cutoff = now - 3600  # 1 hour

        with self._lock:
            for source in list(self._rate_windows.keys()):
                self._rate_windows[source] = deque(
                    [t for t in self._rate_windows[source] if t > cutoff],
                    maxlen=MAX_EVENTS_PER_WINDOW,
                )
            # Also clean event deques (they have maxlen, but still)
            for source in list(self._events.keys()):
                # Keep only events from last hour
                self._events[source] = deque(
                    [e for e in self._events[source] if e.timestamp > cutoff],
                    maxlen=PATTERN_MATCH_HISTORY,
                )

    # ------------------------------------------------------------------
    # Alert emission
    # ------------------------------------------------------------------

    def _emit_alert(
        self,
        alert_type: AlertType,
        level: ThreatLevel,
        description: str,
        sources: set[str],
        evidence: list[SecurityEvent],
        action: str,
    ) -> None:
        """Emit a security alert with deduplication."""
        now = time.time()

        # Cooldown check
        last_alert = self._alert_cooldown.get(alert_type, 0)
        if now - last_alert < ALERT_COOLDOWN:
            return
        self._alert_cooldown[alert_type] = now

        alert = SecurityAlert(
            alert_type=alert_type,
            threat_level=level,
            description=description,
            affected_sources=sources,
            triggered_at=now,
            evidence=evidence,
            recommended_action=action,
        )

        _logger.warning(
            "[ThreatGuardian] ALERT [%s] %s: %s",
            level.name, alert_type.name, description,
        )

        # Persist to audit log
        if self.audit:
            self.audit.log(
                intent="threat_detected",
                action_type="security_alert",
                details={
                    "alert_type": alert_type.name,
                    "threat_level": level.name,
                    "description": description,
                    "sources": list(sources),
                    "action": action,
                },
                reversible=False,
            )

        # Deliver via callback if configured
        if self.alert_callback:
            try:
                self.alert_callback(alert)
            except Exception as exc:
                _logger.error("[ThreatGuardian] Alert callback failed: %s", exc)

    # ------------------------------------------------------------------
    # Status & queries
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        """Return current guardian status.

        Returns:
            Dict with monitoring status, event counts, and recent alert summary.
        """
        with self._lock:
            return {
                "status": "monitoring" if self._running else "stopped",
                "monitored_sources": len(self._events),
                "total_events": sum(len(d) for d in self._events.values()),
                "recent_alerts": len(self._alert_cooldown),
                "alert_cooldowns": {
                    k.name: int(time.time() - v)
                    for k, v in self._alert_cooldown.items()
                },
            }

    def get_recent_events(self, source: Optional[str] = None, limit: int = 50) -> list[SecurityEvent]:
        """Get recent security events.

        Args:
            source: Filter by source (None for all).
            limit: Maximum events to return.

        Returns:
            List of SecurityEvent objects.
        """
        with self._lock:
            if source:
                return list(self._events.get(source, deque()))[-limit:]
            all_events = []
            for evts in self._events.values():
                all_events.extend(evts)
            all_events.sort(key=lambda e: e.timestamp, reverse=True)
            return all_events[:limit]
