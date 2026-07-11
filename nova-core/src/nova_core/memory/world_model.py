"""SQLite-backed world model — persistent knowledge about the user."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS interactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    intent TEXT NOT NULL,
    response TEXT,
    actions_taken TEXT,
    source TEXT,
    success INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    metadata TEXT,
    last_seen TEXT,
    mention_count INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS files_touched (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT UNIQUE NOT NULL,
    name TEXT,
    last_accessed TEXT,
    access_count INTEGER DEFAULT 1,
    tags TEXT
);

CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_interactions_timestamp ON interactions(timestamp);
CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(name);
CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(type);
"""


class WorldModel:
    """SQLite-backed world model for persistent user knowledge.

    Stores interactions, entities, file access patterns, and user preferences
    in a local SQLite database at ~/.nova/world.db.
    """

    DB_PATH = Path.home() / ".nova" / "world.db"

    def __init__(self) -> None:
        self.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.DB_PATH), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    async def record_interaction(self, intent: str, result: dict) -> int:
        """Record a completed interaction in the world model.

        Args:
            intent: Original user intent text.
            result: Result dict from the planner.

        Returns:
            Row ID of the inserted interaction.
        """
        actions = result.get("actions", [])
        success = all(a.get("success", True) for a in actions)
        cursor = self.conn.execute(
            """INSERT INTO interactions (timestamp, intent, response, actions_taken, source, success)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                intent,
                result.get("response", ""),
                json.dumps(actions),
                result.get("source", "text"),
                int(success),
            ),
        )
        self.conn.commit()
        return cursor.lastrowid

    async def recent_files(self, limit: int = 10) -> List[Dict]:
        """Return recently accessed files.

        Args:
            limit: Maximum number of files to return.

        Returns:
            List of file dictionaries with path, name, last_accessed, access_count.
        """
        rows = self.conn.execute(
            "SELECT path, name, last_accessed, access_count FROM files_touched "
            "ORDER BY last_accessed DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    async def relevant_memories(self, query: str, limit: int = 5) -> List[Dict]:
        """Simple keyword-based memory retrieval.

        Vector search is handled by ChromaDB via VectorMemory.

        Args:
            query: User query to match against past intents.
            limit: Maximum number of memories to return.

        Returns:
            List of matching interaction dictionaries.
        """
        words = query.lower().split()
        if not words:
            return []
        like_clauses = " OR ".join("intent LIKE ?" for _ in words)
        params = [f"%{w}%" for w in words] + [limit]

        rows = self.conn.execute(
            f"SELECT intent, response, timestamp FROM interactions "
            f"WHERE {like_clauses} ORDER BY timestamp DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    async def set_preference(self, key: str, value: str) -> None:
        """Store a user preference.

        Args:
            key: Preference key.
            value: Preference value.
        """
        self.conn.execute(
            "INSERT OR REPLACE INTO user_preferences (key, value, updated_at) VALUES (?, ?, ?)",
            (key, value, datetime.now().isoformat()),
        )
        self.conn.commit()

    async def get_preference(self, key: str, default: str = "") -> str:
        """Retrieve a user preference.

        Args:
            key: Preference key.
            default: Default value if key not found.

        Returns:
            Stored preference value or default.
        """
        row = self.conn.execute(
            "SELECT value FROM user_preferences WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    async def recent_interactions(self, limit: int = 20) -> List[Dict]:
        """Return recent interactions.

        Args:
            limit: Maximum number of interactions to return.

        Returns:
            List of interaction dictionaries.
        """
        rows = self.conn.execute(
            "SELECT * FROM interactions ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    async def delete_interaction(self, interaction_id: int) -> bool:
        """Delete a specific interaction.

        Args:
            interaction_id: ID of the interaction to delete.

        Returns:
            True if a row was deleted.
        """
        cursor = self.conn.execute(
            "DELETE FROM interactions WHERE id = ?", (interaction_id,)
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def close(self) -> None:
        """Close the database connection."""
        self.conn.close()
