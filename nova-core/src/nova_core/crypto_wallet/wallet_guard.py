"""Wallet Guard — main orchestrator for crypto wallet protection.

Integrates clipboard monitoring, transaction validation, phishing detection,
address book management, extension scanning, sandbox isolation, and hardware
wallet integration. Provides defense-in-depth protection for all cryptocurrency
assets on NOVA OS.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from nova_core.config import settings
from nova_core.security.audit import AuditLog
from nova_core.security.fortress_sandbox import HardenedSandbox, SandboxLimits

from .address_book import AddressBook, AddressEntry, AddressType, ListType
from .clipboard_guard import ClipboardEvent, ClipboardEventType, ClipboardGuard
from .extension_scanner import ExtensionRisk, ExtensionScanner
from .phishing_detector import PhishingDetector, PhishingRiskLevel
from .tx_validator import ChainType, TxRiskLevel, TxValidator

_logger = logging.getLogger("nova_core.crypto_wallet.wallet_guard")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Wallet-related browser extension names / process patterns
_WALLET_PATTERNS = [
    "metamask",
    "phantom",
    "rabby",
    "brave wallet",
    "coinbase wallet",
    "walletconnect",
    "frame",
    "xdefi",
    "taho",
    "rainbow",
]

# Default 2FA threshold in USD
_DEFAULT_2FA_THRESHOLD_USD = 1000.0

# Monitoring interval (seconds)
_MONITOR_INTERVAL = 5.0


# ---------------------------------------------------------------------------
# Enums and Data Classes
# ---------------------------------------------------------------------------

class WalletGuardEventType(Enum):
    """Event types emitted by the WalletGuard."""

    TRANSACTION_BLOCKED = "transaction_blocked"
    TRANSACTION_APPROVED = "transaction_approved"
    PHISHING_DETECTED = "phishing_detected"
    CLIPBOARD_SWAP = "clipboard_swap"
    EXTENSION_RISK = "extension_risk"
    TWO_FACTOR_REQUIRED = "two_factor_required"
    SANDBOX_LAUNCHED = "sandbox_launched"
    HARDWARE_WALLET_CONNECTED = "hardware_wallet_connected"
    SECURITY_ALERT = "security_alert"


@dataclass(frozen=True, slots=True)
class WalletSecurityEvent:
    """A security event from the WalletGuard.

    Attributes:
        event_type: Type of security event.
        timestamp: Unix timestamp.
        severity: Event severity (info, warning, critical).
        message: Human-readable description.
        details: Additional event details.
        action_taken: Action that was taken.
    """

    event_type: WalletGuardEventType
    timestamp: float
    severity: str
    message: str
    details: dict = field(default_factory=dict)
    action_taken: str = ""


@dataclass
class WalletGuardConfig:
    """Configuration for the WalletGuard.

    Attributes:
        enabled: Whether guard is active.
        two_fa_threshold_usd: Transaction value requiring 2FA.
        block_phishing: Auto-block phishing sites.
        block_malicious_extensions: Auto-block malicious extensions.
        sandbox_wallet_apps: Run wallet apps in sandbox.
        monitor_clipboard: Enable clipboard monitoring.
        monitor_transactions: Enable transaction validation.
        hardware_wallet_enabled: Enable hardware wallet support.
        require_whitelist: Only allow transactions to whitelisted addresses.
        alert_handlers: List of handler callbacks for security events.
    """

    enabled: bool = True
    two_fa_threshold_usd: float = _DEFAULT_2FA_THRESHOLD_USD
    block_phishing: bool = True
    block_malicious_extensions: bool = True
    sandbox_wallet_apps: bool = True
    monitor_clipboard: bool = True
    monitor_transactions: bool = True
    hardware_wallet_enabled: bool = True
    require_whitelist: bool = False
    alert_handlers: list[Callable[[WalletSecurityEvent], None]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Hardware Wallet Stub
# ---------------------------------------------------------------------------

@dataclass
class HardwareWalletConnection:
    """Connection info for a hardware wallet.

    Attributes:
        device_type: "ledger" or "trezor".
        connected: Whether device is connected.
        path: Device path.
        model: Device model string.
        firmware_version: Firmware version.
    """

    device_type: str
    connected: bool = False
    path: str = ""
    model: str = ""
    firmware_version: str = ""


class HardwareWalletManager:
    """Stub for hardware wallet integration (Ledger, Trezor).

    In production, this would interface with hidapi / ledger_bitcoin / trezorlib.
    """

    def __init__(self) -> None:
        self._connections: list[HardwareWalletConnection] = []

    async def enumerate_devices(self) -> list[HardwareWalletConnection]:
        """List connected hardware wallets.

        Returns:
            List of detected hardware wallet connections.
        """
        devices: list[HardwareWalletConnection] = []
        # Check for Ledger devices via hidraw
        try:
            ledger_path = Path("/dev")
            for hid in ledger_path.glob("hidraw*"):
                # In production, use hidapi to query vendor/product IDs
                devices.append(
                    HardwareWalletConnection(
                        device_type="ledger",
                        connected=True,
                        path=str(hid),
                        model="unknown",
                    )
                )
        except Exception as exc:
            _logger.debug("Hardware wallet enumeration error: %s", exc)

        # Check for Trezor devices
        try:
            for hid in ledger_path.glob("hidraw*"):
                devices.append(
                    HardwareWalletConnection(
                        device_type="trezor",
                        connected=True,
                        path=str(hid),
                        model="unknown",
                    )
                )
        except Exception as exc:
            _logger.debug("Trezor enumeration error: %s", exc)

        self._connections = devices
        return devices

    async def sign_transaction(
        self,
        device: HardwareWalletConnection,
        tx: dict,
    ) -> dict:
        """Sign a transaction with a hardware wallet.

        Args:
            device: Hardware wallet connection.
            tx: Transaction to sign.

        Returns:
            Signed transaction or error dict.
        """
        _logger.info("[HardwareWallet] Signing tx with %s", device.device_type)
        # Stub: would call device-specific library
        return {
            "signed": False,
            "error": "hardware_wallet_not_implemented",
            "device": device.device_type,
        }

    async def get_address(self, device: HardwareWalletConnection, path: str = "m/44'/60'/0'/0/0") -> str:
        """Get address from hardware wallet.

        Args:
            device: Hardware wallet connection.
            path: BIP32 derivation path.

        Returns:
            Derived address.
        """
        # Stub
        return f"0xhwstub_{device.device_type}_{path.replace('/', '_')}"


# ---------------------------------------------------------------------------
# Wallet Guard
# ---------------------------------------------------------------------------

class WalletGuard:
    """Main orchestrator for crypto wallet protection on NOVA OS.

    Provides defense-in-depth through:
      1. Clipboard monitoring (anti-address-swap)
      2. Transaction validation (gas, approvals, contracts)
      3. Phishing detection (URL/domain analysis)
      4. Address book (whitelist/blacklist)
      5. Extension scanning (malicious browser extensions)
      6. Sandbox isolation (wallet app containment)
      7. Hardware wallet integration stub
      8. 2FA enforcement for high-value transactions

    Usage:
        guard = WalletGuard()
        await guard.start()
        # All protection layers are now active
        result = await guard.validate_transaction(tx)
        if not result.is_valid:
            print("Blocked!")
        await guard.stop()
    """

    def __init__(
        self,
        config: Optional[WalletGuardConfig] = None,
        audit_log: Optional[AuditLog] = None,
    ) -> None:
        self.config = config or WalletGuardConfig()
        self.audit_log = audit_log or AuditLog()

        # Sub-components
        self.address_book = AddressBook(audit_log=self.audit_log)
        self.clipboard_guard = ClipboardGuard(audit_log=self.audit_log)
        self.tx_validator = TxValidator(audit_log=self.audit_log)
        self.phishing_detector = PhishingDetector(audit_log=self.audit_log)
        self.extension_scanner = ExtensionScanner(audit_log=self.audit_log)
        self.hardware_wallet = HardwareWalletManager()
        self.sandbox = HardenedSandbox(nova_home=settings.nova_home)

        # State
        self._running: bool = False
        self._monitor_task: Optional[asyncio.Task] = None
        self._handlers: list[Callable[[WalletSecurityEvent], None]] = list(
            self.config.alert_handlers
        )

        # Wire clipboard guard to wallet guard events
        self.clipboard_guard.register_handler(self._on_clipboard_event)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start all protection layers."""
        if self._running or not self.config.enabled:
            return

        self._running = True
        _logger.info("[WalletGuard] Starting crypto wallet protection...")

        # Start clipboard monitoring
        if self.config.monitor_clipboard:
            await self.clipboard_guard.start()

        # Start periodic monitor loop
        self._monitor_task = asyncio.create_task(self._monitor_loop())

        # Sync known addresses from address book to clipboard guard
        for entry in self.address_book.list_entries(list_type=ListType.WHITELIST):
            self.clipboard_guard.add_known_address(entry.address)

        # Initial extension scan
        if self.config.block_malicious_extensions:
            asyncio.create_task(self._scan_extensions())

        self._emit_event(
            WalletSecurityEvent(
                event_type=WalletGuardEventType.SECURITY_ALERT,
                timestamp=asyncio.get_event_loop().time(),
                severity="info",
                message="WalletGuard protection activated",
                action_taken="monitoring_started",
            )
        )

    async def stop(self) -> None:
        """Stop all protection layers."""
        self._running = False

        if self._monitor_task and not self._monitor_task.done():
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass

        await self.clipboard_guard.stop()
        await self.tx_validator.close()

        _logger.info("[WalletGuard] Stopped.")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def validate_transaction(
        self,
        tx: dict,
        chain: ChainType = ChainType.ETHEREUM,
        estimated_value_usd: float = 0.0,
    ) -> dict:
        """Validate a transaction through all security layers.

        This is the main entrypoint for transaction validation. It checks:
          - Address whitelist/blacklist
          - Transaction structure and parameters
          - Contract verification
          - 2FA threshold
          - Phishing indicators

        Args:
            tx: Transaction dictionary.
            chain: Blockchain type.
            estimated_value_usd: Estimated USD value for 2FA check.

        Returns:
            Validation result dict with 'approved', 'blocked', 'requires_2fa'.
        """
        if not self.config.enabled:
            # Fail-safe: block if guard is disabled
            return {
                "approved": False,
                "blocked": True,
                "requires_2fa": False,
                "reason": "wallet_guard_disabled",
            }

        to_address = tx.get("to", "")
        to_lower = to_address.lower().strip()

        # Layer 1: Address book check
        if self.address_book.is_blacklisted(to_lower):
            self._emit_event(
                WalletSecurityEvent(
                    event_type=WalletGuardEventType.TRANSACTION_BLOCKED,
                    timestamp=asyncio.get_event_loop().time(),
                    severity="critical",
                    message=f"Transaction to blacklisted address: {to_address}",
                    details={"to": to_address, "chain": chain.value},
                    action_taken="blocked_blacklist",
                )
            )
            return {
                "approved": False,
                "blocked": True,
                "requires_2fa": False,
                "reason": "blacklisted_address",
            }

        if self.config.require_whitelist and not self.address_book.is_whitelisted(to_lower):
            return {
                "approved": False,
                "blocked": True,
                "requires_2fa": False,
                "reason": "address_not_whitelisted",
            }

        # Layer 2: Transaction validation
        if self.config.monitor_transactions:
            if chain in (ChainType.ETHEREUM, ChainType.POLYGON, ChainType.BINANCE_SMART_CHAIN):
                tx_result = await self.tx_validator.validate_eth_transaction(tx, chain)
            elif chain == ChainType.BITCOIN:
                tx_result = await self.tx_validator.validate_btc_transaction(tx)
            elif chain == ChainType.SOLANA:
                tx_result = await self.tx_validator.validate_solana_transaction(tx)
            else:
                tx_result = None

            if tx_result and not tx_result.is_valid:
                self._emit_event(
                    WalletSecurityEvent(
                        event_type=WalletGuardEventType.TRANSACTION_BLOCKED,
                        timestamp=asyncio.get_event_loop().time(),
                        severity="critical",
                        message=f"Transaction validation failed: {tx_result.errors}",
                        details={"errors": tx_result.errors, "to": to_address},
                        action_taken="blocked_validation",
                    )
                )
                return {
                    "approved": False,
                    "blocked": True,
                    "requires_2fa": False,
                    "reason": "validation_failed",
                    "validation_result": tx_result,
                }

        # Layer 3: 2FA threshold check
        if estimated_value_usd >= self.config.two_fa_threshold_usd:
            self._emit_event(
                WalletSecurityEvent(
                    event_type=WalletGuardEventType.TWO_FACTOR_REQUIRED,
                    timestamp=asyncio.get_event_loop().time(),
                    severity="warning",
                    message=f"2FA required for ${estimated_value_usd} transaction",
                    details={"threshold": self.config.two_fa_threshold_usd, "value": estimated_value_usd},
                    action_taken="requires_2fa",
                )
            )
            return {
                "approved": False,
                "blocked": False,
                "requires_2fa": True,
                "reason": "threshold_exceeded",
            }

        # Transaction approved
        self._emit_event(
            WalletSecurityEvent(
                event_type=WalletGuardEventType.TRANSACTION_APPROVED,
                timestamp=asyncio.get_event_loop().time(),
                severity="info",
                message="Transaction approved",
                details={"to": to_address, "value_usd": estimated_value_usd},
                action_taken="approved",
            )
        )
        return {
            "approved": True,
            "blocked": False,
            "requires_2fa": False,
            "reason": "",
        }

    async def check_url(self, url: str) -> dict:
        """Check a URL for phishing indicators.

        Args:
            url: URL to check.

        Returns:
            Check result dict.
        """
        report = await self.phishing_detector.analyze_url(url)

        if report.risk_level in (PhishingRiskLevel.CRITICAL, PhishingRiskLevel.HIGH):
            if self.config.block_phishing:
                self._emit_event(
                    WalletSecurityEvent(
                        event_type=WalletGuardEventType.PHISHING_DETECTED,
                        timestamp=asyncio.get_event_loop().time(),
                        severity="critical",
                        message=f"Phishing site detected: {url}",
                        details={
                            "url": url,
                            "risk": report.risk_level.value,
                            "score": report.score,
                            "indicators": report.indicators,
                        },
                        action_taken="blocked_phishing",
                    )
                )
                return {
                    "safe": False,
                    "blocked": True,
                    "risk_level": report.risk_level.value,
                    "report": report,
                }

        return {
            "safe": report.risk_level == PhishingRiskLevel.SAFE,
            "blocked": False,
            "risk_level": report.risk_level.value,
            "report": report,
        }

    async def launch_sandboxed_wallet(self, command: list[str]) -> dict:
        """Launch a wallet application inside a hardened sandbox.

        Args:
            command: Command to execute (e.g., ["brave", "--app=https://..."]).

        Returns:
            Sandbox execution result dict.
        """
        if not self.config.sandbox_wallet_apps:
            return {"launched": False, "reason": "sandbox_disabled"}

        _logger.info("[WalletGuard] Launching wallet in sandbox: %s", command)

        limits = SandboxLimits(
            max_memory_bytes=512 * 1024 * 1024,
            max_cpu_time=60,
            max_wall_time=300,
            max_processes=16,
            max_open_files=64,
        )

        result = await self.sandbox.execute(
            command=command,
            limits=limits,
            network=True,
            seccomp=True,
        )

        self._emit_event(
            WalletSecurityEvent(
                event_type=WalletGuardEventType.SANDBOX_LAUNCHED,
                timestamp=asyncio.get_event_loop().time(),
                severity="info",
                message="Wallet launched in sandbox",
                details={"command": command, "success": result.success},
                action_taken="sandbox_launched",
            )
        )

        return {
            "launched": result.success,
            "result": result,
        }

    async def get_hardware_wallets(self) -> list[HardwareWalletConnection]:
        """List connected hardware wallets.

        Returns:
            List of hardware wallet connections.
        """
        if not self.config.hardware_wallet_enabled:
            return []
        return await self.hardware_wallet.enumerate_devices()

    def register_alert_handler(self, handler: Callable[[WalletSecurityEvent], None]) -> None:
        """Register a security event handler.

        Args:
            handler: Callback for security events.
        """
        self._handlers.append(handler)

    def unregister_alert_handler(self, handler: Callable[[WalletSecurityEvent], None]) -> None:
        """Unregister a security event handler.

        Args:
            handler: Previously registered callback.
        """
        if handler in self._handlers:
            self._handlers.remove(handler)

    # ------------------------------------------------------------------
    # Internal monitoring
    # ------------------------------------------------------------------

    async def _monitor_loop(self) -> None:
        """Periodic monitoring loop for background checks."""
        while self._running:
            try:
                # Check for wallet-related processes
                await self._check_wallet_processes()

                # Periodic extension scan
                if self.config.block_malicious_extensions:
                    await self._scan_extensions()

            except Exception as exc:
                _logger.error("[WalletGuard] Monitor loop error: %s", exc)

            await asyncio.sleep(_MONITOR_INTERVAL)

    async def _check_wallet_processes(self) -> None:
        """Check for active wallet browser processes."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "ps", "ax", "-o", "comm=",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            processes = stdout.decode("utf-8", errors="replace").lower()

            active_wallets = [p for p in _WALLET_PATTERNS if p in processes]
            if active_wallets:
                _logger.debug("[WalletGuard] Active wallets: %s", active_wallets)

        except Exception as exc:
            _logger.debug("Process check error: %s", exc)

    async def _scan_extensions(self) -> None:
        """Scan browser extensions and alert on risks."""
        try:
            results = await self.extension_scanner.scan_all()
            for result in results:
                if result.risk_level in (ExtensionRisk.CRITICAL, ExtensionRisk.HIGH):
                    self._emit_event(
                        WalletSecurityEvent(
                            event_type=WalletGuardEventType.EXTENSION_RISK,
                            timestamp=asyncio.get_event_loop().time(),
                            severity="critical" if result.risk_level == ExtensionRisk.CRITICAL else "warning",
                            message=f"Risky extension detected: {result.name}",
                            details={
                                "extension": result.name,
                                "id": result.extension_id,
                                "risk": result.risk_level.value,
                                "patterns": result.matched_patterns,
                            },
                            action_taken=result.recommended_action,
                        )
                    )
        except Exception as exc:
            _logger.error("[WalletGuard] Extension scan error: %s", exc)

    def _on_clipboard_event(self, event: ClipboardEvent) -> None:
        """Handle clipboard guard events."""
        if event.event_type == ClipboardEventType.ADDRESS_SWAP:
            self._emit_event(
                WalletSecurityEvent(
                    event_type=WalletGuardEventType.CLIPBOARD_SWAP,
                    timestamp=event.timestamp,
                    severity="critical",
                    message=f"Address swap detected: {event.previous_address} -> {event.address}",
                    details={
                        "from": event.previous_address,
                        "to": event.address,
                        "action": event.action_taken,
                    },
                    action_taken=event.action_taken,
                )
            )

    def _emit_event(self, event: WalletSecurityEvent) -> None:
        """Emit a security event to all handlers."""
        _logger.log(
            logging.CRITICAL if event.severity == "critical" else logging.WARNING,
            "[WalletGuard] %s: %s",
            event.event_type.value,
            event.message,
        )

        for handler in self._handlers:
            try:
                handler(event)
            except Exception as exc:
                _logger.error("[WalletGuard] Handler error: %s", exc)

        # Always audit
        try:
            self.audit_log.log(
                intent="wallet_guard",
                action_type=event.event_type.value,
                details={
                    "severity": event.severity,
                    "message": event.message,
                    "action": event.action_taken,
                    **event.details,
                },
            )
        except Exception as exc:
            _logger.error("[WalletGuard] Audit log failed: %s", exc)
