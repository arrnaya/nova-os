"""Immutable action audit log — user can review and undo actions."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


class AuditLog:
    """Immutable log of every action NOVA takes.

    Stores actions in a local SQLite database at ~/.nova/audit.db.
    Reversible actions include undo_data so the user can roll back.
    """

    LOG_PATH = Path.home() / ".nova" / "audit.db"

    def __init__(self) -> None:
        self.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.LOG_PATH))
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                intent TEXT NOT NULL,
                action_type TEXT NOT NULL,
                action_details TEXT NOT NULL,
                reversible INTEGER DEFAULT 0,
                reversed INTEGER DEFAULT 0,
                undo_data TEXT
            )
        """)
        self.conn.commit()

    def log(
        self,
        intent: str,
        action_type: str,
        details: dict,
        reversible: bool = False,
        undo_data: dict = None,
    ) -> int:
        """Log an action to the audit database.

        Args:
            intent: Original user intent that triggered the action.
            action_type: Type of action performed.
            details: Action details dictionary.
            reversible: Whether the action can be undone.
            undo_data: Data needed to reverse the action.

        Returns:
            Row ID of the inserted log entry.
        """
        cursor = self.conn.execute(
            """INSERT INTO actions
               (timestamp, intent, action_type, action_details, reversible, undo_data)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                intent,
                action_type,
                json.dumps(details),
                int(reversible),
                json.dumps(undo_data) if undo_data else None,
            ),
        )
        self.conn.commit()
        return cursor.lastrowid

    def get_recent(self, limit: int = 20) -> List[Dict]:
        """Get recent audit log entries.

        Args:
            limit: Maximum number of entries to return.

        Returns:
            List of action dictionaries.
        """
        rows = self.conn.execute(
            "SELECT * FROM actions ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        columns = [col[0] for col in self.conn.description]
        return [dict(zip(columns, row)) for row in rows]

    def get_by_id(self, action_id: int) -> Optional[Dict]:
        """Get a specific audit log entry by ID.

        Args:
            action_id: Action ID to look up.

        Returns:
            Action dictionary or None.
        """
        row = self.conn.execute(
            "SELECT * FROM actions WHERE id = ?", (action_id,)
        ).fetchone()
        if not row:
            return None
        columns = [col[0] for col in self.conn.description]
        return dict(zip(columns, row))

    def mark_reversed(self, action_id: int) -> bool:
        """Mark an action as reversed.

        Args:
            action_id: Action ID to mark.

        Returns:
            True if the action was found and updated.
        """
        cursor = self.conn.execute(
            "UPDATE actions SET reversed = 1 WHERE id = ?", (action_id,)
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def close(self) -> None:
        """Close the audit database connection."""
        self.conn.close()
