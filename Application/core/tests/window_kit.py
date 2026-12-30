"""Shared by the window tests: AURON's main window on private files, with nothing running behind it."""
from types import SimpleNamespace

from core import ui


class FakeUpdateService:
    """Stands in for core.updater.UpdateService: nothing is checked or downloaded."""

    def __init__(self, on_event):
        self.on_event, self.ready, self.calls = on_event, None, []

    def start(self, first_delay=0):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")

    def check_now(self, manual=False):
        self.calls.append(("check", manual))

    def apply_on_exit(self):
        self.calls.append("apply_on_exit")


class SameThread:
    """threading.Thread that runs at once, so a test sees the result right away."""

    def __init__(self, target=None, args=(), kwargs=None, **_):
        self._run = lambda: target(*args, **(kwargs or {}))

    def start(self):
        self._run()


def isolate(private_files, monkeypatch):
    """Private settings, keys, profile, notes and memory for a window test."""
    from core import (config, onboarding, push_to_talk, quick_notes, settings_store, update_history,
                      updater, user_profile)
    from core.memory import memory_tool
    from core.memory.memory_engine import MemoryStore
    from actions import social_instagram, social_youtube
    app = private_files(social_instagram, social_youtube, ui, config, onboarding, push_to_talk, settings_store, update_history, updater, user_profile)
    for key in ("GEMINI_API_KEY", "GEMINI_MODEL", "XKIRO_API_KEY", "XKIRO_MODEL", "GROQ_API_KEY",
                "AI_PROVIDER_ORDER", "HOME_CITY", "AURON_SKIP_ONBOARDING"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(quick_notes, "_path_override", app / "notes.json")
    monkeypatch.setattr(memory_tool, "_memory_store", MemoryStore(memory_dir=app / "memory"))
    monkeypatch.setattr(updater, "UpdateService", FakeUpdateService)
    (app / "core" / "persona").mkdir(parents=True, exist_ok=True)
    return app


def set_up(app):
    """The files of someone who finished the first-run setup."""
    from core import user_profile
    from core.safe_store import write_json
    (app / "core" / "config").mkdir(parents=True, exist_ok=True)
    write_json(ui.API_FILE, {"gemini_api_key": "AQ.first", "os_system": "windows"})
    user_profile.save_profile({"name": "Asha"})


def threads(monkeypatch, *modules):
    for module in modules:
        monkeypatch.setattr(module, "threading", SimpleNamespace(**{**vars(module.threading), "Thread": SameThread}))
