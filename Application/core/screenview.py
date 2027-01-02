"""What is on the screen, as data: the front window and its named controls.

``look()`` is the way in. It never raises; when a window cannot be read the view
says why. The controls come from core/screen_controls.py, windows and pictures
from core/screen_windows.py.
"""
from __future__ import annotations

import hashlib
import sys
import threading
import time
from dataclasses import dataclass, field

from core import permissions
from core.screen_controls import missing_packages, read_mac, read_windows  # noqa: F401
from core.screen_windows import (  # noqa: F401
    all_windows, capture, foreground_pid, front_window, is_own_pid, monitor_rect, open_menus,
    picture_digest as _digest_pixels, program_name, virtual_rect, window_pid_at,
)

ROLE_BUTTON, ROLE_EDIT, ROLE_TEXT = "button", "edit", "text"
_USABLE = {"button", "checkbox", "combobox", "edit", "link", "listitem", "menuitem", "radio", "slider", "spinner",
           "tab", "treeitem", "document"}
_SLOW_FOR_S = 60.0

_slow: dict[int, float] = {}                # window handle or pid: when to try it again


def forget_slow_windows() -> None:
    """Try again the windows that took too long to read."""
    _slow.clear()


@dataclass
class Element:
    """One control. Its number is only good for the view it came from."""

    eid: int
    role: str
    name: str = ""
    value: str = ""
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0
    enabled: bool = True
    secret: bool = False                    # a password field; its value is never read

    @property
    def center(self) -> tuple[int, int]:
        return self.left + self.width // 2, self.top + self.height // 2

    def covers(self, x: int, y: int) -> bool:
        return self.left <= x < self.left + self.width and self.top <= y < self.top + self.height


@dataclass
class View:
    app: str = ""
    title: str = ""
    pid: int = 0
    rect: tuple[int, int, int, int] | None = None
    elements: list[Element] = field(default_factory=list)
    source: str = "none"                    # "controls", "self" (AURON's own window) or "none"
    reason: str = ""                        # why nothing could be read
    windows: list[tuple[str, str]] = field(default_factory=list)

    @property
    def degraded(self) -> bool:
        return bool(self.reason)

    def _hash(self, *extra: str) -> str:
        rows = [(e.role, e.name, *(getattr(e, key) for key in extra)) for e in self.elements]
        return hashlib.sha256(repr((self.app, self.title, rows)).encode("utf-8", "replace")).hexdigest()[:16]

    @property
    def digest(self) -> str:
        """Changes with anything on view, also a value or a position."""
        return self._hash("value", "left", "top", "enabled")

    @property
    def stable_digest(self) -> str:
        """Changes when there are other controls, not when a value or position does."""
        return self._hash()

    def first(self, text: str, roles=()) -> Element | None:
        """The control that fits ``text`` best: the same name, then one that starts
        with it, then one that contains it. Usable controls win over plain text."""
        wanted = _plain(text)
        if not wanted:
            return None
        best, best_rank = None, None
        for element in self.elements:
            if roles and element.role not in roles:
                continue
            name = _plain(element.name) or _plain(element.value)
            if name == wanted:
                fit = 0
            elif name.startswith(wanted):
                fit = 1
            elif len(wanted) >= 3 and wanted in name:
                fit = 2
            else:
                continue
            rank = (not element.enabled, fit, element.role not in _USABLE, len(name))
            if best_rank is None or rank < best_rank:
                best, best_rank = element, rank
        return best


def _plain(text: str) -> str:
    return " ".join(str(text or "").replace("&", "").casefold().split())


def _elements(rows: list[dict]) -> list[Element]:
    """The rows worth showing, top to bottom, numbered from 1."""
    kept = [r for r in rows if r["rect"][2] > 0 and r["rect"][3] > 0
            and (r["name"].strip() or r["value"].strip() or r["role"] in ("edit", "combobox"))
            and r["role"] not in ("other", "window")]
    usable = [(r["name"], Element(0, r["role"], "", "", *r["rect"])) for r in kept if r["role"] in _USABLE]
    elements = []
    for row in kept:
        if row["role"] == ROLE_TEXT:
            # The caption inside a button is the button's name once more.
            x, y = Element(0, "", "", "", *row["rect"]).center
            if any(name == row["name"] and box.covers(x, y) for name, box in usable):
                continue
        elements.append(Element(len(elements) + 1, row["role"], row["name"].strip(), row["value"], *row["rect"],
                                enabled=row["enabled"], secret=row["secret"]))
    return elements


def _read_in_time(read, seconds: float) -> list[dict]:
    """``read()``, or TimeoutError. A program that hangs would block the call for good,
    so it runs on a thread that is left behind."""
    box: dict = {}

    def work() -> None:
        try:
            box["rows"] = read()
        except BaseException as error:
            box["error"] = error

    thread = threading.Thread(target=work, name="auron-screen-reader", daemon=True)
    thread.start()
    thread.join(seconds)
    if "error" in box:
        raise box["error"]
    if "rows" not in box:
        raise TimeoutError
    return box["rows"]


def look(*, budget_s: float = 2.0) -> View:
    """The front window and its controls, read for at most about ``budget_s`` seconds."""
    view = View()
    view.reason = permissions.off_message(permissions.SCREEN)
    if view.reason:
        return view
    try:
        view.windows = all_windows()
        front = front_window()
    except Exception as error:
        view.reason = f"the open windows could not be listed ({error})"
        return view
    if not front:
        view.reason = "no window is in front" if sys.platform in ("win32", "darwin") else \
            "reading controls works on Windows and macOS only"
        return view
    view.pid, view.title, view.rect = front["pid"], front["title"], front["rect"]
    view.app = program_name(view.pid)
    if is_own_pid(view.pid):
        view.source, view.reason = "self", "AURON's own window is in front"
        return view

    key = front["handle"] or view.pid
    if time.monotonic() < _slow.get(key, 0):
        view.reason = "this program is too slow to read its controls"
        return view
    if sys.platform == "win32":
        def read():
            return read_windows([front["handle"], *open_menus(view.pid)])
    else:
        def read():
            return read_mac(view.pid, budget_s * 0.9)
    try:
        view.elements, view.source = _elements(_read_in_time(read, budget_s)), "controls"
    except TimeoutError:
        _slow[key] = time.monotonic() + _SLOW_FOR_S
        view.reason = f"the window could not be read within {budget_s:g} seconds"
    except Exception as error:
        view.reason = f"the window could not be read: {error}"
    return view
