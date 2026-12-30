"""Decides whether a finished task is right, by looking at the files it left behind.

No AI is involved. Every task's checks are data in its task.json, and each kind of
check is one function here. A check returns "" when it holds, or why it does not.

`path` names a file the team saved. The path "answer" means its written answer.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ANSWER = "answer"


def numbers(text: str) -> list[float]:
    """Every number in the text. 1,234.50 is one number; signs are left out."""
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(str(value).strip().replace(",", "").lstrip("$€£₹"))
    except ValueError:
        return None


def same(got, want) -> bool:
    """Equal, where 1150 and "1,150.00" are the same and case does not matter."""
    if isinstance(want, dict):
        return isinstance(got, dict) and got.keys() == want.keys() and all(same(got[k], want[k]) for k in want)
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(map(same, got, want))
    if isinstance(want, (int, float)):
        number = _number(got)
        return number is not None and abs(number - want) < 0.005
    return str(got).strip().casefold() == str(want).strip().casefold()


# ── The kinds of check ────────────────────────────────────────────────────

def _check_number(c, text):
    lines = [line for line in text.splitlines() if c.get("near", "").casefold() in line.casefold()]
    if any(abs(n - c["value"]) <= c.get("tolerance", 0.005) for line in lines for n in numbers(line)):
        return ""
    where = f" on a line with \"{c['near']}\"" if c.get("near") else ""
    return f"{c['value']} is not there{where}"


def _check_text(c, text):
    found = any(t.casefold() in text.casefold() for t in c["any"])
    return "" if found else f"does not mention {' or '.join(c['any'])}"


def _check_absent(c, text):
    found = [t for t in c["any"] if t.casefold() in text.casefold()]
    return f"should not say {found[0]!r}" if found else ""


def _check_pattern(c, text):
    found = any(re.search(p, text, re.I | re.M) for p in c["any"])
    return "" if found else "nothing in it matches " + " or ".join(f"/{p}/" for p in c["any"])


def _check_no_pattern(c, text):
    found = next((m for p in c["any"] if (m := re.search(p, text, re.I | re.M))), None)
    return f"should not say {found.group(0).strip()!r}" if found else ""


def _check_words(c, text):
    count = len(text.split())
    if c["kind"] == "max_words":
        return "" if count <= c["value"] else f"has {count} words, over {c['value']}"
    return "" if count >= c["value"] else f"has {count} words, under {c['value']}"


def _check_json(c, text):
    try:
        got = json.loads(text)
    except ValueError as e:
        return f"is not valid JSON ({e})"
    return "" if same(got, c["value"]) else f"holds {json.dumps(got, ensure_ascii=False)[:300]}"


def _check_csv_rows(c, text):
    """The file has exactly these rows, in any order, judged on the named columns."""
    rows = list(csv.DictReader(io.StringIO(text), skipinitialspace=True))
    rows = [{str(k).strip().casefold(): v for k, v in r.items()} for r in rows]
    if not rows or any(col not in rows[0] for col in c["columns"]):
        return f"does not have the columns {', '.join(c['columns'])}"
    left = [[r[col] for col in c["columns"]] for r in rows]
    for want in c["rows"]:
        match = next((r for r in left if same(r, want)), None)
        if match is None:
            return f"has no row for {want}"
        left.remove(match)
    return f"has rows that do not belong: {left}" if left else ""


_TEXT_CHECKS = {"number": _check_number, "text": _check_text, "absent": _check_absent, "pattern": _check_pattern,
                "no_pattern": _check_no_pattern, "max_words": _check_words, "min_words": _check_words,
                "json": _check_json, "csv_rows": _check_csv_rows}
KINDS = {*_TEXT_CHECKS, "python"}


def _check_python(c, source: Path, hidden: Path) -> str:
    """Runs the task's hidden test on the saved module. This executes code a model
    wrote, in a process of its own with an empty environment and a time limit."""
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(source, tmp)
        shutil.copy(hidden / c["test"], tmp)
        start = f"import runpy, sys; sys.path.insert(0, {tmp!r}); runpy.run_path({c['test']!r}, run_name='__main__')"
        try:
            run = subprocess.run([sys.executable, "-I", "-B", "-c", start], cwd=tmp, env={}, capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return "its test did not finish in 20 seconds"
    lines = run.stderr.strip().splitlines()
    failed = [line.strip() for line in lines if line.strip().startswith("assert ")][-1:]
    return "" if run.returncode == 0 else "fails its test: " + " ".join(failed + lines[-1:])[:300]


# ── Grading ───────────────────────────────────────────────────────────────

def grade(checks: list[dict], files: Path, answer: str, hidden: Path) -> list[str]:
    """What is wrong with the work, one sentence per failed check. [] means it passes."""
    problems = []
    for c in checks:
        name = c["path"]
        path = files / name
        if name != ANSWER and not path.is_file():
            problem = "was not saved"
        elif c["kind"] == "python":
            problem = _check_python(c, path, hidden)
        else:
            text = answer if name == ANSWER else path.read_bytes().decode("utf-8-sig", errors="replace")
            problem = _TEXT_CHECKS[c["kind"]](c, text)
        if problem:
            problems.append(f"{name} {problem}")
    return list(dict.fromkeys(problems))
