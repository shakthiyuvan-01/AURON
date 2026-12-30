"""The to-do list: add, list, finish, change and delete tasks."""
from __future__ import annotations

from datetime import date

from core.data.database import get_db

_PRIORITY = {1: "important", 2: "urgent"}


def _line(task: dict) -> str:
    details = [_PRIORITY.get(task["priority"], "")]
    if task["due_date"]:
        late = task["status"] != "done" and task["due_date"] < date.today().isoformat()
        details.append(f"{'was due' if late else 'due'} {task['due_date']}")
    if task["status"] == "done":
        details.append("done")
    details = [d for d in details if d]
    return f"{task['id']}. {task['title']}" + (f" ({', '.join(details)})" if details else "")


def _fields(args: dict) -> dict:
    """The task fields that were given. Raises ValueError for one that can't be used."""
    fields = {name: str(args[name]).strip() for name in ("title", "notes", "status") if args.get(name)}
    if args.get("due_date"):
        try:
            fields["due_date"] = date.fromisoformat(str(args["due_date"]).strip()[:10]).isoformat()
        except ValueError:
            raise ValueError("Give the due date as year-month-day, such as 2027-01-31.") from None
    if args.get("priority") is not None:
        try:
            fields["priority"] = min(max(int(args["priority"]), 0), 2)
        except (TypeError, ValueError):
            raise ValueError("The priority is 0 for normal, 1 for important or 2 for urgent.") from None
    return fields


def _find(db, args: dict) -> dict:
    """The task meant by its number or by words from its title. ValueError if that isn't one task."""
    if args.get("task_id") is not None:
        try:
            task = db.get_task(int(args["task_id"]))
        except (TypeError, ValueError):
            task = None
        if task is None:
            raise ValueError(f"There is no task {args['task_id']}.")
        return task
    wanted = str(args.get("title") or "").strip().lower()
    if not wanted:
        raise ValueError("Which task? Give its number or title.")
    tasks = db.list_tasks(status="open")
    found = [t for t in tasks if t["title"].lower() == wanted] or [t for t in tasks if wanted in t["title"].lower()]
    if not found:
        raise ValueError(f"No open task matches '{args['title']}'.")
    if len(found) > 1:
        raise ValueError("Several tasks match. Which number?\n" + "\n".join(map(_line, found)))
    return found[0]


def task_manager(parameters: dict | None = None, **_) -> str:
    args = parameters or {}
    action = str(args.get("action") or "list").strip().lower()
    db = get_db()
    try:
        if action == "add":
            fields = _fields(args)
            if not fields.get("title"):
                return "What is the task?"
            fields.pop("status", None)
            return f"Added: {_line(db.add_task(**fields))}"
        if action in ("done", "complete"):
            return f"Done: {db.complete_task(_find(db, args)['id'])['title']}"
        if action == "update":
            task = _find(db, args)
            changes = _fields(args)
            if args.get("task_id") is None:
                changes.pop("title", None)          # it was only used to find the task
            if not changes:
                return "What should change?"
            return f"Updated: {_line(db.update_task(task['id'], **changes))}"
        if action == "delete":
            task = _find(db, args)
            db.delete_task(task["id"])
            return f"Deleted: {task['title']}"
        if action == "list":
            status = str(args.get("status") or "open").strip().lower()
            fields = _fields({"due_date": args.get("due_date")})
            tasks = db.list_tasks(fields.get("due_date"), None if status == "all" else status)
            return "\n".join(map(_line, tasks)) or "No tasks there."
    except ValueError as problem:
        return str(problem)
    return "I can list, add, finish, update or delete tasks."
