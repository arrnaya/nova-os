"""Transaction Validator — validate cryptocurrency transactions.

Parses and validates Ethereum, Bitcoin, Solana, and Polygon transactions.
Checks for gas price anomalies, infinite approval risks, proxy contracts,
and verifies contract code via blockchain explorers.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

import httpx

from nova_core.config import settings
from nova_core.security.audit import AuditLog

_logger = logging.getLogger("nova_core.crypto_wallet.tx_validator")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# API endpoints
_ETHERSCAN_API = "https://api.etherscan.io/api"
_BSCSCAN_API = "https://api.bscscan.com/api"
_POLYGONSCAN_API = "https://api.polygonscan.com/api"
_SOLANA_API = "https://api.mainnet-beta.solana.com"

# Request timeouts
_API_TIMEOUT = 10.0

# Rate limiting
_RATE_LIMIT_WINDOW = 60.0
_MAX_API_CALLS_PER_WINDOW = 10

# Gas price thresholds (in gwei)
_ETH_GAS_WARN_GWEI = 200
_ETH_GAS_CRITICAL_GWEI = 500
_BSC_GAS_WARN_GWEI = 10
_BSC_GAS_CRITICAL_GWEI = 30
_POLYGON_GAS_WARN_GWEI = 500
_POLYGON_GAS_CRITICAL_GWEI = 2000

# Infinite approval threshold (very high value)
_INFINITE_APPROVAL_THRESHOLD = 2**200

# Proxy contract detection patterns
_PROXY_PATTERNS = [
    re.compile(r"implementation\(", re.IGNORECASE),
    re.compile(r"delegatecall", re.IGNORECASE),
    re.compile(r"upgradeTo", re.IGNORECASE),
    re.compile(r"transparent.*upgradeable", re.IGNORECASE),
    re.compile(r"eip.?1967", re.IGNORECASE),
]

# Known exploit patterns in contract code
_EXPLOIT_PATTERNS = [
    re.compile(r"selfdestruct", re.IGNORECASE),
    re.compile(r"delegatecall.*msg\.data", re.IGNORECASE),
    re.compile(r"call\.value\s*\(", re.IGNORECASE),
    re.compile(r"tx\.origin", re.IGNORECASE),
    re.compile(r"block\.timestamp", re.IGNORECASE),
    re.compile(r"assembly", re.IGNORECASE),
    re.compile(r"create2", re.IGNORECASE),
]

# ERC-20 function signatures
_ERC20_APPROVE_SIG = "0x095ea7b3"
_ERC20_TRANSFER_SIG = "0xa9059cbb"
_ERC20_TRANSFER_FROM_SIG = "0x23b872dd"

# Chain IDs
_CHAIN_ID_ETHEREUM = 1
_CHAIN_ID_BSC = 56
_CHAIN_ID_POLYGON = 137
_CHAIN_ID_SOLANA = 101  # Conceptual


# ---------------------------------------------------------------------------
# Enums and Data Classes
# ---------------------------------------------------------------------------

class TxRiskLevel(Enum):
    """Risk level for transaction validation."""

    SAFE = "safe"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ChainType(Enum):
    """Supported blockchain types."""

    ETHEREUM = "ethereum"
    BITCOIN = "bitcoin"
    SOLANA = "solana"
    POLYGON = "polygon"
    BINANCE_SMART_CHAIN = "bsc"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class TxValidationResult:
    """Result of transaction validation.

    Attributes:
        is_valid: Whether the transaction passes all checks.
        risk_level: Overall risk classification.
        chain: Blockchain type.
        warnings: List of warning messages.
        errors: List of blocking errors.
        contract_verified: Whether contract is verified on explorer.
        is_proxy: Whether the target is a proxy contract.
        is_upgradeable: Whether contract is upgradeable.
        gas_analysis: Gas price analysis.
        approval_analysis: Token approval analysis.
        exploit_indicators: Detected exploit patterns.
        recommended_action: Recommended action.
    """

    is_valid: bool
    risk_level: TxRiskLevel
    chain: ChainType
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    contract_verified: bool = False
    is_proxy: bool = False
    is_upgradeable: bool = False
    gas_analysis: dict = field(default_factory=dict)
    approval_analysis: dict = field(default_factory=dict)
    exploit_indicators: list[str] = field(default_factory=list)
    recommended_action: str = ""


@dataclass
class TxValidatorConfig:
    """Configuration for transaction validation.

    Attributes:
        etherscan_api_key: API key for Etherscan.
        bscscan_api_key: API key for BscScan.
        polygonscan_api_key: API key for PolygonScan.
        max_gas_multiplier: Max acceptable gas vs network average.
        block_infinite_approvals: Block infinite/unlimited token approvals.
        block_unverified_contracts: Block transactions to unverified contracts.
        block_proxy_contracts: Block transactions to proxy contracts.
        warn_upgradeable: Warn on upgradeable contracts.
    """

    etherscan_api_key: str = ""
    bscscan_api_key: str = ""
    polygonscan_api_key: str = ""
    max_gas_multiplier: float = 3.0
    block_infinite_approvals: bool = True
    block_unverified_contracts: bool = False
    block_proxy_contracts: bool = False
    warn_upgradeable: bool = True


# ---------------------------------------------------------------------------
# Transaction Validator
# ---------------------------------------------------------------------------

class TxValidator:
    """Validates cryptocurrency transactions for safety.

    Checks:
      - Transaction structure and format
      - Gas price anomalies
      - Infinite approval risks
      - Contract verification on explorers
      - Proxy / upgradeable contract detection
      - Known exploit patterns
      - Token allowance analysis

    Usage:
        validator = TxValidator(config=TxValidatorConfig(etherscan_api_key="..."))
        result = await validator.validate_eth_transaction(tx_dict)
        if not result.is_valid:
            print("Transaction blocked:", result.errors)
    """

    def __init__(
        self,
        config: Optional[TxValidatorConfig] = None,
        audit_log: Optional[AuditLog] = None,
    ) -> None:
        self.config = config or TxValidatorConfig()
        self.audit_log = audit_log or AuditLog()
        self._request_times: list[float] = []
        self._lock = asyncio.Lock()
        self._http_client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with timeouts."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=_API_TIMEOUT)
        return self._http_client

    async def close(self) -> None:
        """Close HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def validate_eth_transaction(
        self,
        tx: dict,
        chain: ChainType = ChainType.ETHEREUM,
    ) -> TxValidationResult:
        """Validate an Ethereum-compatible transaction.

        Args:
            tx: Transaction dictionary with to, value, data, gasPrice/maxFeePerGas.
            chain: Blockchain type (ETHEREUM, POLYGON, BSC).

        Returns:
            TxValidationResult with analysis.
        """
        warnings: list[str] = []
        errors: list[str] = []
        contract_verified = False
        is_proxy = False
        is_upgradeable = False
        exploit_indicators: list[str] = []
        gas_analysis: dict = {}
        approval_analysis: dict = {}

        to_address = tx.get("to", "")
        data = tx.get("data", "")
        value = tx.get("value", "0x0")

        # Validate address format
        if not to_address or not re.match(r"^0x[a-fA-F0-9]{40}$", to_address):
            errors.append("invalid_destination_address")
            return TxValidationResult(
                is_valid=False,
                risk_level=TxRiskLevel.CRITICAL,
                chain=chain,
                errors=errors,
                recommended_action="block",
            )

        # Gas analysis
        gas_analysis = await self._analyze_gas(tx, chain)
        if gas_analysis.get("is_anomaly", False):
            if gas_analysis.get("is_critical", False):
                errors.append(f"gas_price_anomaly: {gas_analysis.get('gas_gwei', 0)} gwei")
            else:
                warnings.append(f"high_gas_price: {gas_analysis.get('gas_gwei', 0)} gwei")

        # Contract analysis
        if to_address:
            contract_info = await self._check_contract(to_address, chain)
            contract_verified = contract_info.get("verified", False)
            is_proxy = contract_info.get("is_proxy", False)
            is_upgradeable = contract_info.get("is_upgradeable", False)
            exploit_indicators = contract_info.get("exploit_indicators", [])

            if self.config.block_unverified_contracts and not contract_verified:
                errors.append("contract_not_verified")

            if self.config.block_proxy_contracts and is_proxy:
                errors.append("proxy_contract")

            if self.config.warn_upgradeable and is_upgradeable:
                warnings.append("upgradeable_contract")

            for indicator in exploit_indicators:
                warnings.append(f"exploit_indicator: {indicator}")

        # Approval analysis
        if data and len(data) >= 10:
            sig = data[:10].lower()
            if sig == _ERC20_APPROVE_SIG:
                approval_analysis = self._analyze_approval(data)
                if approval_analysis.get("is_infinite", False):
                    if self.config.block_infinite_approvals:
                        errors.append("infinite_token_approval")
                    else:
                        warnings.append("infinite_token_approval")

        # Determine risk and action
        risk = self._calculate_risk(errors, warnings, exploit_indicators)
        action = "block" if errors else ("warn" if warnings else "allow")
        is_valid = len(errors) == 0

        # Fail-safe: if contract check failed entirely, block
        if contract_info.get("check_failed", False):
            _logger.warning("[TxValidator] Contract check failed for %s, blocking", to_address)
            is_valid = False
            errors.append("contract_verification_failed")
            risk = TxRiskLevel.HIGH
            action = "block"

        result = TxValidationResult(
            is_valid=is_valid,
            risk_level=risk,
            chain=chain,
            warnings=warnings,
            errors=errors,
            contract_verified=contract_verified,
            is_proxy=is_proxy,
            is_upgradeable=is_upgradeable,
            gas_analysis=gas_analysis,
            approval_analysis=approval_analysis,
            exploit_indicators=exploit_indicators,
            recommended_action=action,
        )

        await self._audit("validate_eth_transaction", result, to_address)
        return result

    async def validate_btc_transaction(self, tx: dict) -> TxValidationResult:
        """Validate a Bitcoin transaction.

        Args:
            tx: Transaction dictionary.

        Returns:
            TxValidationResult.
        """
        warnings: list[str] = []
        errors: list[str] = []

        # Basic validation
        if not tx.get("to"):
            errors.append("missing_destination")

        to_addr = tx.get("to", "")
        if not (
            re.match(r"^1[a-zA-Z0-9]{25,34}$", to_addr)
            or re.match(r"^3[a-zA-Z0-9]{25,34}$", to_addr)
            or re.match(r"^bc1[a-zA-Z0-9]{11,71}$", to_addr)
        ):
            errors.append("invalid_btc_address")

        # Fee check
        fee = tx.get("fee", 0)
        if fee > 1000000:  # > 0.01 BTC fee is suspicious
            warnings.append(f"high_fee: {fee} satoshis")

        risk = TxRiskLevel.CRITICAL if errors else (TxRiskLevel.MEDIUM if warnings else TxRiskLevel.SAFE)
        result = TxValidationResult(
            is_valid=len(errors) == 0,
            risk_level=risk,
            chain=ChainType.BITCOIN,
            warnings=warnings,
            errors=errors,
            recommended_action="block" if errors else "allow",
        )
        await self._audit("validate_btc_transaction", result, to_addr)
        return result

    async def validate_solana_transaction(self, tx: dict) -> TxValidationResult:
        """Validate a Solana transaction.

        Args:
            tx: Transaction dictionary.

        Returns:
            TxValidationResult.
        """
        warnings: list[str] = []
        errors: list[str] = []

        to_addr = tx.get("to", "")
        if not re.match(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$", to_addr):
            errors.append("invalid_solana_address")

        # Program ID checks could be added here
        instructions = tx.get("instructions", [])
        if len(instructions) > 10:
            warnings.append("many_instructions")

        risk = TxRiskLevel.CRITICAL if errors else (TxRiskLevel.MEDIUM if warnings else TxRiskLevel.SAFE)
        result = TxValidationResult(
            is_valid=len(errors) == 0,
            risk_level=risk,
            chain=ChainType.SOLANA,
            warnings=warnings,
            errors=errors,
            recommended_action="block" if errors else "allow",
        )
        await self._audit("validate_solana_transaction", result, to_addr)
        return result

    async def check_token_allowance(
        self,
        token_contract: str,
        owner: str,
        spender: str,
        chain: ChainType = ChainType.ETHEREUM,
    ) -> dict:
        """Check current token allowance.

        Args:
            token_contract: ERC-20 token contract address.
            owner: Token owner address.
            spender: Approved spender address.
            chain: Blockchain type.

        Returns:
            Dictionary with allowance information.
        """
        # This would typically call the allowance() function via RPC
        # For now, return a placeholder structure
        return {
            "token": token_contract,
            "owner": owner,
            "spender": spender,
            "allowance": "unknown",
            "is_infinite": False,
            "chain": chain.value,
            "note": "Requires on-chain RPC call for actual value",
        }

    # ------------------------------------------------------------------
    # Internal analysis
    # ------------------------------------------------------------------

    async def _analyze_gas(self, tx: dict, chain: ChainType) -> dict:
        """Analyze gas price for anomalies.

        Args:
            tx: Transaction dict.
            chain: Chain type.

        Returns:
            Gas analysis dictionary.
        """
        gas_price = 0
        if "maxFeePerGas" in tx:
            gas_price = int(tx["maxFeePerGas"], 16) if isinstance(tx["maxFeePerGas"], str) else int(tx["maxFeePerGas"])
        elif "gasPrice" in tx:
            gas_price = int(tx["gasPrice"], 16) if isinstance(tx["gasPrice"], str) else int(tx["gasPrice"])

        gwei = gas_price / 1e9

        if chain == ChainType.ETHEREUM:
            warn = _ETH_GAS_WARN_GWEI
            critical = _ETH_GAS_CRITICAL_GWEI
        elif chain == ChainType.BINANCE_SMART_CHAIN:
            warn = _BSC_GAS_WARN_GWEI
            critical = _BSC_GAS_CRITICAL_GWEI
        elif chain == ChainType.POLYGON:
            warn = _POLYGON_GAS_WARN_GWEI
            critical = _POLYGON_GAS_CRITICAL_GWEI
        else:
            warn = 100
            critical = 500

        return {
            "gas_gwei": round(gwei, 2),
            "is_anomaly": gwei > warn,
            "is_critical": gwei > critical,
            "threshold_warn": warn,
            "threshold_critical": critical,
        }

    @staticmethod
    def _analyze_approval(data: str) -> dict:
        """Analyze ERC-20 approve transaction data.

        Args:
            data: Transaction data hex string.

        Returns:
            Approval analysis dictionary.
        """
        # approve(address spender, uint256 amount)
        # data = 0x095ea7b3 + 32 bytes spender + 32 bytes amount
        if len(data) < 138:
            return {"is_infinite": False, "amount": "0"}

        amount_hex = data[74:138]
        try:
            amount = int(amount_hex, 16)
        except ValueError:
            return {"is_infinite": False, "amount": "0"}

        is_infinite = amount > _INFINITE_APPROVAL_THRESHOLD
        return {
            "is_infinite": is_infinite,
            "amount": str(amount),
            "amount_hex": amount_hex,
        }

    async def _check_contract(self, address: str, chain: ChainType) -> dict:
        """Check contract verification and safety via explorer API.

        Args:
            address: Contract address.
            chain: Blockchain type.

        Returns:
            Contract info dictionary.
        """
        result = {
            "verified": False,
            "is_proxy": False,
            "is_upgradeable": False,
            "exploit_indicators": [],
            "check_failed": False,
        }

        api_key = ""
        api_url = ""
        if chain == ChainType.ETHEREUM:
            api_key = self.config.etherscan_api_key
            api_url = _ETHERSCAN_API
        elif chain == ChainType.BINANCE_SMART_CHAIN:
            api_key = self.config.bscscan_api_key
            api_url = _BSCSCAN_API
        elif chain == ChainType.POLYGON:
            api_key = self.config.polygonscan_api_key
            api_url = _POLYGONSCAN_API
        else:
            return result

        if not api_key:
            # Without API key, skip verification check
            return result

        await self._rate_limit()

        try:
            client = await self._get_client()
            params = {
                "module": "contract",
                "action": "getsourcecode",
                "address": address,
                "apikey": api_key,
            }
            response = await client.get(api_url, params=params)
            data = response.json()

            if data.get("status") == "1" and data.get("result"):
                contract_data = data["result"][0]
                source_code = contract_data.get("SourceCode", "")
                result["verified"] = bool(source_code)

                if source_code:
                    # Check for proxy patterns
                    for pattern in _PROXY_PATTERNS:
                        if pattern.search(source_code):
                            result["is_proxy"] = True
                            result["is_upgradeable"] = True
                            break

                    # Check for exploit indicators
                    for pattern in _EXPLOIT_PATTERNS:
                        if pattern.search(source_code):
                            indicator = pattern.pattern[:30]
                            if indicator not in result["exploit_indicators"]:
                                result["exploit_indicators"].append(indicator)

            return result

        except Exception as exc:
            _logger.error("[TxValidator] Contract check failed: %s", exc)
            result["check_failed"] = True
            return result

    @staticmethod
    def _calculate_risk(
        errors: list[str],
        warnings: list[str],
        exploit_indicators: list[str],
    ) -> TxRiskLevel:
        """Calculate transaction risk level.

        Args:
            errors: Blocking errors.
            warnings: Warnings.
            exploit_indicators: Detected exploit patterns.

        Returns:
            TxRiskLevel.
        """
        if errors:
            return TxRiskLevel.CRITICAL
        if exploit_indicators:
            return TxRiskLevel.HIGH
        if len(warnings) >= 2:
            return TxRiskLevel.HIGH
        if warnings:
            return TxRiskLevel.MEDIUM
        return TxRiskLevel.SAFE

    async def _rate_limit(self) -> None:
        """Enforce API rate limiting."""
        async with self._lock:
            now = asyncio.get_event_loop().time()
            self._request_times = [
                t for t in self._request_times if now - t < _RATE_LIMIT_WINDOW
            ]
            if len(self._request_times) >= _MAX_API_CALLS_PER_WINDOW:
                sleep_time = _RATE_LIMIT_WINDOW - (now - self._request_times[0])
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
            self._request_times.append(now)

    async def _audit(
        self,
        action: str,
        result: TxValidationResult,
        to_address: str,
    ) -> None:
        """Log validation result to audit log."""
        try:
            self.audit_log.log(
                intent="tx_validator",
                action_type=action,
                details={
                    "to": to_address,
                    "valid": result.is_valid,
                    "risk": result.risk_level.value,
                    "warnings": result.warnings,
                    "errors": result.errors,
                    "chain": result.chain.value,
                },
            )
        except Exception as exc:
            _logger.error("[TxValidator] Audit failed: %s", exc)
