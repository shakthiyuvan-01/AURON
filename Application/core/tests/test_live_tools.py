"""What each tool does when the running assistant calls it.

The programs, websites and files behind the tools are replaced: these tests check
that a call reaches the right one, that risky ones ask first, and what the AI is told.
"""
import asyncio
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # as main.py is started

try:
    from core import main as auron_main
    from core.assistant import live_tools
except BaseException as _error:               # GUI packages or a display missing
    pytest.skip(f"core.main cannot be imported here: {_error!r}"[:200], allow_module_level=True)

from core.tool_registry import ToolRegistry, ToolSpec  # noqa: E402

QUIET = "THIS PROGRAM WAS NOT STARTED"


@pytest.fixture
def app():
    app = mock.MagicMock()
    app.ui.muted, app.ui.current_file = False, None
    app._smart_home = app._workspace_store = app._meeting_assistant = app._live_tools = None
    app.asked = []

    def ask(key, title, detail, run):
        app.asked.append(NS(title=title, detail=detail, run=run))
        return "ASKED"
    app._request_user_confirmation = ask
    with mock.patch("core.companion.get_companion", side_effect=RuntimeError("not in tests")), \
            mock.patch("core.telemetry.log_event"):
        yield app


def respond(app, name, /, **args):
    call = NS(id="1", name=name, args=args)
    return asyncio.run(auron_main.JarvisLive._execute_tool(app, call)).response


def run(app, name, /, **args):
    return respond(app, name, **args)["result"]


def replace(monkeypatch, name, result=None, where=live_tools):
    """Swap a program for one that notes how it was called."""
    calls = []

    def program(*args, **kwargs):
        calls.append(NS(args=args, thread=threading.current_thread(), **kwargs))
        return result
    program.__name__ = name
    monkeypatch.setattr(where, name, program)
    return calls


def test_every_declared_tool_has_exactly_one_handler():
    from actions import ingested
    declared = {d["name"] for d in auron_main.TOOL_DECLARATIONS}
    assert declared - set(live_tools.HANDLERS) - set(ingested.registry()) == set()
    assert set(live_tools.HANDLERS) - declared == set()
    with pytest.raises(ValueError, match="two handlers"):
        live_tools.tool("memory")(lambda app, args: "")


@pytest.mark.parametrize("name, program", [
    ("browser_control", "browser_control"), ("youtube_video", "youtube_video"), ("scheduler", "scheduler"),
    ("clipboard", "clipboard"), ("create_presentation", "create_presentation"),
    ("analyze_folder", "analyze_folder"), ("computer_settings", "computer_settings"),
    ("computer_control", "computer_control"), ("flight_finder", "flight_finder"),
    ("spotify_controller", "music_control"), ("generate_images", "image_generator"),
    ("write_content", "content_writer"), ("collect_rss", "rss_collector"), ("scrape_web", "web_scraper"),
    ("draft_content", "content_drafter"), ("track_expenses", "expense_tracker"), ("task_manager", "task_manager"),
    ("reminder", "reminder"), ("open_app", "open_app"), ("project_review", "review_project"),
    ("auto_heal", "auto_heal"), ("file_processor", "file_processor"), ("file_controller", "file_controller"),
    ("desktop_control", "desktop_control"), ("system_diagnostics", "system_diagnostics"),
    ("game_updater", "game_updater"),
])
def test_a_call_reaches_its_program(app, monkeypatch, name, program):
    calls = replace(monkeypatch, program, "it worked")
    assert run(app, name, action="status") == "it worked"
    assert calls[0].parameters["action"] == "status" and calls[0].player is app.ui
    assert calls[0].thread is not threading.main_thread(), "a slow tool would stop AURON from listening"
    assert app.asked == [] and app.ui.set_state.call_args_list[-1] == mock.call("LISTENING")


@pytest.mark.parametrize("name, where, program", [
    ("code_project", "actions.code_project", "code_project"), ("word_document", "actions.docx_tools", "word_document"),
    ("create_pdf", "actions.pdf_tools", "create_pdf"),
    ("create_office_presentation", "actions.office_builder", "create_presentation"),
    ("create_spreadsheet", "actions.office_builder", "create_spreadsheet"),
    ("website_builder", "actions.website_builder", "website_builder"),
    ("routines", "actions.routines", "routines"), ("auron_plugins", "actions.auron_plugins", "auron_plugins"),
    ("background_tasks", "actions.background_tasks", "background_tasks"),
])
def test_a_call_reaches_a_program_that_loads_on_first_use(app, monkeypatch, name, where, program):
    module = pytest.importorskip(where)
    calls = replace(monkeypatch, program, "it worked", where=module)
    assert run(app, name, action="list") == "it worked"
    assert calls[0].parameters == {"action": "list"}


@pytest.mark.parametrize("name", sorted({"globe_view", "live_info", "nasa_wallpaper", "workspace_snapshot",
                                         *live_tools._HANDLER_TOOLS}))
def test_a_tool_with_its_own_handler_is_declared_by_it(name):
    declared = next(d for d in auron_main.TOOL_DECLARATIONS if d["name"] == name)
    assert name in live_tools.HANDLERS and declared["parameters"]["type"].upper() == "OBJECT"


# ── Asking first ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, args, program, shown", [
    ("send_message", {"receiver": "Mum", "message_text": "On my way"}, "send_message", "On my way"),
    ("slack_send", {"message": "Hello team"}, "slack_send", "Hello team"),
    ("telegram_send", {"text": "Hello you"}, "telegram_send", "Hello you"),
    ("discord_send", {"message": "Hello all"}, "discord_send", "Hello all"),
    ("file_controller", {"action": "delete", "name": "old.txt"}, "file_controller", "old.txt"),
    ("file_controller", {"action": "organize_desktop"}, "file_controller", "Undo"),
    ("game_updater", {"shutdown_when_done": True, "game_name": "Chess"}, "game_updater", "Chess"),
])
def test_nothing_happens_until_the_person_agrees(app, monkeypatch, name, args, program, shown):
    calls = replace(monkeypatch, program, "done")
    assert run(app, name, **args) == "ASKED"
    assert calls == [] and shown in app.asked[0].detail
    assert app.asked[0].run() == "done"
    assert calls[0].parameters == args


@pytest.mark.parametrize("name, args, where, program", [
    ("build_project", {"description": "a clock"}, "actions.dev_agent", "dev_agent"),
    ("gemini_code", {"description": "a clock"}, "core.generated_code", "run_generated_code"),
])
def test_generated_programs_ask_first(app, monkeypatch, name, args, where, program):
    calls = replace(monkeypatch, program, "built", where=pytest.importorskip(where))
    assert run(app, name, **args) == "ASKED"
    assert calls == [] and app.asked[0].detail == "a clock"
    assert app.asked[0].run() == "built"


def test_desktop_cleanup_shows_the_files_first(app, monkeypatch, tmp_path):
    from actions import desktop
    calls = replace(monkeypatch, "desktop_control", "tidy")
    files = [(tmp_path / f"{n}.txt", tmp_path) for n in range(14)]
    monkeypatch.setattr(desktop, "plan_desktop_clean", lambda: (tmp_path / "Archive", files))
    assert run(app, "desktop_control", action="clean") == "ASKED"
    assert "0.txt" in app.asked[0].detail and "and 2 more files" in app.asked[0].detail
    assert calls == [] and app.asked[0].run() == "tidy"
    assert calls[0].parameters["_approval_clean_plan"] == (tmp_path / "Archive", files)

    monkeypatch.setattr(desktop, "plan_desktop_organization", lambda mode: ["plan"])
    monkeypatch.setattr(desktop, "describe_desktop_plan", lambda plan: "the plan")
    assert run(app, "desktop_control", action="organize") == "ASKED"
    assert app.asked[1].detail == "the plan"

    monkeypatch.setattr(desktop, "plan_desktop_clean", lambda: (tmp_path / "Archive", []))
    monkeypatch.setattr(desktop, "plan_desktop_organization", lambda mode: [])
    assert "no files to archive" in run(app, "desktop_control", action="clean")
    assert "no desktop files" in run(app, "desktop_control", action="organize")
    assert len(app.asked) == 2


def test_closing_auron_asks_first(app):
    assert run(app, "shutdown_assistant") == "ASKED"
    app._quit_after_goodbye.assert_not_called()
    assert "shutting down" in app.asked[0].run()
    app.speak.assert_called_once()


def test_closing_a_program_is_left_to_the_tool_that_asks(app, monkeypatch):
    calls = replace(monkeypatch, "system_diagnostics", QUIET)
    assert "task manager" in run(app, "system_diagnostics", action="kill")
    assert calls == []


def test_a_call_the_user_did_not_ask_for_waits_for_them(app, monkeypatch):
    calls = replace(monkeypatch, "whatsapp_call", "OPENING")
    app.last_request = "call mum on whatsapp"
    assert run(app, "whatsapp_call", contact="Mum") == "OPENING" and app.asked == []
    assert calls[0].speak is app._announce and calls[0].wait_until_said is app.wait_until_said
    app.last_request = "what does this page say?"
    assert run(app, "whatsapp_call", contact="Raju", call_type="video") == "ASKED" and len(calls) == 1
    assert "Video call" in app.asked[0].detail and "Raju" in app.asked[0].detail
    assert run(app, "whatsapp_call", action="hangup") == "OPENING"


# ── What the AI is told ─────────────────────────────────────────────────────

def test_the_memory_tools_answer_in_fields(app, monkeypatch):
    saved = []
    monkeypatch.setattr(live_tools, "memory_tool", lambda **a: saved.append(a) or '{"success": true}')
    monkeypatch.setattr(live_tools, "session_search_tool", lambda **a: '{"found": 1}')
    assert respond(app, "memory", action="add", content="x") == {"success": True}
    assert respond(app, "session_search", query="x") == {"found": 1}
    assert respond(app, "save_memory", category="identity", key="name", value="Yuvan") == {"result": "ok",
                                                                                         "silent": True}
    assert saved[1] == {"action": "add", "target": "user", "content": "name: Yuvan"}


def test_a_weather_page_is_not_read_as_figures(app, monkeypatch):
    replace(monkeypatch, "weather_action", "Showing the weather for Oslo.")
    assert "do not state any" in run(app, "weather_report", city="Oslo")


def test_long_search_answers_are_shown_on_screen(app, monkeypatch):
    replace(monkeypatch, "web_search", "x" * 200)
    run(app, "web_search", query="cats")
    app.ui.show_content.assert_called_once_with("SEARCH — cats", "x" * 200)


def test_a_dropped_file_is_used_when_none_is_named(app, monkeypatch):
    calls = replace(monkeypatch, "file_processor", "read")
    app.ui.current_file = "report.pdf"
    run(app, "file_processor", action="summarize")
    assert calls[0].parameters["file_path"] == "report.pdf"


def test_looking_at_the_screen(app, monkeypatch):
    from actions import screen_processor
    monkeypatch.setattr(screen_processor, "vision_text", lambda **_: "A blue window.")
    app._log_seen.side_effect = OSError("full")
    assert run(app, "screen_process", text="what is this") == "A blue window."

    def broken(**_):
        raise RuntimeError("no camera")
    monkeypatch.setattr(screen_processor, "vision_text", broken)
    assert run(app, "screen_process") == "Vision error: no camera"


def test_provider_status_answers_under_its_own_name(app, monkeypatch):
    """It used to answer under the last provider's name, which the AI could not match."""
    from core.providers import AI
    monkeypatch.setattr(AI, "status", lambda: {"available": {"gemini": True, "groq": False}, "last_used": "gemini",
                                               "circuit_open": {"groq": 30}})
    answer = asyncio.run(auron_main.JarvisLive._execute_tool(app, NS(id="1", name="provider_status", args={})))
    assert answer.name == "provider_status"
    for part in ("✅ gemini", "❌ groq", "Last used: gemini", "30s remaining"):
        assert part in answer.response["result"]


def test_smart_home(app):
    home = app._smart_home = mock.MagicMock()
    home.list_devices.return_value = []
    assert "No smart home devices" in run(app, "smart_home")
    home.list_devices.return_value = [{"name": "Lamp", "room": "Hall", "is_on": True}]
    assert "Lamp (Hall) - ✅ On" in run(app, "smart_home", action="list_devices")
    home.device_count.return_value = 2
    assert "2 smart home" in run(app, "smart_home", action="device_count")
    home.home_status.return_value = {"connected": False, "device_count": 0}
    assert "Disconnected" in run(app, "smart_home", action="home_status")
    home.execute_command.return_value = {"detail": "Lamp on"}
    assert run(app, "smart_home", action="execute_command", command="lamp on") == "Smart Home: Lamp on"
    home.list_platforms.return_value = [NS(available=True, name="Hue", key="hue")]
    assert "Hue (hue)" in run(app, "smart_home", action="list_platforms")
    home.recent_activity.return_value = []
    assert run(app, "smart_home", action="recent_activity") == "No recent activity."
    assert "Unknown" in run(app, "smart_home", action="dance")


def test_saved_workspaces(app):
    store = app._workspace_store = mock.MagicMock()
    store.list_keys.return_value = []
    assert run(app, "workspace_store") == "Saved workspaces: none"
    run(app, "workspace_store", action="save", key="work", data='{"a": 1}')
    store.save.assert_called_once_with("work", {"a": 1})
    store.load.return_value = None
    assert "not found" in run(app, "workspace_store", action="load", key="work")
    assert "deleted" in run(app, "workspace_store", action="delete", key="work")
    assert "failed" in run(app, "workspace_store", action="save", data="not json")


def test_meetings(app, monkeypatch):
    module = pytest.importorskip("actions.meeting_assistant")
    assert run(app, "meeting_assistant") == "Meeting assistant is stopped."
    assert "not running" in run(app, "meeting_assistant", action="stop")
    monkeypatch.setattr(module, "MeetingAssistant", mock.MagicMock())
    assert "started" in run(app, "meeting_assistant", action="start", title="Plans")
    app._meeting_assistant.start.assert_called_once_with(title="Plans", context="")
    assert run(app, "meeting_assistant", action="stop") == "Meeting assistant stopped."


# ── Tools that wait for other work ──────────────────────────────────────────

@pytest.mark.parametrize("name, method, answer, said", [
    ("trigger_eval", "trigger_eval", {"overall": 80, "regression": "slower",
                                      "details": [{"area": "memory", "score": 80}]}, "80%"),
    ("run_self_optimize", "trigger_optimize", {"kept": True, "target": "tone"}, "improved my tone"),
    ("run_self_optimize", "trigger_optimize", {"error": "offline"}, "Optimization failed: offline"),
    ("run_self_optimize", "trigger_optimize", {"target": "tone"}, "Reverted"),
])
def test_waiting_tools_run_on_the_assistants_own_loop(app, name, method, answer, said):
    threads = []

    async def work():
        threads.append(threading.current_thread())
        return answer
    setattr(app._bg_tasks, method, work)
    assert said in run(app, name)
    assert threads == [threading.current_thread()]


@pytest.mark.parametrize("name, method", [
    ("youtube_account", "_run_social_tool"), ("instagram_account", "_run_social_tool"),
    ("iris_protocol", "_run_iris_protocol"), ("feature_ingest", "_run_feature_ingest"),
])
def test_the_assistants_own_tools(app, name, method):
    setattr(app, method, mock.AsyncMock(return_value="ready"))
    assert run(app, name) == "ready"


# ── When something goes wrong ───────────────────────────────────────────────

def test_unknown_tools_and_adopted_ones(app, monkeypatch):
    from actions import ingested
    assert run(app, "no_such_tool") == "Unknown tool: no_such_tool"
    adopted = {"greet": {"name": "greet", "description": "d", "handler": lambda parameters, player: "hello"}}
    monkeypatch.setattr(ingested, "registry", lambda: adopted)
    assert run(app, "greet") == "hello"
    adopted["greet"]["handler"] = lambda parameters, player: "hello again"
    assert run(app, "greet") == "hello again"


def test_a_failure_is_logged_spoken_and_explained(app, monkeypatch):
    def crash(**_):
        raise OSError("disk full")
    monkeypatch.setattr(live_tools, "open_app", crash)
    with mock.patch("core.telemetry.log_failure") as logged:
        assert run(app, "open_app", app_name="x") == "Tool 'open_app' failed: disk full"
    assert logged.call_args.kwargs == {"tool": "open_app"}
    app.speak_error.assert_called_once()
    assert app._live_tools.registry.history()[-1]["status"] == "failed"


def test_a_stuck_tool_does_not_silence_auron(app, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(live_tools, "TIMEOUT_S", 0.05)
    monkeypatch.setattr(live_tools, "open_app", lambda **_: release.wait(5) and "opened")

    async def call():
        began = time.monotonic()
        answer = await auron_main.JarvisLive._execute_tool(app, NS(id="1", name="open_app", args={"app_name": "x"}))
        waited = time.monotonic() - began
        release.set()
        return answer.response["result"], waited
    result, waited = asyncio.run(call())
    assert "may still be running" in result and "failed" not in result and waited < 2


def test_a_tool_without_a_timeout_runs_on_the_callers_thread():
    seen = []
    registry = ToolRegistry(approve=lambda spec, args: True)
    registry.register(ToolSpec("a", "d", {"type": "OBJECT"}, lambda args: seen.append(threading.current_thread()),
                               timeout=None))
    assert registry.call("a").status == "ok" and seen == [threading.current_thread()]
