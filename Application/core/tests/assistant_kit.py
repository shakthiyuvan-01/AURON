"""Shared by the assistant tests: a JarvisLive with a recording window and nothing running behind it."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.append(str(Path(__file__).resolve().parents[1]))  # core.main imports "config" from core/, as the app does


class Window:
    """What the assistant sees of AURON's window; remembers everything it is told."""

    def __init__(self):
        self.muted, self.current_file = False, None
        self.lines, self.states, self.shown, self.providers, self.notes = [], [], [], [], 0

    def write_log(self, text):
        self.lines.append(text)

    def set_state(self, state):
        self.states.append(state)

    def show_content(self, title, text):
        self.shown.append((title, text))

    def set_ai_provider(self, name):
        self.providers.append(name)

    def set_output_level(self, level):
        self.level = level

    def set_input_level(self, level):
        self.level = level

    def notify_phone_connected(self):
        self.phone = True

    def notes_changed(self):
        self.notes += 1

    def said(self, text):
        return any(text in line for line in self.lines)


class IdleThread:
    """threading.Thread that never runs: start-up must not warm voices or models in a test."""

    started = []

    def __init__(self, target=None, args=(), kwargs=None, daemon=None, name=""):
        self.target, self.args, self.name = target, args, name

    def start(self):
        IdleThread.started.append(self)


def make(monkeypatch, private_files):
    """A JarvisLive built by its own __init__, on private files."""
    from actions import knowledge_galaxy
    from core import companion, main, studio_window
    from core.assistant import chat, context, listening, speech
    from core.memory import memory_manager, session_search
    app = private_files(main, chat, context, listening, speech, memory_manager, session_search)
    IdleThread.started = []
    for name in ("start_clipboard_watch", "start_discord_bot", "start_telegram_bot", "start_scheduler", "start_slack_bot"):
        monkeypatch.setattr(main, name, lambda *a: None)
    app_log = []
    for module in (main, chat):
        monkeypatch.setattr(module, "append_chat", lambda who, text: app_log.append((who, text)), raising=False)
    monkeypatch.setattr(knowledge_galaxy, "prewarm", lambda: None)
    monkeypatch.setattr(knowledge_galaxy, "HOST", dict(knowledge_galaxy.HOST))
    monkeypatch.setattr(studio_window.StudioWindow, "before_gesture_start", None, raising=False)

    def no_companion():
        raise RuntimeError("not in this test")
    monkeypatch.setattr(companion, "get_companion", no_companion)
    from core import tts
    monkeypatch.setattr(tts, "set_level_hook", lambda hook: None)
    monkeypatch.setattr(tts, "_closed", False)              # closing one AURON must not silence the next test
    monkeypatch.setattr(tts, "_local", threading.local())
    monkeypatch.setattr(main, "threading", SimpleNamespace(**{**vars(threading), "Thread": IdleThread}))
    live = main.JarvisLive(Window())
    live.app, live.chat_log, live.spoken = app, app_log, []
    live.speak = live.spoken.append
    return live
