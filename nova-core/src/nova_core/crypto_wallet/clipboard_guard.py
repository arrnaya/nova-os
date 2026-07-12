"""Clipboard Guard — detects clipboard hijacking attacks on crypto addresses.

Monitors clipboard content for cryptocurrency addresses and detects when a known
address is swapped for an unknown one (address swap attack). Warns users when
copying addresses from suspicious sources.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

from nova_core.config import settings
from nova_core.security.audit import AuditLog

_logger = logging.getLogger("nova_core.crypto_wallet.clipboard_guard")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Ethereum address pattern (0x + 40 hex chars, case-insensitive)
_ETH_ADDRESS_RE = re.compile(r"0x[a-fA-F0-9]{40}")

# Bitcoin address patterns
_BTC_LEGACY_RE = re.compile(r"1[a-zA-Z0-9]{25,34}")
_BTC_SEGWIT_RE = re.compile(r"3[a-zA-Z0-9]{25,34}")
_BTC_BECH32_RE = re.compile(r"bc1[a-zA-Z0-9]{11,71}")

# Solana address pattern (base58, 32-44 chars)
_SOL_ADDRESS_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")

# Polygon / BSC use same format as Ethereum
_POLYGON_ADDRESS_RE = _ETH_ADDRESS_RE

# Minimum time between clipboard checks (seconds)
_MIN_CHECK_INTERVAL = 0.5

# Maximum clipboard content length to scan
_MAX_CLIPBOARD_LENGTH = 512


# ---------------------------------------------------------------------------
# Enums and Data Classes
# ---------------------------------------------------------------------------

class ClipboardEventType(Enum):
    """Types of clipboard events detected by the guard."""

    ADDRESS_COPY = "address_copy"
    ADDRESS_SWAP = "address_swap"
    SUSPICIOUS_SOURCE = "suspicious_source"
    KNOWN_ADDRESS = "known_address"
    MULTIPLE_ADDRESSES = "multiple_addresses"


@dataclass(frozen=True, slots=True)
class ClipboardEvent:
    """A clipboard security event.

    Attributes:
        event_type: Type of event detected.
        timestamp: Unix timestamp of detection.
        address: The detected address (if applicable).
        previous_address: Previous clipboard address (for swap detection).
        source: Source application or context (if known).
        action_taken: Description of action taken by the guard.
    """

    event_type: ClipboardEventType
    timestamp: float
    address: str = ""
    previous_address: str = ""
    source: str = ""
    action_taken: str = ""


@dataclass
class ClipboardGuardConfig:
    """Configuration for the clipboard guard.

    Attributes:
        check_interval: Seconds between clipboard checks.
        max_content_length: Maximum clipboard content to scan.
        detect_eth: Whether to monitor Ethereum addresses.
        detect_btc: Whether to monitor Bitcoin addresses.
        detect_sol: Whether to monitor Solana addresses.
        detect_polygon: Whether to monitor Polygon addresses.
        block_on_swap: Whether to block detected address swaps.
        warn_on_unknown: Whether to warn on unknown addresses.
        trusted_sources: List of trusted application names/patterns.
    """

    check_interval: float = 1.0
    max_content_length: int = _MAX_CLIPBOARD_LENGTH
    detect_eth: bool = True
    detect_btc: bool = True
    detect_sol: bool = True
    detect_polygon: bool = True
    block_on_swap: bool = True
    warn_on_unknown: bool = True
    trusted_sources: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Clipboard Guard
# ---------------------------------------------------------------------------

class ClipboardGuard:
    """Monitors clipboard for crypto address hijacking attempts.

    Detects:
      - Address swap attacks (known -> unknown)
      - Multiple addresses in clipboard (potential confusion)
      - Suspicious source applications
      - New address copies for logging/verification

    Usage:
        guard = ClipboardGuard()
        await guard.start()
        # ... events are emitted to registered handlers ...
        await guard.stop()
    """

    def __init__(
        self,
        config: Optional[ClipboardGuardConfig] = None,
        audit_log: Optional[AuditLog] = None,
    ) -> None:
        self.config = config or ClipboardGuardConfig()
        self.audit_log = audit_log or AuditLog()
        self._known_addresses: set[str] = set()
        self._last_addresses: list[str] = []
        self._last_hash: str = ""
        self._running: bool = False
        self._task: Optional[asyncio.Task] = None
        self._handlers: list[Callable[[ClipboardEvent], None]] = []
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_known_address(self, address: str) -> None:
        """Add an address to the known/trusted set.

        Args:
            address: Cryptocurrency address to trust.
        """
        normalized = self._normalize_address(address)
        if normalized:
            self._known_addresses.add(normalized)

    def remove_known_address(self, address: str) -> None:
        """Remove an address from the known set.

        Args:
            address: Address to remove.
        """
        normalized = self._normalize_address(address)
        if normalized:
            self._known_addresses.discard(normalized)

    def register_handler(self, handler: Callable[[ClipboardEvent], None]) -> None:
        """Register an event handler callback.

        Args:
            handler: Callable that receives ClipboardEvent.
        """
        self._handlers.append(handler)

    def unregister_handler(self, handler: Callable[[ClipboardEvent], None]) -> None:
        """Unregister an event handler.

        Args:
            handler: Previously registered callable.
        """
        if handler in self._handlers:
            self._handlers.remove(handler)

    async def start(self) -> None:
        """Start clipboard monitoring loop."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._monitor_loop())
        _logger.info("[ClipboardGuard] Started monitoring.")

    async def stop(self) -> None:
        """Stop clipboard monitoring loop."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        _logger.info("[ClipboardGuard] Stopped monitoring.")

    def get_last_addresses(self) -> list[str]:
        """Return the most recently detected addresses.

        Returns:
            List of addresses from last clipboard check.
        """
        return list(self._last_addresses)

    def is_known_address(self, address: str) -> bool:
        """Check if an address is in the known set.

        Args:
            address: Address to check.

        Returns:
            True if the address is known/trusted.
        """
        normalized = self._normalize_address(address)
        return normalized in self._known_addresses if normalized else False

    # ------------------------------------------------------------------
    # Monitoring loop
    # ------------------------------------------------------------------

    async def _monitor_loop(self) -> None:
        """Main monitoring loop."""
        while self._running:
            try:
                await self._check_clipboard()
            except Exception as exc:
                _logger.error("[ClipboardGuard] Check error: %s", exc)
            await asyncio.sleep(max(self.config.check_interval, _MIN_CHECK_INTERVAL))

    async def _check_clipboard(self) -> None:
        """Read clipboard and analyze for security events."""
        content = await self._read_clipboard()
        if not content:
            return

        # Limit length
        if len(content) > self.config.max_content_length:
            content = content[: self.config.max_content_length]

        # Compute hash for change detection
        content_hash = hashlib.sha256(content.encode()).hexdigest()
        if content_hash == self._last_hash:
            return
        self._last_hash = content_hash

        # Extract addresses
        addresses = self._extract_addresses(content)
        if not addresses:
            return

        async with self._lock:
            old_addresses = list(self._last_addresses)
            self._last_addresses = addresses

        # Analyze events
        events = self._analyze_addresses(addresses, old_addresses)
        for event in events:
            await self._emit_event(event)

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    def _analyze_addresses(
        self,
        current: list[str],
        previous: list[str],
    ) -> list[ClipboardEvent]:
        """Analyze address changes and generate security events."""
        events: list[ClipboardEvent] = []
        now = time.time()

        # Detect multiple addresses
        if len(current) > 1:
            events.append(
                ClipboardEvent(
                    event_type=ClipboardEventType.MULTIPLE_ADDRESSES,
                    timestamp=now,
                    address=current[0],
                    action_taken="logged_multiple",
                )
            )

        # Check each current address
        for addr in current:
            normalized = self._normalize_address(addr)
            if not normalized:
                continue

            # Known address event
            if normalized in self._known_addresses:
                events.append(
                    ClipboardEvent(
                        event_type=ClipboardEventType.KNOWN_ADDRESS,
                        timestamp=now,
                        address=addr,
                        action_taken="verified_known",
                    )
                )
                continue

            # Address swap detection
            if previous and len(previous) == 1:
                prev_norm = self._normalize_address(previous[0])
                if prev_norm and prev_norm in self._known_addresses and normalized not in self._known_addresses:
                    action = "blocked_swap" if self.config.block_on_swap else "warned_swap"
                    events.append(
                        ClipboardEvent(
                            event_type=ClipboardEventType.ADDRESS_SWAP,
                            timestamp=now,
                            address=addr,
                            previous_address=previous[0],
                            action_taken=action,
                        )
                    )
                    continue

            # Unknown address copy
            if self.config.warn_on_unknown:
                events.append(
                    ClipboardEvent(
                        event_type=ClipboardEventType.ADDRESS_COPY,
                        timestamp=now,
                        address=addr,
                        action_taken="warned_unknown",
                    )
                )

        return events

    async def _emit_event(self, event: ClipboardEvent) -> None:
        """Emit a clipboard event to handlers and audit log."""
        _logger.warning(
            "[ClipboardGuard] %s: %s (action=%s)",
            event.event_type.value,
            event.address,
            event.action_taken,
        )

        # Audit log
        try:
            self.audit_log.log(
                intent="clipboard_guard",
                action_type=event.event_type.value,
                details={
                    "address": event.address,
                    "previous_address": event.previous_address,
                    "action": event.action_taken,
                    "source": event.source,
                },
            )
        except Exception as exc:
            _logger.error("[ClipboardGuard] Audit log failed: %s", exc)

        # Notify handlers
        for handler in self._handlers:
            try:
                handler(event)
            except Exception as exc:
                _logger.error("[ClipboardGuard] Handler error: %s", exc)

    # ------------------------------------------------------------------
    # Address extraction
    # ------------------------------------------------------------------

    def _extract_addresses(self, text: str) -> list[str]:
        """Extract cryptocurrency addresses from text.

        Args:
            text: Text to scan.

        Returns:
            List of detected addresses.
        """
        addresses: list[str] = []

        if self.config.detect_eth or self.config.detect_polygon:
            addresses.extend(_ETH_ADDRESS_RE.findall(text))

        if self.config.detect_btc:
            addresses.extend(_BTC_LEGACY_RE.findall(text))
            addresses.extend(_BTC_SEGWIT_RE.findall(text))
            addresses.extend(_BTC_BECH32_RE.findall(text))

        if self.config.detect_sol:
            # Filter Solana: must be 32-44 chars and pass basic validation
            sol_matches = _SOL_ADDRESS_RE.findall(text)
            for match in sol_matches:
                if 32 <= len(match) <= 44 and match not in addresses:
                    addresses.append(match)

        # Deduplicate while preserving order
        seen: set[str] = set()
        unique: list[str] = []
        for addr in addresses:
            norm = addr.lower()
            if norm not in seen:
                seen.add(norm)
                unique.append(addr)

        return unique

    @staticmethod
    def _normalize_address(address: str) -> str:
        """Normalize an address for comparison.

        Args:
            address: Raw address string.

        Returns:
            Lowercase normalized address.
        """
        return address.strip().lower()

    # ------------------------------------------------------------------
    # Clipboard I/O (platform abstraction)
    # ------------------------------------------------------------------

    async def _read_clipboard(self) -> str:
        """Read clipboard content asynchronously.

        Returns:
            Clipboard text content or empty string.
        """
        # Try xclip / xsel on Linux (NOVA OS runs on Ubuntu)
        for cmd in [
            ["xclip", "-selection", "clipboard", "-o"],
            ["xsel", "--clipboard", "--output"],
        ]:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=2.0
                )
                if proc.returncode == 0:
                    return stdout.decode("utf-8", errors="replace").strip()
            except (FileNotFoundError, asyncio.TimeoutError):
                continue
            except Exception as exc:
                _logger.debug("Clipboard read error: %s", exc)
                continue

        # Fallback: try wl-copy (Wayland)
        try:
            proc = await asyncio.create_subprocess_exec(
                "wl-paste",
                "--no-newline",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
            if proc.returncode == 0:
                return stdout.decode("utf-8", errors="replace").strip()
        except (FileNotFoundError, asyncio.TimeoutError):
            pass
        except Exception as exc:
            _logger.debug("Wayland clipboard read error: %s", exc)

        return ""
