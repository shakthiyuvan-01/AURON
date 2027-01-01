"""core/tasks/plan.py — a team's plan, and the checks a finished step must pass.

A plan comes from a model, so it is treated as a proposal: `parse_plan` accepts
it only when every step names a real agent, dependencies exist and do not go in
circles, and every check is one the code below can run. What is wrong comes back
as sentences the planner can act on.

    {"steps": [{"id": "totals", "agent": "analyst", "title": "...",
                "instructions": "...", "expected": "...", "depends_on": [],
                "checks": [{"kind": "file_contains", "path": "report.md", "text": "Total"}]}]}
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from core.tasks import data, program

MAX_STEPS = 6
MAX_CHECKS = 6
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")

# kind: (needs a path, needs a value, how the planner is told about it)
CHECKS = {
    "file_exists": (True, False, "the file was written and is not empty"),
    "file_contains": (True, True, "the file contains this text"),
    "min_words": (True, True, "the file has at least this many words"),
    "min_rows": (True, True, "the CSV file has at least this many rows"),
    "has_columns": (True, True, "the CSV file has these columns, separated by commas"),
    "valid_json": (True, False, "the file is valid JSON"),
    "result_contains": (False, True, "the agent's written answer contains this text"),
}


def flatten(text: str) -> str:
    """Text for comparing: case, spacing and thousands separators do not matter."""
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", str(text or ""))
    return " ".join(text.casefold().split())


def figures(text: str) -> set[str]:
    """The figures in `text` that a reader would rely on: decimals, or two digits
    and more. Single digits are mostly list numbers and counts of words."""
    found = re.findall(r"\d+(?:\.\d+)?", flatten(text))
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in found if len(n) > 1}


_SAVE = r"\b(?:save|write|store|export|overwrite|replace|update|put)\w*\b"
_AT_MOST = (r"\b(?:at most|no more than|not more than|up to|under|below|within|less than|fewer than|"
            r"max(?:imum)?(?: of)?|limit(?: of)?)\s+(?:\w+\s+)?")


def asked_to_save(name: str, text: str) -> bool:
    """Whether the task wants a file of this name written, as in "save the corrected module as x.py"."""
    # A sentence ends at a full stop with a space after it: "x.py" has one too.
    name = rf"[\"'`]?{re.escape(name)}(?![\w-])"
    return re.search(rf"{_SAVE}(?:(?!\.\s)[^\n])*?\b(?:as|to|in|into)\s+{name}|{_SAVE}\s+{name}", text or "", re.I) is not None


def _is_guess(check: dict, step: dict, known: str) -> bool:
    """Whether a check asks for something the planner cannot know will be there.

    A plan is made before the work, yet models like to fill in the answer they
    expect. Correct work would then fail for not matching a guess. So the text
    must be in the task or in what the agent was told to write, and any figure
    in it must come from the task (or from finished steps), not from the plan.
    In the same way a file must have been asked for by name, and a least number of
    words or rows must be in the task: "at most 120 words" asks for no such thing."""
    told = flatten(" ".join((known, step["instructions"], step["expected"])))
    if "path" in check and flatten(check["path"].rsplit("/", 1)[-1]) not in told:
        return True
    if check["kind"].startswith("min_"):
        number = rf"(?<![\d.]){int(check['text'])}(?![\d]|\.\d)"
        return not re.search(number, re.sub(_AT_MOST + number, " ", flatten(known)))
    if not check["kind"].endswith("_contains"):
        return False
    text = flatten(check["text"]).lstrip("#* ")
    return text not in told or not set(re.findall(r"\d+", text)) <= set(re.findall(r"\d+", flatten(known)))


def _check(raw, where: str, problems: list[str]) -> dict | None:
    """One check as code will run it, or None. A check that could never be run, or never
    pass, is left out without rejecting the plan: the checker agent judges every step anyway."""
    if not isinstance(raw, dict) or raw.get("kind") not in CHECKS:
        return None
    needs_path, needs_value, _ = CHECKS[raw["kind"]]
    out = {"kind": raw["kind"]}
    if needs_path:
        path = str(raw.get("path") or "").strip().replace("\\", "/").removeprefix("files/")
        if not path or path.startswith(("/", "~")) or ".." in path.split("/") or ":" in path:
            problems.append(f"{where}: check {raw['kind']} needs a path, as a plain file name")
            return None
        out["path"] = path
        if path.startswith("inputs/"):
            return None               # the user's own file: no step can write it, so there is nothing to check
        if raw["kind"] in ("min_rows", "has_columns") and path.lower().endswith((".json", ".md", ".txt", ".py")):
            return None               # not a table
    if needs_value:
        value = raw.get("text", raw.get("value"))
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        value = str(value if value is not None else "").strip()
        if not value or (raw["kind"].startswith("min_") and not value.isdigit()):
            problems.append(f"{where}: check {raw['kind']} needs a "
                            + ("whole number" if raw["kind"].startswith("min_") else "text") + " in \"text\"")
            return None
        out["text"] = value[:300]
    return out


def _unused(sid: str, taken) -> str:
    return next(name for n in range(2, 1000) if (name := f"{sid[:20]}-{n}") not in taken)


def parse_plan(raw, agents, finished=(), used_ids=(), known="", given=()) -> tuple[list[dict], list[str]]:
    """(steps, problems). `finished` are ids a step may depend on; `used_ids` may
    not be given to a new step: one that repeats the id of an abandoned step is
    renamed, along with what depends on it. Steps are usable only when problems is empty.
    `known` is the task's own text: checks that guess beyond it are dropped,
    and the checker agent judges that part instead. `given` are the names of the user's
    own files. A step that reads one does not have to save it, unless the task says so."""
    own = {name for name in given if not asked_to_save(name, known)}
    problems: list[str] = []
    items = raw.get("steps") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        return [], ["the reply must be a JSON object with a non-empty \"steps\" list"]
    if len(items) > MAX_STEPS:
        problems.append(f"use at most {MAX_STEPS} steps")
    steps: list[dict] = []
    ids: set[str] = set()
    renamed: dict[str, str] = {}
    for n, item in enumerate(items[:MAX_STEPS], 1):
        if not isinstance(item, dict):
            problems.append(f"step {n} is not an object")
            continue
        sid = str(item.get("id") or f"s{n}").strip().lower()
        where = f"step {sid}"
        if not _ID_RE.match(sid):
            problems.append(f"step {n}: id must be short, lowercase letters, digits, - or _")
        if sid in used_ids and sid not in finished and sid not in renamed:
            renamed[sid] = _unused(sid, {*used_ids, *ids})
            sid = renamed[sid]
        elif sid in ids or sid in used_ids:
            problems.append(f"{where}: that id is already used; pick another")
        ids.add(sid)
        agent = str(item.get("agent") or "").strip().lower()
        if agent not in agents:
            problems.append(f"{where}: there is no agent {agent!r}; choose from {', '.join(agents)}")
        instructions = str(item.get("instructions") or "").strip()
        if not instructions:
            problems.append(f"{where}: instructions are empty")
        depends = item.get("depends_on") or []
        if not isinstance(depends, list):
            depends = [depends]
        checks = [c for c in (_check(c, where, problems) for c in (item.get("checks") or [])[:MAX_CHECKS]) if c]
        steps.append({"id": sid, "agent": agent,
                      "title": " ".join(str(item.get("title") or instructions).split())[:100],
                      "instructions": instructions[:4000],
                      "expected": str(item.get("expected") or "").strip()[:600],
                      "depends_on": [str(d).strip().lower() for d in depends], "checks": checks,
                      "status": "pending", "attempt": 1, "result": "", "files": [], "feedback": [],
                      "verdict": {}})
        steps[-1]["checks"] = [c for c in checks if c.get("path") not in own and not _is_guess(c, steps[-1], known)]
    known = ids | set(finished)
    for step in steps:
        step["depends_on"] = [renamed.get(dep, dep) for dep in step["depends_on"]]
        for dep in step["depends_on"]:
            if dep not in known:
                problems.append(f"step {step['id']}: depends on {dep!r}, which does not exist")
    if not problems and _has_cycle(steps):
        problems.append("the steps depend on each other in a circle")
    return steps, problems


def _has_cycle(steps: list[dict]) -> bool:
    waiting = {s["id"]: set(s["depends_on"]) for s in steps}
    while waiting:
        free = [sid for sid, deps in waiting.items() if not deps & waiting.keys()]
        if not free:
            return True
        for sid in free:
            del waiting[sid]
    return False


def describe_check(check: dict) -> str:
    value = f" {check['text']!r}" if check.get("text") else ""
    return f"{check.get('path') or 'answer'}: {check['kind']}{value}"


def failed_checks(step: dict, workdir: Path) -> list[str]:
    """Run a step's checks. Each problem is a sentence for the agent that must fix it."""
    out = []
    for path in step.get("files") or []:
        if not (Path(workdir) / path).is_file():
            out.append(f"{path} was written but is no longer there")
        elif fault := data.syntax_fault(Path(workdir) / path):
            out.append(f"{fault}. Save it again, corrected.")
        elif path.lower().endswith(".py") and (fault := program.fault(Path(workdir) / path)):
            out.append(f"{fault}. Correct it and save it again.")
    for check in step.get("checks") or []:
        try:
            problem = _run_check(check, step, Path(workdir))
        except (OSError, ValueError) as e:
            problem = str(e)
        if problem:
            out.append(f"Check failed ({describe_check(check)}): {problem}")
    return out


def _run_check(check: dict, step: dict, workdir: Path) -> str:
    kind, value = check["kind"], check.get("text", "")
    if kind == "result_contains":
        return "" if flatten(value) in flatten(step.get("result")) else "the answer does not contain it"
    path = workdir / "files" / check["path"]
    if not path.is_file():
        return f"files/{check['path']} does not exist; save it with write_file"
    if path.stat().st_size == 0:
        return "the file is empty"
    if kind == "file_exists":
        return ""
    if kind == "has_columns":
        columns = {c.lower() for c in data.read_table(path)[0]}
        missing = [c.strip() for c in value.split(",") if c.strip() and c.strip().lower() not in columns]
        return f"missing columns: {', '.join(missing)}" if missing else ""
    if kind == "min_rows":
        rows = len(data.read_table(path)[1])
        return "" if rows >= int(value) else f"it has {rows} rows"
    text = data.read_text(path)
    if kind == "file_contains":
        return "" if flatten(value) in flatten(text) else "the file does not contain it"
    if kind == "min_words":
        words = len(text.split())
        return "" if words >= int(value) else f"it has {words} words"
    if kind == "valid_json":
        try:
            json.loads(text)
        except json.JSONDecodeError as e:
            return f"not valid JSON: {e}"
        return ""
    raise ValueError(f"unknown check {kind!r}")
