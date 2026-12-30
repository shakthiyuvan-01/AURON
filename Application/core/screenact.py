"""Clicks, keys and scrolling, on a control from core/screenview.py or at a point.

Every action asks core/mouse_control.py first whether the user allows it, and none
of them acts on AURON's own window or types into a password field.
"""
from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass

from core import mouse_control
from core.screenview import Element

try:
    import pyautogui
    _HAS_PYAUTOGUI = True
except Exception:           # no display, or the package is missing
    _HAS_PYAUTOGUI = False

_KEY_NAMES = {
    "control": "ctrl", "return": "enter", "escape": "esc", "del": "delete", "ins": "insert", "windows": "win",
    "super": "win", "meta": "win", "cmd": "command", "option": "alt", "opt": "alt", "spacebar": "space",
    "pgup": "pageup", "pgdn": "pagedown", "pgdown": "pagedown", "plus": "+", "minus": "-", "arrowup": "up",
    "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "uparrow": "up", "downarrow": "down",
    "leftarrow": "left", "rightarrow": "right", "bksp": "backspace", "caps": "capslock", "printscreen": "prtsc",
}
_MAC_KEYS = {"ctrl": "command", "win": "command", "alt": "option"}
_OTHER_KEYS = {"command": "ctrl"}
_MODIFIERS = {"ctrl", "shift", "alt", "win", "command", "option", "fn"}
# Longer text is pasted: that is instant, and no layout or editor can change it.
_TYPE_UP_TO = 60


@dataclass(frozen=True)
class Point:
    """A place on the screen, for when there is no control to name."""

    x: int
    y: int
    origin: str = ""
    label: str = ""


@dataclass(frozen=True)
class Act:
    """How one action went. It counts as true when it was carried out."""

    ok: bool
    detail: str = ""
    error: str = ""

    def __bool__(self) -> bool:
        return self.ok

    def __str__(self) -> str:
        return self.detail if self.ok else f"FAILED: {self.error}"


class _Refused(Exception):
    """The action was not carried out; the message says why."""


def available() -> tuple[bool, str]:
    """(may AURON act now, why not)."""
    from core.platform_support import input_problem
    problem = input_problem()
    if not problem and not _HAS_PYAUTOGUI:
        problem = "the pyautogui package is missing"
    problem = problem or mouse_control.refusal()
    return not problem, problem


def _act(work) -> Act:
    """Runs one action after the checks that go for all of them."""
    allowed, why = available()
    if not allowed:
        return Act(False, error=why)
    try:
        return Act(True, work())
    except _Refused as refused:
        return Act(False, error=str(refused))
    except Exception as error:
        if type(error).__name__ == "FailSafeException":
            mouse_control.set_enabled(False)
            return Act(False, error="the mouse was pushed into a corner, so computer control is off now")
        return Act(False, error=str(error) or type(error).__name__)


# ── Where ────────────────────────────────────────────────────────────────────

def _name(target) -> str:
    if isinstance(target, Point):
        return target.label or f"({target.x}, {target.y})"
    return repr(target.name or target.value or target.role)


def _place(target, expect_process: str = "") -> tuple[int, int]:
    """The point to click for ``target``, once it is safe to click there."""
    from core import screenview
    if isinstance(target, Element):
        if not target.enabled:
            raise _Refused(f"{_name(target)} is greyed out")
        x, y = target.center
    else:
        x, y = int(target.x), int(target.y)
    if mouse_control.clamp(x, y) != (x, y):
        raise _Refused(f"{_name(target)} is outside the screen")
    pid = screenview.window_pid_at(x, y)
    if screenview.is_own_pid(pid):
        raise _Refused("AURON's own window is there. Bring the other program to the front first")
    if expect_process and pid:
        there = screenview.program_name(pid)
        if there and there != expect_process.lower():
            raise _Refused(f"{there} is in front of {expect_process} at that place")
    return x, y


def _check_keyboard() -> None:
    from core import screenview
    if screenview.is_own_pid(screenview.foreground_pid()):
        raise _Refused("AURON's own window has the keyboard. Bring the other program to the front first")


# ── Mouse ────────────────────────────────────────────────────────────────────

def click(target, *, button: str = "left", clicks: int = 1, expect_process: str = "") -> Act:
    """Clicks a control or a Point. ``expect_process``: the program that must be there."""
    def work() -> str:
        if button not in ("left", "right", "middle"):
            raise _Refused(f"there is no {button} mouse button")
        x, y = _place(target, expect_process)
        pyautogui.moveTo(x, y, duration=0.12)
        pyautogui.click(x, y, clicks=max(1, min(int(clicks), 3)), interval=0.08, button=button)
        how = {("left", 1): "Clicked", ("left", 2): "Double-clicked"}.get((button, clicks), f"{button.title()}-clicked")
        return f"{how} {_name(target)}."
    return _act(work)


def scroll(direction: str = "down", amount: int = 3, *, target=None) -> Act:
    def work() -> str:
        if target is not None:
            pyautogui.moveTo(*_place(target))
        said = mouse_control.scroll(str(direction).strip().lower(), max(1, min(abs(int(amount)), 50)))
        if not mouse_control.is_enabled():      # its own check for the screen corner
            raise _Refused(said)
        return said
    return _act(work)


# ── Keyboard ─────────────────────────────────────────────────────────────────

def normalise_key(name: str) -> str:
    """pyautogui's name for a key. "ctrl" is Command on a Mac, where shortcuts use that."""
    key = str(name or "").strip().lower() or " "
    key = _KEY_NAMES.get(re.sub(r"[\s_-]", "", key) if len(key) > 1 else key, key)
    return (_MAC_KEYS if sys.platform == "darwin" else _OTHER_KEYS).get(key, key)


def _chord(text: str) -> list[str]:
    """The keys in "ctrl+shift+s", with "ctrl++" meaning ctrl and plus."""
    text = str(text or "").strip()
    parts = [part for part in re.split(r"\s*\+\s*", re.sub(r"(^|\+)\+$", r"\1plus", text)) if part]
    keys = [normalise_key(part) for part in parts]
    unknown = [part for part, key in zip(parts, keys) if key not in pyautogui.KEYBOARD_KEYS]
    if not keys or unknown:
        raise _Refused(f"there is no key called {unknown[0]!r}" if unknown else "no key was given")
    if any(key not in _MODIFIERS for key in keys[:-1]):
        raise _Refused(f"{text!r} is not one shortcut. Press one at a time")
    return keys


def press(keys: str, *, presses: int = 1) -> Act:
    """Presses a key or a shortcut such as "ctrl+s"."""
    def work() -> str:
        chord = _chord(keys)
        _check_keyboard()
        for _ in range(max(1, min(int(presses), 50))):
            pyautogui.hotkey(*chord, interval=0.03)
        return f"Pressed {'+'.join(chord)}."
    return _act(work)


def _paste(text: str) -> None:
    import pyperclip
    try:
        before = pyperclip.paste()
    except Exception:
        before = None
    pyperclip.copy(text)
    pyautogui.hotkey("command" if sys.platform == "darwin" else "ctrl", "v", interval=0.03)
    if before is not None:
        time.sleep(0.3)                     # the program reads the clipboard a moment later
        pyperclip.copy(before)


def type_text(text: str, *, target=None, clear_first: bool = False, paste: bool = False) -> Act:
    """Types into ``target``, or wherever the cursor is. ``paste``: through the clipboard, however short."""
    def work() -> str:
        if isinstance(target, Element) and target.secret:
            raise _Refused("that is a password field. The user has to fill it in")
        if target is not None:
            pyautogui.click(*_place(target))
            time.sleep(0.15)
        _check_keyboard()
        if clear_first:
            pyautogui.hotkey("command" if sys.platform == "darwin" else "ctrl", "a", interval=0.03)
            pyautogui.press("backspace")
        if not paste and len(text) <= _TYPE_UP_TO and re.fullmatch(r"[A-Za-z0-9 .,]*", text):
            pyautogui.write(text, interval=0.01)
        else:
            _paste(text)
        where = f" into {_name(target)}" if target is not None else ""
        return f"Typed {len(text)} characters{where}."
    return _act(work)


# ── Programs ─────────────────────────────────────────────────────────────────

def focus_app(name: str) -> Act:
    """Brings a running program to the front."""
    def work() -> str:
        from core import appidentity
        found = appidentity.running(name)
        if not found:
            raise _Refused(f"{name or 'that program'} is not running")
        if not any(appidentity.focus(window) for window in found[:3]):
            raise _Refused(f"{found[0].label} did not come to the front")
        return f"{found[0].label} is in front."
    return _act(work)
