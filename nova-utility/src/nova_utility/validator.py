"""Security validator for generated utilities.

Provides defense-in-depth validation through:
1. AST-based static analysis for Python code
2. Pattern matching for dangerous shell constructs
3. Capability extraction from security annotations
4. File path sanitization and traversal checks
"""

from __future__ import annotations

import ast
import hashlib
import logging
import re
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from nova_utility.config import settings

logger = logging.getLogger("nova_utility.validator")


class Severity(Enum):
    """Validation severity levels."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass(frozen=True)
class Violation:
    """A single security violation found during validation."""

    severity: Severity
    rule_id: str
    message: str
    line: int | None = None
    column: int | None = None
    remediation: str | None = None


@dataclass
class ValidationResult:
    """Result of validating a generated utility."""

    passed: bool
    utility_type: str
    content_hash: str
    violations: list[Violation] = field(default_factory=list)
    capabilities: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_violation(self, violation: Violation) -> None:
        """Add a violation to the result."""
        self.violations.append(violation)
        if violation.severity in (Severity.ERROR, Severity.CRITICAL):
            self.passed = False

    @property
    def critical_count(self) -> int:
        """Count of CRITICAL violations."""
        return sum(1 for v in self.violations if v.severity == Severity.CRITICAL)

    @property
    def error_count(self) -> int:
        """Count of ERROR violations."""
        return sum(1 for v in self.violations if v.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        """Count of WARNING violations."""
        return sum(1 for v in self.violations if v.severity == Severity.WARNING)


class SecurityValidator:
    """Defense-in-depth security validator for generated utilities.

    Performs syntactic validation, static analysis, and capability
    extraction on generated utility scripts.
    """

    # Dangerous shell patterns (regex)
    SHELL_DANGEROUS_PATTERNS: list[tuple[str, str, Severity, str]] = [
        (
            r"rm\s+-rf\s+/\s*;?\s*$|rm\s+-rf\s+/\s+;|rm\s+-rf\s+/[\"\']",
            "SHELL-001",
            Severity.CRITICAL,
            "Removing the root filesystem is never allowed.",
        ),
        (
            r">\s*/dev/sda|dd\s+if=/dev/zero\s+of=/dev/sd",
            "SHELL-002",
            Severity.CRITICAL,
            "Direct disk writes are forbidden.",
        ),
        (
            r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
            "SHELL-003",
            Severity.CRITICAL,
            "Fork bomb detected.",
        ),
        (
            r"curl\s+.*\s*\|\s*bash|wget\s+.*\s*\|\s*bash|fetch\s+.*\s*\|\s*bash",
            "SHELL-004",
            Severity.CRITICAL,
            "Pipe-from-internet to bash is a major security risk.",
        ),
        (
            r"eval\s*\(|`.*`|\$\(.*?\$\(",
            "SHELL-005",
            Severity.ERROR,
            "Nested command substitution and eval are dangerous.",
        ),
        (
            r"sudo\s+rm|sudo\s+dd|sudo\s+mkfs|sudo\s+fdisk",
            "SHELL-006",
            Severity.ERROR,
            "Destructive sudo operations require explicit approval.",
        ),
        (
            r"chmod\s+-R\s+777|chmod\s+-R\s+a\+rwx",
            "SHELL-007",
            Severity.ERROR,
            "World-writable recursive permissions are unsafe.",
        ),
        (
            r"export\s+PATH\s*=|PATH\s*=.*\.",
            "SHELL-008",
            Severity.WARNING,
            "Modifying PATH can lead to command injection.",
        ),
    ]

    # Dangerous Python AST nodes (Python-version dependent; ast.Exec only in Py2)
    PYTHON_DANGEROUS_NODES: dict[type, tuple[str, Severity, str]] = {}
    if hasattr(ast, "Exec"):
        PYTHON_DANGEROUS_NODES[ast.Exec] = (
            "PY-001", Severity.CRITICAL, "exec() is forbidden in generated utilities"
        )

    # Dangerous Python builtins (by name pattern)
    PYTHON_DANGEROUS_BUILTINS: list[tuple[str, str, Severity, str]] = [
        ("eval", "PY-002", Severity.CRITICAL, "eval() is forbidden"),
        ("exec", "PY-003", Severity.CRITICAL, "exec() is forbidden"),
        ("__import__", "PY-004", Severity.CRITICAL, "Dynamic imports via __import__ are forbidden"),
        ("compile", "PY-005", Severity.ERROR, "compile() can circumvent security checks"),
        ("open", "PY-006", Severity.WARNING, "Direct open() usage — verify path sanitization"),
    ]

    # Allowed import modules (whitelist approach)
    PYTHON_ALLOWED_MODULES: set[str] = {
        "argparse",
        "collections",
        "contextlib",
        "copy",
        "csv",
        "dataclasses",
        "datetime",
        "enum",
        "fnmatch",
        "functools",
        "glob",
        "hashlib",
        "inspect",
        "itertools",
        "json",
        "logging",
        "math",
        "operator",
        "os",
        "pathlib",
        "random",
        "re",
        "shutil",
        "signal",
        "socket",
        "statistics",
        "string",
        "subprocess",
        "sys",
        "tempfile",
        "textwrap",
        "threading",
        "time",
        "typing",
        "urllib.parse",
        "uuid",
        "warnings",
        "xml.etree.ElementTree",
    }

    # Forbidden import modules
    PYTHON_FORBIDDEN_MODULES: set[str] = {
        "ctypes",
        "mmap",
        "pickle",
        "shelve",
        "socketserver",
        "multiprocessing",
        "concurrent.futures.process",
    }

    def __init__(self) -> None:
        self._shellcheck_available: bool | None = None

    def validate(
        self,
        content: str,
        utility_type: str,
        expected_capabilities: dict[str, str] | None = None,
    ) -> ValidationResult:
        """Validate generated utility content.

        Args:
            content: The generated utility content.
            utility_type: Type of utility (shell, python, systemd, etc.).
            expected_capabilities: Expected capability annotations.

        Returns:
            ValidationResult with pass/fail status and any violations.
        """
        content_hash = hashlib.sha256(content.encode()).hexdigest()[:16]
        result = ValidationResult(
            passed=True,
            utility_type=utility_type,
            content_hash=content_hash,
        )

        # Size check
        if len(content) > settings.max_script_size:
            result.add_violation(
                Violation(
                    severity=Severity.ERROR,
                    rule_id="GEN-001",
                    message=f"Script size ({len(content)} bytes) exceeds maximum ({settings.max_script_size})",
                    remediation="Reduce script size or increase max_script_size in config",
                )
            )

        # Capability extraction
        result.capabilities = self._extract_capabilities(content)

        # Type-specific validation
        if utility_type in ("shell_script", "sh", "bash"):
            self._validate_shell(content, result)
        elif utility_type in ("python_script", "py", "python"):
            self._validate_python(content, result)
        elif utility_type == "systemd_service":
            self._validate_systemd(content, result)
        elif utility_type == "cron_job":
            self._validate_cron(content, result)
        elif utility_type == "desktop_entry":
            self._validate_desktop_entry(content, result)

        # Path traversal check (universal)
        self._check_path_traversal(content, result)

        return result

    def _extract_capabilities(self, content: str) -> dict[str, str]:
        """Extract CAPABILITY annotations from content.

        Args:
            content: Utility content to scan.

        Returns:
            Dictionary of capability name -> value.
        """
        capabilities: dict[str, str] = {}
        pattern = re.compile(r"#?\s*CAPABILITY:\s*(\w+)=(\S+)", re.IGNORECASE)
        for match in pattern.finditer(content):
            capabilities[match.group(1).lower()] = match.group(2).lower()
        return capabilities

    def _validate_shell(self, content: str, result: ValidationResult) -> None:
        """Validate shell script content.

        Args:
            content: Shell script content.
            result: ValidationResult to append violations to.
        """
        # Pattern-based checks
        for pattern, rule_id, severity, message in self.SHELL_DANGEROUS_PATTERNS:
            for match in re.finditer(pattern, content, re.IGNORECASE | re.MULTILINE):
                result.add_violation(
                    Violation(
                        severity=severity,
                        rule_id=rule_id,
                        message=message,
                        line=content[: match.start()].count("\n") + 1,
                        remediation="Remove or replace the dangerous construct",
                    )
                )

        # Ensure set -euo pipefail is present
        if "set -euo pipefail" not in content and "set -e" not in content:
            result.add_violation(
                Violation(
                    severity=Severity.WARNING,
                    rule_id="SHELL-100",
                    message="Script missing 'set -euo pipefail' or 'set -e' error handling",
                    remediation="Add 'set -euo pipefail' near the top of the script",
                )
            )

        # Shellcheck integration
        if settings.enable_shellcheck and self._shellcheck_available is not False:
            self._run_shellcheck(content, result)

    def _run_shellcheck(self, content: str, result: ValidationResult) -> None:
        """Run shellcheck on shell script content if available.

        Args:
            content: Shell script content.
            result: ValidationResult to append violations to.
        """
        try:
            proc = subprocess.run(
                ["shellcheck", "-", "--format=json", "--severity=warning"],
                input=content,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self._shellcheck_available = True

            if proc.stdout:
                import json

                try:
                    issues = json.loads(proc.stdout)
                    for issue in issues:
                        severity_map = {
                            "error": Severity.ERROR,
                            "warning": Severity.WARNING,
                            "info": Severity.INFO,
                            "style": Severity.INFO,
                        }
                        result.add_violation(
                            Violation(
                                severity=severity_map.get(issue.get("level"), Severity.WARNING),
                                rule_id=f"SHELLCHECK-{issue.get('code', '???')}",
                                message=issue.get("message", "shellcheck issue"),
                                line=issue.get("line"),
                                column=issue.get("column"),
                                remediation=f"See https://www.shellcheck.net/wiki/SC{issue.get('code', '')}",
                            )
                        )
                except json.JSONDecodeError:
                    pass
        except FileNotFoundError:
            self._shellcheck_available = False
            logger.debug("shellcheck not available, skipping")
        except subprocess.TimeoutExpired:
            result.add_violation(
                Violation(
                    severity=Severity.WARNING,
                    rule_id="SHELL-900",
                    message="shellcheck timed out",
                )
            )

    def _validate_python(self, content: str, result: ValidationResult) -> None:
        """Validate Python script using AST analysis.

        Args:
            content: Python source code.
            result: ValidationResult to append violations to.
        """
        if not settings.enable_ast_scan:
            return

        try:
            tree = ast.parse(content)
        except SyntaxError as exc:
            result.add_violation(
                Violation(
                    severity=Severity.ERROR,
                    rule_id="PY-SYN",
                    message=f"Python syntax error: {exc}",
                    line=exc.lineno,
                    column=exc.offset,
                    remediation="Fix the syntax error in the generated code",
                )
            )
            return

        # Walk AST
        for node in ast.walk(tree):
            # Check for dangerous node types
            node_type = type(node)
            if node_type in self.PYTHON_DANGEROUS_NODES:
                rule_id, severity, message = self.PYTHON_DANGEROUS_NODES[node_type]
                result.add_violation(
                    Violation(
                        severity=severity,
                        rule_id=rule_id,
                        message=message,
                        line=getattr(node, "lineno", None),
                        column=getattr(node, "col_offset", None),
                    )
                )

            # Check import statements
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self._check_import(alias.name, result, node)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level > 0:
                    result.add_violation(
                        Violation(
                            severity=Severity.ERROR,
                            rule_id="PY-100",
                            message=f"Relative imports are forbidden: {module}",
                            line=node.lineno,
                            column=node.col_offset,
                        )
                    )
                self._check_import(module, result, node)

            # Check function calls
            if isinstance(node, ast.Call):
                func_name = self._get_call_name(node.func)
                if func_name:
                    for builtin, rule_id, severity, message in self.PYTHON_DANGEROUS_BUILTINS:
                        if func_name == builtin or func_name.endswith(f".{builtin}"):
                            result.add_violation(
                                Violation(
                                    severity=severity,
                                    rule_id=rule_id,
                                    message=message,
                                    line=getattr(node, "lineno", None),
                                    column=getattr(node, "col_offset", None),
                                )
                            )

    def _check_import(self, module: str, result: ValidationResult, node: ast.AST) -> None:
        """Check if an import is allowed.

        Args:
            module: Module name being imported.
            result: ValidationResult to append violations to.
            node: AST node for location info.
        """
        base_module = module.split(".")[0]

        if base_module in self.PYTHON_FORBIDDEN_MODULES:
            result.add_violation(
                Violation(
                    severity=Severity.CRITICAL,
                    rule_id="PY-200",
                    message=f"Forbidden module import: {module}",
                    line=getattr(node, "lineno", None),
                    column=getattr(node, "col_offset", None),
                    remediation=f"Use an alternative to {module}",
                )
            )
        elif base_module not in self.PYTHON_ALLOWED_MODULES and not base_module.startswith("nova"):
            result.add_violation(
                Violation(
                    severity=Severity.WARNING,
                    rule_id="PY-201",
                    message=f"Unreviewed module import: {module}",
                    line=getattr(node, "lineno", None),
                    column=getattr(node, "col_offset", None),
                    remediation="Add to PYTHON_ALLOWED_MODULES if safe",
                )
            )

    def _get_call_name(self, func: ast.expr) -> str | None:
        """Extract the full name of a function call target.

        Args:
            func: AST expression node for the call target.

        Returns:
            Full dotted name or None if unresolvable.
        """
        if isinstance(func, ast.Name):
            return func.id
        elif isinstance(func, ast.Attribute):
            parts: list[str] = []
            node: ast.expr = func
            while isinstance(node, ast.Attribute):
                parts.append(node.attr)
                node = node.value
            if isinstance(node, ast.Name):
                parts.append(node.id)
            return ".".join(reversed(parts))
        return None

    def _validate_systemd(self, content: str, result: ValidationResult) -> None:
        """Validate systemd unit file content.

        Args:
            content: systemd unit content.
            result: ValidationResult to append violations to.
        """
        # Check for required security directives
        required_directives = ["NoNewPrivileges=true"]
        for directive in required_directives:
            if directive not in content:
                result.add_violation(
                    Violation(
                        severity=Severity.ERROR,
                        rule_id="SYSTEMD-001",
                        message=f"Missing required security directive: {directive}",
                        remediation=f"Add '{directive}' to the [Service] section",
                    )
                )

        # Check for dangerous directives
        dangerous = ["User=root", "Group=root"]
        for directive in dangerous:
            if directive in content:
                result.add_violation(
                    Violation(
                        severity=Severity.WARNING,
                        rule_id="SYSTEMD-002",
                        message=f"Potentially dangerous directive: {directive}",
                        remediation="Consider using a dedicated user instead of root",
                    )
                )

    def _validate_cron(self, content: str, result: ValidationResult) -> None:
        """Validate cron job content.

        Args:
            content: Cron job content.
            result: ValidationResult to append violations to.
        """
        # Ensure MAILTO is set (even if empty)
        if "MAILTO" not in content:
            result.add_violation(
                Violation(
                    severity=Severity.WARNING,
                    rule_id="CRON-001",
                    message="MAILTO not set in cron job",
                    remediation="Add MAILTO=\"\" to prevent cron from sending mail",
                )
            )

        # Check for direct root cron without user field
        lines = content.splitlines()
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and not stripped.startswith("SHELL"):
                # Rough heuristic: standard cron lines have 6+ fields
                parts = stripped.split()
                if len(parts) >= 6 and parts[5] == "root":
                    result.add_violation(
                        Violation(
                            severity=Severity.WARNING,
                            rule_id="CRON-002",
                            message="Cron job running as root detected",
                            line=i,
                            remediation="Use a dedicated user or %sudo group",
                        )
                    )

    def _validate_desktop_entry(self, content: str, result: ValidationResult) -> None:
        """Validate desktop entry content.

        Args:
            content: Desktop entry content.
            result: ValidationResult to append violations to.
        """
        if "[Desktop Entry]" not in content:
            result.add_violation(
                Violation(
                    severity=Severity.ERROR,
                    rule_id="DESKTOP-001",
                    message="Missing [Desktop Entry] section",
                )
            )

        # Check for TryExec (safer than Exec alone)
        if "TryExec=" not in content:
            result.add_violation(
                Violation(
                    severity=Severity.INFO,
                    rule_id="DESKTOP-002",
                    message="Missing TryExec directive",
                    remediation="Add TryExec to validate executable exists before showing in menus",
                )
            )

    def _check_path_traversal(self, content: str, result: ValidationResult) -> None:
        """Check for potential path traversal patterns.

        Args:
            content: Utility content to scan.
            result: ValidationResult to append violations to.
        """
        traversal_patterns = [
            r"\.\./\.\./\.\./",
            r"\.\.\\\.\.\\\.\.\\",
            r"/etc/shadow",
            r"/etc/passwd",
            r"/etc/sudoers",
            r"~/.ssh",
        ]
        for pattern in traversal_patterns:
            for match in re.finditer(pattern, content):
                result.add_violation(
                    Violation(
                        severity=Severity.ERROR,
                        rule_id="PATH-001",
                        message=f"Potential path traversal or sensitive path: {match.group()}",
                        line=content[: match.start()].count("\n") + 1,
                        remediation="Use path sanitization and restrict to allowed directories",
                    )
                )
