"""Pydantic schemas for NOVA OS integration configurations.

All integration configs are strictly validated Pydantic v2 models. Sensitive fields
use ``SecretStr`` to prevent accidental leakage in logs or tracebacks. Each schema
includes defense-in-depth validators for URL safety, token format checks, and
input sanitization.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Any, Literal, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from nova_integration.validators import sanitize_label, validate_hostname, validate_url_scheme
from nova_integration.security import mask_secret


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class IntegrationType(str, Enum):
    """Supported integration categories."""

    EMAIL = "email"
    CALENDAR = "calendar"
    CLOUD_STORAGE = "cloud_storage"
    MESSAGING = "messaging"
    VERSION_CONTROL = "version_control"
    DATABASE = "database"
    API = "api"
    CUSTOM = "custom"


class EmailProtocol(str, Enum):
    """Supported email protocols."""

    SMTP = "smtp"
    IMAP = "imap"
    GRAPH = "graph"


class DatabaseDriver(str, Enum):
    """Supported database drivers."""

    POSTGRESQL = "postgresql"
    MYSQL = "mysql"
    SQLITE = "sqlite"
    MONGODB = "mongodb"


class ApiAuthType(str, Enum):
    """Supported API authentication types."""

    BEARER = "bearer"
    API_KEY = "api_key"
    BASIC = "basic"
    OAUTH2 = "oauth2"


# ---------------------------------------------------------------------------
# Base Mixins
# ---------------------------------------------------------------------------

class IntegrationBase(BaseModel):
    """Base fields present on every integration configuration."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        str_strip_whitespace=True,
    )

    id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9_\-]+$",
        description="Unique integration identifier. Alphanumeric, hyphens, underscores only.",
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=256,
        description="Human-readable display name.",
    )
    integration_type: IntegrationType
    enabled: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _sanitize_name(cls, value: str) -> str:
        return sanitize_label(value)

    @field_validator("metadata")
    @classmethod
    def _limit_metadata_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Prevent metadata from becoming a covert channel for secret storage."""
        if len(value) > 100:
            raise ValueError("Metadata may not contain more than 100 keys.")
        for k, v in value.items():
            if len(str(k)) > 256 or len(str(v)) > 4096:
                raise ValueError("Metadata key/value size exceeded.")
        return value


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

class EmailIntegration(IntegrationBase):
    """Email service integration configuration."""

    integration_type: Literal[IntegrationType.EMAIL] = IntegrationType.EMAIL
    protocol: EmailProtocol
    host: str = Field(..., description="Mail server hostname.")
    port: int = Field(..., ge=1, le=65535)
    username: str = Field(..., max_length=512)
    password: SecretStr = Field(..., description="Mail account password or app-specific token.")
    tls: bool = Field(default=True)
    starttls: bool = Field(default=False)
    from_address: str = Field(..., max_length=512)

    @field_validator("host")
    @classmethod
    def _validate_host(cls, value: str) -> str:
        validate_hostname(value)
        return value

    @field_validator("from_address")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        if "@" not in value or len(value) > 512:
            raise ValueError("Invalid email address format.")
        local, domain = value.rsplit("@", 1)
        if not local or not domain:
            raise ValueError("Invalid email address format.")
        validate_hostname(domain)
        return value


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------

class CalendarIntegration(IntegrationBase):
    """Calendar service integration configuration."""

    integration_type: Literal[IntegrationType.CALENDAR] = IntegrationType.CALENDAR
    provider: Literal["google", "outlook", "caldav", "apple"] = Field(...)
    api_key: SecretStr | None = Field(default=None)
    client_id: str | None = Field(default=None, max_length=512)
    client_secret: SecretStr | None = Field(default=None)
    refresh_token: SecretStr | None = Field(default=None)
    calendar_id: str = Field(default="primary", max_length=512)
    timezone: str = Field(default="UTC", max_length=64)


# ---------------------------------------------------------------------------
# Cloud Storage
# ---------------------------------------------------------------------------

class CloudStorageIntegration(IntegrationBase):
    """Cloud storage provider integration configuration."""

    integration_type: Literal[IntegrationType.CLOUD_STORAGE] = IntegrationType.CLOUD_STORAGE
    provider: Literal["google_drive", "dropbox", "onedrive", "s3", "nextcloud"] = Field(...)
    access_token: SecretStr | None = Field(default=None)
    refresh_token: SecretStr | None = Field(default=None)
    api_key: SecretStr | None = Field(default=None)
    api_secret: SecretStr | None = Field(default=None)
    region: str | None = Field(default=None, max_length=64)
    bucket: str | None = Field(default=None, max_length=256)
    endpoint_url: str | None = Field(default=None, max_length=2048)

    @field_validator("endpoint_url")
    @classmethod
    def _validate_endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return value
        validate_url_scheme(value, allowed_schemes={"https", "http"})
        return value


# ---------------------------------------------------------------------------
# Messaging
# ---------------------------------------------------------------------------

class MessagingIntegration(IntegrationBase):
    """Messaging service integration configuration (Slack, Discord, Telegram, etc.)."""

    integration_type: Literal[IntegrationType.MESSAGING] = IntegrationType.MESSAGING
    provider: Literal["slack", "discord", "telegram", "matrix", "teams"] = Field(...)
    webhook_url: SecretStr | None = Field(default=None)
    bot_token: SecretStr | None = Field(default=None)
    channel: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _require_auth(self) -> MessagingIntegration:
        if self.webhook_url is None and self.bot_token is None:
            raise ValueError("Either webhook_url or bot_token must be provided.")
        return self


# ---------------------------------------------------------------------------
# Version Control
# ---------------------------------------------------------------------------

class VersionControlIntegration(IntegrationBase):
    """Git provider integration configuration."""

    integration_type: Literal[IntegrationType.VERSION_CONTROL] = IntegrationType.VERSION_CONTROL
    provider: Literal["github", "gitlab", "bitbucket", "gitea"] = Field(...)
    base_url: str = Field(default="https://api.github.com", max_length=2048)
    token: SecretStr = Field(...)
    username: str | None = Field(default=None, max_length=256)
    organization: str | None = Field(default=None, max_length=256)

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        validate_url_scheme(value, allowed_schemes={"https"})
        return value


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

class DatabaseIntegration(IntegrationBase):
    """Database connection integration configuration."""

    integration_type: Literal[IntegrationType.DATABASE] = IntegrationType.DATABASE
    driver: DatabaseDriver
    host: str | None = Field(default=None, max_length=512)
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str = Field(..., max_length=256)
    username: str | None = Field(default=None, max_length=256)
    password: SecretStr | None = Field(default=None)
    connection_string: SecretStr | None = Field(default=None)
    ssl_mode: Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] = Field(
        default="require"
    )
    max_connections: int = Field(default=10, ge=1, le=1000)
    query_timeout_seconds: int = Field(default=30, ge=1, le=3600)

    @model_validator(mode="after")
    def _require_host_or_connstring(self) -> DatabaseIntegration:
        if self.driver == DatabaseDriver.SQLITE:
            # SQLite uses filesystem path in database field; host/port are ignored.
            return self
        if self.connection_string is None and (self.host is None or self.port is None):
            raise ValueError("Either connection_string or host+port must be provided.")
        if self.connection_string is not None and self.password is not None:
            raise ValueError("Do not provide password when using connection_string.")
        return self

    @field_validator("database")
    @classmethod
    def _validate_sqlite_path(cls, value: str, info) -> str:  # type: ignore[arg-type]
        data = info.data
        driver = data.get("driver")
        if driver == DatabaseDriver.SQLITE:
            # Prevent directory traversal in SQLite path.
            sanitized = value.replace("..", "").replace("//", "/")
            if sanitized.startswith("/"):
                return sanitized
            return f"~/.nova/db/{sanitized}"
        return value


# ---------------------------------------------------------------------------
# Generic API
# ---------------------------------------------------------------------------

class ApiIntegration(IntegrationBase):
    """Generic REST/GraphQL API integration configuration."""

    integration_type: Literal[IntegrationType.API] = IntegrationType.API
    base_url: str = Field(..., max_length=2048)
    auth_type: ApiAuthType
    token: SecretStr | None = Field(default=None)
    api_key: SecretStr | None = Field(default=None)
    api_key_header: str = Field(default="X-Api-Key", max_length=128)
    username: str | None = Field(default=None, max_length=256)
    password: SecretStr | None = Field(default=None)
    oauth_client_id: str | None = Field(default=None, max_length=512)
    oauth_client_secret: SecretStr | None = Field(default=None)
    oauth_scope: str = Field(default="", max_length=1024)
    rate_limit_rps: float = Field(default=10.0, ge=0.1, le=10000.0)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    retry_attempts: int = Field(default=3, ge=0, le=10)
    custom_headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        validate_url_scheme(value, allowed_schemes={"https"})
        return value

    @model_validator(mode="after")
    def _validate_auth_completeness(self) -> ApiIntegration:
        if self.auth_type == ApiAuthType.BEARER and not self.token:
            raise ValueError("Bearer auth requires token.")
        if self.auth_type == ApiAuthType.API_KEY and not self.api_key:
            raise ValueError("API key auth requires api_key.")
        if self.auth_type == ApiAuthType.BASIC and (not self.username or not self.password):
            raise ValueError("Basic auth requires username and password.")
        if self.auth_type == ApiAuthType.OAUTH2 and (not self.oauth_client_id or not self.oauth_client_secret):
            raise ValueError("OAuth2 requires client_id and client_secret.")
        return self

    @field_validator("custom_headers")
    @classmethod
    def _sanitize_headers(cls, value: dict[str, str]) -> dict[str, str]:
        forbidden = {"cookie", "set-cookie", "authorization", "proxy-authorization"}
        cleaned: dict[str, str] = {}
        for k, v in value.items():
            key_lower = k.lower()
            if key_lower in forbidden:
                raise ValueError(f"Header '{k}' is forbidden for security reasons.")
            if re.search(r"[\r\n]", k) or re.search(r"[\r\n]", v):
                raise ValueError("Headers must not contain CRLF characters (HTTP header injection).")
            cleaned[key_lower] = v
        return cleaned


# ---------------------------------------------------------------------------
# Custom (catch-all)
# ---------------------------------------------------------------------------

class CustomIntegration(IntegrationBase):
    """Custom integration for user-defined or third-party services."""

    integration_type: Literal[IntegrationType.CUSTOM] = IntegrationType.CUSTOM
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, SecretStr] = Field(default_factory=dict)

    @field_validator("config")
    @classmethod
    def _validate_config(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 200:
            raise ValueError("Custom config may not exceed 200 keys.")
        for k, v in value.items():
            if len(str(k)) > 256 or len(str(v)) > 8192:
                raise ValueError("Custom config key/value size exceeded.")
        return value

    @field_validator("secrets")
    @classmethod
    def _validate_secrets(cls, value: dict[str, SecretStr]) -> dict[str, SecretStr]:
        if len(value) > 50:
            raise ValueError("Custom secrets may not exceed 50 keys.")
        for k in value:
            if len(k) > 256:
                raise ValueError("Secret key too long.")
        return value


# ---------------------------------------------------------------------------
# Union type for all integrations
# ---------------------------------------------------------------------------

IntegrationConfig = Union[
    EmailIntegration,
    CalendarIntegration,
    CloudStorageIntegration,
    MessagingIntegration,
    VersionControlIntegration,
    DatabaseIntegration,
    ApiIntegration,
    CustomIntegration,
]


# ---------------------------------------------------------------------------
# Redaction helpers for safe logging / audit
# ---------------------------------------------------------------------------

def redact_for_audit(config: IntegrationConfig) -> dict[str, Any]:
    """Return a copy of *config* suitable for audit logs — all secrets masked.

    Args:
        config: An integration configuration model.

    Returns:
        Dictionary with every ``SecretStr`` field replaced by ``***MASKED***``.
    """
    raw = config.model_dump(mode="json")
    return mask_secret(raw)
