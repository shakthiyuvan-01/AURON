"""
core/onboarding.py — first-run setup logic (no Qt, so it can be unit-tested).

Onboarding runs when core/persona/user_profile.json does not exist, which is
the case on a fresh install from GitHub. The owner's machine already has a
profile, so it never runs there unless "Reset onboarding" is pressed in
Settings → Profile.

Where things are saved (the same places the rest of AURON already reads):
  * Gemini key            -> core/config/api_keys.json ("gemini_api_key") + os.environ
  * Xkiro / other keys    -> Application/.env + os.environ
  * Profile & personality -> core/persona/user_profile.json
"""
from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Dict, List

from core import user_profile
from core.safe_store import load_json, read_json, write_json

BASE_DIR = Path(__file__).resolve().parent.parent          # Application/
CONFIG_DIR = BASE_DIR / "core" / "config"
API_FILE = CONFIG_DIR / "api_keys.json"
ENV_FILE = BASE_DIR / ".env"

# ── Links shown beside each field ("How to get it?") ──────────────────────
GEMINI_KEY_URL = "https://aistudio.google.com/apikey"
XKIRO_KEY_URL = "https://xkiro.com"

# The third API slot: one of AURON's other supported providers.
OTHER_PROVIDERS: List[Dict[str, str]] = [
    {"id": "openrouter", "label": "OpenRouter (free models)", "env": "OPENROUTER_API_KEY",
     "url": "https://openrouter.ai/settings/keys"},
    {"id": "groq", "label": "Groq (fast screen vision)", "env": "GROQ_API_KEY",
     "url": "https://console.groq.com/keys"},
    {"id": "aimlapi", "label": "AI/ML API", "env": "AIMLAPI_API_KEY",
     "url": "https://aimlapi.com/app/keys"},
    {"id": "composio", "label": "Composio (Gmail, Drive, apps)", "env": "COMPOSIO_API_KEY",
     "url": "https://platform.composio.dev"},
]


# ── Should onboarding run? ────────────────────────────────────────────────

def needs_onboarding() -> bool:
    if os.environ.get("AURON_SKIP_ONBOARDING", "").strip() == "1":
        return False
    return not user_profile.profile_exists()


# ── API keys ──────────────────────────────────────────────────────────────

def _read_json(path: Path) -> dict:
    return read_json(path)


def _write_json(path: Path, data: dict) -> None:
    write_json(path, data)


def _set_env(key: str, value: str) -> None:
    """Upsert KEY=value in Application/.env (created if missing)."""
    os.environ[key] = value
    from core.secret_store import env_value, write_private
    value = env_value(key, value)
    lines: list[str] = []
    if ENV_FILE.exists():
        lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    out, found = [], False
    for line in lines:
        stripped = line.lstrip()
        if not stripped.startswith("#") and stripped.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}")
            found = True
        else:
            out.append(line)
    if not found:
        out.append(f"{key}={value}")
    write_private(ENV_FILE, ("\n".join(out) + "\n").encode("utf-8"))


def current_keys() -> Dict[str, str]:
    """Keys already configured (to prefill the form). Values stay local."""
    cfg = _read_json(API_FILE)
    keys = {
        "gemini": os.getenv("GEMINI_API_KEY") or cfg.get("gemini_api_key", ""),
        "xkiro": os.getenv("XKIRO_API_KEY", ""),
    }
    for p in OTHER_PROVIDERS:
        keys[p["id"]] = os.getenv(p["env"], "")
    return keys


# Google AI Studio now issues "AQ." auth keys; older keys start with "AIza".
GEMINI_KEY_PREFIXES = ("AQ.", "AIza")


def validate_keys(gemini: str, xkiro: str, other: str) -> List[str]:
    """Warnings (not errors) about the entered keys. Every key may be skipped."""
    warn: list[str] = []
    gemini, xkiro, other = gemini.strip(), xkiro.strip(), other.strip()
    if not gemini:
        warn.append("No Gemini key: live voice chat will not work until you add one.")
    elif not gemini.startswith(GEMINI_KEY_PREFIXES) or len(gemini) < 30:
        warn.append("The Gemini key doesn't look right (it normally starts with 'AQ.' or 'AIza').")
    if not xkiro:
        warn.append("No Xkiro key: AURON loses its cloud fallback brain.")
    if not (gemini or xkiro or other):
        warn.append("With no keys at all, AURON can only answer if you add the third API in the next step.")
    for name, key in (("Gemini", gemini), ("Xkiro", xkiro), ("Other", other)):
        if key and any(c.isspace() for c in key):
            warn.append(f"The {name} key contains spaces; check you copied it exactly.")
    return warn


def save_keys(gemini: str, xkiro: str, other: str = "", other_id: str = "") -> List[str]:
    """Save non-empty keys. Blank fields never wipe an existing key."""
    saved: list[str] = []
    gemini, xkiro, other = gemini.strip(), xkiro.strip(), other.strip()
    cfg = load_json(API_FILE)
    if gemini:
        cfg["gemini_api_key"] = gemini
        os.environ["GEMINI_API_KEY"] = gemini
        saved.append("Gemini")
    # The main window's first-boot check needs os_system as well.
    if not cfg.get("os_system"):
        cfg["os_system"] = {"darwin": "mac", "windows": "windows"}.get(
            platform.system().lower(), "linux")
    _write_json(API_FILE, cfg)
    if xkiro:
        _set_env("XKIRO_API_KEY", xkiro)
        saved.append("Xkiro")
    if other:
        prov = next((p for p in OTHER_PROVIDERS if p["id"] == other_id), OTHER_PROVIDERS[0])
        _set_env(prov["env"], other)
        saved.append(prov["label"])
    if not ENV_FILE.exists():
        ENV_FILE.write_text("", encoding="utf-8")
    return saved


# ── Profile ───────────────────────────────────────────────────────────────

def build_profile(name: str, city: str = "", state: str = "", country: str = "",
                  hobbies: str = "", news_interests: List[str] | None = None,
                  personality: str = user_profile.DEFAULT_PERSONALITY,
                  profession: str = "", language: str = "English") -> Dict[str, object]:
    name = name.strip()
    if not name:
        raise ValueError("Name is required")
    if personality not in user_profile.PERSONALITIES:
        personality = user_profile.DEFAULT_PERSONALITY
    location = {k: v.strip() for k, v in
                (("city", city), ("state", state), ("country", country)) if v.strip()}
    return {
        "name": name,
        "address_as": name.split()[0],
        "location": location,
        "profession": profession.strip(),
        "hobbies": user_profile._as_list(hobbies),
        "news_interests": [n.strip() for n in (news_interests or []) if n.strip()],
        "personality": personality,
        "language": language.strip() or "English",
    }


def finish(profile: Dict[str, object]) -> None:
    """Save the profile; also point weather at the user's city."""
    user_profile.save_profile(profile)
    loc = profile.get("location") or {}
    city = loc.get("city") if isinstance(loc, dict) else ""
    if city:
        try:
            _set_env("HOME_CITY", str(city))
        except Exception:
            pass
