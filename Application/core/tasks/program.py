"""Runs a Python program an agent wrote, so that someone has seen it work before it is called done.

The user is not asked, so the program gets nothing that could do harm: a process and an empty
folder of its own, no environment, a short list of modules that only compute, and limits on
time, memory and output. core/tasks/program_child.py refuses files, network and other programs.

That is done inside Python, not by the operating system. It stops what a program does through
Python. It would not stop one that exploits a flaw in Python itself.
"""
from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path

from core.lifecycle import stop_process_tree, track

TIMEOUT_S = 10
START_S = 20                   # a busy or slow computer needs longer to start Python than to run the program
MAX_MEMORY = 400 * 1024 * 1024
_CHILD = Path(__file__).with_name("program_child.py")
_SHOWN = 4000
UNEXPECTED = "NOT the expected"     # what program_child.py prints
UNCHANGED = "gives exactly the same for each of these lines"
_GIVES = re.compile(r"^(?P<call>\S.*?)  (?:gives  (?P<value>.*?)(?P<how>, as expected|, NOT the expected .*)?|(?P<error>fails: .*))$",
                    re.M)


def _memory(process) -> int:
    import psutil
    try:
        parent = psutil.Process(process.pid)
        return sum(p.memory_info().rss for p in [parent, *parent.children(recursive=True)])
    except psutil.Error:
        return 0


def _sources(path: Path) -> dict[str, str]:
    """The program and the ones saved beside it, which it may import."""
    from core.tasks import data
    found = {}
    for file in sorted(path.parent.glob("*.py"))[:20]:
        try:
            found[file.stem] = data.read_text(file)
        except (OSError, ValueError):
            continue
    return found


def run(path: Path, code: str = "") -> dict:
    """{"status", "error", "output"}. Loads the program at ``path``, then runs ``code``, which can use
    everything defined in it. The status is "ok", "failed" when something raised an error, or
    "unavailable" when it cannot be run here, which is no fault of the program."""
    path = Path(path)
    return dict(_run(json.dumps(_sources(path), sort_keys=True), path.stem, code.strip()))


@lru_cache(maxsize=64)
def _run(sources: str, name: str, code: str) -> tuple:
    return tuple(_start({"sources": json.loads(sources), "name": name, "code": code}).items())


def _start(request: dict) -> dict:
    try:
        import psutil  # noqa: F401
    except ImportError:            # without it nothing would limit the memory
        return {"status": "unavailable", "error": "psutil is not installed", "output": ""}
    with tempfile.TemporaryDirectory(prefix="auron-program-", ignore_cleanup_errors=True) as folder:
        (Path(folder) / "request.json").write_text(json.dumps(request), encoding="utf-8")
        # Python on Windows cannot start without SYSTEMROOT.
        env = {k: v for k, v in os.environ.items() if k.upper() == "SYSTEMROOT"}
        try:
            # sys.executable is right in the packaged app too: its launcher runs a .py file like Python does.
            process = track(subprocess.Popen(
                [sys.executable, "-I", "-B", str(_CHILD), folder], cwd=folder, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
        except OSError as error:
            return {"status": "unavailable", "error": f"Python could not start: {error}", "output": ""}
        result, started, stopped = Path(folder) / "result.json", time.monotonic(), ""
        running = None
        while not stopped:
            try:
                process.wait(0.05)
                break
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                running = running or (now if result.exists() else None)
                if running and now - running > TIMEOUT_S:
                    stopped = f"it was still running after {TIMEOUT_S} seconds, so it was stopped"
                elif not running and now - started > START_S:
                    return _stop(process, "unavailable", "Python took too long to start")
                elif _memory(process) > MAX_MEMORY:
                    stopped = "it used too much memory, so it was stopped"
        if stopped:
            return _stop(process, "failed", stopped)
        try:
            return json.loads(result.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"status": "unavailable", "error": "it ended without an answer", "output": ""}


def _stop(process, status: str, why: str) -> dict:
    stop_process_tree(process)
    return {"status": status, "error": why, "output": ""}


def fault(path: Path) -> str:
    """Why the program cannot even be loaded, or "". Loading runs what stands outside its functions."""
    result = run(path)
    return f"{Path(path).name} stops with an error as soon as it is run: {result['error']}" \
        if result["status"] == "failed" else ""


def report(path: Path, code: str) -> str:
    """What an agent is told about a run."""
    result, name = run(path, code), Path(path).name
    output = result["output"].strip()
    if len(output) > _SHOWN:
        output = output[:_SHOWN] + "\n[cut]"
    if result["status"] == "unavailable":
        return f"{name} could not be run here: {result['error']}.\n{output}".strip()
    if result["error"] and result["error"] not in output:
        output = f"{output}\n{result['error']}".strip()
    return f"{name} was run.\n{output or 'It printed nothing. Pass code that calls it, to see what it gives.'}"


def outcomes(text: str) -> dict[str, tuple[str, bool | None]]:
    """What each line of a run gave, and whether that was expected; None when nothing was."""
    return {m["call"]: (m["value"] or m["error"], False if m["error"] or UNEXPECTED in (m["how"] or "") else
                        True if m["how"] else None) for m in _GIVES.finditer(text)}


def against(original: Path, path: Path, code: str) -> str:
    """What the user's own version of a program gives for the same lines.

    Seen live: a checker ran the corrected program, read the original, and rejected the
    correction for the mistake in the original. Others passed a correction that changed nothing."""
    new, old = (outcomes(run(p, code)["output"]) for p in (path, original))
    new = {call: value for call, (value, _) in new.items() if "(" in call}
    if not new or not old:
        return ""
    other = [f"{call}  gave  {old[call][0]}" for call, value in new.items() if call in old and old[call][0] != value]
    if not other:
        return (f"\nThe user's original {original.name} {UNCHANGED}. If the task asks for other results, the "
                f"mistake is still there.")
    return f"\nThe user's original {original.name}, before it was changed: " + "; ".join(other[:3])[:600]


def same_value(one: str, other: str) -> bool:
    """Whether two values written as in Python are equal: 18 and 18.00 are."""
    try:
        a, b = ast.literal_eval(one.strip()), ast.literal_eval(other.strip())
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return one.strip() == other.strip()
    numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (a, b))
    return math.isclose(a, b) if numbers else type(a) is type(b) and a == b
