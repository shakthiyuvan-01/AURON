"""
command_runner.py — AURON runs CMD / PowerShell commands for Yuvan.

Every command waits for the person: run_command() puts the exact text on screen
(core/confirm.py) and only a press of CONFIRM runs it. There is no parameter the
AI can set to skip that, whoever calls the tool.
"""
import subprocess
import sys
import unicodedata
from pathlib import Path

from core import confirm
from core.secret_store import environment_without_secrets

TIMEOUT_SECONDS = 60
MAX_COMMAND = 3000           # longer than the dialog can show whole
MAX_LINES = 30
MAX_OUTPUT = 1500


def _hidden_character(text: str) -> bool:
    """Characters that would make the dialog show something else than what runs."""
    return any(unicodedata.category(c) in ("Cc", "Cf") and c not in "\n\t" for c in text)


def _argv(command: str, shell: str) -> tuple[str, list[str]]:
    """(shell name, arguments), or ValueError for a shell AURON doesn't know."""
    if sys.platform != "win32":
        return "Bash", ["bash", "-lc", command]
    if shell in {"cmd", "command prompt", "command_prompt"}:
        return "Command Prompt", ["cmd.exe", "/d", "/s", "/c", command]
    if shell in {"powershell", "pwsh", "ps"}:
        executable = "pwsh.exe" if shell == "pwsh" else "powershell.exe"
        return "PowerShell", [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
    raise ValueError("Choose 'cmd' or 'powershell' for the shell.")


def run_command(parameters=None, response=None, player=None, session_memory=None) -> str:
    """Check the command, then ask the person on screen. Returns what to say now."""
    params = parameters or {}
    command = str(params.get("command") or params.get("cmd") or "").replace("\r\n", "\n").strip()
    folder = str(params.get("working_directory") or "").strip()
    if not command:
        return "What command should I run, Yuvan?"
    if len(command) > MAX_COMMAND or command.count("\n") >= MAX_LINES:
        return "That command is too long to show you in full, so I won't run it. Split it into smaller steps."
    if _hidden_character(command + folder):
        return "That command contains hidden characters, so I won't run it."
    try:
        shell_name, argv = _argv(command, str(params.get("shell") or "powershell").strip().lower())
    except ValueError as e:
        return str(e)
    cwd = Path(folder).expanduser() if folder else None
    if cwd is not None and not cwd.is_dir():
        return f"Working directory does not exist or is not a folder: {cwd}"

    detail = f"Shell: {shell_name}\n"
    if cwd is not None:
        detail += f"Working directory: {cwd}\n"
    return confirm.request(
        key="run_command", title="Run this command?", detail=f"{detail}\nCommand:\n{command}",
        run=lambda: _run(shell_name, argv, cwd))


def _run(shell_name: str, argv: list[str], cwd: Path | None) -> str:
    try:
        proc = subprocess.run(
            argv, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
            timeout=TIMEOUT_SECONDS, encoding="utf-8", errors="replace",
            env=environment_without_secrets())
    except subprocess.TimeoutExpired:
        return f"The command timed out after {TIMEOUT_SECONDS} seconds, Yuvan."
    except FileNotFoundError:
        return "I couldn't find the shell to run that, Yuvan."
    except OSError as e:
        return f"Command failed, Yuvan: {e}"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip() or "(no output)"
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + "…"
    status = "success" if proc.returncode == 0 else f"exit code {proc.returncode}"
    location = f" in {cwd}" if cwd else ""
    return f"{shell_name} command finished ({status}){location}, Yuvan:\n{out}"
