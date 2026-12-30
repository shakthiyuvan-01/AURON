"""One-step computer controls: sound, media, brightness, windows, tabs, typing, power.

Most actions are only a keyboard shortcut and live in `_SHORTCUTS`. The rest are
small functions marked with `@_does("action_name")`. Both end up in `ACTIONS`,
which is also what the model is told it may ask for.

Restart, shut down and Wi-Fi wait for a press on the screen (core/confirm.py).
Sound, brightness and theme changes can be undone.
"""
from __future__ import annotations

import difflib
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, NamedTuple

from actions import pc_health
from core import confirm, mac_support, mouse_control, power_and_radio, sound
from core.undo import push_undo

_MAC = sys.platform == "darwin"
_STEP = 10            # how far "louder" or "brighter" goes when no amount is given
_MOST_PRESSES = 20

ACTIONS: dict[str, Callable[[Any, dict], str]] = {}


def _does(*names: str):
    def add(function):
        ACTIONS.update(dict.fromkeys(names, function))
        return function
    return add


def _number(value: Any) -> int | None:
    """The first whole number in 40, "40%" or "by 40"."""
    found = re.search(r"-?\d+(?:\.\d+)?", str(value)) if value is not None else None
    return round(float(found[0])) if found else None


# -- keyboard --------------------------------------------------------------

# "mod" is Ctrl on Windows and Linux, Command on a Mac. A pair is (Windows, Mac).
_SHORTCUTS: dict[str, str | tuple[str, str]] = {
    "close_app": ("alt+f4", "command+q"),
    "close_window": "mod+w",
    "full_screen": ("f11", "ctrl+command+f"),
    "minimize": ("win+down", "command+m"),
    "maximize": ("win+up", "ctrl+command+f"),
    "switch_window": ("alt+tab", "command+tab"),
    "show_desktop": ("win+d", "fn+f11"),
    "focus_search": "mod+l",
    "refresh_page": ("f5", "command+r"),
    "new_tab": "mod+t",
    "close_tab": "mod+w",
    "next_tab": ("ctrl+tab", "command+shift+]"),
    "prev_tab": ("ctrl+shift+tab", "command+shift+["),
    "go_back": ("alt+left", "command+left"),
    "go_forward": ("alt+right", "command+right"),
    "zoom_in": "mod+=",
    "zoom_out": "mod+-",
    "zoom_reset": "mod+0",
    "find_on_page": "mod+f",
    "scroll_top": ("ctrl+home", "command+up"),
    "scroll_bottom": ("ctrl+end", "command+down"),
    "page_up": "pageup",
    "page_down": "pagedown",
    "copy": "mod+c",
    "paste": "mod+v",
    "cut": "mod+x",
    "undo": "mod+z",
    "redo": ("ctrl+y", "command+shift+z"),
    "select_all": "mod+a",
    "save": "mod+s",
    "enter": "enter",
    "escape": "escape",
    "pause_video": "space",
    "screenshot": ("win+shift+s", "command+shift+3"),
    "open_run": ("win+r", "command+space"),        # Spotlight is the Mac's Run box
}
# A number with these means "that many times".
_REPEATABLE = {"refresh_page", "close_tab", "next_tab", "prev_tab", "go_back", "go_forward", "zoom_in",
               "zoom_out", "page_up", "page_down", "undo", "redo", "paste", "enter"}


def _keyboard():
    try:
        import pyautogui
    except Exception as e:      # also fails without a screen
        raise RuntimeError(f"AURON can't use the keyboard and mouse here ({e})") from e
    pyautogui.FAILSAFE = True
    return pyautogui


def _press(shortcut: str, times: int = 1, pause: float = 0.05) -> None:
    keyboard = _keyboard()
    keys = shortcut.replace("mod", "command" if _MAC else "ctrl").split("+")
    for turn in range(times):
        if turn:
            time.sleep(pause)
        keyboard.hotkey(*keys)


def _shortcut_action(name: str, keys: str | tuple[str, str]):
    if isinstance(keys, tuple):
        keys = keys[_MAC]

    def act(value, _params):
        times = max(1, min(_MOST_PRESSES, _number(value) or 1)) if name in _REPEATABLE else 1
        _press(keys, times, pause=0.8 if name == "refresh_page" else 0.05)
        return f"Done: {name}" + (f", {times} times." if times > 1 else ".")
    return act


for _name, _keys in _SHORTCUTS.items():
    ACTIONS[_name] = _shortcut_action(_name, _keys)


@_does("press_key")
def _press_key(value, params):
    wanted = str(value or params.get("key") or "").strip().lower().replace(" ", "")
    if not wanted:
        return "Which key should I press?"
    known = set(_keyboard().KEYBOARD_KEYS) | {"mod"}
    unknown = [k for k in wanted.split("+") if k not in known]
    if unknown:
        return f"There is no key called '{unknown[0]}'."
    _press(wanted)
    return f"Pressed {wanted}."


@_does("type_text")
def _type_text(value, params):
    text = str(value or params.get("text") or "").strip()
    if not text:
        return "What should I type?"
    try:       # pasting is instant and handles every alphabet
        import pyperclip
        kept = pyperclip.paste()
        pyperclip.copy(text)
    except Exception:
        _keyboard().write(text, interval=0.02)
    else:
        time.sleep(0.15)
        _press("mod+v")
        time.sleep(0.3)        # the app reads the clipboard a moment later
        if kept:
            pyperclip.copy(kept)
    if str(params.get("press_enter", "")).lower() in ("true", "1", "yes"):
        time.sleep(0.1)
        _press("enter")
    return f"Typed: {text[:80]}"


@_does("scroll_up", "scroll_down")
def _scroll(value, params):
    up = params["action"] == "scroll_up"
    amount = abs(_number(value) or 500)
    _keyboard().scroll(amount if up else -amount)
    return "Scrolled up." if up else "Scrolled down."


# -- sound and media -------------------------------------------------------

def _changing_sound(label: str, *, level: int | None = None, muted: bool | None = None) -> None:
    before = sound.read()
    sound.write(level, muted)
    old = {"level": before.level if level is not None else None,
           "muted": before.muted if muted is not None else None}
    if any(v is not None for v in old.values()):
        push_undo(label, lambda: sound.write(**old) or "The sound is back the way it was.")


@_does("volume_set")
def _volume_set(value, _params):
    level = _number(value)
    if level is None:
        return "What volume, from 0 to 100?"
    level = max(0, min(100, level))
    try:
        _changing_sound(f"volume to {level}%", level=level)
    except Exception as e:
        print(f"[Settings] Setting the volume with keys instead: {e}")
        keyboard = _keyboard()
        keyboard.press("volumedown", presses=50)      # a press is 2 points
        keyboard.press("volumeup", presses=round(level / 2))
    return f"Volume set to {level}%."


@_does("volume_up", "volume_down")
def _volume_step(value, params):
    up = params["action"] == "volume_up"
    step = min(100, abs(_number(value) or _STEP))
    now = sound.read().level
    if now is None:
        _keyboard().press("volumeup" if up else "volumedown", presses=max(1, round(step / 2)))
        return f"Volume {'raised' if up else 'lowered'}."
    return _volume_set(now + step if up else now - step, params)


@_does("mute", "unmute", "toggle_mute")
def _mute(_value, params):
    muted = {"mute": True, "unmute": False}.get(params["action"])
    now = sound.read().muted
    if muted is None and now is not None:
        muted = not now
    try:
        if muted is None:
            raise OSError("the mute state can't be read")
        _changing_sound("muting" if muted else "unmuting", muted=muted)
    except Exception as e:
        print(f"[Settings] Using the mute key instead: {e}")
        if muted is None or muted != now:             # the key only switches over
            _keyboard().press("volumemute")
        return "Pressed the mute key."
    return "Muted." if muted else "Unmuted."


# our action -> (keyboard key, name on a Mac, playerctl command)
_MEDIA = {
    "play_pause": ("playpause", "play_pause", "play-pause"),
    "next_track": ("nexttrack", "next", "next"),
    "previous_track": ("prevtrack", "previous", "previous"),
    "stop_media": ("stop", "stop", "stop"),
}


@_does(*_MEDIA)
def _media(_value, params):
    key, on_mac, on_linux = _MEDIA[params["action"]]
    if _MAC:
        if not mac_support.media_key(on_mac):
            return "Spotify or Music didn't answer. macOS asks once to let AURON control them."
    elif sys.platform == "win32":
        _keyboard().press(key)
    else:
        subprocess.run(["playerctl", on_linux], capture_output=True, timeout=5, check=True)
    return f"Done: {params['action']}."


# -- screen and windows ----------------------------------------------------

@_does("brightness_up", "brightness_down", "brightness_set")
def _brightness(value, params):
    before, amount = pc_health.get_brightness(), _number(value)
    if params["action"] == "brightness_set":
        if amount is None:
            return "What brightness, from 0 to 100?"
        level = amount
    elif before is None:
        return "This screen's brightness can't be changed from the computer. Use the buttons on the screen."
    else:
        step = abs(amount or _STEP)
        level = before + (step if params["action"] == "brightness_up" else -step)
    answer = pc_health.set_brightness(level)
    if before is not None:
        push_undo(f"brightness to {max(0, min(100, level))}%", lambda: pc_health.set_brightness(before))
    return answer


@_does("dark_mode")
def _theme(value, _params):
    was_dark = power_and_radio.is_dark()
    dark = {"on": True, "dark": True, "off": False, "light": False}.get(str(value).lower(), not was_dark)
    if dark != was_dark:
        power_and_radio.set_dark(dark)
        push_undo("the theme", lambda: power_and_radio.set_dark(was_dark) or "Theme switched back.")
    return f"{'Dark' if dark else 'Light'} mode is on."


@_does("snap_left", "snap_right")
def _snap(_value, params):
    side = params["action"].removeprefix("snap_")
    if not _MAC:
        _press(f"win+{side}")
    elif not mac_support.tile_front_window(side):
        return ("macOS didn't let AURON move that window. Turn AURON on in System Settings > "
                "Privacy & Security > Accessibility.")
    return f"Moved the window to the {side}."


# our action -> (Windows shortcut, arguments for the Mac's `open`)
_PLACES = {
    "task_manager": ("ctrl+shift+esc", ("-a", "Activity Monitor")),
    "open_settings": ("win+i", ("-b", "com.apple.systempreferences")),
    "file_explorer": ("win+e", (str(Path.home()),)),
}


@_does(*_PLACES)
def _open_place(_value, params):
    shortcut, for_mac = _PLACES[params["action"]]
    if not _MAC:
        _press(shortcut)
    elif not mac_support.open_with(*for_mac):
        return "macOS couldn't open it."
    return f"Done: {params['action']}."


@_does("sleep_display")
def _screen_off(_value, _params):
    power_and_radio.screen_off()
    return "The screen is off."


@_does("lock_screen")
def _lock(_value, _params):
    power_and_radio.lock()
    return "Locked."


# -- only after a press on the screen --------------------------------------

class _Gate(NamedTuple):
    title: str
    warning: str
    run: Callable[[], str]


_GATED = {
    "restart": _Gate("Restart this computer", "Save your work first. Anything unsaved is lost.",
                     lambda: power_and_radio.shut_down(restart=True) or "Restarting."),
    "shutdown": _Gate("Shut down this computer", "Save your work first. Anything unsaved is lost.",
                      lambda: power_and_radio.shut_down() or "Shutting down."),
    "toggle_wifi": _Gate("Switch Wi-Fi off or on",
                         "With Wi-Fi off, AURON may lose its connection and can't switch it back on by voice.",
                         lambda: f"Wi-Fi is {power_and_radio.toggle_wifi()}."),
}


@_does(*_GATED)
def _ask_first(_value, params):
    gate = _GATED[params["action"]]
    return confirm.request(key=params["action"], title=gate.title, detail=gate.warning, run=gate.run)


# -- finding out what was meant --------------------------------------------

_SAME_AS = {"fullscreen": "full_screen", "reload": "refresh_page", "reload_n": "refresh_page",
            "refresh_n": "refresh_page", "reload_page_n": "refresh_page", "media_play_pause": "play_pause",
            "screen_off": "sleep_display", "set_volume": "volume_set", "type": "type_text", "write": "type_text",
            "write_on_screen": "type_text", "set_brightness": "brightness_set"}

# Ways to say an action besides its own name. Every word must be in the sentence; the longest match wins.
_SAYINGS = {
    "volume_up": ("louder", "turn it up", "raise volume", "increase volume", "volume higher"),
    "volume_down": ("quieter", "turn it down", "lower volume", "decrease volume", "reduce volume"),
    "volume_set": ("volume",),
    "mute": ("silence", "sound off", "no sound"),
    "unmute": ("sound on", "sound back on"),
    "next_track": ("next song", "skip song", "skip track"),
    "previous_track": ("previous song", "last song", "back a song"),
    "play_pause": ("play music", "pause music", "resume music"),
    "stop_media": ("stop music", "stop playback"),
    "brightness_up": ("brighter", "raise brightness", "increase brightness"),
    "brightness_down": ("dimmer", "dim", "lower brightness", "decrease brightness"),
    "brightness_set": ("brightness",),
    "close_window": ("close this", "close it"),
    "full_screen": ("fullscreen", "maximise screen"),
    "maximize": ("maximise window",),
    "minimize": ("minimise window",),
    "show_desktop": ("minimise everything", "minimize everything", "go to desktop"),
    "lock_screen": ("lock",),
    "sleep_display": ("screen off", "display off"),
    "dark_mode": ("night mode", "light mode", "toggle theme"),
    "toggle_wifi": ("wifi", "wi fi", "internet off", "internet on"),
    "task_manager": ("processes", "task list"),
    "screenshot": ("capture screen", "screen shot", "snip"),
    "refresh_page": ("refresh", "reload"),
    "new_tab": ("open tab",),
    "prev_tab": ("previous tab",),
    "file_explorer": ("open files",),
    "shutdown": ("shut down", "power off", "turn off computer", "switch off pc", "turn off pc"),
    "restart": ("reboot",),
}


def _phrases():
    for action in ACTIONS:
        for words in (action.replace("_", " "), *_SAYINGS.get(action, ())):
            yield frozenset(words.split()), action


def understand(sentence: str) -> tuple[str, Any]:
    """(action, value) for a free sentence, or ("", None)."""
    words = re.findall(r"[a-z]+|\d+", sentence.lower())
    exact = "_".join(words)
    exact = _SAME_AS.get(exact, exact)
    if exact in ACTIONS:
        return exact, None
    said = set(words)
    fits = [(len(needed), sum(map(len, needed)), action) for needed, action in _phrases() if needed <= said]
    if fits:
        action = max(fits)[2]
        if action == "dark_mode":
            return action, "light" if "light" in said else None
        if re.search(r"\bto \d", sentence.lower()):      # "raise the volume to 80" names the level itself
            action = re.sub(r"^(volume|brightness)_(up|down)$", r"\1_set", action)
        return action, _number(sentence)
    close = difflib.get_close_matches(exact, ACTIONS, n=1, cutoff=0.75)
    return (close[0], None) if close else ("", None)


# Enough to open the Run box and start a program, so they need the Computer control
# switch, like the same actions in computer_control.
_TYPING = {"open_run", "type_text", "press_key", "enter", "paste"}


def _refusal(action: str) -> str:
    """Why AURON may not do this right now, or ""."""
    if action in _TYPING:
        return mouse_control.refusal()
    if action == "pause_video" and confirm.pending_title():
        return mouse_control.WAITING_MESSAGE      # Space would press a focused CONFIRM button
    return ""


def _suggest(asked: str) -> str:
    near = difflib.get_close_matches(asked.lower().replace(" ", "_"), ACTIONS, n=5, cutoff=0.3)
    return (f"I don't know the computer action '{asked}'. Call computer_settings again with one of: "
            f"{', '.join(near or sorted(ACTIONS))}.")


def computer_settings(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    value = params.get("value")
    asked = str(params.get("action") or "").strip() or str(params.get("description") or "").strip()
    action, implied = understand(asked)
    if not action:
        return _suggest(asked)
    params["action"] = action
    refused = _refusal(action)
    if refused:
        return refused
    if player:
        player.write_log(f"[Settings] {action}")
    try:
        return ACTIONS[action](implied if value in (None, "") else value, params)
    except Exception as e:
        print(f"[Settings] {action} failed: {e}")
        return f"That didn't work ({action}): {e}."


TOOL = {
    "name": "computer_settings",
    "description": (
        "Does ONE simple thing on the computer: sound, media playback for any player, brightness, windows, "
        "browser tabs, scrolling, zoom, keyboard shortcuts, typing text, screenshot, lock, dark mode, Wi-Fi, "
        "restart, shut down. restart, shutdown and toggle_wifi only put a question on the user's screen: they "
        "have NOT happened until the user presses it, so never say they are done. Volume, mute, brightness and "
        "dark mode can be taken back with the `undo` tool."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "Exactly one of: " + " | ".join(ACTIONS)},
            "description": {"type": "STRING", "description": "Only when no action fits: what to do, in a few words"},
            "value": {"type": "STRING", "description": (
                "Level 0-100 for volume_set and brightness_set, how many points for volume/brightness up and down, "
                "the text for type_text, the key or combination for press_key (ctrl+s), light or dark for "
                "dark_mode, how many times for tabs, zoom and refresh")},
        },
        "required": [],
    },
    "handler": computer_settings,
}
