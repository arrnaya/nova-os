"""Audit logging for the NOVA Utility Generator.

Records every generation, validation, and execution event to an
immutable SQLite database for accountability and forensics.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from nova_utility.config import settings

logger = logging.getLogger("nova_utility.audit")


class UtilityAuditLog:
    """Immutable audit log for utility generation events.

    All entries are append-only. Updates are performed by adding
    new records that reference previous ones, preserving full history.
    """

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.audit_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        """Initialize the SQLite audit database schema."""
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS utility_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    utility_name TEXT NOT NULL,
                    utility_type TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    source_intent TEXT,
                    user_id TEXT,
                    status TEXT NOT NULL,
                    details TEXT,
                    parent_event_id INTEGER,
                    FOREIGN KEY (parent_event_id) REFERENCES utility_events(id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_timestamp
                ON utility_events(timestamp)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_name
                ON utility_events(utility_name)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_hash
                ON utility_events(content_hash)
            """)
            conn.commit()

    def log_event(
        self,
        event_type: str,
        utility_name: str,
        utility_type: str,
        content_hash: str,
        status: str,
        source_intent: str | None = None,
        user_id: str | None = None,
        details: dict[str, Any] | None = None,
        parent_event_id: int | None = None,
    ) -> int:
        """Log a utility generation event.

        Args:
            event_type: Type of event (generate, validate, execute, sign, install).
            utility_name: Name of the utility.
            utility_type: Type of utility (shell, python, systemd, etc.).
            content_hash: SHA-256 hash of the utility content.
            status: Event status (success, failure, pending, blocked).
            source_intent: Original user intent that triggered generation.
            user_id: User who initiated the action.
            details: Additional structured details.
            parent_event_id: ID of a related prior event.

        Returns:
            Row ID of the inserted event.
        """
        timestamp = datetime.now().isoformat()
        try:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.execute(
                    """INSERT INTO utility_events
                       (timestamp, event_type, utility_name, utility_type,
                        content_hash, source_intent, user_id, status, details, parent_event_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        timestamp,
                        event_type,
                        utility_name,
                        utility_type,
                        content_hash,
                        source_intent,
                        user_id,
                        status,
                        json.dumps(details) if details else None,
                        parent_event_id,
                    ),
                )
                conn.commit()
                event_id = cursor.lastrowid
                logger.info(
                    "Audit: %s %s/%s [%s] id=%d",
                    event_type, utility_type, utility_name, status, event_id,
                )
                return event_id
        except sqlite3.Error as exc:
            logger.error("Failed to write audit log: %s", exc)
            raise

    def get_events(
        self,
        utility_name: str | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Query audit events with optional filters.

        Args:
            utility_name: Filter by utility name.
            event_type: Filter by event type.
            limit: Maximum results.
            offset: Pagination offset.

        Returns:
            List of event dictionaries.
        """
        conditions: list[str] = []
        params: list[Any] = []

        if utility_name:
            conditions.append("utility_name = ?")
            params.append(utility_name)
        if event_type:
            conditions.append("event_type = ?")
            params.append(event_type)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        query = f"""
            SELECT * FROM utility_events
            {where_clause}
            ORDER BY timestamp DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])

        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]

    def get_event_chain(self, event_id: int) -> list[dict[str, Any]]:
        """Get an event and all its ancestors.

        Args:
            event_id: Starting event ID.

        Returns:
            List of events from root to the given event.
        """
        chain: list[dict[str, Any]] = []
        current_id = event_id

        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            while current_id:
                row = conn.execute(
                    "SELECT * FROM utility_events WHERE id = ?", (current_id,)
                ).fetchone()
                if not row:
                    break
                event = dict(row)
                chain.append(event)
                current_id = event.get("parent_event_id")

        return list(reversed(chain))

    def get_statistics(self, since: datetime | None = None) -> dict[str, Any]:
        """Get aggregate statistics from the audit log.

        Args:
            since: Only count events since this datetime.

        Returns:
            Dictionary with statistics.
        """
        params: list[Any] = []
        where_clause = ""
        if since:
            where_clause = "WHERE timestamp >= ?"
            params.append(since.isoformat())

        with sqlite3.connect(str(self.db_path)) as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM utility_events {where_clause}", params
            ).fetchone()[0]

            by_status = conn.execute(
                f"""
                SELECT status, COUNT(*) as count
                FROM utility_events
                {where_clause}
                GROUP BY status
                """,
                params,
            ).fetchall()

            by_type = conn.execute(
                f"""
                SELECT utility_type, COUNT(*) as count
                FROM utility_events
                {where_clause}
                GROUP BY utility_type
                """,
                params,
            ).fetchall()

        return {
            "total_events": total,
            "by_status": {row[0]: row[1] for row in by_status},
            "by_type": {row[0]: row[1] for row in by_type},
        }
