"""Builds a new project from a description: plan, write, install, run, repair.

live_tools asks the user on the screen before this starts. The project gets its own
folder in "AURON Projects", Python packages go into the project's own environment,
and the program runs without AURON's keys.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from core.generated_code import find_python
from core.safe_paths import inside
from core.secret_store import environment_without_secrets

_MAX_FILES = 12
_MAX_REPAIRS = 3
_INSTALL_TIMEOUT_S = 600
# A package name with an optional version. Never an option, a path or an address.
_PACKAGE = re.compile(r"[A-Za-z0-9][\w.-]*(\[[\w,.-]+\])?([=<>~!]=?[\w.*]+)?")
_FENCED = re.compile(r"```[^\n]*\n(.*?)\n?```", re.S)
_BLOCK = re.compile(r"^=== (.+?) ===[ \t]*\n(.*?)(?=^=== .+? ===[ \t]*$|\Z)", re.S | re.M)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ProjectError(Exception):
    """The project could not be built; the message is for the user."""


@dataclass
class Plan:
    name: str
    entry: str
    files: dict[str, str]                       # path: what the file is for
    packages: list[str] = field(default_factory=list)


@dataclass
class Run:
    worked: bool
    output: str
    still_running: bool = False


def ask_ai(prompt: str, system: str) -> str:
    from core.providers import AI
    reply = str(AI.generate(prompt, system=system, max_tokens=8000, temperature=0.2) or "").strip()
    if not reply or reply.startswith("[AI error"):
        raise ProjectError("no AI provider answered. Check the keys in Settings > AI providers")
    return reply


def code_in(reply: str) -> str:
    """The code in a reply, with or without a code fence around it."""
    match = _FENCED.search(reply)
    return (match[1] if match else reply).rstrip() + "\n"


# ── Planning and writing ─────────────────────────────────────────────────────

def _read_plan(reply: str) -> Plan:
    start, end = reply.find("{"), reply.rfind("}")
    try:
        data = json.loads(reply[start:end + 1])
        files = {str(f["path"]).strip(): str(f.get("purpose", "")) for f in data["files"]}
        entry = str(data["entry"]).strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ProjectError("the AI's plan could not be read") from None
    if not files or len(files) > _MAX_FILES:
        raise ProjectError(f"the plan needs between 1 and {_MAX_FILES} files")
    if entry not in files:
        raise ProjectError("the plan does not say which file starts the program")
    packages = [str(p).strip() for p in data.get("packages") or []]
    return Plan(str(data.get("name") or "Project"), entry, files,
                [p for p in packages if _PACKAGE.fullmatch(p)])


def make_plan(description: str, language: str) -> Plan:
    return _read_plan(ask_ai(
        f"Language: {language}\nThe computer runs {sys.platform}.\n\nProject:\n{description}",
        "You plan small, complete software projects. Reply with one JSON object and nothing else: "
        '{"name": "short name", "entry": "path of the file that starts it", '
        '"packages": ["installable packages"], "files": [{"path": "...", "purpose": "what it contains"}]}. '
        f"At most {_MAX_FILES} files, relative paths, text files only, as few packages as possible. "
        "The program must work without keyboard input at the start."))


def write_files(folder: Path, plan: Plan, description: str, progress) -> None:
    """Writes the entry file last, when it can see everything it uses."""
    outline = "\n".join(f"- {path}: {purpose}" for path, purpose in plan.files.items())
    written = ""
    for path in sorted(plan.files, key=lambda p: p == plan.entry):
        target = inside(folder, path)
        progress(f"Writing {path}")
        reply = ask_ai(
            f"Project: {description}\n\nFiles:\n{outline}\n\nAlready written:\n{written[-40_000:] or '(none)'}\n\n"
            f"Write the complete file {path}.",
            "You write one file of a project. Reply with its full content only, in a single code block, "
            "with nothing left to fill in. It must fit the files already written.")
        content = code_in(reply)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written += f"=== {path} ===\n{content}\n"


def repair(folder: Path, plan: Plan, problem: str) -> bool:
    """Asks for corrected files. Returns whether anything changed."""
    sources = "".join(f"=== {path} ===\n{inside(folder, path).read_text(encoding='utf-8')}\n" for path in plan.files)
    reply = ask_ai(
        f"{sources[-60_000:]}\n\nStarting {plan.entry} failed with:\n{problem[-4000:]}",
        "You repair a project. Reply only with the files that must change, each complete, in this form:\n"
        "=== path ===\n<file content>\nUse no code fences and no explanation.")
    changed = False
    for path, content in _BLOCK.findall(reply):
        if path not in plan.files:
            continue
        content = code_in(content)
        target = inside(folder, path)
        if content.strip() and content != target.read_text(encoding="utf-8"):
            target.write_text(content, encoding="utf-8")
            changed = True
    return changed


# ── Installing and running ───────────────────────────────────────────────────

def _run(command: list[str], folder: Path, timeout: int) -> Run:
    from core.lifecycle import stop_process_tree, track
    process = track(subprocess.Popen(
        command, cwd=str(folder), env=environment_without_secrets(PYTHONIOENCODING="utf-8"),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW))
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_process_tree(process)
        try:
            output, _ = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            output = ""
        return Run(True, output or "", still_running=True)
    return Run(process.returncode == 0, output or "")


def _python_for(folder: Path, packages: list[str]) -> str:
    """The Python to run the project with, with its packages installed."""
    python = find_python()
    if python is None:
        raise ProjectError("Python is not installed on this computer. Get it from python.org to run the project")
    if not packages:
        return python
    environment = folder / ".venv"
    made = _run([python, "-m", "venv", str(environment)], folder, _INSTALL_TIMEOUT_S)
    if not made.worked or made.still_running:
        raise ProjectError("the project's Python environment could not be made")
    own = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    done = _run([str(own), "-m", "pip", "install", "--disable-pip-version-check", *packages], folder, _INSTALL_TIMEOUT_S)
    if not done.worked or done.still_running:
        raise ProjectError(f"these packages could not be installed: {', '.join(packages)}")
    (folder / "requirements.txt").write_text("\n".join(packages) + "\n", encoding="utf-8")
    return str(own)


def _start_command(folder: Path, plan: Plan) -> list[str] | None:
    """How to start the project, or None for a kind AURON does not run."""
    entry, kind = str(inside(folder, plan.entry)), Path(plan.entry).suffix.lower()
    if kind == ".py":
        return [_python_for(folder, plan.packages), entry]
    if kind in (".js", ".mjs") and not plan.packages and shutil.which("node"):
        return [shutil.which("node"), entry]
    return None


# ── The tool ─────────────────────────────────────────────────────────────────

def _new_folder(name: str) -> Path:
    from core.documents.files import file_name, free_path
    from core.user_paths import desktop_dir
    folder = free_path(desktop_dir() / "AURON Projects" / file_name(name, "Project"))
    folder.mkdir(parents=True)
    return folder


def _build(description: str, language: str, name: str, timeout: int, progress) -> str:
    progress("Planning the project")
    plan = make_plan(description, language)
    folder = _new_folder(name or plan.name)
    try:
        write_files(folder, plan, description, progress)
        from actions.code_project import _open_project
        try:
            _open_project(folder)
        except OSError:
            pass                                # the folder is named in the answer
        if Path(plan.entry).suffix.lower() in (".html", ".htm"):
            from core.documents.files import show
            show(inside(folder, plan.entry))
            return f"The project is ready in {folder}. {plan.entry} opens in your browser."
        command = _start_command(folder, plan)
        if command is None:
            return f"The project is written in {folder}. I haven't run it. It starts with {plan.entry}."
        for attempt in range(_MAX_REPAIRS + 1):
            progress(f"Running {plan.entry}")
            run = _run(command, folder, timeout)
            if run.still_running:
                return (f"The project is ready in {folder}. {plan.entry} ran for {timeout} seconds "
                        "without an error, then I stopped it.")
            if run.worked:
                shown = run.output.strip()[-600:]
                return f"The project is ready in {folder} and runs." + (f" It printed:\n{shown}" if shown else "")
            if attempt == _MAX_REPAIRS:
                break
            progress("It failed, so I'm repairing it")
            if not repair(folder, plan, run.output):
                break
        return f"I wrote the project in {folder}, but it still fails:\n{run.output.strip()[-600:]}"
    except (ProjectError, ValueError, OSError) as error:
        return f"I couldn't finish the project: {error}. What I have is in {folder}."


def dev_agent(parameters: dict, response=None, player=None, session_memory=None, speak=None) -> str:
    args = parameters or {}
    description = str(args.get("description") or args.get("task") or "").strip()
    if not description:
        return "Tell me what the project should do."
    try:
        timeout = min(max(int(args.get("timeout") or 30), 5), 300)
    except (TypeError, ValueError):
        timeout = 30

    def progress(message: str) -> None:
        if player and hasattr(player, "write_log"):
            player.write_log(f"[Project] {message}")

    if speak:
        speak("I'm building the project now. This can take a few minutes.")
    try:
        return _build(description, str(args.get("language") or "python"),
                      str(args.get("project_name") or "").strip(), timeout, progress)
    except Exception as error:
        return f"I couldn't build the project: {error}"


TOOL = {
    "name": "dev_agent",
    "description": "Builds complete multi-file projects from scratch: plans, writes files, installs deps, opens VSCode, runs and fixes errors.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "description": {"type": "STRING", "description": "What the project should do"},
            "language": {"type": "STRING", "description": "Programming language (default: python)"},
            "project_name": {"type": "STRING", "description": "Optional project folder name"},
            "timeout": {"type": "INTEGER", "description": "Run timeout in seconds (default: 30)"},
        },
        "required": ["description"],
    },
    "handler": dev_agent,
}
