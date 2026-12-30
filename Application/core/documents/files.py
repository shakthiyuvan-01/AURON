"""Where a finished document goes, and showing it to the user."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_WINDOWS_DEVICES = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))}


def file_name(title: str, fallback: str = "Document") -> str:
    """``title`` as a name every system accepts, without an extension."""
    name = re.sub(r"\s+", " ", _FORBIDDEN.sub(" ", str(title or ""))).strip(" .")[:80].rstrip(" .")
    if not name:
        return fallback
    return f"{name} file" if name.lower() in _WINDOWS_DEVICES else name


def free_path(path: Path) -> Path:
    """``path``, or the first "name (2)", "name (3)"... that is not taken."""
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    return candidate


def destination(title: str, suffix: str, requested: str = "") -> Path:
    """The file to write. Existing files are never replaced.

    ``requested`` may be a file, a folder, or empty for the Desktop. A relative
    path is taken from the Desktop.
    """
    from core.user_paths import desktop_dir

    raw = str(requested or "").strip().strip('"')
    target = desktop_dir()
    if raw:
        target = target / Path(os.path.expandvars(raw)).expanduser()
    if not raw or target.is_dir() or raw.endswith(("/", "\\")):
        target = target / f"{file_name(title)}{suffix}"
    elif target.suffix.lower() != suffix:
        target = target.with_name(target.name + suffix)
    target.parent.mkdir(parents=True, exist_ok=True)
    return free_path(target)


def show(path: Path) -> bool:
    """Open ``path`` in the program the user has for it."""
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            return False
    except OSError:
        return False
    return True


def log(player, message: str) -> None:
    write = getattr(player, "write_log", None)
    if callable(write):
        write(message)
