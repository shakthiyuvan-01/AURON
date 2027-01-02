"""core/permissions.py — what the user lets AURON use: screen, camera, microphone, files and messages.

Everything is allowed until the user switches it off in Settings > Permissions.
Only that page changes a switch: there is no tool for it, so neither the AI nor a
web page it reads can switch something back on.

A switch is enforced twice. The tool registry refuses a tool that needs what is
off, which covers the live assistant, short commands and background agents. The
functions that take the picture, open the camera or the microphone, or reach a
mailbox ask again (``require``), so a feature that uses no tool, or a tool added
later, is stopped too. What is already running stops within seconds.

Two things are left alone because the user set them up as a way in: the face
lock uses the camera before AURON starts, and a Telegram, Discord or Slack bot
of the user's own still takes their requests.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from core.safe_store import load_json, update_json

_KEY = "switched_off"

SCREEN, CAMERA, MICROPHONE, FILES, MESSAGES = "screen", "camera", "microphone", "files", "messages"


@dataclass(frozen=True)
class Kind:
    name: str
    icon: str
    title: str            # also how AURON calls it: "access to the camera"
    about: str


KINDS = (
    Kind(SCREEN, "monitor", "the screen",
         "Look at the screen and read what is in your windows. Clicking and typing have their own "
         "Computer control switch."),
    Kind(CAMERA, "camera", "the camera",
         "Look through the webcam and follow hand gestures. The face lock keeps working."),
    Kind(MICROPHONE, "mic", "the microphone",
         "Hear you, and listen to calls in meeting mode. You can still type."),
    Kind(FILES, "folder", "your files",
         "Find, read, make, change and delete files, and run commands and code."),
    Kind(MESSAGES, "message", "your messages",
         "Read your email and chats, send messages and call people. This covers the apps in Composio."),
)
_TITLES = {kind.name: kind.title for kind in KINDS}


class SwitchedOff(RuntimeError):
    """The user has switched this off. Its text can be read out.

    Not a PermissionError: that is an OSError, which file and device code often ignores.
    """


def path() -> Path:
    """In the user's data folder, because a Mac update replaces AURON's own folder."""
    from core.user_paths import get_user_data_dir
    return get_user_data_dir() / "permissions.json"


# ── The switches ────────────────────────────────────────────────────────────

_lock = threading.Lock()
_off: frozenset[str] | None = None         # None until the file could be read


def _read() -> frozenset[str]:
    global _off
    with _lock:
        if _off is None:
            try:
                saved = load_json(path()).get(_KEY)
            except OSError:
                return frozenset(_TITLES)   # can't tell what the user chose, so nothing for now
            _off = frozenset(saved if isinstance(saved, list) else ()) & frozenset(_TITLES)
        return _off


def allowed(kind: str) -> bool:
    return kind not in _read()


def switch(choices: dict[str, bool]) -> None:
    """Save {kind: allowed}. Called by the Settings page and by nothing else."""
    global _off
    off = set(_read())
    for kind, on in choices.items():
        if kind in _TITLES:
            (off.discard if on else off.add)(kind)
    update_json(path(), {_KEY: sorted(off)})
    with _lock:
        _off = frozenset(off)


def off_message(*kinds: str) -> str:
    """Why this is not possible, or "" when all of ``kinds`` are allowed."""
    off = [_TITLES[kind] for kind in kinds if not allowed(kind)]
    if not off:
        return ""
    return (f"Access to {' and '.join(off)} is switched off. "
            "You can switch it on in Settings > Permissions.")


def require(*kinds: str) -> None:
    message = off_message(*kinds)
    if message:
        raise SwitchedOff(message)


# ── What each tool needs ────────────────────────────────────────────────────

_ALWAYS = {
    **dict.fromkeys((
        "analyze_folder", "build_project", "code_project", "create_office_presentation", "create_pdf",
        "create_presentation", "create_spreadsheet", "desktop_control", "feature_ingest", "file_controller",
        "file_processor", "folder_organizer", "gemini_code", "generate_images", "knowledge_galaxy",
        "project_check", "project_review", "run_command", "website_builder", "word_document",
        "write_content"), (FILES,)),
    **dict.fromkeys((
        "discord_send", "read_emails", "read_gmail", "send_message", "slack_send", "telegram_send",
        "whatsapp_call"), (MESSAGES,)),
    "screen_agent": (SCREEN,),
}

# These need something for some of what they do. An argument the AI left out counts as "".
_SOMETIMES = {
    "auron_plugins": lambda a: (FILES,) if a("action") == "disk_map" else (),
    "background_tasks": lambda a: (FILES,) if a("file_path") else (),
    "browser_control": lambda a: (FILES,) if a("url").startswith("file:") else (),
    "chat_takeover": lambda a: () if a("action") in ("stop", "status") else (SCREEN, MESSAGES),
    "composio": lambda a: (MESSAGES,) if a("action") == "execute" else (),
    "computer_control": lambda a: (SCREEN,) if a("action") in (
        "screenshot", "screen_find", "screen_click") else (),
    "design_3d": lambda a: (FILES,) if a("action") in ("save", "load", "export", "import") else (),
    "food_nutrition": lambda a: (FILES,) if a("path") else (SCREEN,) if a("source") == "screen" else (CAMERA,),
    "instagram_account": lambda a: (MESSAGES,) if a("action") == "dms" else (),
    "meeting_assistant": lambda a: (SCREEN, MICROPHONE) if a("action") == "start" else (),
    "screen_process": lambda a: (CAMERA,) if a("angle") == "camera" else (SCREEN,),
    "track_expenses": lambda a: (MESSAGES,) if a("action") == "sync" else (),
    "youtube_account": lambda a: (FILES,) if a("action") == "upload" else (),
}

# Looked at, and needs none of them. A new tool must be added to one of the three
# (core/tests/test_permissions.py), so that nobody forgets to ask the question.
NEEDS_NOTHING = frozenset((
    "agent_execute", "app_control", "audio_list_devices", "audio_set_device", "auron_performance",
    "auto_heal", "clipboard", "collect_rss", "computer_settings", "draft_content", "flight_finder",
    "game_updater", "globe_view", "iris_protocol", "learned_rules", "live_info", "memory",
    "nasa_wallpaper", "neural_memory", "open_app", "pronunciation", "provider_status", "quick_notes",
    "reminder", "routines", "run_self_optimize", "save_memory", "scheduler", "scrape_web",
    "self_improve", "session_search", "set_voice", "shutdown_assistant", "smart_home",
    "spotify_controller", "system_diagnostics", "system_status", "task_manager", "task_queue_status",
    "trigger_eval", "video_player", "weather_report", "web_search", "workspace_snapshot",
    "workspace_store", "youtube_video",
))


def needed(tool: str, args: dict) -> tuple[str, ...]:
    """What this call of a tool uses."""
    if tool in _SOMETIMES:
        return _SOMETIMES[tool](lambda name: str(args.get(name) or "").strip().lower())
    return _ALWAYS.get(tool, ())


def known_tools() -> frozenset[str]:
    return NEEDS_NOTHING | _ALWAYS.keys() | _SOMETIMES.keys()


def refusal(tool: str, args: dict) -> str:
    """Why the user's switches forbid this call, or ""."""
    return off_message(*needed(tool, args))
