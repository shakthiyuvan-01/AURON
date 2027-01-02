"""core/assistant/context.py — what every part of the assistant needs to know.

Paths, the Gemini key, the system prompt and how the user is addressed.
Nothing here depends on the window, the voice or a running assistant.
"""
from __future__ import annotations

import os as _os
import re
import sys
from pathlib import Path


def _app_dir() -> Path:
    """The Application folder. The Windows program says where that is."""
    if getattr(sys, "frozen", False):
        return Path(_os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    return Path(__file__).resolve().parents[2]


BASE_DIR = _app_dir()
API_CONFIG_PATH = BASE_DIR / "core" / "config" / "api_keys.json"
PROMPT_PATH = BASE_DIR / "core" / "prompt.txt"


def _get_api_key() -> str:
    key = _os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    from core.safe_store import read_json
    return read_json(API_CONFIG_PATH)["gemini_api_key"]


def _load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except OSError:
        return ("You are AURON, a personal assistant on the user's computer. Answer briefly. When a tool can "
                "do or look up what is asked, use it, and never make up its result.")


def _gemini_retry_delay_seconds(error: str) -> float:
    """Read a quota retry delay from Gemini's 429 response when provided."""
    message = str(error)
    retry = re.search(r"retryDelay[^0-9]{0,16}(\d+(?:\.\d+)?)s", message, re.IGNORECASE)
    if retry:
        return min(max(float(retry.group(1)), 60.0), 24 * 60 * 60)
    retry = re.search(
        r"retry in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s)?",
        message, re.IGNORECASE,
    )
    if retry:
        hours, minutes, seconds = (float(x or 0) for x in retry.groups())
        return min(max(hours * 3600 + minutes * 60 + seconds, 60.0), 24 * 60 * 60)
    if "per day" in message.lower() or "perday" in message.lower():
        return 24 * 60 * 60
    return 5 * 60


def _personalize(text):
    """Swap the original owner's name for the current user's (no-op for the owner)."""
    try:
        from core.user_profile import personalize
        return personalize(text)
    except Exception:
        return text


def _user_name() -> str:
    try:
        from core.user_profile import address_name
        return address_name()
    except Exception:
        return "Friend"
