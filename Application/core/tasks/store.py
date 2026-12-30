"""Tasks on disk, so that a restart can carry on where the work stopped.

    <root>/<id>.json                the task
    <root>/<id>.turns.json          its conversation with the model
    <root>/<id>.<key>.turns.json    one more conversation, such as a team step's
    <root>/<id>/                    its files: inputs/, files/, notes.md
"""
from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path


def new_id() -> str:
    return f"t{time.strftime('%m%d')}{uuid.uuid4().hex[:6]}"


def write_json(path: Path, data) -> None:
    """Saves in one step: a crash leaves the old file or the new one, never half."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    scratch.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(scratch, path)
            return
        except PermissionError:             # a virus scanner has the old file open
            if attempt == 4:
                scratch.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))


def read_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _is_task(value) -> bool:
    return isinstance(value, dict) and all(key in value for key in ("id", "status", "task", "budget", "used"))


class TaskStore:
    """The tasks, in memory and on disk. Callers get copies, and change through mutate."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        saved = (read_json(path, None) for path in self.root.glob("t*.json") if path.name.count(".") == 1)
        self._tasks: dict[str, dict] = {task["id"]: task for task in saved if _is_task(task)}

    def workdir(self, tid: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", str(tid)):
            raise ValueError(f"{tid!r} is not a task id")
        return self.root / tid

    def _save(self, task: dict) -> None:
        write_json(self.root / f"{task['id']}.json", task)

    def create(self, task: dict) -> dict:
        with self._lock:
            self._tasks[task["id"]] = copy.deepcopy(task)
            self._save(task)
        return copy.deepcopy(task)

    def get(self, tid: str) -> dict | None:
        with self._lock:
            return copy.deepcopy(self._tasks.get(tid))

    def all(self) -> list[dict]:
        """Every task, newest first."""
        with self._lock:
            return sorted(copy.deepcopy(list(self._tasks.values())), key=lambda t: t.get("created", 0), reverse=True)

    def mutate(self, tid: str, change) -> dict | None:
        """Runs ``change(task)`` on the task itself and saves it."""
        with self._lock:
            task = self._tasks.get(tid)
            if task is None:
                return None
            change(task)
            self._save(task)
            return copy.deepcopy(task)

    def update(self, tid: str, **fields) -> dict | None:
        return self.mutate(tid, lambda task: task.update(fields))

    def _turns_path(self, tid: str, key: str) -> Path:
        name = re.sub(r"[^A-Za-z0-9_-]", "_", key)
        return self.root / (f"{tid}.{name}.turns.json" if name else f"{tid}.turns.json")

    def load_turns(self, tid: str, key: str = "") -> list:
        turns = read_json(self._turns_path(tid, key), [])
        return turns if isinstance(turns, list) else []

    def save_turns(self, tid: str, turns: list, key: str = "") -> None:
        write_json(self._turns_path(tid, key), turns)
