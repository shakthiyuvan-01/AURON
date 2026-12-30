"""The parts of the task agent that read the screen, wait and use files, with a pretend screen."""
import os
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from core import mouse_control, screenview, task_agent as ta
from core.task_agent import Observation, TaskAgent, TaskStopped


class Act:
    """Records input instead of sending it."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a, k)) or f"{name} ok"


@pytest.fixture
def on():
    mouse_control.set_enabled(True)
    yield
    mouse_control.set_enabled(False)


@pytest.fixture
def agent(on):
    def make(**kw):
        kw = {"locate": lambda *a: None, "settle": None, "act": Act(), "pause": 0, "watch_esc": False,
              "observe": Observation, "decide": lambda *a: "", "launch": lambda a: "Opened",
              "open_url": lambda u: f"opened {u}", **kw}
        return TaskAgent("task", **kw)
    return make


def _element(eid, name, **kw):
    return NS(**{"eid": eid, "role": "button", "name": name, "value": "", "enabled": True, **kw})


def _view(**kw):
    return NS(**{"app": "notepad", "title": "Untitled", "elements": [], "source": "uia", "reason": "",
                 "windows": [("notepad", "Untitled")], "stable_digest": "d1", "digest": "d0", **kw})


# ── Reading the screen ──────────────────────────────────────────────────────

def test_observation_lists_named_controls_and_scales_the_picture(monkeypatch):
    from PIL import Image
    view = _view(elements=[_element(1, "OK"), _element(2, "Save", enabled=False), _element(3, "")])
    monkeypatch.setattr(screenview, "look", lambda **_: view)
    monkeypatch.setattr(screenview, "monitor_rect", lambda v: {})
    monkeypatch.setattr(screenview, "capture", lambda r: (Image.new("RGB", (2560, 1440)),
                                                          {"left": -100, "top": 50}, 2.0))
    obs = ta.observe_screen()
    assert obs.elements_text == "1: button 'OK'\n2: button 'Save' (disabled)"
    assert set(obs.elements) == {1, 2}
    assert (obs.width, obs.height, obs.origin) == (1280, 720, (-100.0, 50.0))
    assert obs.scale == 1.0                      # half size, two pixels per mouse unit
    assert obs.image_b64 and obs.digest == "d1" and "Untitled" in obs.windows


@pytest.mark.parametrize("view, said", [
    (_view(source="self"), "never click AURON's window"),
    (_view(reason="access denied"), "access denied"),
])
def test_a_screen_that_cannot_be_read_is_explained_to_the_model(monkeypatch, view, said):
    def broken(*_):
        raise OSError("no screen")
    monkeypatch.setattr(screenview, "look", lambda **_: view)
    monkeypatch.setattr(screenview, "capture", broken)
    obs = ta.observe_screen()
    assert said in obs.elements_text and obs.image_b64 == ""


@pytest.mark.parametrize("setting, skipped", [("", ("ollama",)), ("1", ())])
def test_the_slow_local_model_is_only_used_when_asked_for(monkeypatch, setting, skipped):
    from core import vision
    seen = {}
    monkeypatch.setenv("TASK_AGENT_ALLOW_OLLAMA", setting)
    monkeypatch.setattr(vision, "describe", lambda *a, **k: seen.update(k) or "reply")
    assert ta.ask_model("p", "img") == "reply"
    assert seen["skip"] == skipped and seen["fast"] is True


def test_locate_waits_for_a_control_and_accepts_another_role(monkeypatch):
    looks = []

    def first(name, roles=()):
        return "found" if len(looks) >= 2 and not roles else None

    def look(**_):
        looks.append(1)
        return NS(first=first)
    monkeypatch.setattr(screenview, "look", look)
    assert ta.locate("OK", "button", timeout=3) == "found"
    looks.clear()
    assert ta.locate("OK", "button") is None
    stop = threading.Event()
    stop.set()
    looks.clear()
    started = time.monotonic()
    assert ta.locate("OK", "button", timeout=30, stop=stop) is None
    assert time.monotonic() - started < 5


def test_window_with(monkeypatch):
    monkeypatch.setattr(screenview, "all_windows", lambda: [("code", "main.py - Editor")])
    assert ta.window_with("EDITOR") and ta.window_with("code") and not ta.window_with("mail")
    monkeypatch.setattr(screenview, "all_windows", lambda: 1 / 0)
    assert ta.window_with("code") is False


def test_waiting_for_a_new_window(monkeypatch):
    monkeypatch.setattr(screenview, "all_windows", lambda: [("a", "1"), ("b", "2")])
    assert ta.wait_new_window({("a", "1")}) is True
    assert ta.wait_new_window({("a", "1"), ("b", "2")}, timeout=0.1) is False
    stop = threading.Event()
    stop.set()
    assert ta.wait_new_window(set(), stop=stop) is False
    monkeypatch.setattr(screenview, "all_windows", lambda: 1 / 0)
    assert ta.wait_new_window(set()) is False


def test_settle_returns_once_the_picture_stops_changing(monkeypatch):
    frames = iter(["a", "b"])
    monkeypatch.setattr(screenview, "_digest_pixels", lambda: next(frames, "c"))
    started = time.monotonic()
    ta.settle(10)
    assert time.monotonic() - started < 5
    monkeypatch.setattr(screenview, "_digest_pixels", lambda: "")
    ta.settle(0.2)
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(screenview, "_digest_pixels", lambda: "a")
    ta.settle(10, stop)


# ── Links and files ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "C:\\Windows\\cmd.exe",
                                 "search-ms:query=x", "", None])
def test_only_safe_links_open(monkeypatch, url):
    monkeypatch.setattr(subprocess, "Popen", lambda *a: pytest.fail("opened"))
    monkeypatch.setattr(os, "startfile", lambda *a: pytest.fail("opened"), raising=False)
    assert ta._open_url(url).startswith("refused")


@pytest.mark.parametrize("platform, opener", [("darwin", "open"), ("linux", "xdg-open")])
def test_links_open_in_the_default_app(monkeypatch, platform, opener):
    opened = []
    monkeypatch.setattr(ta.sys, "platform", platform)
    monkeypatch.setattr(subprocess, "Popen", opened.append)
    assert ta._open_url("https://example.com") == "opened https://example.com"
    assert opened == [[opener, "https://example.com"]]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(ta, "_home", lambda: tmp_path.resolve())
    return tmp_path.resolve()


def test_find_file_skips_hidden_and_library_folders(home):
    for folder in ("Documents/a", ".cache", "Documents/node_modules"):
        (home / folder).mkdir(parents=True)
        (home / folder / "x.ino").write_text("x", encoding="utf-8")
    assert ta._find_file("../../x.ino") == [str(home / "Documents" / "a" / "x.ino")]
    assert ta._find_file("") == []
    assert ta._find_file("x.ino", roots=[home / "missing"]) == []


def test_file_actions_refuse_paths_outside_home(agent, home, monkeypatch):
    a, obs = agent(), Observation()
    outside = str(home.parent / "elsewhere")
    assert a.execute({"action": "create_folder", "path": outside}, obs).startswith("refused")
    assert a.execute({"action": "paste_file", "path": outside}, obs).startswith("refused")
    assert a.execute({"action": "paste_file", "path": "\0"}, obs).startswith("refused")
    monkeypatch.setattr(ta, "MAX_PASTE_BYTES", 3)
    (home / "big.txt").write_text("too long", encoding="utf-8")
    assert "too big" in a.execute({"action": "paste_file", "path": str(home / "big.txt")}, obs)
    assert not Path(outside).exists() and a.act.calls == []


def test_find_file_answer_reaches_the_next_prompt(agent, home):
    (home / "x.ino").write_text("x", encoding="utf-8")
    a = agent()
    assert str(home / "x.ino") in a.execute({"action": "find_file", "name": "x.ino"}, Observation())
    assert "x.ino" in a.extra
    assert "No file called" in a.execute({"action": "find_file", "name": "y.ino"}, Observation())


# ── Single actions ──────────────────────────────────────────────────────────

def test_actions_reach_the_right_input(agent):
    a, obs = agent(), Observation(elements={1: _element(1, "List")})
    a.execute({"action": "focus", "app": "code"}, obs)
    a.execute({"action": "scroll", "element": 1, "direction": "up", "amount": 2}, obs)
    a.execute({"action": "press"}, obs)
    a.execute({"action": "click", "x": 5, "y": 6, "button": "right", "clicks": 2}, obs)
    assert [c[0] for c in a.act.calls] == ["focus_app", "scroll", "press", "click"]
    assert a.act.calls[1][1] == ("up", 2) and a.act.calls[2][1] == ("enter",)
    assert a.act.calls[3][2] == {"button": "right", "clicks": 2}
    for bad in ({"action": "click"}, {"action": "dance"}, {"action": "click", "element": "x"}):
        with pytest.raises(ValueError):
            a.execute(bad, obs)


def test_positions_from_an_old_screen_are_not_used(agent):
    a, obs = agent(), Observation(elements={1: _element(1, "OK")})
    a._fresh = False
    for old in ({"action": "click", "element": 1}, {"action": "click", "x": 1, "y": 1},
                {"action": "click", "name": "OK"}):
        with pytest.raises(ta._Stale):
            a.execute(old, obs)
    assert a.act.calls == []


def test_unknown_number_falls_back_to_the_name(agent):
    a = agent(locate=lambda *args: "by name")
    a.execute({"action": "click", "element": 9, "name": "OK"}, Observation())
    assert a.act.calls[0][1] == ("by name",)


def test_wait_actions(agent, monkeypatch):
    a, slept = agent(), []
    monkeypatch.setattr(a, "_sleep", slept.append)
    monkeypatch.setattr(ta, "window_with", lambda name: name == "Preferences")
    assert a.execute({"action": "wait", "seconds": 99}, Observation()) == "waited 15s"
    assert a.execute({"action": "wait_for", "seconds": 1}, Observation()) == "waited 1s"
    assert "on screen" in a.execute({"action": "wait_for", "name": "Preferences"}, Observation())
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(ta.time, "monotonic", lambda: next(clock))
    with pytest.raises(ta._Stale):
        a.execute({"action": "wait_for", "name": "Missing"}, Observation())


def test_opening_waits_for_the_window(agent, monkeypatch):
    waited, settled = [], []
    monkeypatch.setattr(screenview, "all_windows", lambda: [("a", "1")])
    monkeypatch.setattr(ta, "wait_new_window", lambda before, *_: waited.append(before))
    a = agent(settle=lambda timeout, stop: settled.append(timeout))
    assert a.execute({"action": "launch", "app": "x"}, Observation()) == "Opened"
    assert a.execute({"action": "open_url", "url": "https://x"}, Observation()) == "opened https://x"
    assert waited == [{("a", "1")}] * 2 and settled == [2.5, 2.5]


def test_switching_off_interrupts_a_wait(agent):
    a = agent()
    mouse_control.set_enabled(False)
    with pytest.raises(TaskStopped, match="off"):
        a._sleep(5)


def test_a_settle_that_fails_is_only_a_short_pause(agent, monkeypatch):
    a, slept = agent(settle=lambda *_: 1 / 0), []
    monkeypatch.setattr(a, "_sleep", slept.append)
    a._settle()
    assert slept == [0.5]


# ── Ending a task ───────────────────────────────────────────────────────────

def test_corner_failsafe_ends_the_task_and_switches_control_off(agent):
    class FailSafeException(Exception):
        pass

    def observe():
        raise FailSafeException
    result = agent(observe=observe).run()
    assert result.status == "stopped" and not mouse_control.is_enabled()


def test_an_unexpected_error_is_reported(agent):
    result = agent(observe=lambda: 1 / 0).run()
    assert result.status == "failed" and "division" in result.message


def test_a_question_on_screen_is_not_answered_by_the_task(agent):
    refused = Act()
    refused.press = lambda keys: f"press FAILED: {mouse_control.WAITING_MESSAGE}"
    result = agent(act=refused, decide=lambda *a: '{"action": "press", "keys": "tab"}').run()
    assert result.status == "failed" and "answered it yourself" in result.message


def test_esc_stops_but_the_agents_own_esc_does_not(monkeypatch):
    from core import mac_support
    monkeypatch.setattr(ta.sys, "platform", "darwin")
    monkeypatch.setattr(mac_support, "key_state_reader", lambda: lambda code: code == 0x1B)
    stop = threading.Event()
    watcher = ta._EscWatcher(stop)
    watcher.muted.set()
    watcher.start()
    assert not stop.wait(0.4)
    watcher.muted.clear()
    assert stop.wait(3)
    watcher.join(3)
    monkeypatch.setattr(mac_support, "key_state_reader", lambda: None)
    ta._EscWatcher(threading.Event()).run()          # no permission to read keys: just ends


def test_own_esc_press_is_muted(agent, monkeypatch):
    monkeypatch.setattr(ta.time, "sleep", lambda s: None)
    a, seen = agent(), []
    a._esc = ta._EscWatcher(a.stop)
    a.act.press = lambda keys: seen.append(a._esc.muted.is_set()) or "ok"
    a._press("esc")
    a._press("enter")
    assert seen == [True, False] and not a._esc.muted.is_set()


def test_one_task_at_a_time_and_it_can_be_stopped(on):
    looking, done = threading.Event(), []

    def observe():
        looking.set()
        time.sleep(0.05)
        return Observation()
    kw = {"observe": observe, "decide": lambda *a: '{"action": "wait", "seconds": 5}', "act": Act(),
          "watch_esc": False, "settle": None, "log": lambda t: None}
    assert "Starting" in ta.start("task", finished=done.append, **kw)
    assert looking.wait(5) and ta.is_running()
    assert "already doing a task" in ta.start("other", **kw)
    assert ta.stop_current() is True
    ta._current["thread"].join(5)
    assert done[0].status == "stopped" and ta.stop_current() is False


@pytest.mark.parametrize("action, text", [
    ({"action": "click", "name": "OK"}, "Click 'OK'"),
    ({"action": "click", "element": 4, "clicks": 2}, "Double-click control 4"),
    ({"action": "click", "x": 1, "y": 2, "button": "right"}, "Right-click (1, 2)"),
    ({"action": "type", "text": "x" * 50}, "Type " + repr("x" * 40) + "…"),
    ({"action": "focus", "app": "code"}, "Focus code"),
    ({"action": "create_folder", "path": "p"}, "Create folder p"),
    ({"action": "find_file", "name": "f"}, "Find f"),
    ({"action": "open_url", "url": "u"}, "Open u"),
    ({"action": "wait_for", "name": "w"}, "Wait for 'w'"),
    ({"action": "scroll"}, "Scroll down"),
    ({"action": "wait"}, "Wait 2s"),
    ({"action": "dance", "step": 3, "note": "why"}, "[3] dance — why"),
])
def test_steps_are_described_in_words(action, text):
    assert ta.describe_action(action) == text


@pytest.mark.parametrize("error, words", [("503 busy", "overloaded"), ("429", "quota"), ("403", "refused"),
                                          ("no vision provider left", "no vision AI"), ("other", "other")])
def test_errors_are_short(error, words):
    assert words in ta._short_error(Exception(error))
