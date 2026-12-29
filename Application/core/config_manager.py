import os
import sys
from pathlib import Path

from core.safe_store import load_json, read_json, write_json

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    return Path(__file__).resolve().parent.parent


BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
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


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'AURON' if not set."""
    return load_api_keys().get("assistant_name", "AURON") or "AURON"

def get_user_name() -> str:
    """Return the configured user name for addressing."""
    name = (load_api_keys().get("user_name", "") or "").strip()
    if name:
        return name
    try:
        from core.user_profile import address_name
        return address_name()
    except Exception:
        return "Yuvan"

def save_assistant_config(assistant_name: str, user_name: str) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    data["assistant_name"] = assistant_name.strip() or "AURON"
    data["user_name"] = user_name.strip()
    write_json(CONFIG_FILE, data)

# ── Assistant voice ──────────────────────────────────────────────────────────
# Male voices only; see core/voice_defaults.py.
AVAILABLE_VOICES = ["Charon", "Puck", "Fenrir", "Orus"]
DEFAULT_VOICE    = "Charon"

def get_voice() -> str:
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in AVAILABLE_VOICES else DEFAULT_VOICE

def save_voice(voice_name: str) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    v = (voice_name or "").strip()
    data["voice_name"] = v if v in AVAILABLE_VOICES else DEFAULT_VOICE
    write_json(CONFIG_FILE, data)

def get_wake_word_enabled() -> bool:
    return load_api_keys().get("wake_word_enabled", False)

def save_wake_word_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    data["wake_word_enabled"] = bool(enabled)
    write_json(CONFIG_FILE, data)

def get_brief_enabled() -> bool:
    return load_api_keys().get("morning_brief_enabled", True)

def save_brief_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    data["morning_brief_enabled"] = enabled
    write_json(CONFIG_FILE, data)

# ── Audio devices ────────────────────────────────────────────────────────────
def _patch_config(**fields) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    data.update(fields)
    write_json(CONFIG_FILE, data)

def get_input_device() -> str:
    return (load_api_keys().get("input_device", "") or "").strip()

def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())

def get_output_device() -> str:
    return (load_api_keys().get("output_device", "") or "").strip()

def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())

def get_plugin_enabled(plugin_name: str) -> bool:
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)

# ── Per-plugin settings ("tokens" / connection details) ───────────────────────
def get_plugin_config(namespace: str) -> dict:
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}

def get_plugin_setting(namespace: str, key: str, default=None):
    return get_plugin_config(namespace).get(key, default)

def save_plugin_config(namespace: str, values: dict) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    pc = data.get("plugin_config")
    if not isinstance(pc, dict):
        pc = {}
    cur = pc.get(namespace)
    if not isinstance(cur, dict):
        cur = {}
    cur.update(values)
    pc[namespace] = cur
    data["plugin_config"] = pc
    write_json(CONFIG_FILE, data)

def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    ensure_config_dir()
    data = load_json(CONFIG_FILE)
    plugins_cfg = data.get("plugins_enabled")
    if not isinstance(plugins_cfg, dict):
        plugins_cfg = {}
    plugins_cfg[plugin_name] = enabled
    data["plugins_enabled"] = plugins_cfg
    write_json(CONFIG_FILE, data)
