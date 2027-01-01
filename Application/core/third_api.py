"""Sets up the third API (core/providers/sandbase.py), old installs included.

``apply_order()`` runs at every start, before anything asks an AI: it takes Ollama, which
AURON no longer uses, out of a saved AI_PROVIDER_ORDER and puts Sandbase in.
``connect()`` tries the user's own key. Only when it has answered does AURON say DONE.
The form for the key is core/ui/third_api_overlay.py.
"""
from __future__ import annotations

import os

from core import settings_store
from core.safe_store import read_json, update_json

NAME = "sandbase"
DONE = "The TAD API successfully generated."
KEY_NAME = "SANDBASE_API_KEY"
KEY_URL = "https://www.sandbase.ai"
_DECLINED, _NEWS = "third_api_declined", "third_api_news"

on_connected = None        # main.py sets it: () called on a worker thread once a key worked


def new_order(saved: str) -> str:
    """``saved`` without Ollama, and with Sandbase as the third fallback."""
    names = [n.strip().lower() for n in saved.split(",") if n.strip()]
    had_local_first = names[:1] == ["ollama"]
    names = [n for n in names if n != "ollama"]
    if had_local_first and names[:1] == ["local_gguf"]:
        # Ollama was the choice, not the 8 GB model file behind it.
        names = names[1:] + ["local_gguf"]
    if NAME not in names:
        # After the main AI and two fallbacks, and always before a model on this computer
        # that only stands in.
        at = 4 if names[:1] == ["local_gguf"] else 3
        if "local_gguf" in names[1:]:
            at = min(at, names.index("local_gguf"))
        names.insert(at, NAME)
    return ",".join(names)


def apply_order() -> bool:
    """Update the saved order. True when Ollama was in it."""
    saved = os.getenv("AI_PROVIDER_ORDER", "")
    if not saved.strip():
        return False                       # the default order already has it
    wanted = new_order(saved)
    if wanted != saved:
        os.environ["AI_PROVIDER_ORDER"] = wanted
        settings_store._set_env_file("AI_PROVIDER_ORDER", wanted)
    return "ollama" in saved.lower()


def has_key() -> bool:
    return bool(os.getenv(KEY_NAME, "").strip())


def should_ask() -> bool:
    """Whether to ask for the key at this start: until there is one, or the user says not to."""
    return not has_key() and not read_json(settings_store.API_FILE).get(_DECLINED)


def stop_asking() -> None:
    update_json(settings_store.API_FILE, {_DECLINED: True})


def connect(key: str) -> tuple[bool, str]:
    """Try ``key`` with a real question and keep it if it works: (worked, what to tell the user)."""
    from core.providers import manager
    key = (key or "").strip()
    if not key:
        return False, "Paste your key first."
    if any(c.isspace() for c in key):
        return False, "The key contains spaces. Copy it again."
    try:
        manager.get_provider(NAME).check(key)
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        print(f"[ThirdAPI] {type(error).__name__} {status or ''}")       # never the key
        if status in (401, 403):
            return False, "Sandbase did not accept this key. Copy it again."
        if status == 429:
            return False, "Sandbase says this key has reached its limit. Try again later."
        return False, "Sandbase did not answer. Check your internet and try again."
    os.environ[KEY_NAME] = key
    settings_store._set_env_file(KEY_NAME, key)
    manager._breaker.pop(NAME, None)               # a rest earned by an earlier, bad key
    update_json(settings_store.API_FILE, {_NEWS: True})
    if on_connected:
        on_connected()
    return True, DONE


def take_news() -> bool:
    """True once after the API was connected: the moment to say DONE."""
    if not read_json(settings_store.API_FILE).get(_NEWS):
        return False
    update_json(settings_store.API_FILE, {_NEWS: False})
    return True
