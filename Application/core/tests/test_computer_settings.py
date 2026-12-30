"""Computer controls with a pretend keyboard, sound card and system. Nothing real is touched."""
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("psutil")
from actions import computer_settings as cs  # noqa: E402
from core import confirm, mouse_control, power_and_radio, sound, undo  # noqa: E402


class Keyboard(types.ModuleType):
    KEYBOARD_KEYS = ["ctrl", "command", "s", "enter", "volumeup"]

    def __init__(self):
        super().__init__("pyautogui")
        self.log = []

    def hotkey(self, *keys):
        self.log.append("+".join(keys))

    def press(self, key, presses=1):
        self.log.append(f"{key} x{presses}")

    def scroll(self, amount):
        self.log.append(amount)

    def write(self, text, interval=0):
        self.log.append(text)


@pytest.fixture
def pc(monkeypatch):
    """A Windows-like computer at volume 40, brightness 50, light theme."""
    state = types.SimpleNamespace(keys=Keyboard(), sound=sound.Sound(40, False), light=50, dark=False,
                                  clipboard="mine", asked=[], did=[])

    def write(level=None, muted=None):
        state.sound = sound.Sound(state.sound.level if level is None else level,
                                  state.sound.muted if muted is None else muted)

    def brighten(level):
        state.light = max(0, min(100, level))
        return f"Brightness set to {state.light}%."
    clip = types.ModuleType("pyperclip")
    clip.paste = lambda: state.clipboard

    def copy(text):
        state.did.append(("copy", text))
        state.clipboard = text
    clip.copy = copy
    monkeypatch.setitem(sys.modules, "pyautogui", state.keys)
    monkeypatch.setitem(sys.modules, "pyperclip", clip)
    monkeypatch.setattr(cs.time, "sleep", lambda s: None)
    monkeypatch.setattr(cs, "_MAC", False)
    monkeypatch.setattr(sound, "read", lambda: state.sound)
    monkeypatch.setattr(sound, "write", write)
    monkeypatch.setattr(cs.pc_health, "get_brightness", lambda: state.light)
    monkeypatch.setattr(cs.pc_health, "set_brightness", brighten)
    monkeypatch.setattr(power_and_radio, "is_dark", lambda: state.dark)
    monkeypatch.setattr(power_and_radio, "set_dark", lambda dark: setattr(state, "dark", dark))
    monkeypatch.setattr(power_and_radio, "shut_down", lambda restart=False: state.did.append(("off", restart)))
    monkeypatch.setattr(confirm, "request", lambda **k: state.asked.append(k) or "waiting")
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: True)
    undo.clear()
    yield state
    undo.clear()


def do(action, value=None, **more):
    return cs.computer_settings({"action": action, "value": value, **more})


@pytest.mark.parametrize("sentence, expected", [
    ("volume_up", ("volume_up", None)),
    ("turn the volume down by 20", ("volume_down", 20)),
    ("raise the volume to 80", ("volume_set", 80)),
    ("set volume to 30%", ("volume_set", 30)),
    ("take a screenshot", ("screenshot", None)),
    ("turn off the screen", ("sleep_display", None)),
    ("turn off the computer", ("shutdown", None)),
    ("light mode", ("dark_mode", "light")),
    ("Full-Screen", ("full_screen", None)),
    ("reload", ("refresh_page", None)),
    ("fullscren", ("full_screen", None)),
    ("write a poem about ducks", ("", None)),
    ("", ("", None)),
])
def test_understanding(sentence, expected):
    assert cs.understand(sentence) == expected


def test_every_promised_action_exists_and_unknown_ones_get_suggestions(pc):
    promised = cs.TOOL["parameters"]["properties"]["action"]["description"].split(": ")[1].split(" | ")
    assert set(promised) == set(cs.ACTIONS) and len(promised) > 55
    assert all(names <= set(cs.ACTIONS) for names in (set(cs._SAYINGS), set(cs._SAME_AS.values()), cs._REPEATABLE))
    assert "I don't know" in do("newer browser tabs") and "new_tab" in do("newer browser tabs")
    assert pc.keys.log == []


def test_volume_moves_and_comes_back(pc):
    assert do("volume_up", "by 30") == "Volume set to 70%."
    assert do("volume_down") == "Volume set to 60%."
    assert do("volume_set", "250") == "Volume set to 100%."
    assert "What volume" in do("volume_set")
    for level in (60, 70, 40):
        undo.undo_last()
        assert pc.sound.level == level


def test_mute_is_a_state(pc):
    assert do("unmute") == "Unmuted." and pc.sound.muted is False
    assert do("toggle_mute") == "Muted." and pc.sound.muted is True
    undo.undo_last()
    assert pc.sound == (40, False)


def test_volume_keys_are_the_fallback(pc, monkeypatch):
    def broken(**_):
        raise OSError("no sound card")
    monkeypatch.setattr(sound, "read", lambda: sound.Sound())
    monkeypatch.setattr(sound, "write", lambda *a, **k: broken())
    do("volume_set", 30)
    do("volume_up", 10)
    do("mute")
    assert pc.keys.log == ["volumedown x50", "volumeup x15", "volumeup x5", "volumemute x1"]
    assert not undo.can_undo()


def test_shortcuts_repeats_and_platforms(pc, monkeypatch):
    do("new_tab")
    do("zoom_in", "3")
    do("close_window", "3")
    monkeypatch.setattr(cs, "_MAC", True)
    do("copy")
    assert pc.keys.log == ["ctrl+t"] + ["ctrl+="] * 3 + ["ctrl+w", "command+c"]
    assert cs._shortcut_action("close_app", ("alt+f4", "command+q"))(None, {}) == "Done: close_app."
    assert pc.keys.log[-1] == "command+q"


def test_press_key_checks_the_name(pc):
    assert do("press_key", "Ctrl + S") == "Pressed ctrl+s."
    assert "no key called 'banana'" in do("press_key", "banana")
    assert pc.keys.log == ["ctrl+s"]


def test_typing_gives_the_clipboard_back(pc):
    assert do("type_text", "வணக்கம்", press_enter="true") == "Typed: வணக்கம்"
    assert pc.did == [("copy", "வணக்கம்"), ("copy", "mine")]
    assert pc.keys.log == ["ctrl+v", "enter"]


def test_brightness_and_theme(pc, monkeypatch):
    do("brightness_down", 15)
    assert pc.light == 35
    do("dark_mode")
    assert do("dark_mode", "dark") == "Dark mode is on."
    undo.undo_last()
    undo.undo_last()
    assert (pc.dark, pc.light) == (False, 50)
    monkeypatch.setattr(cs.pc_health, "get_brightness", lambda: None)
    assert "can't be changed" in do("brightness_up")


@pytest.mark.parametrize("action", ["restart", "shutdown", "toggle_wifi"])
def test_risky_actions_only_ask(pc, action):
    assert do(action, "yes", confirmed="yes") == "waiting"
    assert [a["key"] for a in pc.asked] == [action] and pc.did == []


def test_typing_needs_the_switch_however_it_is_asked_for(pc, monkeypatch):
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: False)
    for asked in ("write", "type_text", "open run", "press_key", "paste"):
        assert do(asked, "win+r") == mouse_control.OFF_MESSAGE
    assert do("pause_video") == "Done: pause_video."
    monkeypatch.setattr(confirm, "pending_title", lambda: "Delete it?")
    assert do("pause_video") == mouse_control.WAITING_MESSAGE
    assert pc.keys.log == ["space"]


def test_confirmed_restart_restarts(pc):
    do("reboot")
    assert pc.asked[0]["run"]() == "Restarting." and pc.did == [("off", True)]


def test_failures_are_reported(pc, monkeypatch):
    def refuse():
        raise OSError("not allowed")
    monkeypatch.setattr(power_and_radio, "lock", refuse)
    assert do("lock_screen") == "That didn't work (lock_screen): not allowed."


# -- the system modules, with the system commands replaced --------------------

def answers(monkeypatch, module, replies):
    ran = []

    def run(command, **_):
        command = list(command)
        ran.append(command[1:])
        code, out = next((r for start, r in replies.items() if " ".join(command[1:]).startswith(start)), (0, ""))
        if code and _.get("check"):
            raise subprocess.CalledProcessError(code, command)
        return types.SimpleNamespace(returncode=code, stdout=out, stderr="")
    monkeypatch.setattr(module.subprocess, "run", run)
    return ran


def test_mac_sound(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    said = []
    monkeypatch.setattr(sound.mac_support, "osascript", lambda script: said.append(script) or "35 true")
    assert sound.read() == (35, True)
    sound.write(120, False)
    assert said[-1] == "set volume output volume 100 output muted false"
    monkeypatch.setattr(sound.mac_support, "osascript", lambda script: None)
    assert sound.read() == (None, None)
    with pytest.raises(OSError):
        sound.write(level=5)


def test_linux_sound(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    ran = answers(monkeypatch, sound, {"get-sink-volume": (0, "front-left: 41000 / 63% / -12 dB"),
                                       "get-sink-mute": (0, "Mute: yes")})
    assert sound.read() == (63, True)
    sound.write(muted=False)
    assert ran[-1] == ["set-sink-mute", "@DEFAULT_SINK@", "0"]


def test_mac_wifi(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    ran = answers(monkeypatch, power_and_radio, {
        "-listallhardwareports": (0, "Hardware Port: Ethernet\nDevice: en5\n\nHardware Port: Wi-Fi\nDevice: en1\n"),
        "-getairportpower": (0, "Wi-Fi Power (en1): On")})
    assert power_and_radio.toggle_wifi() == "off"
    assert ran[-1] == ["-setairportpower", "en1", "off"]


def test_a_refused_system_command_says_why(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    answers(monkeypatch, power_and_radio, {"/s": (5, "Access is denied.(5)\n")})
    with pytest.raises(OSError, match="Access is denied"):
        power_and_radio.shut_down()
