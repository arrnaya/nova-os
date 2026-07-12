"""Input Validator — strict validation, sanitization, and injection prevention.

Provides schema-based input validation, output encoding, HTML/JS injection
prevention, path sanitization, command injection detection, and data type
coercion with comprehensive error reporting.

Every external input into NOVA OS should pass through this validator.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Callable, Optional, Union

import jsonschema
from pydantic import BaseModel, Field, ValidationError, validator as pydantic_validator

_logger = logging.getLogger("nova_core.security.fortress_validator")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_STRING_LENGTH = 100_000
MAX_LIST_LENGTH = 10_000
MAX_DEPTH = 20
VALID_PATH_CHARS = re.compile(r"^[\w.\-/\\]+$")
EMAIL_PATTERN = re.compile(
    r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
)
URL_PATTERN = re.compile(
    r"^https?://(?:[-\w.])+(?:[:\d]+)?(?:/(?:[\w/_.])*(?:\?(?:[\w&=%.])*)?(?:#(?:[\w.])*)?)?$"
)

# Dangerous characters/patterns for various contexts
DANGEROUS_SHELL_CHARS = set(";|&$`\"'\\<>{}[]*?~\n\r")
SQL_KEYWORDS = {"drop", "delete", "insert", "update", "union", "select", "exec", "execute"}
HTML_SCRIPT_PATTERN = re.compile(r"<\s*script[^>]*>.*<\s*/\s*script\s*>", re.IGNORECASE | re.DOTALL)
EVENT_HANDLER_PATTERN = re.compile(r"on\w+\s*=", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class ValidationFailure(Exception):
    """Raised when input fails validation."""
    pass


class SanitizationError(Exception):
    """Raised when input cannot be safely sanitized."""
    pass


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

class ValidationResult:
    """Result of a validation operation.

    Attributes:
        valid: Whether validation passed.
        value: The validated/sanitized value (if valid).
        errors: List of error messages (if invalid).
        sanitized: Whether the value was modified during sanitization.
    """

    def __init__(
        self,
        valid: bool,
        value: Any = None,
        errors: Optional[list[str]] = None,
        sanitized: bool = False,
    ) -> None:
        self.valid = valid
        self.value = value
        self.errors = errors or []
        self.sanitized = sanitized

    def unwrap(self) -> Any:
        """Return the value if valid, otherwise raise ValidationFailure."""
        if not self.valid:
            raise ValidationFailure("; ".join(self.errors))
        return self.value


@dataclass(frozen=True, slots=True)
class StringConstraints:
    """Constraints for string validation.

    Attributes:
        min_length: Minimum string length.
        max_length: Maximum string length.
        pattern: Regex pattern to match.
        allow_empty: Whether empty strings are allowed.
        encoding: Required encoding (checked via encode()).
    """
    min_length: int = 0
    max_length: int = MAX_STRING_LENGTH
    pattern: Optional[re.Pattern] = None
    allow_empty: bool = True
    encoding: str = "utf-8"


# ---------------------------------------------------------------------------
# Pydantic Models for Structured Validation
# ---------------------------------------------------------------------------

class IntentPayload(BaseModel):
    """Validated intent payload from any input source."""
    text: str = Field(..., min_length=1, max_length=MAX_STRING_LENGTH)
    source: str = Field(default="text", pattern=r"^(voice|text|shell|api)$")
    context_override: dict[str, Any] = Field(default_factory=dict)

    @pydantic_validator("text")
    @classmethod
    def no_control_chars(cls, v: str) -> str:
        """Reject strings containing control characters except newlines."""
        for ch in v:
            if ord(ch) < 32 and ch not in "\n\r\t":
                raise ValueError("Text contains invalid control characters")
        return v


class FilePathPayload(BaseModel):
    """Validated file path payload."""
    path: str = Field(..., min_length=1, max_length=4096)
    operation: str = Field(default="read", pattern=r"^(read|write|delete|list|stat)$")

    @pydantic_validator("path")
    @classmethod
    def safe_path(cls, v: str) -> str:
        """Reject path traversal attempts."""
        resolved = Path(v).resolve()
        # Check for traversal
        parts = resolved.parts
        if ".." in parts:
            raise ValueError("Path contains traversal sequences")
        # Prevent absolute paths to sensitive locations
        sensitive = {"/etc", "/usr", "/bin", "/sbin", "/lib", "/sys", "/proc", "/dev", "/root"}
        for sens in sensitive:
            try:
                resolved.relative_to(Path(sens))
                raise ValueError(f"Path accesses restricted location: {sens}")
            except ValueError:
                continue
        return str(resolved)


class CommandPayload(BaseModel):
    """Validated command execution payload."""
    command: str = Field(..., min_length=1, max_length=4096)
    timeout: int = Field(default=30, ge=1, le=3600)
    shell: bool = Field(default=False)

    @pydantic_validator("command")
    @classmethod
    def no_shell_injection(cls, v: str) -> str:
        """Detect obvious shell injection patterns."""
        dangerous = [";", "&&", "||", "|", "`", "$", "\n", "\r"]
        for d in dangerous:
            if d in v:
                raise ValueError(f"Command contains potentially dangerous character: {d!r}")
        return v


# ---------------------------------------------------------------------------
# InputValidator
# ---------------------------------------------------------------------------

class InputValidator:
    """Comprehensive input validation and sanitization engine.

    Provides validators for all common input types used across NOVA OS:
    strings, paths, commands, URLs, emails, JSON, and arbitrary structured data.
    """

    def __init__(self) -> None:
        self._custom_validators: dict[str, Callable[[Any], ValidationResult]] = {}

    # ------------------------------------------------------------------
    # String validation
    # ------------------------------------------------------------------

    def validate_string(
        self,
        value: Any,
        constraints: Optional[StringConstraints] = None,
    ) -> ValidationResult:
        """Validate and optionally constrain a string input.

        Args:
            value: Input value (coerced to string).
            constraints: Optional StringConstraints.

        Returns:
            ValidationResult.
        """
        constraints = constraints or StringConstraints()
        errors: list[str] = []

        if not isinstance(value, str):
            try:
                value = str(value)
            except Exception:
                return ValidationResult(False, errors=["Value cannot be converted to string"])

        # Length checks
        if not constraints.allow_empty and len(value) == 0:
            errors.append("Empty strings are not allowed")
        if len(value) < constraints.min_length:
            errors.append(f"String too short (min {constraints.min_length})")
        if len(value) > constraints.max_length:
            errors.append(f"String too long (max {constraints.max_length})")

        # Encoding check
        try:
            value.encode(constraints.encoding)
        except UnicodeEncodeError:
            errors.append(f"String is not valid {constraints.encoding}")

        # Pattern check
        if constraints.pattern and not constraints.pattern.match(value):
            errors.append("String does not match required pattern")

        if errors:
            return ValidationResult(False, errors=errors)
        return ValidationResult(True, value=value)

    # ------------------------------------------------------------------
    # Path validation
    # ------------------------------------------------------------------

    def validate_path(
        self,
        path: Union[str, Path],
        must_exist: bool = False,
        allow_absolute: bool = True,
        allowed_bases: Optional[list[Path]] = None,
    ) -> ValidationResult:
        """Validate a filesystem path for safety.

        Args:
            path: Input path.
            must_exist: Whether the path must already exist.
            allow_absolute: Whether absolute paths are permitted.
            allowed_bases: List of allowed base directories.

        Returns:
            ValidationResult.
        """
        errors: list[str] = []
        try:
            p = Path(str(path)).expanduser().resolve()
        except Exception as exc:
            return ValidationResult(False, errors=[f"Invalid path: {exc}"])

        # Check for path traversal in original string
        original = str(path)
        if ".." in original:
            errors.append("Path contains traversal sequences")

        # Absolute path check
        if not allow_absolute and p.is_absolute():
            errors.append("Absolute paths are not allowed")

        # Base directory check
        if allowed_bases:
            in_allowed = False
            for base in allowed_bases:
                try:
                    p.relative_to(base.resolve())
                    in_allowed = True
                    break
                except ValueError:
                    continue
            if not in_allowed:
                errors.append(f"Path is outside allowed directories")

        # Existence check
        if must_exist and not p.exists():
            errors.append("Path does not exist")

        # Sensitive location check
        sensitive_prefixes = ["/etc", "/sys", "/proc", "/dev", "/root", "/boot"]
        for prefix in sensitive_prefixes:
            if str(p).startswith(prefix):
                errors.append(f"Path accesses restricted system location: {prefix}")
                break

        if errors:
            return ValidationResult(False, errors=errors)
        return ValidationResult(True, value=p)

    # ------------------------------------------------------------------
    # Command validation
    # ------------------------------------------------------------------

    def validate_command(self, command: str) -> ValidationResult:
        """Validate a command string for injection attempts.

        Args:
            command: Command to validate.

        Returns:
            ValidationResult.
        """
        errors: list[str] = []
        if not isinstance(command, str):
            errors.append("Command must be a string")
            return ValidationResult(False, errors=errors)

        if len(command) > 4096:
            errors.append("Command exceeds maximum length")

        # Check for shell metacharacters
        for char in DANGEROUS_SHELL_CHARS:
            if char in command:
                errors.append(f"Command contains shell metacharacter: {char!r}")

        # Check for obvious injection patterns
        dangerous_patterns = [
            r";\s*\w+", r"\|\s*\w+", r"&&\s*\w+", r"\|\|\s*\w+",
            r"`[^`]*`", r"\$\([^)]*\)", r"\$\{[^}]*\}",
        ]
        for pattern in dangerous_patterns:
            if re.search(pattern, command):
                errors.append(f"Command matches dangerous pattern")
                break

        if errors:
            return ValidationResult(False, errors=errors)
        return ValidationResult(True, value=command)

    # ------------------------------------------------------------------
    # URL / Email validation
    # ------------------------------------------------------------------

    def validate_email(self, email: str) -> ValidationResult:
        """Validate an email address format.

        Args:
            email: Email string.

        Returns:
            ValidationResult.
        """
        if not isinstance(email, str):
            return ValidationResult(False, errors=["Email must be a string"])
        if len(email) > 254:
            return ValidationResult(False, errors=["Email too long"])
        if not EMAIL_PATTERN.match(email):
            return ValidationResult(False, errors=["Invalid email format"])
        return ValidationResult(True, value=email.lower())

    def validate_url(self, url: str, allowed_schemes: Optional[set[str]] = None) -> ValidationResult:
        """Validate a URL for safety.

        Args:
            url: URL string.
            allowed_schemes: Set of permitted schemes (default: http, https).

        Returns:
            ValidationResult.
        """
        if not isinstance(url, str):
            return ValidationResult(False, errors=["URL must be a string"])
        if len(url) > 2048:
            return ValidationResult(False, errors=["URL too long"])

        schemes = allowed_schemes or {"http", "https"}
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
        except Exception:
            return ValidationResult(False, errors=["Malformed URL"])

        if parsed.scheme not in schemes:
            return ValidationResult(False, errors=[f"URL scheme must be one of: {schemes}"])

        # Block common localhost/internal addresses
        hostname = parsed.hostname or ""
        blocked_hosts = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"}
        if hostname.lower() in blocked_hosts:
            return ValidationResult(False, errors=["URL points to blocked internal address"])

        return ValidationResult(True, value=url)

    # ------------------------------------------------------------------
    # JSON / structured data validation
    # ------------------------------------------------------------------

    def validate_json(
        self,
        data: Union[str, bytes],
        schema: Optional[dict[str, Any]] = None,
        max_depth: int = MAX_DEPTH,
    ) -> ValidationResult:
        """Validate JSON data, optionally against a schema.

        Args:
            data: JSON string or bytes.
            schema: Optional JSON Schema dict.
            max_depth: Maximum nesting depth.

        Returns:
            ValidationResult.
        """
        try:
            if isinstance(data, bytes):
                data = data.decode("utf-8")
            parsed = json.loads(data)
        except json.JSONDecodeError as exc:
            return ValidationResult(False, errors=[f"Invalid JSON: {exc}"])
        except Exception as exc:
            return ValidationResult(False, errors=[f"JSON parse error: {exc}"])

        # Depth check
        depth = self._calculate_depth(parsed)
        if depth > max_depth:
            return ValidationResult(False, errors=[f"JSON nesting depth {depth} exceeds maximum {max_depth}"])

        # Schema validation
        if schema:
            try:
                jsonschema.validate(instance=parsed, schema=schema)
            except jsonschema.ValidationError as exc:
                return ValidationResult(False, errors=[f"Schema validation failed: {exc.message}"])

        return ValidationResult(True, value=parsed)

    @staticmethod
    def _calculate_depth(obj: Any, current: int = 0) -> int:
        """Calculate maximum nesting depth of a JSON-like object."""
        if isinstance(obj, dict):
            if not obj:
                return current
            return max(InputValidator._calculate_depth(v, current + 1) for v in obj.values())
        elif isinstance(obj, list):
            if not obj:
                return current
            return max(InputValidator._calculate_depth(v, current + 1) for v in obj)
        return current

    # ------------------------------------------------------------------
    # Sanitization
    # ------------------------------------------------------------------

    def sanitize_html(self, text: str, allowed_tags: Optional[set[str]] = None) -> str:
        """Sanitize HTML by stripping tags and encoding entities.

        Args:
            text: Input text that may contain HTML.
            allowed_tags: Set of allowed HTML tags (default: none).

        Returns:
            Sanitized text.
        """
        if allowed_tags:
            # In production, use bleach or similar; here we strip everything
            _logger.warning("HTML sanitization with allowed_tags not fully implemented")

        # Strip script tags aggressively
        text = HTML_SCRIPT_PATTERN.sub("", text)
        # Escape all HTML entities
        text = html.escape(text)
        return text

    def sanitize_shell_arg(self, arg: str) -> str:
        """Escape a string for safe use as a shell argument.

        Args:
            arg: Argument to escape.

        Returns:
            Shell-safe quoted string.
        """
        # Use single quotes and escape any single quotes
        return "'" + arg.replace("'", "'\"'\"'") + "'"

    @staticmethod
    def sanitize_path_traversal(path: str) -> str:
        """Remove path traversal sequences from a path string.

        Args:
            path: Input path.

        Returns:
            Sanitized path.
        """
        # Normalize and check
        p = Path(path)
        parts = [part for part in p.parts if part not in ("..", ".")]
        safe = Path(*parts)
        return str(safe)

    # ------------------------------------------------------------------
    # Pydantic model validation helpers
    # ------------------------------------------------------------------

    def validate_intent(self, data: dict[str, Any]) -> ValidationResult:
        """Validate an intent payload using the IntentPayload model.

        Args:
            data: Raw intent dictionary.

        Returns:
            ValidationResult with validated IntentPayload.
        """
        try:
            payload = IntentPayload.model_validate(data)
            return ValidationResult(True, value=payload)
        except ValidationError as exc:
            errors = [f"{e['loc']}: {e['msg']}" for e in exc.errors()]
            return ValidationResult(False, errors=errors)

    def validate_file_operation(self, data: dict[str, Any]) -> ValidationResult:
        """Validate a file operation payload.

        Args:
            data: Raw operation dictionary.

        Returns:
            ValidationResult.
        """
        try:
            payload = FilePathPayload.model_validate(data)
            return ValidationResult(True, value=payload)
        except ValidationError as exc:
            errors = [f"{e['loc']}: {e['msg']}" for e in exc.errors()]
            return ValidationResult(False, errors=errors)

    def validate_command_payload(self, data: dict[str, Any]) -> ValidationResult:
        """Validate a command execution payload.

        Args:
            data: Raw command dictionary.

        Returns:
            ValidationResult.
        """
        try:
            payload = CommandPayload.model_validate(data)
            return ValidationResult(True, value=payload)
        except ValidationError as exc:
            errors = [f"{e['loc']}: {e['msg']}" for e in exc.errors()]
            return ValidationResult(False, errors=errors)
