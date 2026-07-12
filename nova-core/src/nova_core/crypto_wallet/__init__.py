"""Crypto Wallet Guard — defense-in-depth protection for cryptocurrency assets on NOVA OS.

Provides multi-layer security for browser wallets (MetaMask, Phantom, Rabby, etc.)
including transaction validation, phishing detection, address book management,
clipboard protection, extension scanning, and hardware wallet integration stubs.

Usage:
    from nova_core.crypto_wallet import WalletGuard
    guard = WalletGuard()
    await guard.start_monitoring()
"""

from .address_book import AddressBook, AddressEntry, AddressType, ListType
from .clipboard_guard import ClipboardGuard, ClipboardEvent
from .extension_scanner import ExtensionScanner, ExtensionRisk, ExtensionScanResult
from .phishing_detector import PhishingDetector, PhishingReport, PhishingRiskLevel
from .tx_validator import TxValidator, TxValidationResult, TxRiskLevel
from .wallet_guard import WalletGuard, WalletGuardConfig, WalletSecurityEvent

__all__ = [
    "AddressBook",
    "AddressEntry",
    "AddressType",
    "ClipboardGuard",
    "ClipboardEvent",
    "ExtensionScanner",
    "ExtensionRisk",
    "ExtensionScanResult",
    "ListType",
    "PhishingDetector",
    "PhishingReport",
    "PhishingRiskLevel",
    "TxValidator",
    "TxValidationResult",
    "TxRiskLevel",
    "WalletGuard",
    "WalletGuardConfig",
    "WalletSecurityEvent",
]
