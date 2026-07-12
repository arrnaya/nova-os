"""Extension Scanner — detect malicious browser extensions.

Scans Chrome and Firefox extensions for malicious code patterns,
permission abuse, known vulnerabilities, and suspicious network activity.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from nova_core.config import settings
from nova_core.security.audit import AuditLog

_logger = logging.getLogger("nova_core.crypto_wallet.extension_scanner")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Chrome extension paths on Linux
_CHROME_EXTENSION_PATHS = [
    Path.home() / ".config" / "google-chrome" / "Default" / "Extensions",
    Path.home() / ".config" / "chromium" / "Default" / "Extensions",
    Path.home() / ".config" / "brave" / "Default" / "Extensions",
    Path.home() / ".config" / "opera" / "Extensions",
]

# Firefox extension paths
_FIREFOX_EXTENSION_PATHS = [
    Path.home() / ".mozilla" / "firefox",
]

# Malicious code patterns to detect
_MALICIOUS_PATTERNS = [
    # Keylogging
    re.compile(r"addEventListener\s*\(\s*['\"]key", re.IGNORECASE),
    re.compile(r"onkey\w+\s*=", re.IGNORECASE),
    re.compile(r"keylogger", re.IGNORECASE),
    # Clipboard stealing
    re.compile(r"clipboardData|clipboard", re.IGNORECASE),
    re.compile(r"execCommand\s*\(\s*['\"]copy", re.IGNORECASE),
    re.compile(r"navigator\.clipboard", re.IGNORECASE),
    # Password / seed phrase theft
    re.compile(r"seed\s*phrase|mnemonic|private\s*key|secret\s*key", re.IGNORECASE),
    re.compile(r"password|passphrase|wallet.*unlock", re.IGNORECASE),
    # WebRequest interception (common in malicious extensions)
    re.compile(r"chrome\.webRequest", re.IGNORECASE),
    re.compile(r"browser\.webRequest", re.IGNORECASE),
    # Remote code execution
    re.compile(r"eval\s*\(", re.IGNORECASE),
    re.compile(r"Function\s*\(", re.IGNORECASE),
    re.compile(r"setTimeout\s*\(\s*['\"].+['\"]\s*\)", re.IGNORECASE),
    re.compile(r"setInterval\s*\(\s*['\"].+['\"]\s*\)", re.IGNORECASE),
    re.compile(r"fetch\s*\(\s*['\"]https?://", re.IGNORECASE),
    re.compile(r"XMLHttpRequest", re.IGNORECASE),
    # Crypto-specific theft
    re.compile(r"ethereum|web3|sendTransaction|signTransaction", re.IGNORECASE),
    re.compile(r"eth_requestAccounts|eth_sendTransaction", re.IGNORECASE),
    re.compile(r"solana|phantom|window\.solana", re.IGNORECASE),
    re.compile(r"bitcoin|btc|signmessage", re.IGNORECASE),
    # Obfuscation indicators
    re.compile(r"\\\\x[0-9a-fA-F]{2}", re.IGNORECASE),
    re.compile(r"String\.fromCharCode", re.IGNORECASE),
    re.compile(r"atob\s*\(|btoa\s*\(", re.IGNORECASE),
    re.compile(r"decodeURIComponent|unescape", re.IGNORECASE),
    # DOM manipulation for phishing
    re.compile(r"innerHTML\s*=|outerHTML\s*=", re.IGNORECASE),
    re.compile(r"document\.write\s*\(", re.IGNORECASE),
    re.compile(r"createElement\s*\(\s*['\"]iframe", re.IGNORECASE),
]

# Dangerous permissions
_DANGEROUS_PERMISSIONS: frozenset[str] = frozenset({
    "<all_urls>",
    "*://*/*",
    "webRequestBlocking",
    "debugger",
    "nativeMessaging",
    "proxy",
    "downloads",
    "tabs",
    "history",
    "bookmarks",
    "cookies",
    "webNavigation",
    "contentSettings",
    "management",
})

# Permissions that are suspicious for wallet-related extensions
_SUSPICIOUS_WALLET_PERMISSIONS: frozenset[str] = frozenset({
    "clipboardWrite",
    "clipboardRead",
    "background",
    "storage",
    "unlimitedStorage",
})

# Known malicious extension IDs (example hashes, would be updated from threat intel)
_KNOWN_MALICIOUS_IDS: frozenset[str] = frozenset({
    # Placeholder - in production this would be synced from threat feeds
})


# ---------------------------------------------------------------------------
# Enums and Data Classes
# ---------------------------------------------------------------------------

class ExtensionRisk(Enum):
    """Risk level for a browser extension."""

    SAFE = "safe"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class ExtensionScanResult:
    """Result of scanning a single extension.

    Attributes:
        extension_id: Extension identifier.
        name: Extension name.
        version: Extension version.
        browser: Browser type (chrome/firefox).
        risk_level: Overall risk classification.
        matched_patterns: List of matched malicious patterns.
        dangerous_permissions: List of dangerous permissions found.
        is_known_malicious: Whether in known malicious list.
        manifest_analysis: Key manifest findings.
        file_path: Path to extension files.
        recommended_action: Recommended action.
    """

    extension_id: str
    name: str
    version: str
    browser: str
    risk_level: ExtensionRisk
    matched_patterns: list[str] = field(default_factory=list)
    dangerous_permissions: list[str] = field(default_factory=list)
    is_known_malicious: bool = False
    manifest_analysis: dict = field(default_factory=dict)
    file_path: str = ""
    recommended_action: str = ""


@dataclass
class ExtensionScannerConfig:
    """Configuration for the extension scanner.

    Attributes:
        scan_chrome: Whether to scan Chrome extensions.
        scan_firefox: Whether to scan Firefox extensions.
        scan_javascript: Whether to scan JS files for patterns.
        max_files_per_extension: Maximum files to scan.
        block_on_critical: Auto-block critical extensions.
        block_on_high: Auto-block high-risk extensions.
    """

    scan_chrome: bool = True
    scan_firefox: bool = True
    scan_javascript: bool = True
    max_files_per_extension: int = 50
    block_on_critical: bool = True
    block_on_high: bool = False


# ---------------------------------------------------------------------------
# Extension Scanner
# ---------------------------------------------------------------------------

class ExtensionScanner:
    """Scans browser extensions for malicious indicators.

    Detects:
      - Malicious code patterns in JS/HTML files
      - Overly broad or dangerous permissions
      - Known malicious extension IDs
      - Manifest analysis (content scripts, background pages)
      - Obfuscation indicators

    Usage:
        scanner = ExtensionScanner()
        results = await scanner.scan_all()
        for result in results:
            if result.risk_level == ExtensionRisk.CRITICAL:
                print(f"BLOCK: {result.name}")
    """

    def __init__(
        self,
        config: Optional[ExtensionScannerConfig] = None,
        audit_log: Optional[AuditLog] = None,
    ) -> None:
        self.config = config or ExtensionScannerConfig()
        self.audit_log = audit_log or AuditLog()
        self._known_malicious: set[str] = set(_KNOWN_MALICIOUS_IDS)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def scan_all(self) -> list[ExtensionScanResult]:
        """Scan all installed browser extensions.

        Returns:
            List of scan results.
        """
        results: list[ExtensionScanResult] = []
        tasks: list[asyncio.Task] = []

        if self.config.scan_chrome:
            for base_path in _CHROME_EXTENSION_PATHS:
                if base_path.exists():
                    tasks.append(asyncio.create_task(self._scan_chrome_extensions(base_path)))

        if self.config.scan_firefox:
            for base_path in _FIREFOX_EXTENSION_PATHS:
                if base_path.exists():
                    tasks.append(asyncio.create_task(self._scan_firefox_extensions(base_path)))

        for completed in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(completed, list):
                results.extend(completed)
            elif isinstance(completed, Exception):
                _logger.error("[ExtensionScanner] Scan task error: %s", completed)

        # Audit log summary
        critical_count = sum(1 for r in results if r.risk_level == ExtensionRisk.CRITICAL)
        high_count = sum(1 for r in results if r.risk_level == ExtensionRisk.HIGH)
        if critical_count or high_count:
            try:
                self.audit_log.log(
                    intent="extension_scan",
                    action_type="scan_complete",
                    details={
                        "total_scanned": len(results),
                        "critical": critical_count,
                        "high": high_count,
                    },
                )
            except Exception as exc:
                _logger.error("[ExtensionScanner] Audit failed: %s", exc)

        return results

    async def scan_single(
        self,
        extension_path: Path,
        browser: str = "chrome",
    ) -> Optional[ExtensionScanResult]:
        """Scan a single extension directory.

        Args:
            extension_path: Path to extension directory.
            browser: Browser type.

        Returns:
            Scan result or None if invalid.
        """
        manifest_path = extension_path / "manifest.json"
        if not manifest_path.exists():
            return None

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

        ext_id = extension_path.name
        name = manifest.get("name", "Unknown")
        version = manifest.get("version", "0.0.0")

        # Known malicious check
        is_known_malicious = ext_id in self._known_malicious

        # Analyze permissions
        permissions = manifest.get("permissions", []) + manifest.get("optional_permissions", [])
        dangerous = [p for p in permissions if p in _DANGEROUS_PERMISSIONS]
        suspicious = [p for p in permissions if p in _SUSPICIOUS_WALLET_PERMISSIONS]

        # Content scripts analysis
        content_scripts = manifest.get("content_scripts", [])
        matches = []
        for cs in content_scripts:
            matches.extend(cs.get("matches", []))

        # Background / service worker
        background = manifest.get("background", {})
        has_persistent_bg = background.get("persistent", False)

        manifest_analysis = {
            "permissions_count": len(permissions),
            "dangerous_permissions": dangerous,
            "suspicious_permissions": suspicious,
            "content_script_matches": matches,
            "has_persistent_background": has_persistent_bg,
            "web_accessible_resources": manifest.get("web_accessible_resources", []),
        }

        # Scan files for malicious patterns
        matched_patterns: list[str] = []
        if self.config.scan_javascript:
            matched_patterns = await self._scan_files(extension_path)

        # Calculate risk
        risk = self._calculate_risk(
            is_known_malicious,
            dangerous,
            suspicious,
            matched_patterns,
            has_persistent_bg,
            matches,
        )

        action = self._determine_action(risk)

        result = ExtensionScanResult(
            extension_id=ext_id,
            name=name,
            version=version,
            browser=browser,
            risk_level=risk,
            matched_patterns=matched_patterns,
            dangerous_permissions=dangerous,
            is_known_malicious=is_known_malicious,
            manifest_analysis=manifest_analysis,
            file_path=str(extension_path),
            recommended_action=action,
        )

        if risk in (ExtensionRisk.HIGH, ExtensionRisk.CRITICAL):
            try:
                self.audit_log.log(
                    intent="extension_scan",
                    action_type="high_risk_extension",
                    details={
                        "extension_id": ext_id,
                        "name": name,
                        "risk": risk.value,
                        "patterns": matched_patterns,
                        "permissions": dangerous,
                    },
                )
            except Exception as exc:
                _logger.error("[ExtensionScanner] Audit failed: %s", exc)

        return result

    def add_known_malicious_id(self, extension_id: str) -> None:
        """Add an extension ID to the known malicious list.

        Args:
            extension_id: Malicious extension ID.
        """
        self._known_malicious.add(extension_id)

    # ------------------------------------------------------------------
    # Internal scanning
    # ------------------------------------------------------------------

    async def _scan_chrome_extensions(self, base_path: Path) -> list[ExtensionScanResult]:
        """Scan Chrome extension directories."""
        results: list[ExtensionScanResult] = []
        for ext_id_dir in base_path.iterdir():
            if not ext_id_dir.is_dir():
                continue
            # Chrome extensions are nested by version
            for version_dir in ext_id_dir.iterdir():
                if version_dir.is_dir():
                    result = await self.scan_single(version_dir, browser="chrome")
                    if result:
                        results.append(result)
                    break  # Only scan latest version
        return results

    async def _scan_firefox_extensions(self, base_path: Path) -> list[ExtensionScanResult]:
        """Scan Firefox extension directories."""
        results: list[ExtensionScanResult] = []
        # Firefox extensions are stored as .xpi files or extracted directories
        for profile_dir in base_path.iterdir():
            if not profile_dir.is_dir():
                continue
            extensions_dir = profile_dir / "extensions"
            if not extensions_dir.exists():
                continue
            for item in extensions_dir.iterdir():
                if item.is_dir():
                    result = await self.scan_single(item, browser="firefox")
                    if result:
                        results.append(result)
                elif item.suffix == ".xpi":
                    # XPI files are ZIP archives - would need extraction in production
                    _logger.debug("Skipping XPI file: %s", item)
        return results

    async def _scan_files(self, extension_path: Path) -> list[str]:
        """Scan extension files for malicious patterns.

        Args:
            extension_path: Path to extension directory.

        Returns:
            List of matched pattern descriptions.
        """
        matched: list[str] = []
        files_scanned = 0

        for file_path in extension_path.rglob("*"):
            if not file_path.is_file():
                continue
            if file_path.suffix not in {".js", ".html", ".json", ".css"}:
                continue
            if files_scanned >= self.config.max_files_per_extension:
                break

            try:
                content = file_path.read_text(encoding="utf-8", errors="replace")
                files_scanned += 1
            except OSError:
                continue

            for pattern in _MALICIOUS_PATTERNS:
                if pattern.search(content):
                    desc = f"{pattern.pattern[:40]}... in {file_path.name}"
                    if desc not in matched:
                        matched.append(desc)

        return matched

    @staticmethod
    def _calculate_risk(
        known_malicious: bool,
        dangerous: list[str],
        suspicious: list[str],
        patterns: list[str],
        persistent_bg: bool,
        matches: list[str],
    ) -> ExtensionRisk:
        """Calculate overall risk level.

        Args:
            known_malicious: In known bad list.
            dangerous: Dangerous permissions.
            suspicious: Suspicious permissions.
            patterns: Matched malicious patterns.
            persistent_bg: Has persistent background.
            matches: Content script match patterns.

        Returns:
            ExtensionRisk level.
        """
        if known_malicious:
            return ExtensionRisk.CRITICAL

        score = 0
        if patterns:
            score += min(len(patterns) * 15, 60)
        if dangerous:
            score += len(dangerous) * 20
        if suspicious:
            score += len(suspicious) * 5
        if persistent_bg:
            score += 10
        if any("<all_urls>" in m or "*://*/*" in m for m in matches):
            score += 25

        if score >= 80:
            return ExtensionRisk.CRITICAL
        if score >= 60:
            return ExtensionRisk.HIGH
        if score >= 40:
            return ExtensionRisk.MEDIUM
        if score >= 20:
            return ExtensionRisk.LOW
        return ExtensionRisk.SAFE

    def _determine_action(self, risk: ExtensionRisk) -> str:
        """Determine recommended action.

        Args:
            risk: Risk level.

        Returns:
            Action string.
        """
        if risk == ExtensionRisk.CRITICAL:
            return "block_remove" if self.config.block_on_critical else "warn"
        if risk == ExtensionRisk.HIGH:
            return "block_remove" if self.config.block_on_high else "warn"
        if risk == ExtensionRisk.MEDIUM:
            return "review"
        if risk == ExtensionRisk.LOW:
            return "monitor"
        return "allow"
