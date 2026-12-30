"""Keeps the user's routines in one JSON file and runs them when they are due.

The host (core/routines/auron_adapter.py) does the actual speaking and working:
    ready(), idle_seconds(), say(text), prompt(text), builtin(name, options),
    start_task(text, agent, minutes, deliver), log(text)
"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime

from core.routines import rules
from core.safe_store import load_json, write_json

KINDS = ("say", "prompt", "task", "builtin")
_TEXT_FIELDS = ("name", "text", "deliver", "agent")
_TICK_S = 5.0
# How late a routine may still run after the computer slept or AURON was closed.
# A one-off matters more than a missed turn of something that comes round again.
_LATE_ONCE_S, _LATE_REPEATING_S = 12 * 3600, 30 * 60


class RoutineEngine:
    def __init__(self, path, host, log=print, clock=time.time):
        self.host = host
        self._path, self._log, self._clock = path, log, clock
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._startup_due = False
        saved = load_json(path)
        self._quiet = str(saved.get("quiet_hours") or "")
        self._seeded = bool(saved.get("seeded"))
        self._items: list[dict] = [r for r in saved.get("routines") or [] if self._usable(r)]

    @staticmethod
    def _usable(item) -> bool:
        return isinstance(item, dict) and bool(item.get("id")) and item.get("kind") in KINDS \
            and isinstance(item.get("trigger"), dict)

    def _save(self) -> None:
        write_json(self._path, {"version": 1, "quiet_hours": self._quiet, "seeded": self._seeded,
                                "routines": self._items})

    # ── Reading and changing ─────────────────────────────────────────────────

    @property
    def seeded(self) -> bool:
        return self._seeded

    def mark_seeded(self) -> None:
        with self._lock:
            self._seeded = True
            self._save()

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._items]

    def _find(self, routine_id: str) -> dict | None:
        return next((item for item in self._items if item["id"] == routine_id), None)

    def find_builtin(self, name: str) -> dict | None:
        return next((item for item in self.list() if item["kind"] == "builtin" and item.get("builtin") == name), None)

    def _next(self, trigger: dict) -> float:
        return rules.next_time(trigger["rule"], self._clock()) if trigger["type"] == "time" else 0.0

    def add(self, name: str, kind: str, trigger: dict, text: str = "", builtin: str = "", options: dict | None = None,
            deliver: str = "voice", agent: str = "general", minutes: int = 10, quiet: bool | None = None,
            system: bool = False, enabled: bool = True) -> dict:
        if kind not in KINDS:
            raise ValueError(f"a routine is one of {', '.join(KINDS)}")
        if kind != "builtin" and not str(text).strip():
            raise ValueError("say what the routine should do")
        item = {
            "id": f"r{uuid.uuid4().hex[:6]}", "name": str(name or text)[:80], "kind": kind, "builtin": builtin,
            "text": str(text), "trigger": trigger, "options": dict(options or {}), "deliver": deliver,
            "agent": agent, "minutes": max(1, int(minutes)), "quiet": bool(quiet), "system": system,
            "enabled": bool(enabled), "created": self._clock(), "next_ts": self._next(trigger),
            "last_run": 0.0, "runs": 0, "last_result": "",
        }
        with self._lock:
            self._items.append(item)
            self._save()
            return dict(item)

    def update(self, routine_id: str, **fields) -> dict:
        with self._lock:
            item = self._find(routine_id)
            if item is None:
                raise ValueError(f"there is no routine {routine_id}")
            for key, value in fields.items():
                if key in _TEXT_FIELDS:
                    item[key] = str(value)
                elif key in ("quiet", "enabled"):
                    item[key] = bool(value)
                elif key == "minutes":
                    item[key] = max(1, int(value))
                elif key == "options":
                    item[key] = {**(item.get("options") or {}), **value}
                elif key == "trigger":
                    item[key] = value
            item["next_ts"] = self._next(item["trigger"])
            self._save()
            return dict(item)

    def remove(self, routine_id: str) -> bool:
        with self._lock:
            item = self._find(routine_id)
            if item is None:
                return False
            self._items.remove(item)
            self._save()
            return True

    def describe(self, item: dict) -> str:
        trigger = item["trigger"]
        if trigger["type"] == "startup":
            return "when AURON starts"
        if trigger["type"] == "idle":
            return f"after {trigger['minutes']} quiet minutes, at most every {trigger['cooldown']}"
        return rules.describe(trigger["rule"])

    # ── Quiet hours ──────────────────────────────────────────────────────────

    def quiet_hours(self) -> str:
        return self._quiet

    def set_quiet_hours(self, between: str) -> str:
        """Sets "22:00-07:00", or turns quiet hours off with an empty text or "off"."""
        text = str(between or "").strip()
        if text.lower() in ("", "off", "none"):
            text = ""
        else:
            start, end = rules.span(text)
            text = f"{start:%H:%M}-{end:%H:%M}"
        with self._lock:
            self._quiet = text
            self._save()
        return text

    def _is_quiet(self) -> bool:
        if not self._quiet:
            return False
        start, end = rules.span(self._quiet)
        now = datetime.fromtimestamp(self._clock()).time()
        return start <= now < end if start <= end else now >= start or now < end

    # ── Running ──────────────────────────────────────────────────────────────

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="auron-routines", daemon=True)
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()

    def session_started(self, awake: bool = True) -> None:
        """AURON has started; run the startup routines once it can speak."""
        self._startup_due = bool(awake)

    def _loop(self) -> None:
        while not self._stop.wait(_TICK_S):
            try:
                self.tick()
            except Exception as error:
                self._log(f"[Routines] {error}")

    def _is_due(self, item: dict, startup: bool, idle: float) -> bool:
        trigger, now = item["trigger"], self._clock()
        if trigger["type"] == "startup":
            return startup
        if trigger["type"] == "idle":
            return idle >= trigger["minutes"] * 60 and now - item.get("last_run", 0) >= trigger["cooldown"] * 60
        due = item.get("next_ts") or 0
        if not due or now < due:
            return False
        once = trigger["rule"]["type"] == "once"
        item["next_ts"] = self._next(trigger)
        if once:
            item["enabled"] = False             # it has had its turn
        in_time = now - due <= (_LATE_ONCE_S if once else _LATE_REPEATING_S)
        if not in_time:
            item["last_result"] = "missed: the computer was off"
        self._save()
        return in_time

    def tick(self) -> None:
        """Runs what is due now."""
        if not self.host.ready():
            return
        startup, self._startup_due = self._startup_due, False
        idle, quiet = self.host.idle_seconds(), self._is_quiet()
        with self._lock:
            due = [item for item in self._items if item["enabled"] and self._is_due(item, startup, idle)]
            due = [item["id"] for item in due if not (quiet and item.get("quiet"))]
        for routine_id in due:
            self.run_now(routine_id)

    def run_now(self, routine_id: str) -> str:
        with self._lock:
            item = self._find(routine_id)
            if item is None:
                raise ValueError(f"there is no routine {routine_id}")
            job = dict(item)
        try:
            if job["kind"] == "say":
                self.host.say(job["text"])
            elif job["kind"] == "prompt":
                self.host.prompt(job["text"])
            elif job["kind"] == "task":
                self.host.start_task(job["text"], agent=job["agent"], minutes=job["minutes"], deliver=job["deliver"])
            else:
                self.host.builtin(job["builtin"], job.get("options") or {})
            result = "done"
        except Exception as error:
            result = f"failed: {error}"
            self._log(f"[Routines] {job['name']} {result}")
        with self._lock:
            item = self._find(routine_id)
            if item is not None:
                item.update(last_run=self._clock(), runs=int(item.get("runs") or 0) + 1, last_result=result)
                self._save()
        return result
