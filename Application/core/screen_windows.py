"""Windows and monitors: which exist, which is in front, and pictures of them.

Positions are in the units the mouse uses: pixels on Windows, points on a Mac.
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache

from core import permissions
_WINDOWS, _MAC = sys.platform == "win32", sys.platform == "darwin"


@lru_cache(maxsize=256)
def _program(pid: int, _started: float) -> str:
    import psutil
    return os.path.splitext(psutil.Process(pid).name())[0].lower()


def program_name(pid: int) -> str:
    """"notepad" for Notepad's process id, "" when it cannot be told."""
    try:
        import psutil
        # The start time tells apart two programs that were given the same id.
        return _program(pid, psutil.Process(pid).create_time())
    except Exception:
        return ""


def is_own_pid(pid: int) -> bool:
    from core.appidentity import _own_pids
    return bool(pid) and pid in _own_pids()


# ── Windows ──────────────────────────────────────────────────────────────────

def _user32():
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    return user32


def _pid_of(handle) -> int:
    import ctypes
    from ctypes import wintypes
    pid = wintypes.DWORD()
    _user32().GetWindowThreadProcessId(handle, ctypes.byref(pid))
    return int(pid.value)


def _window_text(handle) -> str:
    import ctypes
    text = ctypes.create_unicode_buffer(512)
    _user32().GetWindowTextW(handle, text, 512)
    return text.value


def _window_rect(handle) -> tuple[int, int, int, int]:
    import ctypes
    from ctypes import wintypes
    rect = wintypes.RECT()
    _user32().GetWindowRect(handle, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def open_menus(pid: int) -> list[int]:
    """Handles of the menus a program has open. Each is a window of its own."""
    import ctypes
    from ctypes import wintypes
    user32, found = _user32(), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle, _):
        if user32.IsWindowVisible(handle) and _pid_of(handle) == pid:
            name = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(handle, name, 64)
            if name.value == "#32768":
                found.append(int(handle))
        return True

    user32.EnumWindows(visit, 0)
    return found


# ── Mac ──────────────────────────────────────────────────────────────────────

def _mac_windows() -> list[dict]:
    """The ordinary windows on screen, front first."""
    import Quartz
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    rows = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
    windows = []
    for row in rows:
        if row.get("kCGWindowLayer", 1) != 0:
            continue
        box = row.get("kCGWindowBounds") or {}
        windows.append({"pid": int(row.get("kCGWindowOwnerPID", 0)), "app": str(row.get("kCGWindowOwnerName") or ""),
                        "title": str(row.get("kCGWindowName") or ""),
                        "rect": tuple(int(box.get(k, 0)) for k in ("X", "Y", "Width", "Height"))})
    return windows


# ── For every system ─────────────────────────────────────────────────────────

def front_window() -> dict:
    """{"handle", "pid", "title", "rect"} of the window with the keyboard, or {}."""
    if _WINDOWS:
        handle = _user32().GetForegroundWindow()
        if not handle:
            return {}
        return {"handle": int(handle), "pid": _pid_of(handle), "title": _window_text(handle),
                "rect": _window_rect(handle)}
    if _MAC:
        windows = _mac_windows()
        if windows:
            return {"handle": 0, **{k: windows[0][k] for k in ("pid", "title", "rect")}}
    return {}


def foreground_pid() -> int:
    try:
        return front_window().get("pid", 0)
    except Exception:
        return 0


def window_pid_at(x: int, y: int) -> int:
    """The program whose window is at this point, or 0."""
    try:
        if _WINDOWS:
            from ctypes import wintypes
            handle = _user32().WindowFromPoint(wintypes.POINT(int(x), int(y)))
            return _pid_of(handle) if handle else 0
        if _MAC:
            for window in _mac_windows():
                left, top, width, height = window["rect"]
                if left <= x < left + width and top <= y < top + height:
                    return window["pid"]
    except Exception:
        pass
    return 0


def all_windows() -> list[tuple[str, str]]:
    """(program, title) of every open window."""
    if _WINDOWS:
        from core.appidentity import _windows_top_level
        return [(program_name(pid), title) for _handle, pid, title in _windows_top_level()]
    if _MAC:
        return [(w["app"], w["title"]) for w in _mac_windows()]
    return []


# ── Monitors and pictures ────────────────────────────────────────────────────

def _grabber():
    import mss
    return getattr(mss, "MSS", mss.mss)()


def virtual_rect() -> dict:
    """The area all monitors cover together."""
    with _grabber() as grabber:
        return dict(grabber.monitors[0])


def monitor_rect(view=None) -> dict:
    """The monitor that ``view``'s window is on, or the main one."""
    with _grabber() as grabber:
        monitors = [dict(m) for m in grabber.monitors[1:]] or [dict(grabber.monitors[0])]
    if view is not None and getattr(view, "rect", None):
        left, top, width, height = view.rect
        x, y = left + width // 2, top + height // 2
        for monitor in monitors:
            if monitor["left"] <= x < monitor["left"] + monitor["width"] \
                    and monitor["top"] <= y < monitor["top"] + monitor["height"]:
                return monitor
    return monitors[0]


def capture(monitor: dict | None = None):
    """(picture, the area it shows, picture pixels for each mouse unit)."""
    from PIL import Image
    permissions.require(permissions.SCREEN)
    monitor = monitor or monitor_rect()
    area = {key: int(monitor[key]) for key in ("left", "top", "width", "height")}
    with _grabber() as grabber:
        shot = grabber.grab(area)
    return Image.frombytes("RGB", shot.size, shot.rgb), area, shot.size[0] / area["width"]


def picture_digest() -> str:
    """Changes when the screen visibly changes. "" when there is no picture."""
    import hashlib
    try:
        image, _area, _scale = capture(virtual_rect())
    except Exception:
        return ""
    # Few pixels and few shades, so a blinking cursor is not a change.
    small = image.convert("L").resize((48, 48)).point(lambda shade: shade & 0xF0)
    return hashlib.sha256(small.tobytes()).hexdigest()[:16]
