"""NOVA OS Integration Configuration Manager.

Provides secure, encrypted, audited management of external service integrations.
"""

from nova_integration.audit import (
    AuditAction,
    AuditSeverity,
    IntegrationAuditLog,
)
from nova_integration.config_manager import (
    ConfigManager,
    ConfigManagerError,
    ConfigNotFoundError,
    ConfigSecurityError,
    ConfigValidationError,
)
from nova_integration.registry import IntegrationRegistry
from nova_integration.schemas import (
    ApiAuthType,
    ApiIntegration,
    CalendarIntegration,
    CloudStorageIntegration,
    CustomIntegration,
    DatabaseDriver,
    DatabaseIntegration,
    EmailIntegration,
    EmailProtocol,
    IntegrationBase,
    IntegrationConfig,
    IntegrationType,
    MessagingIntegration,
    VersionControlIntegration,
    redact_for_audit,
)
from nova_integration.security import (
    SAFE_DIR_MODE,
    SAFE_FILE_MODE,
    check_file_permissions,
    compute_integrity,
    ensure_safe_dir,
    ensure_safe_file,
    harden_file,
    mask_secret,
    resolve_safe_path,
    verify_integrity,
)
from nova_integration.storage import (
    DecryptionError,
    EncryptedStorage,
    IntegrityError,
    StorageError,
)
from nova_integration.validators import (
    sanitize_label,
    validate_api_key,
    validate_bearer_token,
    validate_hostname,
    validate_url_scheme,
)

__version__ = "0.1.0"

__all__ = [
    # Config manager
    "ConfigManager",
    "ConfigManagerError",
    "ConfigNotFoundError",
    "ConfigSecurityError",
    "ConfigValidationError",
    # Audit
    "AuditAction",
    "AuditSeverity",
    "IntegrationAuditLog",
    # Registry
    "IntegrationRegistry",
    # Schemas
    "ApiAuthType",
    "ApiIntegration",
    "CalendarIntegration",
    "CloudStorageIntegration",
    "CustomIntegration",
    "DatabaseDriver",
    "DatabaseIntegration",
    "EmailIntegration",
    "EmailProtocol",
    "IntegrationBase",
    "IntegrationConfig",
    "IntegrationType",
    "MessagingIntegration",
    "VersionControlIntegration",
    "redact_for_audit",
    # Security
    "SAFE_DIR_MODE",
    "SAFE_FILE_MODE",
    "check_file_permissions",
    "compute_integrity",
    "ensure_safe_dir",
    "ensure_safe_file",
    "harden_file",
    "mask_secret",
    "resolve_safe_path",
    "verify_integrity",
    # Storage
    "DecryptionError",
    "EncryptedStorage",
    "IntegrityError",
    "StorageError",
    # Validators
    "sanitize_label",
    "validate_api_key",
    "validate_bearer_token",
    "validate_hostname",
    "validate_url_scheme",
    # Meta
    "__version__",
]
