"""What the AI may not do by itself: type, answer its own question, change connected apps,
write outside a project or read AURON's keys from generated code."""
import json
import sys
from types import SimpleNamespace

import pytest

from core import confirm, mouse_control
from core.composio_integration import approval_detail
from core.safe_paths import inside


@pytest.fixture
def keys(monkeypatch):
    """A keyboard that records instead of typing."""
    sent = []

    class Keyboard(SimpleNamespace):
        def __getattr__(self, name):
            return lambda *a, **k: sent.append((name, a))
    fake = Keyboard(FAILSAFE=True, PAUSE=0)
    monkeypatch.setitem(sys.modules, "pyautogui", fake)
    from actions import computer_settings
    monkeypatch.setattr(computer_settings, "pyautogui", fake, raising=False)
    mouse_control.set_enabled(False)
    confirm._pending = None
    yield sent
    mouse_control.set_enabled(False)
    confirm._pending = None


@pytest.fixture
def waiting_question(keys, monkeypatch):
    monkeypatch.setattr(confirm, "_show_cb", lambda *_: None)
    confirm.request("t", "Run this command?", "", lambda: "ran")
    mouse_control.set_enabled(True)
    return keys


COMPUTER_CONTROL = [
    {"action": "hotkey", "keys": "win+r"}, {"action": "press", "key": "enter"},
    {"action": "type", "text": "calc"}, {"action": "smart_type", "text": "calc"},
    {"action": "paste", "text": "calc"}, {"action": "clear_field"},
    {"action": "click", "x": 1, "y": 1},
]
COMPUTER_SETTINGS = [
    {"action": "open_run"}, {"action": "type_text", "value": "calc"},
    {"action": "press_key", "value": "enter"}, {"action": "enter"}, {"action": "paste"},
]


def _both():
    from actions.computer_control import computer_control
    from actions.computer_settings import computer_settings
    return [(computer_control, p) for p in COMPUTER_CONTROL] + [(computer_settings, p) for p in COMPUTER_SETTINGS]


def test_typing_needs_the_computer_control_switch(keys):
    for tool, params in _both():
        assert tool(dict(params)) == mouse_control.OFF_MESSAGE, params
    assert keys == []


def test_the_ai_cannot_answer_its_own_question(waiting_question):
    for tool, params in _both():
        assert tool(dict(params)) == mouse_control.WAITING_MESSAGE, params
    with pytest.raises(mouse_control.MouseControlOff):
        mouse_control.click()
    assert waiting_question == []
    assert confirm.pending_title() == "Run this command?"


def test_the_screen_agent_waits_for_the_question_too(waiting_question):
    from core import screenact
    if not screenact._HAS_PYAUTOGUI:
        pytest.skip("pyautogui is not installed")
    assert screenact.available() == (False, mouse_control.WAITING_MESSAGE)


def test_typing_works_with_the_switch_on(keys):
    from actions.computer_control import computer_control
    mouse_control.set_enabled(True)
    assert computer_control({"action": "press", "key": "enter"}) == "Pressed enter."
    assert ("press", ("enter",)) in keys


@pytest.mark.parametrize("slug", ["GMAIL_FETCH_EMAILS", "GOOGLECALENDAR_EVENTS_LIST", "GITHUB_GET_A_REPOSITORY"])
def test_reading_a_connected_app_does_not_ask(slug):
    assert approval_detail({"action": "execute", "tool_slug": slug}) == ""


@pytest.mark.parametrize("slug", ["GMAIL_SEND_EMAIL", "GITHUB_CREATE_AN_ISSUE", "googledrive_delete_file",
                                  "GMAIL_GET_AND_DELETE_EMAIL", "SOMEAPP_DO_THING", ""])
def test_changing_a_connected_app_asks_with_everything_shown(slug):
    detail = approval_detail({"action": "Execute", "tool_slug": slug, "arguments": {"to": "a@example.com"}})
    assert slug.upper() in detail and "a@example.com" in detail


def test_cut_arguments_say_so():
    detail = approval_detail({"action": "execute", "tool_slug": "GMAIL_SEND_EMAIL",
                              "arguments": json.dumps({"body": "x" * 9000})})
    assert "more characters are not shown" in detail


def test_looking_around_does_not_ask():
    for action in ("status", "search", "connect", ""):
        assert approval_detail({"action": action, "tool_slug": "GMAIL_SEND_EMAIL"}) == ""


@pytest.mark.parametrize("name", ["../evil.py", "a/../../evil.py", "..\\..\\evil.py", "/etc/passwd", "", "."])
def test_generated_files_stay_in_their_project(tmp_path, name):
    with pytest.raises(ValueError):
        inside(tmp_path / "project", name)


def test_generated_files_in_subfolders_are_fine(tmp_path):
    assert inside(tmp_path, "src\\app.py") == tmp_path.resolve() / "src" / "app.py"


def test_website_files_cannot_leave_the_project(tmp_path, monkeypatch):
    from actions import website_builder as wb
    project = tmp_path / "site"
    project.mkdir()
    monkeypatch.setattr(wb, "_get_api_key", lambda: "k")
    monkeypatch.setattr(wb, "_resolve_project_dir", lambda _p: project)
    monkeypatch.setattr(wb, "_generate_code_bundle", lambda _p: {"files": {"../evil.txt": "x"}})
    with pytest.raises(ValueError):
        wb.website_builder({})
    assert not (tmp_path / "evil.txt").exists()


def test_wallpaper_is_only_fetched_from_the_web():
    pytest.importorskip("pyautogui")
    from actions.desktop import set_wallpaper_from_url
    assert "web address" in set_wallpaper_from_url("file:///etc/passwd")
