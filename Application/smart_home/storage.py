"""Remembers smart home accounts, devices and recent activity in SQLite.

The tables keep the names and columns of earlier AURON versions, so homes that
are already set up carry on working.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from core.safe_store import ensure_healthy_db

from .vault import Vault

_FOLDER = Path(__file__).resolve().parents[1] / "core" / "config"

_TABLES = {
    "provider_accounts": "id TEXT PRIMARY KEY, provider_key TEXT NOT NULL, account_label TEXT NOT NULL, "
                         "credentials_encrypted TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL",
    "devices": "id TEXT PRIMARY KEY, provider_account_id TEXT NOT NULL, provider_key TEXT NOT NULL, "
               "external_id TEXT NOT NULL, name TEXT NOT NULL, manufacturer TEXT NOT NULL, room TEXT NOT NULL, "
               "device_type TEXT NOT NULL, image_key TEXT NOT NULL, is_on INTEGER NOT NULL DEFAULT 0, "
               "traits_json TEXT NOT NULL DEFAULT '{}', created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, "
               "UNIQUE(provider_account_id, external_id)",
    "activities": "id INTEGER PRIMARY KEY AUTOINCREMENT, created_at INTEGER NOT NULL, "
                  "title TEXT NOT NULL, detail TEXT NOT NULL",
}

# What a scan may leave out, and what is stored then.
_DEVICE_DEFAULTS = {"manufacturer": "", "room": "Unassigned", "device_type": "device", "image_key": "device"}

# Adding a device again refreshes it but keeps its id.
_SAVE_DEVICE = """
    INSERT INTO devices VALUES (:id, :account, :provider, :external_id, :name, :manufacturer, :room,
                                :device_type, :image_key, :is_on, :traits, :now, :now)
    ON CONFLICT (provider_account_id, external_id) DO UPDATE SET
        name = excluded.name, manufacturer = excluded.manufacturer, room = excluded.room,
        device_type = excluded.device_type, image_key = excluded.image_key, is_on = excluded.is_on,
        traits_json = excluded.traits_json, updated_at = excluded.updated_at
    RETURNING id"""

# NULL keeps the old value; traits are merged by SQLite, so two changes at once can't undo each other.
_CHANGE_DEVICE = """
    UPDATE devices SET
        name = COALESCE(:name, name), room = COALESCE(:room, room), is_on = COALESCE(:is_on, is_on),
        traits_json = json_patch(CASE WHEN json_valid(traits_json) THEN traits_json ELSE '{}' END, :traits),
        updated_at = :now
    WHERE id = :id"""

_FIND_DEVICES = """
    SELECT devices.*, account_label FROM devices
    JOIN provider_accounts ON provider_accounts.id = provider_account_id
    WHERE (:id IS NULL OR devices.id = :id) AND (:room = '' OR room = :room)
      AND (name || char(10) || manufacturer || char(10) || room) LIKE '%' || :search || '%'
    ORDER BY devices.updated_at DESC, devices.created_at DESC"""


def _now() -> int:
    return time.time_ns() // 1_000_000


def _as_device(row: dict[str, Any]) -> dict[str, Any]:
    try:
        traits = json.loads(row.pop("traits_json"))
    except ValueError:
        traits = {}
    return {**row, "is_on": bool(row["is_on"]), "traits": traits}


class SmartHomeStorage:
    def __init__(self, db_path: Path | None = None, key_file: Path | None = None):
        self._file = Path(db_path or _FOLDER / "smart_home.sqlite3")
        self._file.parent.mkdir(parents=True, exist_ok=True)
        ensure_healthy_db(self._file)
        self._vault = Vault(key_file or _FOLDER / "smart_home.key")
        self._run("PRAGMA journal_mode=WAL")
        for table, columns in _TABLES.items():
            self._run(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")

    def _run(self, sql: str, *batches: dict[str, Any]) -> list[dict[str, Any]]:
        """Run one statement, once per set of values, all or nothing. Returns the rows.

        Every call opens its own connection, so any thread may use the store.
        """
        with closing(sqlite3.connect(self._file, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            return [dict(row) for values in batches or ({},) for row in db.execute(sql, values).fetchall()]

    # -- accounts ----------------------------------------------------------

    def save_provider_account(self, provider_key: str, account_label: str, credentials: dict[str, Any]) -> str:
        """Save a login and return its id. The same brand and label updates the saved one."""
        entry = {"key": provider_key, "label": account_label, "login": self._vault.seal(credentials),
                 "now": _now(), "id": str(uuid.uuid4())}
        known = self._run("UPDATE provider_accounts SET credentials_encrypted = :login, updated_at = :now "
                          "WHERE provider_key = :key AND account_label = :label RETURNING id", entry)
        if known:
            return known[0]["id"]
        self._run("INSERT INTO provider_accounts VALUES (:id, :key, :label, :login, :now, :now)", entry)
        return entry["id"]

    def get_provider_account(self, account_id: str) -> dict[str, Any] | None:
        for row in self._run("SELECT * FROM provider_accounts WHERE id = :id", {"id": account_id}):
            return {**row, "credentials": self._vault.unseal(row.pop("credentials_encrypted"))}
        return None

    # -- devices -----------------------------------------------------------

    def save_devices(self, provider_account_id: str, provider_key: str, devices: list[dict[str, Any]]) -> list[str]:
        if not devices:
            return []
        shared = {"account": provider_account_id, "provider": provider_key, "now": _now()}
        rows = self._run(_SAVE_DEVICE, *(
            {**shared, "id": str(uuid.uuid4()), "external_id": str(d["external_id"]), "name": str(d["name"]),
             **{k: str(d.get(k, default)) for k, default in _DEVICE_DEFAULTS.items()},
             "is_on": int(bool(d.get("is_on"))), "traits": json.dumps(d.get("traits") or {})}
            for d in devices))
        return [row["id"] for row in rows]

    def _find(self, device_id: str | None = None, search: str = "", room: str = "") -> list[dict[str, Any]]:
        wanted = {"id": device_id, "search": search.strip(), "room": room}
        return [_as_device(row) for row in self._run(_FIND_DEVICES, wanted)]

    def list_devices(self, search: str = "", room: str = "") -> list[dict[str, Any]]:
        return self._find(search=search, room=room)

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        return next(iter(self._find(str(device_id))), None)

    def update_device(self, device_id: str, *, name: str | None = None, room: str | None = None,
                      is_on: bool | None = None, traits: dict[str, Any] | None = None) -> None:
        """Change what is given; everything else, including other traits, stays."""
        self._run(_CHANGE_DEVICE, {
            "id": device_id, "name": name or None, "room": room or None, "now": _now(),
            "is_on": None if is_on is None else int(is_on), "traits": json.dumps(traits or {})})

    def forget_device(self, device_id: str) -> None:
        self._run("DELETE FROM devices WHERE id = :id", {"id": device_id})

    def count_devices(self) -> int:
        return self._run("SELECT COUNT(*) AS n FROM devices")[0]["n"]

    # -- activity ----------------------------------------------------------

    def log_activity(self, title: str, detail: str) -> None:
        self._run("INSERT INTO activities (created_at, title, detail) VALUES (:now, :title, :detail)",
                  {"now": _now(), "title": title, "detail": detail})

    def recent_activity(self, limit: int = 10) -> list[dict[str, Any]]:
        """Newest first."""
        return self._run("SELECT created_at, title, detail FROM activities ORDER BY id DESC LIMIT :n",
                         {"n": max(1, int(limit))})
