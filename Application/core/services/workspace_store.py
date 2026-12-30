"""Named pieces of JSON the user asked AURON to keep, in a small SQLite file."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from core.safe_store import ensure_healthy_db
from core.user_paths import app_dir

STORE_FILE = app_dir() / "core" / "config" / "workspace_store.sqlite3"
_RESERVED = "active_conversation_id"        # written by older versions, not by the user


class WorkspaceStore:
    def __init__(self, db_path: Path | None = None):
        self._file = Path(db_path or STORE_FILE)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        ensure_healthy_db(self._file)
        self._run("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def _run(self, sql: str, values: tuple = ()) -> list[tuple]:
        with self._lock, closing(sqlite3.connect(self._file, timeout=10)) as db, db:
            return db.execute(sql, values).fetchall()

    def save(self, key: str, data: Any) -> None:
        self._run("INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                  (key, json.dumps(data, ensure_ascii=False)))

    def load(self, key: str) -> Any:
        """What was saved as ``key``, or None."""
        rows = self._run("SELECT value FROM state WHERE key = ?", (key,))
        if not rows:
            return None
        try:
            return json.loads(rows[0][0])
        except ValueError:
            return rows[0][0]

    def list_keys(self) -> list[str]:
        return [key for (key,) in self._run("SELECT key FROM state WHERE key != ? ORDER BY key", (_RESERVED,))]

    def delete(self, key: str) -> None:
        self._run("DELETE FROM state WHERE key = ?", (key,))
