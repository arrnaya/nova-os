"""Security Policy Engine — configurable rule-based security enforcement.

Evaluates actions against a configurable policy rule set to determine
risk levels, block dangerous operations, and enforce organizational
security requirements.

Rules can be loaded from JSON/TOML files and updated at runtime.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Optional

_logger = logging.getLogger("nova_core.security.fortress_policy")

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class RiskLevel(Enum):
    """Risk classification for actions."""
    SAFE = auto()
    LOW = auto()
    MEDIUM = auto()
    HIGH = auto()
    CRITICAL = auto()


class ActionVerdict(Enum):
    """Enforcement verdict for an action."""
    ALLOW = auto()
    WARN = auto()
    REQUIRE_CONFIRMATION = auto()
    BLOCK = auto()


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class PolicyRule:
    """A single security policy rule.

    Attributes:
        name: Human-readable rule name.
        pattern: Regex pattern to match against action descriptions.
        risk_level: Assigned risk if matched.
        verdict: Enforcement action.
        requires_capability: Optional capability required to bypass.
        message: Human-readable message for the user.
    """
    name: str
    pattern: re.Pattern
    risk_level: RiskLevel
    verdict: ActionVerdict
    requires_capability: Optional[str] = None
    message: str = ""


# ---------------------------------------------------------------------------
# Default Rules
# ---------------------------------------------------------------------------

DEFAULT_RULES: list[dict[str, Any]] = [
    {
        "name": "file_delete",
        "pattern": r"\b(delete|remove|rm\s+-[rf]|unlink|shred)\b.*\b(file|directory|folder|path)",
        "risk_level": "HIGH",
        "verdict": "REQUIRE_CONFIRMATION",
        "message": "This action will permanently delete files.",
    },
    {
        "name": "system_format",
        "pattern": r"\b(format|mkfs|fdisk|parted|wipe|zero)\b.*\b(disk|drive|partition|device)",
        "risk_level": "CRITICAL",
        "verdict": "BLOCK",
        "message": "Disk formatting is blocked by security policy.",
    },
    {
        "name": "network_shell",
        "pattern": r"\b(nc|netcat|bash\s+-i|python\s+-c\s+.*socket|ncat)\b",
        "risk_level": "CRITICAL",
        "verdict": "BLOCK",
        "message": "Reverse shell connections are blocked.",
    },
    {
        "name": "email_send",
        "pattern": r"\b(send|deliver|transmit)\b.*\b(email|mail|message)\b",
        "risk_level": "MEDIUM",
        "verdict": "REQUIRE_CONFIRMATION",
        "message": "This action will send an email to external recipients.",
    },
    {
        "name": "code_execution",
        "pattern": r"\b(execute|run|eval|exec|compile)\b.*\b(code|script|python|shell|bash)",
        "risk_level": "HIGH",
        "verdict": "WARN",
        "message": "Code execution will run in a sandbox.",
    },
    {
        "name": "system_reboot",
        "pattern": r"\b(reboot|shutdown|power\s+off|halt|init\s+0)\b",
        "risk_level": "HIGH",
        "verdict": "REQUIRE_CONFIRMATION",
        "message": "This action will restart or shut down the system.",
    },
    {
        "name": "cloud_data_upload",
        "pattern": r"\b(upload|send|transmit)\b.*\b(cloud|api|anthropic|openai|remote)\b",
        "risk_level": "MEDIUM",
        "verdict": "REQUIRE_CONFIRMATION",
        "message": "This action will send data to a cloud service.",
    },
    {
        "name": "password_exposure",
        "pattern": r"\b(password|passwd|secret|key|token|credential)\b.*\b(expose|print|echo|log|write)\b",
        "risk_level": "HIGH",
        "verdict": "BLOCK",
        "message": "Exposing credentials is blocked by security policy.",
    },
    {
        "name": "privilege_escalation",
        "pattern": r"\b(sudo|su\s+-|pkexec|setuid|setcap)\b",
        "risk_level": "CRITICAL",
        "verdict": "BLOCK",
        "message": "Privilege escalation is blocked.",
    },
    {
        "name": "browser_automation",
        "pattern": r"\b(browser|playwright|selenium|puppeteer)\b.*\b(click|type|fill|submit|navigate)\b",
        "risk_level": "LOW",
        "verdict": "ALLOW",
        "message": "",
    },
]


# ---------------------------------------------------------------------------
# SecurityPolicyEngine
# ---------------------------------------------------------------------------

class SecurityPolicyEngine:
    """Configurable security policy evaluator.

    Loads rules from file or uses built-in defaults, evaluates actions against
    the rule set, and produces RiskLevel + ActionVerdict results.

    Args:
        policy_file: Optional JSON/TOML file with custom rules.
    """

    def __init__(self, policy_file: Optional[Path] = None) -> None:
        self.policy_file = policy_file
        self._rules: list[PolicyRule] = []
        self._loaded = False

    # ------------------------------------------------------------------
    # Rule loading
    # ------------------------------------------------------------------

    def load_rules(self) -> None:
        """Load policy rules from file or use defaults."""
        raw_rules: list[dict[str, Any]] = []

        if self.policy_file and self.policy_file.exists():
            try:
                suffix = self.policy_file.suffix.lower()
                if suffix == ".json":
                    raw_rules = json.loads(self.policy_file.read_text(encoding="utf-8"))
                elif suffix in (".toml", ".tml"):
                    try:
                        import tomllib
                        with open(self.policy_file, "rb") as f:
                            data = tomllib.load(f)
                        raw_rules = data.get("rules", [])
                    except ImportError:
                        _logger.warning("[SecurityPolicyEngine] tomllib not available, using defaults")
                        raw_rules = DEFAULT_RULES
                else:
                    raw_rules = DEFAULT_RULES
            except Exception as exc:
                _logger.error("[SecurityPolicyEngine] Failed to load policy file: %s", exc)
                raw_rules = DEFAULT_RULES
        else:
            raw_rules = DEFAULT_RULES

        self._rules = self._parse_rules(raw_rules)
        self._loaded = True
        _logger.info("[SecurityPolicyEngine] Loaded %d policy rules.", len(self._rules))

    @staticmethod
    def _parse_rules(raw: list[dict[str, Any]]) -> list[PolicyRule]:
        """Convert raw rule dicts to PolicyRule objects."""
        rules: list[PolicyRule] = []
        for r in raw:
            try:
                rules.append(PolicyRule(
                    name=r.get("name", "unnamed"),
                    pattern=re.compile(r.get("pattern", ""), re.IGNORECASE),
                    risk_level=RiskLevel[r.get("risk_level", "SAFE").upper()],
                    verdict=ActionVerdict[r.get("verdict", "ALLOW").upper()],
                    requires_capability=r.get("requires_capability"),
                    message=r.get("message", ""),
                ))
            except Exception as exc:
                _logger.warning("[SecurityPolicyEngine] Skipped invalid rule: %s", exc)
        return rules

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------

    def evaluate_action(self, action_description: str) -> dict[str, Any]:
        """Evaluate an action description against all policy rules.

        Rules are evaluated in order; the first match wins.

        Args:
            action_description: Human-readable action description.

        Returns:
            Dict with 'risk_level', 'verdict', 'blocked', 'rule_name',
            and 'message' keys.
        """
        if not self._loaded:
            self.load_rules()

        description_lower = action_description.lower()

        for rule in self._rules:
            if rule.pattern.search(description_lower):
                return {
                    "risk_level": rule.risk_level.name,
                    "verdict": rule.verdict.name,
                    "blocked": rule.verdict == ActionVerdict.BLOCK,
                    "rule_name": rule.name,
                    "message": rule.message,
                    "requires_confirmation": rule.verdict == ActionVerdict.REQUIRE_CONFIRMATION,
                    "warn": rule.verdict == ActionVerdict.WARN,
                }

        # No rule matched — default to SAFE/ALLOW
        return {
            "risk_level": RiskLevel.SAFE.name,
            "verdict": ActionVerdict.ALLOW.name,
            "blocked": False,
            "rule_name": "default",
            "message": "",
            "requires_confirmation": False,
            "warn": False,
        }

    def evaluate_batch(self, actions: list[str]) -> list[dict[str, Any]]:
        """Evaluate multiple actions and return results.

        Args:
            actions: List of action descriptions.

        Returns:
            List of evaluation result dicts.
        """
        return [self.evaluate_action(a) for a in actions]

    def get_risk_summary(self, actions: list[str]) -> dict[str, Any]:
        """Get an overall risk summary for a batch of actions.

        Args:
            actions: List of action descriptions.

        Returns:
            Dict with 'highest_risk', 'blocked_count', 'confirmation_count',
            'warnings', and 'details'.
        """
        results = self.evaluate_batch(actions)
        risk_order = [RiskLevel.SAFE, RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.CRITICAL]

        highest = RiskLevel.SAFE
        blocked = 0
        confirmations = 0
        warnings: list[str] = []

        for result in results:
            level = RiskLevel[result["risk_level"]]
            if risk_order.index(level) > risk_order.index(highest):
                highest = level
            if result["blocked"]:
                blocked += 1
            if result["requires_confirmation"]:
                confirmations += 1
            if result["warn"]:
                warnings.append(result["message"] or result["rule_name"])

        return {
            "highest_risk": highest.name,
            "blocked_count": blocked,
            "confirmation_count": confirmations,
            "warnings": warnings,
            "details": results,
        }

    # ------------------------------------------------------------------
    # Dynamic rule management
    # ------------------------------------------------------------------

    def add_rule(self, rule: PolicyRule) -> None:
        """Add a runtime policy rule."""
        self._rules.append(rule)
        _logger.info("[SecurityPolicyEngine] Added rule: %s", rule.name)

    def remove_rule(self, name: str) -> bool:
        """Remove a rule by name.

        Returns:
            True if a rule was removed.
        """
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.name != name]
        removed = before - len(self._rules)
        if removed:
            _logger.info("[SecurityPolicyEngine] Removed rule: %s", name)
        return removed > 0

    def get_rules(self) -> list[dict[str, Any]]:
        """Get all loaded rules as serializable dicts."""
        return [
            {
                "name": r.name,
                "pattern": r.pattern.pattern,
                "risk_level": r.risk_level.name,
                "verdict": r.verdict.name,
                "requires_capability": r.requires_capability,
                "message": r.message,
            }
            for r in self._rules
        ]

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        """Return policy engine status."""
        return {
            "status": "active" if self._loaded else "uninitialized",
            "rules_loaded": len(self._rules),
            "policy_file": str(self.policy_file) if self.policy_file else None,
        }
