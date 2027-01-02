"""Hands long work to a background agent, and answers questions about it (core/tasks/)."""
from __future__ import annotations

from datetime import datetime, timedelta

from core import outcome, phone_notify
from core.tasks import desktop
from core.tasks.engine import ACTIVE

_NAME = "background_tasks"


def _start_time(text: str) -> float:
    """"02:00" is the next time it is two o'clock."""
    text, now = str(text or "").strip(), datetime.now()
    if not text:
        return 0.0
    try:
        clock = datetime.strptime(text, "%H:%M")
    except ValueError:
        try:
            at = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError("at must be HH:MM or YYYY-MM-DD HH:MM") from None
        if at.timestamp() < now.timestamp():
            raise ValueError("that time has already passed")
        return at.timestamp()
    at = now.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
    return (at if at > now else at + timedelta(days=1)).timestamp()


def _plan(task: dict) -> str:
    """A team task's steps, one line each; '' for every other task."""
    steps = [s for s in (task.get("team") or {}).get("steps") or [] if s["status"] != "dropped"]
    return "\n".join(f"{s['id']} [{s['status']}] {s['agent']} · {s['title']}"
                     + (f" · attempt {s['attempt']}" if s["attempt"] > 1 else "") for s in steps)


def _pick(engine, tid: str, running_only: bool) -> dict | None:
    """The task with this id, or the latest one that fits."""
    if tid:
        return engine.get(tid)
    return next((t for t in engine.list() if not running_only or t["status"] in ACTIVE), None)


def _start(engine, args: dict) -> str:
    text = str(args.get("task") or "").strip()
    if not text:
        return outcome.failed(_NAME, "task is missing: give the whole request in the user's words")
    try:
        task = engine.start(text, agent=args.get("agent") or "general", minutes=args.get("minutes"),
                            deliver=args.get("deliver") or "voice", not_before=_start_time(args.get("at")),
                            files=[args["file_path"]] if args.get("file_path") else None,
                            phone=bool(args.get("notify_phone") or phone_notify.current()))
    except (ValueError, OSError) as error:
        return outcome.failed(_NAME, str(error))
    phone_notify.hand_over()
    begins = f"{datetime.fromtimestamp(task['not_before']):%Y-%m-%d %H:%M}" if task["status"] == "scheduled" else None
    return outcome.started(_NAME, task_id=task["id"], agent=task["agent"], minutes=task["budget"]["minutes"],
                           begins=begins)


def _list(engine) -> str:
    rows = [f"{t['id']} [{t['status']}] {t['agent']}: {t['title']}" for t in engine.list()]
    return outcome.done(_NAME, tasks=len(rows)) + ("\n" + outcome.untrusted("tasks", "\n".join(rows)) if rows else "")


def _status(task: dict) -> str:
    text = outcome.done(_NAME, task_id=task["id"], state=task["status"], title=task["title"],
                        minutes_used=round(task["used"]["seconds"] / 60, 1), minutes_allowed=task["budget"]["minutes"],
                        error=task.get("error") or None)
    plan = _plan(task)
    if plan:
        text += "\n" + outcome.untrusted("task-plan", plan)
    recent = "\n".join(event["text"] for event in task["events"][-6:])
    return f"{text}\n{outcome.untrusted('task-progress', recent)}"


def _result(task: dict) -> str:
    facts = {"task_id": task["id"], "report": task.get("report") or None}
    if task["status"] in ACTIVE:
        return outcome.done(_NAME, task_id=task["id"], state=task["status"], note="it has no result yet")
    result = outcome.untrusted("task-result", (task.get("result") or "")[:12_000])
    if task["status"] == "done":
        return f"{outcome.done(_NAME, **facts)}\n{result}"
    text = outcome.failed(_NAME, task.get("error") or f"the task was {task['status']}", **facts)
    return f"{text}\nThe parts below were completed.\n{result}" if task.get("result") else text


def background_tasks(parameters: dict, player=None) -> str:
    args = parameters or {}
    engine = desktop.ensure(player)
    action = str(args.get("action") or "list").strip().lower()
    if action == "start":
        return _start(engine, args)
    if action == "list":
        return _list(engine)
    if action == "agents":
        return outcome.done(_NAME) + "\n" + "\n".join(
            f"{a.name}: {a.description}" for a in engine.agents(reload=True).values() if a.mode != "verify")
    if action not in ("status", "result", "finish", "cancel", "steer"):
        return outcome.failed(_NAME, f"there is no action {action}")

    task = _pick(engine, str(args.get("task_id") or "").strip(), action in ("finish", "cancel", "steer"))
    if task is None:
        return outcome.failed(_NAME, "there is no such task")
    if action in ("status", "result"):
        text = _status(task) if action == "status" else _result(task)
        if player is not None and hasattr(player, "show_content"):
            player.show_content(f"BACKGROUND TASK: {action.upper()}", outcome.unwrap(text))
        return text
    if action == "steer":
        if engine.steer(task["id"], args.get("note")):
            return outcome.done(_NAME, task_id=task["id"], note_added=True)
        return outcome.failed(_NAME, "steer needs a note and a task that is still running")
    if not engine.cancel(task["id"], finish=action == "finish"):
        return outcome.failed(_NAME, "that task is not running")
    if action == "finish":
        return outcome.started(_NAME, task_id=task["id"], writing_up=True)
    return outcome.done(_NAME, task_id=task["id"], cancelled=True)


TOOL = {
    "name": "background_tasks",
    "description": (
        "Hands long work to an agent that carries on in the background while you keep talking: research, a report, "
        "a long list. For something the user is waiting for now, use web_search. "
        "start: give the whole request in task, in the user's words. agent is 'researcher' for finding things out "
        "from many web pages, 'team' for work with several parts or figures that must be right, 'analyst' for the "
        "user's own tables, else 'general'. Then tell the user in one sentence that it has begun; the result is "
        "announced by itself. "
        "status, result, finish (stop now and write up what there is), cancel and steer (pass on a note) are about "
        "one task: task_id, or the latest when it is empty. list shows all tasks, agents shows the agents."),
    "brief": "Long work in the background: start, list, status, result, finish, cancel, steer.",
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["start", "list", "status", "result", "finish", "cancel", "steer", "agents"]},
            "task": {"type": "STRING", "description": "start: the complete request"},
            "agent": {"type": "STRING", "description": "start: researcher, team, analyst or general"},
            "minutes": {"type": "INTEGER", "description": "start: only when the user names a time or wants it thorough"},
            "at": {"type": "STRING", "description": "start: when to begin, HH:MM or YYYY-MM-DD HH:MM"},
            "deliver": {"type": "STRING", "enum": ["voice", "panel", "silent"],
                        "description": "start: how to tell the user when it is done"},
            "notify_phone": {"type": "BOOLEAN",
                             "description": "start: true when the user wants the result on their phone too"},
            "file_path": {"type": "STRING", "description": "start: a file to work from"},
            "task_id": {"type": "STRING"},
            "note": {"type": "STRING", "description": "steer: what to pass on"},
        },
        "required": ["action"],
    },
    "handler": background_tasks,
}
