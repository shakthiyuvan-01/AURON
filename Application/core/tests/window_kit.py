"""Shared by the window tests: AURON's main window on private files, with nothing running behind it."""
import importlib
import pkgutil
from types import SimpleNamespace

import core.ui


class WindowCode:
    """All modules of core/ui as one: ``ui.X`` finds X wherever it lives."""

    def __init__(self):
        found = pkgutil.walk_packages(core.ui.__path__, "core.ui.")
        self.modules = [core.ui, *(importlib.import_module(m.name) for m in found)]

    def __getattr__(self, name):
        for module in self.modules:
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(f"core/ui has no {name}")

    def replace(self, monkeypatch, name, value):
        """Replaces X in every module of core/ui that uses it."""
        users = [module for module in self.modules if name in vars(module)]
        assert users, f"core/ui has no {name}"
        for module in users:
            monkeypatch.setattr(module, name, value)


ui = WindowCode()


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
    from core import (onboarding, permissions, push_to_talk, quick_notes, settings_store, update_history,
                      updater, user_profile)
    from core.memory import memory_tool
    from core.memory.memory_engine import MemoryStore
    from actions import social_instagram, social_youtube
    app = private_files(social_instagram, social_youtube, *ui.modules, onboarding, push_to_talk, settings_store, update_history, updater, user_profile)
    monkeypatch.setattr(permissions, "_off", None)
    for key in ("GEMINI_API_KEY", "GEMINI_MODEL", "XKIRO_API_KEY", "XKIRO_MODEL", "GROQ_API_KEY",
                "AI_PROVIDER_ORDER", "HOME_CITY", "AURON_SKIP_ONBOARDING"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SANDBASE_API_KEY", "sb-test")       # without one, a ready window asks for it first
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
    """Runs background work at once, in the given modules or else in the whole window."""
    # The sampler of the figures runs until AURON closes, so it keeps its own thread.
    for module in modules or [m for m in ui.modules if "threading" in vars(m) and m.__name__ != "core.ui.metrics"]:
        monkeypatch.setattr(module, "threading", SimpleNamespace(**{**vars(module.threading), "Thread": SameThread}))
