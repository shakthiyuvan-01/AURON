"""Reading the screen and acting on it. Only the last test touches a real window, on Windows."""
from __future__ import annotations

import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from core import mouse_control, screen_windows, screenact, screenview
from core.screenview import Element, View


def row(role, name="", value="", rect=(0, 0, 10, 10), enabled=True, secret=False):
    return {"role": role, "name": name, "value": value, "rect": rect, "enabled": enabled, "secret": secret}


# ── Reading ──────────────────────────────────────────────────────────────────

@pytest.fixture
def front(monkeypatch):
    def show(read, pid=77):
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(screenview, "all_windows", lambda: [("notepad", "Notes")])
        monkeypatch.setattr(screenview, "front_window",
                            lambda: {"handle": 5, "pid": pid, "title": "Notes", "rect": (0, 0, 100, 100)})
        monkeypatch.setattr(screenview, "program_name", lambda p: "notepad")
        monkeypatch.setattr(screenview, "is_own_pid", lambda p: p == 1)
        monkeypatch.setattr(screenview, "open_menus", lambda p: [])
        monkeypatch.setattr(screenview, "read_windows", read)
    screenview.forget_slow_windows()
    yield show
    screenview.forget_slow_windows()


def test_a_view_lists_what_can_be_named_or_filled_in(front):
    front(lambda handles: [row("window", "Notes"), row("button", "Save"), row("text", "Save"), row("edit"),
                           row("text", "Ready", rect=(50, 50, 9, 9)), row("button", "gone", rect=(0, 0, 0, 0))])
    view = screenview.look()
    assert [(e.eid, e.role, e.name) for e in view.elements] == [(1, "button", "Save"), (2, "edit", ""), (3, "text", "Ready")]
    assert (view.app, view.title, view.source, view.degraded) == ("notepad", "Notes", "controls", False)


def test_a_slow_window_is_left_alone_until_it_is_forgotten(front):
    reads = []

    def slow(handles):
        reads.append(1)
        time.sleep(0.4)
        return []
    front(slow)
    assert "within 0.05 seconds" in screenview.look(budget_s=0.05).reason
    assert "too slow" in screenview.look(budget_s=0.05).reason and len(reads) == 1
    screenview.forget_slow_windows()
    assert not screenview.look(budget_s=3).degraded


def test_auron_does_not_read_itself_and_errors_are_explained(front):
    front(lambda handles: 1 / 0, pid=1)
    assert screenview.look().source == "self"
    front(lambda handles: 1 / 0)
    assert "division" in screenview.look().reason


def test_the_best_match_wins():
    names = [("text", "Send"), ("button", "Send later"), ("button", "&Send"), ("edit", "Resend to"), ("button", "OK")]
    view = View(elements=[Element(i, role, name) for i, (role, name) in enumerate(names, 1)])
    assert view.first("send").eid == 3
    assert view.first("send", roles=("edit",)).eid == 4
    assert view.first("send", roles=["text"]).eid == 1
    assert view.first("K") is None and view.first("") is None


def test_digests():
    before, after = (View(elements=[Element(1, "edit", "Name", value)]) for value in ("", "Asha"))
    assert before.stable_digest == after.stable_digest and before.digest != after.digest


# ── Acting ───────────────────────────────────────────────────────────────────

@pytest.fixture
def sent(monkeypatch):
    calls = []

    class Fake(SimpleNamespace):
        def __getattr__(self, name):
            return lambda *a, **k: calls.append((name, *a))
    fake = Fake(KEYBOARD_KEYS=["ctrl", "shift", "command", "s", "a", "v", "+", "enter", "up", "backspace"])
    monkeypatch.setattr(screenact, "pyautogui", fake, raising=False)
    monkeypatch.setattr(screenact, "_HAS_PYAUTOGUI", True)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr("core.platform_support.input_problem", lambda: "")
    monkeypatch.setattr(mouse_control, "clamp", lambda x, y: (max(0, min(x, 999)), max(0, min(y, 999))))
    monkeypatch.setattr(screenview, "window_pid_at", lambda x, y: 1 if x > 900 else 77)
    monkeypatch.setattr(screenview, "foreground_pid", lambda: 77)
    monkeypatch.setattr(screenview, "is_own_pid", lambda pid: pid == 1)
    monkeypatch.setattr(screenview, "program_name", lambda pid: "notepad")
    mouse_control.set_enabled(True)
    yield calls
    mouse_control.set_enabled(False)


BUTTON = Element(1, "button", "Save", left=10, top=20, width=40, height=20)


def test_clicking_a_control(sent):
    assert str(screenact.click(BUTTON, expect_process="Notepad")) == "Clicked 'Save'."
    assert sent[-1] == ("click", 30, 30)


@pytest.mark.parametrize("target, process, said", [
    (Element(1, "button", "Save", enabled=False), "", "greyed out"),
    (screenact.Point(5000, 5), "", "outside the screen"), (screenact.Point(950, 5), "", "AURON's own window"),
    (BUTTON, "chrome", "notepad is in front of chrome"),
])
def test_clicks_that_are_refused(sent, target, process, said):
    act = screenact.click(target, expect_process=process)
    assert not act and said in str(act) and str(act).startswith("FAILED") and sent == []


def test_nothing_is_sent_while_computer_control_is_off(sent):
    mouse_control.set_enabled(False)
    for act in (screenact.click(BUTTON), screenact.press("enter"), screenact.type_text("x"), screenact.scroll()):
        assert not act and act.error == mouse_control.OFF_MESSAGE
    assert sent == []


def test_keys_do_not_go_to_auron_itself(sent, monkeypatch):
    monkeypatch.setattr(screenview, "foreground_pid", lambda: 1)
    assert "keyboard" in str(screenact.press("enter")) and "keyboard" in str(screenact.type_text("hi"))
    assert sent == []


@pytest.mark.parametrize("keys, pressed", [
    ("Ctrl+S", ("ctrl", "s")), ("control + shift + s", ("ctrl", "shift", "s")), ("ctrl++", ("ctrl", "+")),
    ("Return", ("enter",)), ("arrow up", ("up",)),
])
def test_shortcuts(sent, keys, pressed):
    assert screenact.press(keys)
    assert sent == [("hotkey", *pressed)]


def test_unknown_keys_are_named(sent):
    assert "'banana'" in str(screenact.press("ctrl+banana")) and "one shortcut" in str(screenact.press("a+s"))
    assert sent == []


def test_ctrl_is_command_on_a_mac(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert screenact.normalise_key("Ctrl") == "command"


def test_typing(sent, monkeypatch):
    board = {"text": "mine"}
    monkeypatch.setitem(sys.modules, "pyperclip", SimpleNamespace(
        paste=lambda: board["text"], copy=lambda t: (sent.append(("copy", t)), board.update(text=t))))
    assert screenact.type_text("hello", target=BUTTON, clear_first=True)
    assert ("write", "hello") in sent and ("hotkey", "ctrl", "a") in sent
    sent.clear()
    assert screenact.type_text("வணக்கம்\nline 2")
    assert sent == [("copy", "வணக்கம்\nline 2"), ("hotkey", "ctrl", "v"), ("copy", "mine")]
    assert "password" in str(screenact.type_text("x", target=Element(1, "edit", "PIN", secret=True)))


def test_pictures_report_their_scale(monkeypatch):
    class Shot:
        size, rgb = (20, 10), bytes(600)

    class Grabber:
        monitors = [{"left": -10, "top": 0, "width": 20, "height": 5}, {"left": 0, "top": 0, "width": 10, "height": 5},
                    {"left": -10, "top": 0, "width": 10, "height": 5}]
        __enter__ = lambda self: self
        __exit__ = lambda self, *a: None
        grab = lambda self, area: Shot
    monkeypatch.setattr(screen_windows, "_grabber", Grabber)
    second = screen_windows.monitor_rect(View(rect=(-8, 1, 4, 2)))
    assert second["left"] == -10
    image, area, scale = screen_windows.capture(second)
    assert image.size == (20, 10) and area["left"] == -10 and scale == 2.0


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_a_real_window_is_read():
    from core.appidentity import _windows_top_level
    from core.screen_controls import read_windows
    title = "AURON screen test"
    box = subprocess.Popen([sys.executable, "-c",
                            f"import ctypes; ctypes.windll.user32.MessageBoxW(0, 'Hello there', '{title}', 1)"])
    try:
        deadline, handles = time.monotonic() + 15, []
        while not handles and time.monotonic() < deadline:
            time.sleep(0.2)
            handles = [handle for handle, _pid, text in _windows_top_level() if text == title]
        assert handles, "the window did not open"
        elements = screenview._elements(read_windows(handles))
        assert {"button", "text"} <= {e.role for e in elements}
        assert any(e.name == "Hello there" for e in elements) and all(e.width for e in elements)
    finally:
        box.kill()
