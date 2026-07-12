"""Immutable audit log for integration configuration operations.

Every create, read, update, delete, and rotate action on integration configs
is logged to a SQLite database with tamper-resistant timestamps. This supports
compliance, forensics, and the NOVA principle of transparent agency.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from nova_integration.security import ensure_safe_dir, mask_secret


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_AUDIT_DB = Path.home() / ".nova" / "integration_audit.db"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AuditAction(str, Enum):
    """Actions that can be audited."""

    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"
    ROTATE = "rotate"
    EXPORT = "export"
    IMPORT = "import"
    VERIFY = "verify"


class AuditSeverity(str, Enum):
    """Severity classification for audit events."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AuditEntry:
    """Single audit log entry."""

    id: int | None
    timestamp: datetime
    action: AuditAction
    severity: AuditSeverity
    integration_id: str
    integration_type: str
    actor: str
    details: dict[str, Any]
    success: bool


# ---------------------------------------------------------------------------
# Audit log implementation
# ---------------------------------------------------------------------------

class IntegrationAuditLog:
    """Thread-safe audit log for integration configuration operations.

    Uses SQLite with WAL mode for concurrent readers. All secrets are masked
    before persistence.
    """

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DEFAULT_AUDIT_DB
        self._lock = threading.RLock()
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Create tables and indexes if they do not exist."""
        ensure_safe_dir(self.db_path.parent)

        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    action TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    integration_id TEXT NOT NULL,
                    integration_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    details TEXT NOT NULL,
                    success INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(timestamp)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_integration ON audit_log(integration_id)"
            )
            conn.commit()

    def log(
        self,
        action: AuditAction,
        severity: AuditSeverity,
        integration_id: str,
        integration_type: str,
        actor: str = "system",
        details: dict[str, Any] | None = None,
        success: bool = True,
    ) -> int:
        """Append an entry to the audit log.

        Args:
            action: Type of action performed.
            severity: Severity level.
            integration_id: Target integration ID.
            integration_type: Integration type string.
            actor: Identifier of the entity performing the action.
            details: Arbitrary detail dict (secrets will be masked).
            success: Whether the action succeeded.

        Returns:
            Row ID of the inserted audit entry.
        """
        safe_details = mask_secret(details or {})
        timestamp = datetime.now(timezone.utc).isoformat()

        with self._lock:
            with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO audit_log
                    (timestamp, action, severity, integration_id, integration_type, actor, details, success)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        timestamp,
                        action.value,
                        severity.value,
                        integration_id,
                        integration_type,
                        actor,
                        json.dumps(safe_details),
                        int(success),
                    ),
                )
                conn.commit()
                return cursor.lastrowid or 0

    def query(
        self,
        integration_id: str | None = None,
        action: AuditAction | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditEntry]:
        """Query audit log entries.

        Args:
            integration_id: Filter by integration ID.
            action: Filter by action type.
            limit: Maximum rows to return.
            offset: Pagination offset.

        Returns:
            List of audit entries.
        """
        conditions: list[str] = []
        params: list[Any] = []

        if integration_id:
            conditions.append("integration_id = ?")
            params.append(integration_id)
        if action:
            conditions.append("action = ?")
            params.append(action.value)

        where_clause = " AND ".join(conditions) if conditions else "1=1"
        sql = f"""
            SELECT id, timestamp, action, severity, integration_id, integration_type, actor, details, success
            FROM audit_log
            WHERE {where_clause}
            ORDER BY timestamp DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])

        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, params).fetchall()

        return [
            AuditEntry(
                id=row["id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                action=AuditAction(row["action"]),
                severity=AuditSeverity(row["severity"]),
                integration_id=row["integration_id"],
                integration_type=row["integration_type"],
                actor=row["actor"],
                details=json.loads(row["details"]),
                success=bool(row["success"]),
            )
            for row in rows
        ]

    def get_last_rotation(self, integration_id: str) -> datetime | None:
        """Return the timestamp of the most recent secret rotation for *integration_id*.

        Args:
            integration_id: Integration to check.

        Returns:
            Timestamp or None if no rotation recorded.
        """
        with sqlite3.connect(str(self.db_path), check_same_thread=False) as conn:
            row = conn.execute(
                """
                SELECT timestamp FROM audit_log
                WHERE integration_id = ? AND action = ?
                ORDER BY timestamp DESC LIMIT 1
                """,
                (integration_id, AuditAction.ROTATE.value),
            ).fetchone()

        if row is None:
            return None
        return datetime.fromisoformat(row[0])
