"""Writes a Python script for a request and runs it.

Callers ask the user on the screen first (core/confirm.py). The script runs in its
own process and folder, without AURON's keys in its environment, and is stopped
after a time limit.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

TIMEOUT_S = 120
_MAX_OUTPUT = 2000
_FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S | re.I)

_SYSTEM = (
    "You write one complete Python 3 script for the user's request. Reply with the code only. "
    "Use the standard library unless a package is essential. Print a short result at the end. "
    "Do not delete or overwrite the user's files, ask for input, or install anything."
)


def find_python() -> str | None:
    """A Python to run scripts with. The packaged app is not one itself."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    return next(filter(None, map(shutil.which, ("python", "python3", "py"))), None)


def write_script(description: str) -> str:
    """The code for ``description``. Raises SyntaxError when it is not valid Python."""
    from core.providers import AI

    prompt = f"The computer runs {sys.platform}, home folder {Path.home()}.\n\nRequest:\n{description}"
    reply = AI.generate(prompt, system=_SYSTEM, max_tokens=4000, temperature=0.2) or ""
    match = _FENCE.search(reply)
    code = (match[1] if match else reply).strip()
    compile(code, "<generated>", "exec")
    return code


def run_script(code: str) -> tuple[bool, str]:
    """Runs ``code``; returns whether it worked and what it printed."""
    from core.secret_store import environment_without_secrets

    python = find_python()
    if python is None:
        return False, "Python is not installed on this computer. Get it from python.org and try again."
    with tempfile.TemporaryDirectory(prefix="auron-script-", ignore_cleanup_errors=True) as folder:
        script = Path(folder) / "script.py"
        script.write_text(code, encoding="utf-8")
        try:
            done = subprocess.run(
                [python, str(script)], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                errors="replace", stdin=subprocess.DEVNULL, timeout=TIMEOUT_S,
                env=environment_without_secrets(PYTHONIOENCODING="utf-8"),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
        except subprocess.TimeoutExpired:
            return False, f"It was still running after {TIMEOUT_S} seconds, so I stopped it."
        except OSError as error:
            return False, f"Python could not start: {error}"
    output = (done.stdout if done.returncode == 0 else done.stderr or done.stdout).strip()
    return done.returncode == 0, output[-_MAX_OUTPUT:]


def run_generated_code(description: str, speak: Callable | None = None) -> str:
    if speak:
        speak("Writing the code for that now.")
    try:
        code = write_script(description)
    except SyntaxError:
        return "The AI's code was not valid Python, so I didn't run it. Please try again."
    except Exception as error:
        return f"I couldn't get the code written: {error}"
    if not code:
        return "The AI sent back no code, so nothing was run."
    worked, output = run_script(code)
    if not worked:
        return f"The code failed. {output}"
    return output or "The code ran and printed nothing."
