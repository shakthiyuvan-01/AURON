import os
import sys
from pathlib import Path

from core.safe_store import load_json, read_json, write_json

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    return Path(__file__).resolve().parent.parent

BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "core" / "config"
CONFIG_FILE = CONFIG_DIR / "api_keys.json"

def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

def config_exists() -> bool:
    return CONFIG_FILE.exists()

def save_api_keys(gemini_api_key: str) -> None:
    ensure_config_dir()

    data = load_json(CONFIG_FILE)

    data["gemini_api_key"] = gemini_api_key.strip()

    write_json(CONFIG_FILE, data)

def load_api_keys() -> dict:
    return read_json(CONFIG_FILE)

def get_gemini_key() -> str | None:
    return load_api_keys().get("gemini_api_key")

def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key) > 15)