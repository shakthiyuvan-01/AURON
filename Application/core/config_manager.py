"""Values other parts read from core/config/api_keys.json. Settings writes most of them."""
from __future__ import annotations

from core import safe_store
from core.user_paths import app_dir
from core.voice_defaults import GEMINI_MALE_VOICES

CONFIG_FILE = app_dir() / "core" / "config" / "api_keys.json"

AVAILABLE_VOICES = list(GEMINI_MALE_VOICES)
DEFAULT_VOICE = "Charon"


def load_api_keys() -> dict:
    return safe_store.read_json(CONFIG_FILE)


def get_user_name() -> str:
    return str(load_api_keys().get("user_name") or "").strip()
