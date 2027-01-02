"""Connects the routine engine to the running assistant."""
from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

_lock = threading.RLock()
_engine = None
_app = None
_BASE = Path(__file__).resolve().parents[2]


class _Host:
    def __init__(self, app):
        self.app = app

    def ready(self):
        return bool(getattr(self.app, "_routine_ready", False))

    def idle_seconds(self):
        return max(0.0, time.monotonic() - getattr(self.app, "_last_user_speech", time.monotonic()))

    def say(self, text):
        self.app.speak(str(text))

    def prompt(self, text):
        self.app._on_text_command(str(text))

    def start_task(self, text, agent="general", minutes=10, deliver="voice"):
        from core.tasks import desktop as tasks

        app = self.app
        task = tasks.ensure(app).start(str(text), agent=agent, minutes=minutes, deliver=deliver,
                                       origin="routine")
        app.ui.write_log(f"SYS: Routine started background task {task['id']}.")
        return task["id"]

    def builtin(self, name, options):
        loop = getattr(self.app, "_loop", None)
        if not loop or loop.is_closed():
            raise RuntimeError("AURON's event loop is not available")
        asyncio.run_coroutine_threadsafe(self.app._run_routine_builtin(name, options), loop)

    def log(self, text):
        self.app.ui.write_log(str(text))


def _seed(eng):
    watch = eng.find_builtin("news_watch")      # from before: no topic could ever be added to it
    if watch:
        eng.remove(watch["id"])
    briefing = eng.find_builtin("briefing")     # from before: the greeting took its place
    if briefing:
        eng.remove(briefing["id"])
    if eng.seeded and not briefing:
        return

    defaults = [("Startup greeting", "greeting", {"type": "startup"}, False)]
    if not eng.seeded:
        defaults.append(("Check-in", "checkin", {"type": "idle", "minutes": 15, "cooldown": 20}, True))
    for title, builtin, trigger, quiet in defaults:
        if eng.find_builtin(builtin) is None:
            eng.add(name=title, kind="builtin", builtin=builtin, trigger=trigger, system=True, quiet=quiet)
    eng.mark_seeded()


def attach(app):
    global _engine, _app
    with _lock:
        _app = app
        if _engine is None:
            from core.routines.engine import RoutineEngine

            path = _BASE / "Data" / "Ready Plugins" / "routines.json"
            _engine = RoutineEngine(path, _Host(app), log=app.ui.write_log)
            _seed(_engine)
            _engine.start()
        else:
            _engine.host = _Host(app)
        return _engine


def engine():
    return _engine


def session_started(awake=True):
    if _engine:
        _engine.session_started(awake=awake)
