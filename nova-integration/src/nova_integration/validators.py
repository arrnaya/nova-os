"""Input validation and sanitization for NOVA OS integration configurations.

All user-provided strings pass through validators here before reaching models
or storage. This provides a second layer of defense beneath Pydantic schema
validation.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_LABEL_LENGTH = 256
ALLOWED_URL_SCHEMES = {"https", "http"}
FORBIDDEN_HOSTNAMES = {
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "::1",
    "[::1]",
}

# Regex for valid hostname characters (RFC 1123 relaxed).
HOSTNAME_RE = re.compile(
    r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)*"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?$"
)


# ---------------------------------------------------------------------------
# Label sanitization
# ---------------------------------------------------------------------------

def sanitize_label(value: str) -> str:
    """Sanitize a user-provided display label.

    Steps:
        1. Strip whitespace.
        2. Normalize Unicode (NFC).
        3. Truncate to ``MAX_LABEL_LENGTH``.
        4. Remove null bytes and control characters.
        5. Reject if label becomes empty.

    Args:
        value: Raw user input.

    Returns:
        Sanitized label string.

    Raises:
        ValueError: If the label is empty after sanitization or contains
                    dangerous characters.
    """
    value = value.strip()
    value = unicodedata.normalize("NFC", value)
    value = value.replace("\x00", "")

    # Remove control characters except common whitespace.
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Cc" or ch in {"\t", "\n", "\r"})

    if len(value) > MAX_LABEL_LENGTH:
        value = value[:MAX_LABEL_LENGTH]

    if not value:
        raise ValueError("Label is empty after sanitization.")

    return value


# ---------------------------------------------------------------------------
# Hostname validation
# ---------------------------------------------------------------------------

def validate_hostname(value: str) -> None:
    """Validate that *value* is a safe, non-loopback hostname.

    Args:
        value: Hostname or IP string.

    Raises:
        ValueError: If the hostname is invalid or points to loopback.
    """
    if not value:
        raise ValueError("Hostname must not be empty.")

    if value.lower() in FORBIDDEN_HOSTNAMES:
        raise ValueError(f"Loopback address '{value}' is not allowed for integrations.")

    # If it looks like an IP, validate octets.
    if re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$", value):
        octets = value.split(".")
        for octet in octets:
            if int(octet) > 255:
                raise ValueError(f"Invalid IP address: {value}")
        raise ValueError(f"Raw IP addresses are not allowed for integrations: {value}")

    if not HOSTNAME_RE.match(value) or len(value) > 253:
        raise ValueError(f"Invalid hostname format: {value}")


# ---------------------------------------------------------------------------
# URL scheme validation
# ---------------------------------------------------------------------------

def validate_url_scheme(url: str, allowed_schemes: set[str] | None = None) -> None:
    """Validate that *url* uses an allowed scheme and is well-formed.

    Args:
        url: URL string to validate.
        allowed_schemes: Set of permissible schemes (default HTTPS only).

    Raises:
        ValueError: If the URL is malformed or uses a disallowed scheme.
    """
    if allowed_schemes is None:
        allowed_schemes = {"https"}

    parsed = urlparse(url)
    if not parsed.scheme:
        raise ValueError(f"URL missing scheme: {url}")

    if parsed.scheme.lower() not in allowed_schemes:
        raise ValueError(
            f"URL scheme '{parsed.scheme}' is not allowed. "
            f"Allowed: {', '.join(sorted(allowed_schemes))}"
        )

    if parsed.scheme.lower() == "https" and not parsed.netloc:
        raise ValueError(f"HTTPS URL missing host: {url}")

    # Reject URLs with embedded credentials (defense against accidental secret leakage).
    if parsed.username or parsed.password:
        raise ValueError("URLs containing embedded credentials are not allowed.")

    # Reject fragment-only or query-only URLs that could be used for injection.
    if not parsed.netloc and not parsed.path:
        raise ValueError(f"URL has no netloc or path: {url}")


# ---------------------------------------------------------------------------
# Token format validators
# ---------------------------------------------------------------------------

def validate_bearer_token(token: str) -> None:
    """Validate bearer token format (prevents common copy-paste errors).

    Args:
        token: Raw token string.

    Raises:
        ValueError: If the token looks malformed.
    """
    if not token or len(token) < 8:
        raise ValueError("Bearer token is too short.")

    # Reject tokens that are obviously placeholder strings.
    lower = token.lower()
    if lower in {"your-token-here", "changeme", "password", "secret", "token", "apikey"}:
        raise ValueError("Bearer token appears to be a placeholder.")


def validate_api_key(key: str) -> None:
    """Validate API key format.

    Args:
        key: Raw API key string.

    Raises:
        ValueError: If the key looks malformed.
    """
    if not key or len(key) < 4:
        raise ValueError("API key is too short.")

    lower = key.lower()
    if lower in {"your-api-key", "changeme", "secret", "key"}:
        raise ValueError("API key appears to be a placeholder.")
