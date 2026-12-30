"""Connects background tasks to the running app: where they are kept, and how they are announced."""
from __future__ import annotations

import threading
from pathlib import Path

from core import outcome, phone_notify
from core.user_paths import app_dir

_lock = threading.RLock()
_engine = None
_player = None              # the assistant: write_log, show_content and request_say


def tasks_dir() -> Path:
    return app_dir() / "memory" / "tasks"


def reports_dir() -> Path:
    return app_dir() / "reports"


def agents_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "agents"


def engine():
    """The engine, or None while no task has been needed yet."""
    return _engine


def ensure(player=None):
    """The engine, started if necessary."""
    global _engine, _player
    with _lock:
        if player is not None and (_player is None or not hasattr(_player, "request_say")):
            _player = player
        if _engine is None:
            from core.tasks.engine import TaskEngine
            # The user's own agents, next to the installed app, replace the built-in ones.
            _engine = TaskEngine(tasks_dir(), reports_dir(), [agents_dir(), app_dir() / "agents"], notify=_notify)
        return _engine


def attach(player):
    """Called when AURON starts, so that unfinished tasks go on."""
    global _player
    with _lock:
        _player = player
        return ensure(player)


def _call(method: str, *args) -> None:
    function = getattr(_player, method, None)
    if callable(function):
        try:
            function(*args)
        except Exception as error:
            print(f"[Tasks] {method}: {error}")


def _notify(event: str, task: dict, text: str) -> None:
    title, silent = task["title"], task.get("deliver") == "silent"
    if event == "progress":
        _call("write_log", f"SYS: {title[:40]}: {text[:160]}")
    elif event == "started":
        _call("write_log", f"SYS: Background task started: {title}")
    elif event == "waiting":
        _call("write_log", f"SYS: Background task waits for an AI provider: {title}")
    elif event == "cancelled":
        _call("write_log", f"SYS: Background task stopped: {title}")
    elif event in ("done", "failed"):
        failed = event == "failed"
        _call("write_log", f"{'ERR: Background task failed' if failed else 'SYS: Background task finished'}: {title}"
                           + (f" ({(task.get('error') or '')[:160]})" if failed else ""))
        result = (task.get("result") or "").strip()
        if task.get("phone"):
            notice = phone_notify.Notice(title, lambda line: _call("write_log", line))
            notice.tell(event, ((task.get("error") or "No reason was given.") + (" Some parts were completed." if result else ""))
                        if failed else result)
        if silent:
            return
        if result:
            # A failed task can still have parts that were completed and checked.
            more = f"\n\nFull report: {task['report']}" if task.get("report") else ""
            _call("show_content", "BACKGROUND TASK NOT FINISHED" if failed else "BACKGROUND TASK FINISHED",
                  f"{title}\n\n{result[:4000]}{more}")
        if task.get("deliver") == "panel":
            return
        # core/main.py looks for these first words and has one sentence made from the rest.
        if failed:
            _call("request_say", f"[BACKGROUND TASK FAILED] Tell the user that you could not finish the task "
                                 f"\"{title}\", and why: {(task.get('error') or 'no reason given')[:400]}"
                                 + (" The completed parts are on the screen." if result else ""))
        else:
            _call("request_say", f"[BACKGROUND TASK FINISHED] Tell the user that the task \"{title}\" is done, with its "
                                 f"main result.\n{outcome.untrusted('task-result', result[:1500])}")
