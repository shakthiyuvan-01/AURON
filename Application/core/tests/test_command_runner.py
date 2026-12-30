"""Commands run only after a press on screen, exactly as shown, without AURON's keys."""
import subprocess
import sys
from types import SimpleNamespace

import pytest

from actions import command_runner as cr
from core import confirm


class Dialog:
    """Stands in for the window: keeps what was shown and presses the button."""

    def __init__(self):
        self.shown, self.log = [], []

    def bind(self):
        confirm.bind(lambda title, detail: self.shown.append((title, detail)), lambda: None, self.log.append)

    def press(self, accepted, monkeypatch):
        class Now:                       # run the approved work on this thread
            def __init__(self, target, **_):
                self.start = target
        with monkeypatch.context() as m:
            m.setattr(confirm.threading, "Thread", Now)
            confirm.resolve(accepted)


@pytest.fixture
def dialog():
    d = Dialog()
    saved = confirm._show_cb, confirm._hide_cb, confirm._log_cb
    confirm._pending = None
    d.bind()
    yield d
    confirm._pending = None
    confirm.bind(*saved)


@pytest.fixture
def ran(monkeypatch):
    calls = []

    def run(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "hello\n", "")
    # Only for this tool: a background thread left by another test may be starting programs too.
    monkeypatch.setattr(cr, "subprocess", SimpleNamespace(**{**vars(subprocess), "run": run}))
    return calls


@pytest.mark.parametrize("extra", [{}, {"confirm": True}, {"confirm": "true"}, {"confirmed": "yes"}])
def test_nothing_runs_without_the_button(dialog, ran, extra):
    said = cr.run_command({"command": "echo hello", **extra})
    assert "[CONFIRMATION_PENDING]" in said
    assert ran == []


def test_runs_what_was_shown_once_approved(dialog, ran, monkeypatch, tmp_path):
    cr.run_command({"command": "echo hello", "working_directory": str(tmp_path)})
    title, detail = dialog.shown[0]
    assert title == "Run this command?"
    assert "echo hello" in detail and str(tmp_path) in detail
    dialog.press(True, monkeypatch)
    argv, kw = ran[0]
    assert argv[-1] == "echo hello" and kw["cwd"] == str(tmp_path)
    assert "success" in dialog.log[-1] and "hello" in dialog.log[-1]


def test_cancel_runs_nothing(dialog, ran, monkeypatch):
    cr.run_command({"command": "echo hello"})
    dialog.press(False, monkeypatch)
    assert ran == []
    assert "Cancelled" in dialog.log[-1]


def test_an_old_dialog_no_longer_runs_anything(dialog, ran, monkeypatch):
    cr.run_command({"command": "echo hello"})
    confirm._pending.at -= confirm.TIMEOUT_SECONDS + 1
    dialog.press(True, monkeypatch)
    assert ran == []


def test_a_second_command_cannot_replace_the_one_on_screen(dialog, ran, monkeypatch):
    cr.run_command({"command": "echo first"})
    assert "already waiting" in cr.run_command({"command": "echo second"})
    dialog.press(True, monkeypatch)
    assert [argv[-1] for argv, _ in ran] == ["echo first"]


def test_no_window_means_no_command(ran):
    saved = confirm._show_cb, confirm._hide_cb, confirm._log_cb
    confirm.bind(None, None)
    try:
        assert "not available" in cr.run_command({"command": "echo hello"})
    finally:
        confirm.bind(*saved)
    assert ran == []


@pytest.mark.parametrize("command, why", [
    ("", "What command"),
    ("x" * (cr.MAX_COMMAND + 1), "too long"),
    ("echo a" + "\n" * cr.MAX_LINES + "del secret", "too long"),
    ("echo safe\u202e cod.exe", "hidden characters"),
    ("echo safe\x1b[2K", "hidden characters"),
    ("echo safe\rdel secret", "hidden characters"),
])
def test_commands_that_cannot_be_shown_honestly_are_refused(dialog, ran, command, why):
    assert why in cr.run_command({"command": command})
    assert dialog.shown == [] and ran == []


def test_missing_folder_is_reported(dialog, tmp_path):
    assert "does not exist" in cr.run_command({"command": "dir", "working_directory": str(tmp_path / "no")})
    assert dialog.shown == []


def test_shell_choice(monkeypatch):
    monkeypatch.setattr(cr.sys, "platform", "win32")
    assert cr._argv("dir", "cmd")[1][0] == "cmd.exe"
    assert cr._argv("dir", "powershell")[1][0] == "powershell.exe"
    assert cr._argv("dir", "pwsh")[1][0] == "pwsh.exe"
    with pytest.raises(ValueError):
        cr._argv("dir", "zsh")
    monkeypatch.setattr(cr.sys, "platform", "darwin")
    assert cr._argv("ls", "powershell") == ("Bash", ["bash", "-lc", "ls"])


def test_unknown_shell_is_explained(dialog, monkeypatch):
    monkeypatch.setattr(cr.sys, "platform", "win32")
    assert "Choose 'cmd'" in cr.run_command({"command": "dir", "shell": "zsh"})


@pytest.mark.parametrize("error, said", [
    (subprocess.TimeoutExpired("x", 60), "timed out"),
    (FileNotFoundError(), "couldn't find the shell"),
    (PermissionError("denied"), "denied"),
])
def test_failures_are_reported(monkeypatch, error, said):
    def fail(*_a, **_k):
        raise error
    monkeypatch.setattr(cr.subprocess, "run", fail)
    assert said in cr._run("Shell", ["x"], None)


def test_a_real_command_runs_without_auron_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "top-secret-1")
    monkeypatch.setenv("GROQ_API_KEY_2", "top-secret-2")
    monkeypatch.setenv("AURON_PLAIN_SETTING", "kept")
    said = cr._run("Python", [sys.executable, "-c", "import os; print(dict(os.environ))"], None)
    assert "exit code" not in said
    env = cr.environment_without_secrets()
    assert "top-secret" not in said and "top-secret" not in str(env)
    assert env["AURON_PLAIN_SETTING"] == "kept"


def test_long_output_and_exit_code():
    said = cr._run("Python", [sys.executable, "-c", "print('x' * 5000); raise SystemExit(3)"], None)
    assert "exit code 3" in said and said.endswith("…")
    assert len(said) < cr.MAX_OUTPUT + 200
