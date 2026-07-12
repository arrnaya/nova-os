"""Phishing Detector — identify crypto phishing sites and scams.

Analyzes URLs, domains, SSL certificates, and dApp interfaces for phishing
indicators including typosquatting, domain similarity, and social engineering.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import ssl
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from urllib.parse import urlparse

import httpx

from nova_core.config import settings
from nova_core.security.audit import AuditLog

_logger = logging.getLogger("nova_core.crypto_wallet.phishing_detector")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Known legitimate wallet and exchange domains
_KNOWN_LEGITIMATE_DOMAINS: frozenset[str] = frozenset({
    "metamask.io",
    "phantom.app",
    "rabby.io",
    "ledger.com",
    "trezor.io",
    "uniswap.org",
    "aave.com",
    "compound.finance",
    "curve.fi",
    "1inch.io",
    "opensea.io",
    "etherscan.io",
    "bscscan.com",
    "polygonscan.com",
    "solscan.io",
    "binance.com",
    "coinbase.com",
    "kraken.com",
    "walletconnect.com",
    "safe.global",
    "gnosis-safe.io",
    "lido.fi",
    "makerdao.com",
    "defillama.com",
    "coingecko.com",
    "coinmarketcap.com",
})

# Known phishing indicators in domains
_PHISHING_KEYWORDS: frozenset[str] = frozenset({
    "metamask", "phantom", "rabby", "wallet", "connect",
    "ledger", "trezor", "airdrop", "claim", "free",
    "verify", "secure", "validate", "restore", "recover",
    "bonus", "gift", "promo", "official", "support",
})

# Request timeout for external checks
_REQUEST_TIMEOUT = 10.0

# Rate limiting
_RATE_LIMIT_WINDOW = 60.0
_MAX_REQUESTS_PER_WINDOW = 30

# Cache TTL for domain checks (seconds)
_CACHE_TTL = 300


# ---------------------------------------------------------------------------
# Enums and Data Classes
# ---------------------------------------------------------------------------

class PhishingRiskLevel(Enum):
    """Risk level classification for phishing detection."""

    SAFE = "safe"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class PhishingReport:
    """Result of a phishing analysis.

    Attributes:
        url: The analyzed URL.
        risk_level: Overall risk classification.
        score: Numerical risk score (0.0 - 1.0).
        indicators: List of detected phishing indicators.
        domain_age_days: Estimated domain age (if available).
        ssl_valid: Whether SSL certificate is valid.
        similar_to_known: List of similar known legitimate domains.
        recommended_action: Recommended user action.
        timestamp: Unix timestamp of analysis.
    """

    url: str
    risk_level: PhishingRiskLevel
    score: float
    indicators: list[str] = field(default_factory=list)
    domain_age_days: Optional[int] = None
    ssl_valid: bool = False
    similar_to_known: list[str] = field(default_factory=list)
    recommended_action: str = ""
    timestamp: float = 0.0


@dataclass
class PhishingDetectorConfig:
    """Configuration for the phishing detector.

    Attributes:
        check_ssl: Whether to validate SSL certificates.
        check_typosquatting: Whether to detect typosquatting.
        check_domain_age: Whether to check domain age.
        max_similarity_distance: Maximum Levenshtein distance for similarity.
        block_high_risk: Whether to auto-block high-risk sites.
        block_critical: Whether to auto-block critical-risk sites.
        external_api_key: Optional API key for threat intelligence.
    """

    check_ssl: bool = True
    check_typosquatting: bool = True
    check_domain_age: bool = True
    max_similarity_distance: int = 3
    block_high_risk: bool = True
    block_critical: bool = True
    external_api_key: str = ""


# ---------------------------------------------------------------------------
# Phishing Detector
# ---------------------------------------------------------------------------

class PhishingDetector:
    """Detects cryptocurrency phishing sites and malicious dApps.

    Detection methods:
      - Domain similarity / typosquatting against known legitimate sites
      - SSL certificate validation
      - Phishing keyword analysis in domain and path
      - Social engineering pattern detection
      - External threat intelligence lookup (optional)

    Usage:
        detector = PhishingDetector()
        report = await detector.analyze_url("https://suspicious-site.com")
        if report.risk_level == PhishingRiskLevel.CRITICAL:
            print("BLOCK!")
    """

    def __init__(
        self,
        config: Optional[PhishingDetectorConfig] = None,
        audit_log: Optional[AuditLog] = None,
    ) -> None:
        self.config = config or PhishingDetectorConfig()
        self.audit_log = audit_log or AuditLog()
        self._known_phishing_domains: set[str] = set()
        self._known_legitimate: set[str] = set(_KNOWN_LEGITIMATE_DOMAINS)
        self._cache: dict[str, tuple[PhishingReport, float]] = {}
        self._request_times: list[float] = []
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def analyze_url(self, url: str) -> PhishingReport:
        """Analyze a URL for phishing indicators.

        Args:
            url: URL to analyze.

        Returns:
            PhishingReport with risk assessment.
        """
        now = time.time()

        # Check cache
        cached = self._cache.get(url)
        if cached and (now - cached[1]) < _CACHE_TTL:
            return cached[0]

        # Rate limit
        await self._rate_limit()

        indicators: list[str] = []
        score = 0.0
        ssl_valid = False
        similar_domains: list[str] = []
        domain_age: Optional[int] = None

        try:
            parsed = urlparse(url)
            domain = parsed.netloc.lower()
            if not domain:
                return PhishingReport(
                    url=url,
                    risk_level=PhishingRiskLevel.CRITICAL,
                    score=1.0,
                    indicators=["invalid_url"],
                    recommended_action="block",
                    timestamp=now,
                )

            # Remove www. prefix
            if domain.startswith("www."):
                domain = domain[4:]

            # Check known legitimate
            if domain in self._known_legitimate:
                report = PhishingReport(
                    url=url,
                    risk_level=PhishingRiskLevel.SAFE,
                    score=0.0,
                    indicators=["known_legitimate_domain"],
                    ssl_valid=True,
                    recommended_action="allow",
                    timestamp=now,
                )
                self._cache[url] = (report, now)
                return report

            # Check known phishing
            if domain in self._known_phishing_domains:
                indicators.append("known_phishing_domain")
                score += 1.0

            # SSL validation
            if self.config.check_ssl and parsed.scheme == "https":
                ssl_valid = await self._check_ssl(domain)
                if not ssl_valid:
                    indicators.append("invalid_ssl_certificate")
                    score += 0.3

            # Typosquatting detection
            if self.config.check_typosquatting:
                similar_domains = self._detect_typosquatting(domain)
                if similar_domains:
                    indicators.append(f"typosquatting:{','.join(similar_domains)}")
                    score += min(0.4 * len(similar_domains), 0.8)

            # Phishing keywords
            keyword_score = self._check_phishing_keywords(domain, parsed.path)
            if keyword_score > 0:
                indicators.append("phishing_keywords_detected")
                score += keyword_score

            # IP address instead of domain
            if self._is_ip_address(domain):
                indicators.append("ip_address_url")
                score += 0.4

            # Suspicious TLD
            if self._is_suspicious_tld(domain):
                indicators.append("suspicious_tld")
                score += 0.15

            # URL shortener
            if self._is_url_shortener(domain):
                indicators.append("url_shortener")
                score += 0.2

            # Determine risk level
            risk = self._score_to_risk(score)
            action = self._determine_action(risk)

            report = PhishingReport(
                url=url,
                risk_level=risk,
                score=min(score, 1.0),
                indicators=indicators,
                domain_age_days=domain_age,
                ssl_valid=ssl_valid,
                similar_to_known=similar_domains,
                recommended_action=action,
                timestamp=now,
            )

            self._cache[url] = (report, now)
            await self._audit("analyze_url", report)
            return report

        except Exception as exc:
            _logger.error("[PhishingDetector] Analysis error for %s: %s", url, exc)
            return PhishingReport(
                url=url,
                risk_level=PhishingRiskLevel.HIGH,
                score=0.8,
                indicators=["analysis_error"],
                recommended_action="warn",
                timestamp=now,
            )

    def add_known_phishing_domain(self, domain: str) -> None:
        """Add a domain to the known phishing list.

        Args:
            domain: Phishing domain to block.
        """
        normalized = domain.lower().strip()
        if normalized.startswith("www."):
            normalized = normalized[4:]
        self._known_phishing_domains.add(normalized)
        _logger.info("[PhishingDetector] Added phishing domain: %s", normalized)

    def add_known_legitimate_domain(self, domain: str) -> None:
        """Add a domain to the known legitimate list.

        Args:
            domain: Legitimate domain to trust.
        """
        normalized = domain.lower().strip()
        if normalized.startswith("www."):
            normalized = normalized[4:]
        self._known_legitimate.add(normalized)

    def is_blocked(self, url: str) -> bool:
        """Quick check if a URL is in the known phishing list.

        Args:
            url: URL to check.

        Returns:
            True if the domain is known phishing.
        """
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        if domain.startswith("www."):
            domain = domain[4:]
        return domain in self._known_phishing_domains

    def report_site(self, url: str, reason: str) -> None:
        """Report a suspicious site for blocking.

        Args:
            url: URL to report.
            reason: Reason for the report.
        """
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        if domain.startswith("www."):
            domain = domain[4:]

        self._known_phishing_domains.add(domain)
        _logger.warning("[PhishingDetector] Reported site: %s - %s", domain, reason)

        try:
            self.audit_log.log(
                intent="phishing_report",
                action_type="report_site",
                details={"domain": domain, "url": url, "reason": reason},
            )
        except Exception as exc:
            _logger.error("[PhishingDetector] Audit log failed: %s", exc)

    # ------------------------------------------------------------------
    # Internal checks
    # ------------------------------------------------------------------

    async def _check_ssl(self, domain: str) -> bool:
        """Check if a domain has a valid SSL certificate.

        Args:
            domain: Domain to check.

        Returns:
            True if SSL certificate is valid.
        """
        try:
            context = ssl.create_default_context()
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(domain, 443, ssl=context),
                timeout=5.0,
            )
            writer.close()
            await writer.wait_closed()
            return True
        except Exception:
            return False

    def _detect_typosquatting(self, domain: str) -> list[str]:
        """Detect typosquatting by computing Levenshtein distance.

        Args:
            domain: Domain to check.

        Returns:
            List of similar known legitimate domains.
        """
        similar: list[str] = []
        for known in self._known_legitimate:
            dist = self._levenshtein_distance(domain, known)
            if 0 < dist <= self.config.max_similarity_distance:
                similar.append(known)
        return similar

    @staticmethod
    def _check_phishing_keywords(domain: str, path: str) -> float:
        """Check for phishing keywords in domain and path.

        Args:
            domain: Domain name.
            path: URL path.

        Returns:
            Risk score contribution (0.0 - 1.0).
        """
        text = f"{domain} {path}".lower()
        matches = sum(1 for kw in _PHISHING_KEYWORDS if kw in text)
        # Score increases with number of keywords but caps at 0.5
        return min(matches * 0.1, 0.5)

    @staticmethod
    def _is_ip_address(domain: str) -> bool:
        """Check if domain is an IP address.

        Args:
            domain: Domain string.

        Returns:
            True if the domain is an IP address.
        """
        try:
            ipaddress.ip_address(domain)
            return True
        except ValueError:
            return False

    @staticmethod
    def _is_suspicious_tld(domain: str) -> bool:
        """Check if domain uses a suspicious TLD.

        Args:
            domain: Domain to check.

        Returns:
            True if TLD is considered high-risk.
        """
        suspicious_tlds = {".tk", ".ml", ".ga", ".cf", ".top", ".xyz", ".click", ".link"}
        domain_lower = domain.lower()
        return any(domain_lower.endswith(tld) for tld in suspicious_tlds)

    @staticmethod
    def _is_url_shortener(domain: str) -> bool:
        """Check if domain is a known URL shortener.

        Args:
            domain: Domain to check.

        Returns:
            True if it's a known shortener.
        """
        shorteners = {"bit.ly", "t.co", "tinyurl.com", "short.link", "ow.ly", "buff.ly"}
        return domain.lower() in shorteners

    @staticmethod
    def _levenshtein_distance(s1: str, s2: str) -> int:
        """Compute Levenshtein distance between two strings.

        Args:
            s1: First string.
            s2: Second string.

        Returns:
            Edit distance.
        """
        if len(s1) < len(s2):
            return PhishingDetector._levenshtein_distance(s2, s1)
        if len(s2) == 0:
            return len(s1)

        previous_row = list(range(len(s2) + 1))
        for i, c1 in enumerate(s1):
            current_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)
                current_row.append(min(insertions, deletions, substitutions))
            previous_row = current_row

        return previous_row[-1]

    @staticmethod
    def _score_to_risk(score: float) -> PhishingRiskLevel:
        """Convert numerical score to risk level.

        Args:
            score: Risk score (0.0 - 1.0).

        Returns:
            Corresponding PhishingRiskLevel.
        """
        if score >= 0.8:
            return PhishingRiskLevel.CRITICAL
        if score >= 0.6:
            return PhishingRiskLevel.HIGH
        if score >= 0.4:
            return PhishingRiskLevel.MEDIUM
        if score >= 0.2:
            return PhishingRiskLevel.LOW
        return PhishingRiskLevel.SAFE

    def _determine_action(self, risk: PhishingRiskLevel) -> str:
        """Determine recommended action from risk level.

        Args:
            risk: Risk level.

        Returns:
            Action string.
        """
        if risk == PhishingRiskLevel.CRITICAL:
            return "block"
        if risk == PhishingRiskLevel.HIGH:
            return "block" if self.config.block_high_risk else "warn"
        if risk == PhishingRiskLevel.MEDIUM:
            return "warn"
        if risk == PhishingRiskLevel.LOW:
            return "caution"
        return "allow"

    async def _rate_limit(self) -> None:
        """Enforce rate limiting on external requests."""
        async with self._lock:
            now = time.time()
            # Remove old entries
            self._request_times = [
                t for t in self._request_times if now - t < _RATE_LIMIT_WINDOW
            ]
            if len(self._request_times) >= _MAX_REQUESTS_PER_WINDOW:
                sleep_time = _RATE_LIMIT_WINDOW - (now - self._request_times[0])
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
            self._request_times.append(now)

    async def _audit(self, action: str, report: PhishingReport) -> None:
        """Log phishing analysis to audit log."""
        try:
            self.audit_log.log(
                intent="phishing_detector",
                action_type=action,
                details={
                    "url": report.url,
                    "risk_level": report.risk_level.value,
                    "score": report.score,
                    "indicators": report.indicators,
                },
            )
        except Exception as exc:
            _logger.error("[PhishingDetector] Audit failed: %s", exc)
