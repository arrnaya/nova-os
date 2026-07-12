# NOVA OS — Integration Configuration Manager

Secure, encrypted, audited management of external service integrations for NOVA OS.

## Security Architecture (Defense-in-Depth)

| Layer | Implementation |
|---|---|
| Schema Validation | Pydantic v2 strict models with `extra="forbid"` |
| Input Sanitization | Unicode normalization, control-character stripping, label truncation |
| Path Safety | Traversal prevention, absolute-path rejection, max-length enforcement |
| Encryption at Rest | Fernet (AES-128-CBC + HMAC) via `cryptography`; key in system keyring |
| Permission Hardening | `0o600` files, `0o700` directories; auto-detect and fix over-permissive files |
| Integrity Verification | HMAC-SHA256 per secret sidecar; tamper detection on read |
| Audit Logging | Immutable SQLite WAL log; every CRUD + security op recorded |
| Secret Masking | Recursive redaction of secret-like keys before any logging/persistence |
| Env Override | `NOVA_INTEGRATION_{ID}_{FIELD}` allows secret injection without disk storage |

## Supported Integrations

- **Email** — SMTP, IMAP, Microsoft Graph
- **Calendar** — Google, Outlook, CalDAV, Apple
- **Cloud Storage** — Google Drive, Dropbox, OneDrive, S3, Nextcloud
- **Messaging** — Slack, Discord, Telegram, Matrix, Teams
- **Version Control** — GitHub, GitLab, Bitbucket, Gitea
- **Database** — PostgreSQL, MySQL, SQLite, MongoDB
- **Generic API** — Bearer, API Key, Basic, OAuth2
- **Custom** — User-defined key/value config + secrets

## Quick Start

```python
from nova_integration import ConfigManager

manager = ConfigManager()

# Create
cfg = manager.create({
    "id": "github_main",
    "name": "GitHub Primary",
    "integration_type": "version_control",
    "provider": "github",
    "base_url": "https://api.github.com",
    "token": "ghp_xxxxxxxxxxxx",
})

# Read (no secrets by default)
cfg = manager.get("github_main")

# Read with secrets
cfg = manager.get("github_main", include_secrets=True)

# Update
manager.update("github_main", {"enabled": False})

# Delete
manager.delete("github_main")

# List
all_cfg = manager.list_all()

# Security operations
manager.verify_integrity()
manager.rotate_encryption_key()
```

## Testing

```bash
PYTHONPATH=src:$PYTHONPATH python3 -m pytest tests/ -v
```

## Requirements

- Python >= 3.12 (target platform)
- `pydantic>=2.6.0`
- `cryptography>=42.0.0`
- `keyring>=25.0.0`
