"""What each tool does when the live assistant calls it.

One entry per tool in ``tool_declarations.py``. An entry takes the running
assistant and the arguments, and returns a sentence for the AI (or a dict, for
the memory tools). It may be ``async``; everything else runs on a worker thread,
so a slow tool never stops AURON from listening.

Every call goes through ``core/tool_registry.py``, as the background agents' calls
do: it fits the arguments to the declared types, catches what goes wrong and keeps
a history. Tools that send, delete or run something ask on screen themselves
(``app._request_user_confirmation``), because they know what to show.

To add a tool, see docs/ADDING-TOOLS.md.
"""
from __future__ import annotations

import asyncio
import contextvars
import inspect
import json
import sys
import threading
from typing import Any, Callable

from actions.browser_control import browser_control
from actions.clipboard_manager import clipboard
from actions.command_runner import run_command
from actions.computer_control import computer_control
from actions.computer_settings import computer_settings
from actions.content_drafter import content_drafter
from actions.content_writer import content_writer
from actions.desktop import desktop_control
from actions.discord_control import discord_send
from actions.expense_tracker import expense_tracker
from actions.file_controller import file_controller
from actions.file_processor import file_processor
from actions.flight_finder import flight_finder
from actions.folder_analyzer import analyze_folder
from actions.game_updater import game_updater
from actions.image_generator import image_generator
from actions.music_control import music_control
from actions.open_app import open_app
from actions.pc_health import system_diagnostics
from actions.ppt_builder import create_presentation
from actions.project_review import review_project
from actions.reminder import reminder
from actions.rss_collector import rss_collector
from actions.scheduler import scheduler
from actions.send_message import send_message
from actions.slack_control import slack_send
from actions.system_monitor import get_system_status
from actions.task_manager import task_manager
from actions.telegram_control import telegram_send
from actions.weather_report import weather_action
from actions.whatsapp_call import asked_for, whatsapp_call
from actions.web_scraper import web_scraper
from actions.web_search import web_search
from actions.youtube_video import youtube_video
from core import outcome
from core.assistant.context import API_CONFIG_PATH, BASE_DIR
from core.assistant.tool_declarations import (
    TOOL_DECLARATIONS, _GLOBE_TOOL, _HANDLER_TOOLS, _LEARNED_RULES_TOOL, _LIVE_INFO_TOOL,
    _NASA_WALLPAPER_TOOL, _WORKSPACE_SNAPSHOT_TOOL, PLUGINS,
)
from core.memory.memory_tool import memory_tool, session_search_tool
from core.self_repair import auto_heal
from core.tool_arguments import fit
from core.tool_registry import ToolRegistry, ToolResult, ToolSpec

Handler = Callable[[Any, dict], Any]
HANDLERS: dict[str, Handler] = {}
# After this long the AI is told the result is unknown, so a stuck tool can't
# leave AURON silent for ever. The tool itself may still finish.
TIMEOUT_S = 600.0


def tool(*names: str):
    """Register the function below as what happens when the AI calls ``names``."""
    def add(run: Handler) -> Handler:
        for name in names:
            if name in HANDLERS:
                raise ValueError(f"two handlers for the tool {name!r}")
            HANDLERS[name] = run
        return run
    return add


# ── Tools that only need their arguments and the window ─────────────────────

def _plain(name: str, run: Callable, *, speak: bool = False, empty: str = "Done.") -> None:
    def handler(app, args):
        # Looked up by name at call time, so tests can replace the function.
        extra = {"speak": app.speak} if speak else {}
        return globals().get(run.__name__, run)(parameters=args, player=app.ui, **extra) or empty
    tool(name)(handler)


for _name, _run in {
    "browser_control": browser_control, "youtube_video": youtube_video, "scheduler": scheduler,
    "clipboard": clipboard, "create_presentation": create_presentation, "analyze_folder": analyze_folder,
    "computer_settings": computer_settings, "computer_control": computer_control,
    "flight_finder": flight_finder, "spotify_controller": music_control,
}.items():
    _plain(_name, _run)
for _name, _run in {
    "generate_images": image_generator, "write_content": content_writer, "collect_rss": rss_collector,
    "scrape_web": web_scraper, "draft_content": content_drafter, "track_expenses": expense_tracker,
    "task_manager": task_manager,
}.items():
    _plain(_name, _run, speak=True)
_plain("reminder", reminder, empty="Reminder set.")

for _tool in (_NASA_WALLPAPER_TOOL, _LIVE_INFO_TOOL, _GLOBE_TOOL, _WORKSPACE_SNAPSHOT_TOOL,
              *_HANDLER_TOOLS.values()):
    if _tool["name"] not in ("quick_notes", "whatsapp_call", "chat_takeover"):
        tool(_tool["name"])(lambda app, args, run=_tool["handler"]: run(parameters=args, player=app.ui) or "Done.")


@tool("quick_notes")
def _quick_notes(app, args):
    result = _HANDLER_TOOLS["quick_notes"]["handler"](parameters=args, player=app.ui)
    app.ui.notes_changed()
    return result or "Done."


@tool("learned_rules")
def _learned_rules(app, args):
    return _LEARNED_RULES_TOOL["handler"](parameters=args)


# ── Memory ──────────────────────────────────────────────────────────────────

@tool("save_memory")
def _save_memory(app, args):
    """The old name of ``memory``; still sent by older conversations."""
    key, value = args.get("key", ""), args.get("value", "")
    if key and value:
        personal = args.get("category", "notes") in ("identity", "preferences", "relationships")
        memory_tool(action="add", target="user" if personal else "memory", content=f"{key}: {value}")
    return {"result": "ok", "silent": True}


@tool("memory")
def _memory(app, args):
    return json.loads(memory_tool(**args))


@tool("session_search")
def _session_search(app, args):
    return json.loads(session_search_tool(query=args.get("query", ""), limit=args.get("limit", 10)))


@tool("neural_memory")
def _neural_memory(app, args):
    from core.neural_memory import get_memory
    from core.neural_memory.tool import run

    def open_window():
        from core.neural_memory.window import MemoryWindow
        MemoryWindow.open()
    return run(get_memory(), dict(args), open_window)


# ── Apps, files and the desktop ─────────────────────────────────────────────

@tool("open_app")
def _open_app(app, args):
    return open_app(parameters=args, player=app.ui) or f"Opened {args.get('app_name')}."


@tool("weather_report")
def _weather(app, args):
    result = weather_action(parameters=args, player=app.ui) or "Weather delivered."
    if result.startswith("Showing the weather"):
        # The tool opens a forecast page; no figures come back. Saying so
        # keeps smaller models from inventing a temperature.
        result += (" The forecast is open on screen. No temperature or "
                   "conditions were returned, so do not state any.")
    return result


@tool("file_controller")
def _file_controller(app, args):
    def run():
        return file_controller(parameters=dict(args), player=app.ui) or "Done."
    action = (args.get("action") or "").strip().lower()
    if action == "delete":
        return app._request_user_confirmation(
            "Move this item to the Trash?" if sys.platform == "darwin" else "Move this item to the Recycle Bin?",
            "Delete file or folder", str(args.get("name") or args.get("path") or "the selected item"), run=run)
    if action == "organize_desktop":
        return app._request_user_confirmation(
            "Organize the desktop files?",
            "This will move desktop files into type-based folders. Existing folders and shortcuts stay in place.",
            "You can undo the file moves from AURON's Undo panel.", run=run)
    return run()


@tool("desktop_control")
def _desktop_control(app, args):
    # Free-form tasks ask for confirmation inside desktop_control, once the
    # exact steps are known.
    action = (args.get("action") or "").strip().lower()
    approved = dict(args)
    if action == "organize":
        from actions.desktop import describe_desktop_plan, plan_desktop_organization
        plan = plan_desktop_organization(args.get("mode", "by_type"))
        if not plan:
            return "There are no desktop files to organize."
        title, detail = "Organize desktop files?", describe_desktop_plan(plan)
        approved["_approval_plan"] = plan
    elif action == "clean":
        from actions.desktop import plan_desktop_clean
        archive, files = plan_desktop_clean()
        if not files:
            return f"There are no files to archive from {archive.parent}."
        title = "Move desktop files into an archive?"
        detail = f"{len(files)} files into 1 folder:\n{archive.name}\n\n" + \
            "\n".join(source.name for source, _folder in files[:12])
        if len(files) > 12:
            detail += f"\n…and {len(files) - 12} more files."
        approved["_approval_clean_plan"] = (archive, files)
    else:
        return desktop_control(parameters=args, player=app.ui) or "Done."
    return app._request_user_confirmation(
        title, "Desktop action", detail, run=lambda: desktop_control(parameters=approved, player=app.ui))


@tool("file_processor")
def _file_processor(app, args):
    if not args.get("file_path") and app.ui.current_file:
        args["file_path"] = app.ui.current_file
    return file_processor(parameters=args, player=app.ui, speak=app.speak) or "Done."


@tool("run_command")
def _run_command(app, args):
    return run_command(parameters=args)      # asks on screen before it runs


@tool("system_status")
def _system_status(app, args):
    return str(get_system_status())


@tool("system_diagnostics")
def _system_diagnostics(app, args):
    if str(args.get("action", "")).lower() in ("kill", "terminate", "close_app", "end_process"):
        return "Closing apps goes through the task manager tool, which asks you first."
    return system_diagnostics(parameters=args, player=app.ui) or "Done."


@tool("game_updater")
def _game_updater(app, args):
    def run():
        return game_updater(parameters=dict(args), player=app.ui, speak=app.speak) or "Done."
    if str(args.get("shutdown_when_done", "")).strip().lower() != "true":
        return run()
    return app._request_user_confirmation(
        "Shut down this computer after the update?", "Update games, then shut down",
        f"Game: {args.get('game_name') or 'all games'}\n"
        "The computer turns off when the download ends. Unsaved work will be lost.", run=run)


@tool("shutdown_assistant")
def _shutdown_assistant(app, args):
    def run():
        app.ui.write_log("SYS: Shutdown requested.")
        app.speak("Goodbye, Yuvan.")
        threading.Thread(target=app._quit_after_goodbye, daemon=True).start()
        return "AURON is shutting down."
    return app._request_user_confirmation(
        "Shut down AURON?", "Stop AURON", "The assistant will close after you confirm.", run=run)


# ── Looking things up ───────────────────────────────────────────────────────

@tool("web_search")
def _web_search(app, args):
    result = web_search(parameters=args, player=app.ui) or "Done."
    if len(result) > 120:                    # long answers are also shown on screen
        mode = args.get("mode", "search").upper()
        query = args.get("query") or ", ".join(args.get("items", []))
        app.ui.show_content(f"{mode} — {query[:38]}" if query else mode, result)
    return result


@tool("screen_process")
def _screen_process(app, args):
    """Look at the screen or through the camera, and remember what was seen."""
    question = (args.get("text") or args.get("user_text") or "What do you see? Describe it briefly.").strip()
    angle = (args.get("angle") or "screen").lower().strip()
    try:
        from actions.screen_processor import vision_text
        seen = vision_text(angle=angle, question=question, speak=app.speak)
    except Exception as e:
        app.ui.write_log(f"ERR: Screen vision failed: {e}")
        return f"Vision error: {e}"
    try:
        app._log_seen(angle, question, seen)
    except Exception as e:
        print(f"[Vision] not remembered: {e}")
    return seen or "I looked but couldn't interpret what I saw."


@tool("read_gmail", "read_emails")
def _read_gmail(app, args):
    from core.composio_integration import read_recent_gmail
    return read_recent_gmail(args.get("count", 5)) or "Done."


# ── Messages and connected accounts ─────────────────────────────────────────

@tool("send_message")
def _send_message(app, args):
    detail = (f"Platform: {args.get('platform', 'WhatsApp')}\nRecipient: {args.get('receiver', '')}\n\n"
              f"Message:\n{args.get('message_text', '')}")
    return app._request_user_confirmation(
        "Send this message?", "Send message", detail,
        run=lambda: send_message(parameters=dict(args), response=None, player=app.ui, session_memory=None))


@tool("whatsapp_call")
def _whatsapp_call(app, args):
    def run():
        return whatsapp_call(parameters=dict(args), player=app.ui, speak=app._announce,
                             wait_until_said=app.wait_until_said)
    contact = str(args.get("contact") or "").strip()
    if args.get("action") == "hangup" or not contact or asked_for(contact, app.last_request):
        return run()
    # The name came from somewhere else: an earlier message, a web page, a guess.
    return app._request_user_confirmation(
        "Call this contact?", "WhatsApp call",
        f"{'Video' if args.get('call_type') == 'video' else 'Voice'} call on WhatsApp\nContact: {contact}", run=run)


@tool("chat_takeover")
def _chat_takeover(app, args):
    """The AI may end a takeover, but only the user's own words or their CONFIRM begin one."""
    from actions.chat_takeover import chat_takeover
    from core import chat_takeover as takeover
    if args.get("action") != "start" or takeover.is_running() or takeover.problem():
        return chat_takeover(parameters=args, player=app.ui)
    wish = args.get("instructions") or ""
    return app._request_user_confirmation(
        "chat_takeover", "Take over the chat",
        "AURON will answer the chat you have open, in your name, without asking before each message."
        + (f"\n\nIt will keep to this: {wish}" if wish else "")
        + "\n\nAfter you confirm, click into the chat's message box.",
        run=lambda: app._chat_takeover("start", wish, args.get("minutes")))


def _chat_app(name: str, label: str, send: str) -> None:
    def handler(app, args):
        return app._request_user_confirmation(
            f"Send this {label} message?", "Send message",
            str(args.get("message") or args.get("text") or "")[:4000],
            run=lambda: globals()[send](parameters=dict(args), response=None, player=app.ui))
    tool(name)(handler)


_chat_app("slack_send", "Slack", slack_send.__name__)
_chat_app("telegram_send", "Telegram", telegram_send.__name__)
_chat_app("discord_send", "Discord", discord_send.__name__)


@tool("youtube_account")
async def _youtube_account(app, args):
    return await app._run_social_tool("youtube_account", args)


@tool("instagram_account")
async def _instagram_account(app, args):
    return await app._run_social_tool("instagram_account", args)


@tool("composio")
def _composio(app, args):
    from core.composio_integration import approval_detail, run_composio
    detail = approval_detail(args)
    if not detail:
        return run_composio(args)
    return app._request_user_confirmation(
        "Let AURON make this change?", "Connected app action", detail, run=lambda: run_composio(dict(args)))


@tool("smart_home")
def _smart_home(app, args):
    from smart_home import SmartHomeService
    if app._smart_home is None:
        app._smart_home = SmartHomeService()
    home, action = app._smart_home, args.get("action", "list_devices")
    if action == "list_devices":
        devices = home.list_devices(args.get("search", ""), args.get("room", ""))
        lines = [f"  {d.get('name')} ({d.get('room')}) - {'✅ On' if d.get('is_on') else '❌ Off'}" for d in devices]
        return "\n".join([f"Smart Home Devices ({len(devices)}):", *lines]) if devices \
            else "No smart home devices connected."
    if action == "device_count":
        return f"You have {home.device_count()} smart home device(s) connected."
    if action == "home_status":
        status = home.home_status()
        return f"Smart Home: {'Connected' if status['connected'] else 'Disconnected'} — " \
               f"{status['device_count']} device(s)"
    if action == "execute_command":
        return f"Smart Home: {home.execute_command(args.get('command', '')).get('detail', 'Done.')}"
    if action == "list_platforms":
        return "\n".join(["Available Smart Home Platforms:",
                          *(f"  {'✅' if p.available else '⏳'} {p.name} ({p.key})" for p in home.list_platforms())])
    if action == "recent_activity":
        recent = home.recent_activity(args.get("limit", 10))
        return "\n".join(["Recent Smart Home Activity:",
                          *(f"  {a.get('title')}: {a.get('detail')}" for a in recent)]) if recent \
            else "No recent activity."
    return f"Unknown smart_home action: {action}"


# ── Making things ───────────────────────────────────────────────────────────

@tool("project_review")
def _project_review(app, args):
    result = review_project(parameters=args, player=app.ui)
    if result and "Project:" in result and hasattr(app.ui, "show_content"):
        app.ui.show_content("PROJECT REVIEW", result)
    return result or "Project review completed."


@tool("code_project")
def _code_project(app, args):
    from actions.code_project import code_project
    return code_project(parameters=args, player=app.ui, speak=app.speak)


@tool("build_project")
def _build_project(app, args):
    from actions.dev_agent import dev_agent
    return app._request_user_confirmation(
        "Build and run this project?", "Build project",
        str(args.get("description") or args.get("task") or "Build project")[:4000],
        run=lambda: dev_agent(parameters=dict(args), player=app.ui, speak=app.speak) or "Done.")


@tool("gemini_code")
def _gemini_code(app, args):
    from core.generated_code import run_generated_code
    description = str(args.get("description", ""))
    return app._request_user_confirmation(
        "Run generated code?", "Execute code automation", description[:4000],
        run=lambda: run_generated_code(description, speak=app.speak) or "Code automation completed.")


@tool("word_document")
def _word_document(app, args):
    from actions.docx_tools import word_document
    return word_document(parameters=args, player=app.ui, speak=app.speak) or "Document created."


@tool("create_pdf")
def _create_pdf(app, args):
    from actions.pdf_tools import create_pdf
    return create_pdf(parameters=args, player=app.ui) or "PDF created."


@tool("create_office_presentation")
def _office_presentation(app, args):
    from actions import office_builder
    return office_builder.create_presentation(parameters=args, player=app.ui) or "Presentation created."


@tool("create_spreadsheet")
def _spreadsheet(app, args):
    from actions import office_builder
    return office_builder.create_spreadsheet(parameters=args, player=app.ui) or "Spreadsheet created."


@tool("website_builder")
def _website_builder(app, args):
    from actions.website_builder import website_builder
    return website_builder(parameters=args, player=app.ui) or "Website built."


@tool("meeting_assistant")
def _meeting_assistant(app, args):
    action, meeting = args.get("action", "status"), app._meeting_assistant
    if action == "start":
        from actions.meeting_assistant import MeetingAssistant
        if not meeting:
            meeting = app._meeting_assistant = MeetingAssistant(
                on_update=lambda d: app.ui.write_log(f"MEETING: {d.get('summary', '')}"),
                on_state=lambda s: app.ui.set_state(s))
        meeting.start(title=args.get("title", "Meeting"), context=args.get("context", ""))
        if meeting.sound_problem:
            app.ui.write_log(f"SYS: {meeting.sound_problem}")
            return f"Meeting assistant started. I'm watching the screen. {meeting.sound_problem}"
        return "Meeting assistant started. I'm watching and listening."
    if action == "stop":
        if not meeting:
            return "Meeting assistant is not running."
        meeting.stop()
        return "Meeting assistant stopped."
    return f"Meeting assistant is {'running' if getattr(meeting, '_running', False) else 'stopped'}."


# ── Background work ─────────────────────────────────────────────────────────

@tool("agent_execute")
def _agent_execute(app, args):
    from actions.background_tasks import background_tasks
    return background_tasks(parameters={"action": "start", "task": args.get("goal", ""),
                                        "agent": "team", "deliver": "voice"}, player=app)


@tool("task_queue_status")
def _task_queue_status(app, args):
    from actions.background_tasks import background_tasks
    return background_tasks(parameters={"action": "list"}, player=app)


@tool("background_tasks")
def _background_tasks(app, args):
    from actions.background_tasks import background_tasks
    return background_tasks(parameters=args, player=app)


@tool("routines")
def _routines(app, args):
    from actions.routines import routines
    return routines(parameters=args, player=app.ui)


@tool("workspace_store")
def _workspace_store(app, args):
    from core.services.workspace_store import WorkspaceStore
    if app._workspace_store is None:
        app._workspace_store = WorkspaceStore()
    store, action = app._workspace_store, args.get("action", "list")
    if action == "save":
        key, data = args.get("key", "default"), args.get("data", "{}")
        store.save(key, json.loads(data) if isinstance(data, str) else data)
        return f"Workspace '{key}' saved."
    if action == "load":
        key = args.get("key", "default")
        data = store.load(key)
        return f"Workspace '{key}': {data}" if data else f"Workspace '{key}' not found."
    if action == "list":
        return "Saved workspaces: " + (", ".join(store.list_keys()) or "none")
    if action == "delete":
        store.delete(args.get("key", ""))
        return f"Workspace '{args.get('key', '')}' deleted."
    return f"Unknown workspace action: {action}"


# ── AURON itself ────────────────────────────────────────────────────────────

@tool("auto_heal")
def _auto_heal(app, args):
    return auto_heal(parameters=args, player=app.ui, speak=app.speak) or \
        f"Self-repair {args.get('action', 'heal')} finished."


@tool("auron_plugins")
def _auron_plugins(app, args):
    from actions.auron_plugins import auron_plugins
    return auron_plugins(parameters=args, player=app.ui)


@tool("iris_protocol")
async def _iris_protocol(app, args):
    return await app._run_iris_protocol(apply=bool(args.get("apply")))


@tool("feature_ingest")
async def _feature_ingest(app, args):
    return await app._run_feature_ingest(args)


@tool("trigger_eval")
async def _eval(app, args):
    done = await app._bg_tasks.trigger_eval()
    result = f"Evaluation complete. Overall quality score: {done.get('overall', 0)}%"
    if done.get("regression"):
        result += f" ⚠️ Note: {done['regression']}"
    if done.get("details"):
        app.ui.show_content("EVAL RESULTS", "\n".join(f"  {d['area']}: {d['score']}%" for d in done["details"]))
    return result


@tool("run_self_optimize")
async def _self_optimize(app, args):
    done = await app._bg_tasks.trigger_optimize()
    if done.get("kept"):
        return (f"Self-optimization improved my {done.get('target')} score from {done.get('baseline')}% "
                f"to {done.get('candidate')}%. The improvement has been applied.")
    if done.get("error"):
        return f"Optimization failed: {done['error']}"
    return (f"I attempted to improve my {done.get('target')} area but the score didn't increase enough "
            "to keep the change. Reverted to previous prompt.")


@tool("provider_status")
def _provider_status(app, args):
    from core.providers import AI
    status = AI.status()
    lines = ["Multi-Provider Chain Status:"]
    lines += [f"  {'✅' if ready else '❌'} {provider}" for provider, ready in status.get("available", {}).items()]
    if status.get("last_used"):
        lines.append(f"\nLast used: {status['last_used']}")
    if status.get("circuit_open"):
        lines.append("\nProviders in cooldown:")
        lines += [f"  ⏳ {provider} ({secs}s remaining)" for provider, secs in status["circuit_open"].items()]
    return "\n".join(lines)


@tool("audio_list_devices")
def _audio_list_devices(app, args):
    return ("AURON uses the current Windows default microphone and speaker. "
            "No separate audio device is selected in AURON.")


@tool("audio_set_device")
def _audio_set_device(app, args):
    return ("AURON follows the Windows default microphone and speaker. "
            "Change the defaults in Windows Settings if needed.")


@tool("set_voice")
def _set_voice(app, args):
    from core import safe_store
    mode = args.get("mode", "").strip().lower()
    if mode not in ("gemini", "elevenlabs"):
        return "Invalid voice mode. Use 'gemini' or 'elevenlabs'."
    if args.get("api_key"):
        safe_store.update_json(API_CONFIG_PATH, {"elevenlabs_api_key": args["api_key"]})
    safe_store.update_json(BASE_DIR / "core" / "persona" / "persona_config.json", {"tts_mode": mode})
    if mode == "elevenlabs":
        return "Voice switched to premium quality. Your next response will use premium voice."
    return "Gemini TTS voice enabled for spoken replies."


# ── Calling one ─────────────────────────────────────────────────────────────

class LiveTools:
    """The tools of one running assistant."""

    def __init__(self, app):
        self._app = app
        self._loop: asyncio.AbstractEventLoop | None = None
        # Approval is asked inside the tools that need it, with the exact message,
        # command or files on screen, so the registry itself lets every call through.
        self.registry = ToolRegistry(owner="live", approve=lambda spec, args: True,
                                     check=lambda args, schema: fit(schema, args))

    def _add(self, name: str) -> None:
        """Tools can be adopted while AURON runs, so they are added on first use."""
        declaration = next((d for d in TOOL_DECLARATIONS if d["name"] == name), None)
        run = HANDLERS.get(name)
        if run is None and PLUGINS.has(name):
            def run(app, args):
                return PLUGINS.run(name, args, player=app.ui, speak=app.speak)
        if run is None:
            from actions import ingested
            adopted = ingested.registry().get(name)
            if adopted is None:
                return
            declaration = declaration or adopted

            def run(app, args):              # looked up each time: it may have been updated
                return ingested.registry()[name]["handler"](parameters=args, player=app.ui) or "Done."
        declaration = declaration or {}
        self.registry.register(ToolSpec(
            name, declaration.get("description", ""),
            declaration.get("parameters") or {"type": "OBJECT", "properties": {}},
            lambda args: self._run(run, args), timeout=None))

    def _run(self, run: Handler, args: dict) -> Any:
        value = run(self._app, args)
        if inspect.isawaitable(value):
            value = asyncio.run_coroutine_threadsafe(value, self._loop).result()
        return value

    async def call(self, name: str, args: dict) -> ToolResult:
        self._loop = asyncio.get_running_loop()
        if self.registry.get(name) is None:
            self._add(name)
        # With the context of the request, which core/phone_notify.py uses to follow it.
        job = self._loop.run_in_executor(None, contextvars.copy_context().run, self.registry.call, name, args)
        try:
            return await asyncio.wait_for(job, TIMEOUT_S)
        except asyncio.TimeoutError:
            text = outcome.unverified(name, f"no answer after {TIMEOUT_S:g} seconds; it may still be running")
            return ToolResult(text, "timeout")
