"""
core/appidentity.py: find running apps by the name a person says.

    running("vs code")   -> [AppWindow(name="Code.exe", label="Visual Studio Code", ...)]
    focus(window)        -> True if it came to the front
    request_close(win)   -> (closed?, note), closing the way the X button does

Names are compared after folding case, accents, spaces and punctuation, so
"VS Code", "vscode" and "Code" all reach Visual Studio Code. AURON's own
processes are never returned unless include_self=True.
"""
from __future__ import annotations

import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass

# Spoken names that differ from the program's file name.
ALIASES = {
    "vscode": "code", "visualstudiocode": "code", "word": "winword", "powerpoint": "powerpnt",
    "excel": "excel", "chrome": "chrome", "googlechrome": "chrome", "edge": "msedge",
    "microsoftedge": "msedge", "fileexplorer": "explorer", "explorer": "explorer",
    "teams": "ms-teams", "whatsapp": "whatsapp", "calculator": "calculatorapp",
    "notepad": "notepad", "terminal": "windowsterminal", "cmd": "cmd",
}


@dataclass(frozen=True)
class AppWindow:
    name: str          # executable, e.g. "Code.exe"
    label: str         # what to call it, e.g. the window title's app part
    pid: int
    handle: int = 0    # Windows window handle (0 when unknown)


def fold(text: str) -> str:
    """Lowercase, without accents, spaces or punctuation."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _own_pids() -> set[int]:
    pids = {os.getpid()}
    try:
        import psutil
        me = psutil.Process()
        pids |= {p.pid for p in me.children(recursive=True)}
        parent = me.parent()
        if parent is not None and fold(parent.name()).startswith(("python", "auron")):
            pids.add(parent.pid)
    except Exception:
        pass
    return pids


def _matches(spoken: str, exe: str, title: str) -> bool:
    want = ALIASES.get(spoken, spoken)
    stem = fold(os.path.splitext(exe)[0])
    if not want:
        return False
    if stem == want or (len(want) >= 3 and stem.startswith(want)) or (len(stem) >= 4 and want.startswith(stem)):
        return True
    # A title ends with the app's own name: "Report - Notepad". The rest of it is
    # the document, so a page about Spotify is not Spotify.
    app = fold(re.split(r" [-–—|] ", title)[-1])
    return len(spoken) >= 4 and spoken in app


# ── Windows ──────────────────────────────────────────────────────────────────

def _windows_top_level() -> list[tuple[int, int, str]]:
    """(hwnd, pid, title) of every visible, titled top-level window."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found: list[tuple[int, int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):   # 4 = GW_OWNER
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append((int(hwnd), int(pid.value), buf.value))
        return True

    user32.EnumWindows(visit, 0)
    return found


def _process_name(pid: int) -> str:
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:
        return ""


def _label(exe: str, title: str) -> str:
    # "Document1 - Word" -> "Word"; otherwise the program name.
    if " - " in title:
        return title.rsplit(" - ", 1)[-1].strip() or exe
    return os.path.splitext(exe)[0] or title


def running(name: str, include_self: bool = False) -> list[AppWindow]:
    """Running apps whose program or window title matches the spoken `name`."""
    spoken = fold(name)
    if not spoken:
        return []
    skip = set() if include_self else _own_pids()
    hits: list[AppWindow] = []
    if sys.platform == "win32":
        for hwnd, pid, title in _windows_top_level():
            if pid in skip:
                continue
            exe = _process_name(pid)
            if exe and _matches(spoken, exe, title):
                hits.append(AppWindow(exe, _label(exe, title), pid, hwnd))
        return hits
    if sys.platform == "darwin":
        from core import mac_support
        for app in mac_support.open_apps():
            if app["pid"] not in skip and (_matches(spoken, app["title"], "") or _matches(spoken, app["name"], "")):
                hits.append(AppWindow(app["name"], app["title"], app["pid"]))
        return hits
    try:
        import psutil
        for proc in psutil.process_iter(["pid", "name"]):
            exe = proc.info.get("name") or ""
            if proc.info["pid"] not in skip and _matches(spoken, exe, ""):
                hits.append(AppWindow(exe, os.path.splitext(exe)[0], proc.info["pid"]))
    except Exception:
        pass
    return hits


def focus(window: AppWindow) -> bool:
    """Bring the app to the front. True if it is now the foreground window."""
    if sys.platform == "win32" and window.handle:
        import ctypes
        user32 = ctypes.windll.user32
        if user32.IsIconic(window.handle):
            user32.ShowWindow(window.handle, 9)            # SW_RESTORE
        # Windows only lets the foreground app hand focus over; a synthetic
        # Alt key press makes AURON count as the last input source.
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(window.handle)
        time.sleep(0.05)
        return int(user32.GetForegroundWindow()) == window.handle
    if sys.platform == "darwin":
        from core import mac_support
        front = "tell application \"System Events\" to set frontmost of (first process whose unix id is {}) to true"
        return mac_support.osascript(front.format(int(window.pid))) is not None
    return False


def request_close(window: AppWindow, wait: float = 3.0) -> tuple[bool, str]:
    """Ask the app to close like its X button (unsaved work can still prompt)."""
    if sys.platform == "win32" and window.handle:
        import ctypes
        ctypes.windll.user32.PostMessageW(window.handle, 0x0010, 0, 0)   # WM_CLOSE
    elif sys.platform == "darwin":
        from core import mac_support
        # The same request as Command+Q. False means macOS did not pass it on.
        if mac_support.quit_app(window.pid) is False:
            return False, "macOS did not pass the quit request on to it"
    else:
        try:
            import psutil
            psutil.Process(window.pid).terminate()
        except Exception as exc:
            return False, str(exc)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not _alive(window):
            return True, ""
        time.sleep(0.15)
    return False, f"{window.label} is still open; it may be asking to save your work."


def _alive(window: AppWindow) -> bool:
    if sys.platform == "win32" and window.handle:
        import ctypes
        return bool(ctypes.windll.user32.IsWindow(window.handle))
    try:
        import psutil
        return psutil.pid_exists(window.pid)
    except Exception:
        return False
