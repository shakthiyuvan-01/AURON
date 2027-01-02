"""What a code project is built with, whether its files parse, and running its tests.

Only ``run_tests`` runs the project's own code; the user asks for that separately.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from core.secret_store import environment_without_secrets

_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "env", "dist", "build", ".next", "target"}
_LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".go": "Go",
    ".rs": "Rust", ".c": "C", ".cpp": "C++", ".ino": "Arduino", ".php": "PHP", ".rb": "Ruby", ".swift": "Swift",
    ".html": "HTML", ".css": "CSS",
}
# Name in a dependency list: how to say it.
_FRAMEWORKS = {
    "django": "Django", "flask": "Flask", "fastapi": "FastAPI", "pyqt6": "PyQt", "pyside6": "Qt for Python",
    "streamlit": "Streamlit", "pygame": "Pygame", "torch": "PyTorch", "tensorflow": "TensorFlow",
    "react": "React", "next": "Next.js", "vue": "Vue", "svelte": "Svelte", "@angular/core": "Angular",
    "express": "Express", "electron": "Electron", "vite": "Vite",
}
_CONFLICT = re.compile(r"^(<{7} |>{7} )", re.M)
_TEST_TIMEOUT_S = 300
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _package_json(folder: Path) -> dict:
    try:
        data = json.loads(_read(folder / "package.json") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _dependencies(folder: Path) -> set[str]:
    names: set[str] = set()
    for path in folder.glob("requirements*.txt"):
        names |= {m[0].lower() for m in re.finditer(r"^[A-Za-z0-9][\w.-]*", _read(path), re.M)}
    names |= {n.lower() for n in re.findall(r"""["']([A-Za-z0-9][\w.-]*)\s*(?:[\[<>=~!;][^"']*)?["']""",
                                            _read(folder / "pyproject.toml"))}
    package = _package_json(folder)
    for group in ("dependencies", "devDependencies"):
        if isinstance(package.get(group), dict):
            names |= set(package[group])
    return names


def detect_stack(folder: Path) -> dict:
    """{"languages": most used first, "frameworks": [...], "tests": "pytest" | "unittest" | "npm" | ""}"""
    counts: dict[str, int] = {}
    python_tests = uses_pytest = False
    for root, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if f not in _SKIP]
        for name in files:
            language = _LANGUAGES.get(Path(name).suffix.lower())
            if language:
                counts[language] = counts.get(language, 0) + 1
            if re.fullmatch(r"test_.*\.py|.*_test\.py", name):
                python_tests = True
                uses_pytest = uses_pytest or "pytest" in _read(Path(root) / name)
    needs = _dependencies(folder)
    tests = ""
    if python_tests:
        configured = "pytest" in needs or uses_pytest or (folder / "pytest.ini").exists()
        tests = "pytest" if configured else "unittest"
    else:
        script = (_package_json(folder).get("scripts") or {}).get("test", "")
        if script and "no test specified" not in script:
            tests = "npm"
    return {"languages": sorted(counts, key=lambda k: -counts[k]),
            "frameworks": [label for name, label in _FRAMEWORKS.items() if name in needs], "tests": tests}


def describe_stack(stack: dict) -> str:
    if not stack["languages"]:
        return "no code files I recognise"
    text = ", ".join(stack["languages"][:5])
    if stack["frameworks"]:
        text += f" with {', '.join(stack['frameworks'])}"
    return text + (f"; tests run with {stack['tests']}" if stack["tests"] else "; no tests found")


# ── Reading the files ────────────────────────────────────────────────────────

def _python_problem(text: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return f"line {error.lineno}: {error.msg}"
    except ValueError as error:
        return str(error)
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.ClassDef)):
            continue
        seen: dict[str, int] = {}
        for node in scope.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.decorator_list:
                if node.name in seen:
                    return f"line {node.lineno}: {node.name} replaces the one on line {seen[node.name]}"
                seen[node.name] = node.lineno
    return ""


def _javascript_problem(text: str, suffix: str, node: str) -> str:
    """What `node --check` says. It parses the file and does not run it."""
    with tempfile.TemporaryDirectory() as scratch:
        module = suffix == ".js" and re.search(r"^\s*(import|export)\b", text, re.M)
        copy = Path(scratch) / f"file{'.mjs' if module else suffix}"
        copy.write_text(text, encoding="utf-8")
        try:
            done = subprocess.run([node, "--check", str(copy)], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=20, creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return ""
    if not done.returncode:
        return ""
    line = re.search(r":(\d+)\s*$", done.stderr, re.M)
    error = re.search(r"^SyntaxError: (.*)$", done.stderr, re.M)
    return f"line {line[1] if line else '?'}: {error[1]}" if error else ""


def static_problems(folder: Path, files: dict[str, str], stack: dict) -> dict[str, str]:
    """{file: its first problem} for ``files`` (name: text). Runs none of them."""
    problems, node = {}, shutil.which("node")
    for name, text in files.items():
        suffix, problem = Path(name).suffix.lower(), ""
        conflict = _CONFLICT.search(text)
        if conflict:
            problem = f"line {text.count(chr(10), 0, conflict.start()) + 1}: an unfinished merge"
        elif suffix == ".py":
            problem = _python_problem(text)
        elif suffix == ".json" and not re.match(r"[tj]sconfig", Path(name).name):    # those may hold comments
            try:
                json.loads(text.lstrip("\ufeff") or "null")
            except ValueError as error:
                problem = str(error)
        elif suffix in (".js", ".mjs", ".cjs") and node:
            problem = _javascript_problem(text, suffix, node)
        if problem:
            problems[name] = problem
    return problems


# ── Running the tests ────────────────────────────────────────────────────────

def _project_python(folder: Path) -> str | None:
    for name in (".venv", "venv", "env"):
        for inner in ("Scripts/python.exe", "bin/python"):
            if (folder / name / inner).is_file():
                return str(folder / name / inner)
    from core.generated_code import find_python
    return find_python()


def run_tests(folder: Path, stack: dict) -> dict | None:
    """{"ok", "failed": [names], "output"}, or None when the project has no tests to run."""
    kind = stack.get("tests")
    program = shutil.which("npm") if kind == "npm" else _project_python(folder) if kind else None
    if not program:
        return None
    command = [program, "test"] if kind == "npm" else \
        [program, "-m", "pytest", "-q", "-p", "no:cacheprovider"] if kind == "pytest" else \
        [program, "-m", "unittest", "discover"]
    from core.lifecycle import stop_process_tree, track
    process = track(subprocess.Popen(
        command, cwd=str(folder), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW,
        env=environment_without_secrets(CI="1", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")))
    try:
        output, _ = process.communicate(timeout=_TEST_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        stop_process_tree(process)
        return {"ok": False, "failed": [], "output": f"The tests were still running after {_TEST_TIMEOUT_S} seconds."}
    failed = re.findall(r"^FAILED (\S+)", output, re.M) + re.findall(r"^(?:FAIL|ERROR): (\S+)", output, re.M)
    return {"ok": process.returncode == 0, "failed": failed, "output": output}
