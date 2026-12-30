"""core/tasks/data.py — reading files and doing exact arithmetic for a background task.

Models are unreliable at adding up a column, and a checker that adds it up the
same way repeats the mistake. These functions do the sums in code, so the agent
that writes a figure and the agent that checks it both get it from here.

Everything stays inside the task's folder: `inputs/` holds copies of what the
user attached, `files/` holds what the task has written.
"""
from __future__ import annotations

import ast
import csv
import io
import json
import operator
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

FOLDERS = ("files", "inputs")
OPERATIONS = ("count", "sum", "mean", "min", "max")
MAX_READ = 20_000             # characters returned by one read
MAX_BYTES = 20_000_000
MAX_GROUPS = 200
DOCUMENTS = {".pdf": b"%PDF", ".docx": b"PK", ".pptx": b"PK"}     # how such a file really starts


def find_file(workdir: Path, name: str) -> Path:
    """The file `name` means: a path inside the task's folder, or a bare name
    looked up in files/ and then inputs/. Raises when it is outside or missing."""
    root = Path(workdir).resolve()
    text = str(name or "").strip().strip('"').replace("\\", "/")
    if not text:
        raise ValueError("path is empty")
    for candidate in (root / text, *(root / folder / text for folder in FOLDERS)):
        path = candidate.resolve()
        if not any((root / folder).resolve() in path.parents for folder in FOLDERS):
            continue
        if path.is_file():
            return path
    raise FileNotFoundError(f"there is no file called {text} in this task's folder")


def list_files(workdir: Path) -> list[tuple[str, int]]:
    root = Path(workdir)
    return [(path.relative_to(root).as_posix(), path.stat().st_size)
            for folder in ("inputs", "files") for path in sorted((root / folder).rglob("*"))
            if path.is_file()]


def read_text(path: Path) -> str:
    """The words in a file. For a PDF, Word or PowerPoint file that is the text a reader sees."""
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("that file is larger than 20 MB")
    raw = path.read_bytes()
    if raw.startswith(DOCUMENTS.get(path.suffix.lower(), b"\0")):
        return _document_text(path)
    if b"\0" in raw[:4096]:
        raise ValueError("that is not a text file")
    return raw.decode("utf-8-sig", errors="replace")


def _document_text(path: Path) -> str:
    from actions.file_processor import document_text
    try:
        text = document_text(path)
    except Exception as e:               # a damaged file, or the library for it is missing
        raise ValueError(f"{path.name} cannot be read: {e}") from e
    if not text.strip():
        raise ValueError(f"{path.name} has no text in it; it may be a scan")
    return text


def syntax_fault(path: Path) -> str:
    """Why a program or a JSON file cannot be read by a computer, or "" when it can.
    Nothing is run: Python files are only parsed."""
    try:
        if path.suffix.lower() == ".py":
            ast.parse(read_text(path))
        elif path.suffix.lower() == ".json":
            json.loads(read_text(path))
    except SyntaxError as e:
        return f"{path.name} is not valid Python: {e.msg}, line {e.lineno}"
    except (ValueError, RecursionError, MemoryError) as e:
        return f"{path.name} cannot be read: {e}"
    return ""


def real_newlines(text: str) -> str:
    """Text whose line breaks a model wrote as the two characters \\ and n, put right.
    Small models do that in tool calls. Text that has real line breaks is left alone,
    and so is a line with a Windows path in it, like C:\\new."""
    if "\n" in text or "\\n" not in text or re.search(r"\b[A-Za-z]:\\", text):
        return text
    return text.replace("\\r", "").replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')


def read_part(path: Path, offset: int = 0) -> str:
    text = read_text(path)
    offset = max(0, int(offset))
    part = text[offset:offset + MAX_READ]
    end = offset + len(part)
    if end < len(text):
        part += f"\n[{len(text) - end} more characters: read on with offset={end}]"
    return part or "(empty)"


# ── Tables ────────────────────────────────────────────────────────────────

def read_table(path: Path) -> tuple[list[str], list[dict]]:
    text = read_text(path)
    first = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=first.count)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    columns = [str(c).strip() for c in reader.fieldnames or []]
    if not columns:
        raise ValueError("the table has no header row")
    reader.fieldnames = columns
    return columns, [row for row in reader if any(str(v or "").strip() for v in row.values())]


def _number(value) -> Decimal | None:
    text = str(value or "").strip().replace(",", "").replace(" ", "").lstrip("$€£₹")
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _plain(number: Decimal) -> str:
    text = f"{number.quantize(Decimal('0.0001')) if number.as_tuple().exponent < -4 else number:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _column(columns: list[str], name: str) -> str:
    match = next((c for c in columns if c.lower() == name.strip().lower()), None)
    if match is None:
        raise ValueError(f"there is no column {name!r}; the columns are: {', '.join(columns)}")
    return match


def table_query(path: Path, operation: str, column: str = "", group_by: str = "",
                where_column: str = "", where_value: str = "") -> str:
    columns, rows = read_table(path)
    if operation not in OPERATIONS:
        raise ValueError(f"operation must be one of: {', '.join(OPERATIONS)}")
    if where_column:
        key = _column(columns, where_column)
        rows = [r for r in rows if str(r.get(key) or "").strip().lower() == where_value.strip().lower()]
    if operation != "count" and not column:
        raise ValueError(f"{operation} needs a column")
    column = _column(columns, column) if column else ""
    group_by = _column(columns, group_by) if group_by else ""

    groups: dict[str, list] = {}
    skipped = 0
    for row in rows:
        value = _number(row.get(column)) if column else Decimal(1)
        if value is None and operation != "count":
            skipped += 1
            continue
        groups.setdefault(str(row.get(group_by) or "").strip() if group_by else "", []).append(value)

    def work_out(values: list) -> str:
        if operation == "count":
            return str(len(values))
        if operation == "sum":
            return _plain(sum(values, Decimal(0)))
        if operation == "mean":
            return _plain(sum(values, Decimal(0)) / len(values))
        return _plain(min(values) if operation == "min" else max(values))

    what = f"{operation} of {column}" if column else operation
    if not groups:
        lines = [f"{what}: {'0' if operation == 'count' else 'no matching numbers'}"]
    elif group_by:
        lines = [f"{what} by {group_by}:"] + [f"{name or '(blank)'}: {work_out(values)}"
                                             for name, values in list(groups.items())[:MAX_GROUPS]]
        if len(groups) > MAX_GROUPS:
            lines.append(f"[{len(groups) - MAX_GROUPS} more groups not shown]")
    else:
        lines = [f"{what}: {work_out(groups[''])}"]
    lines.append(f"(from {len(rows)} rows" + (f"; {skipped} skipped, not a number" if skipped else "") + ")")
    return "\n".join(lines)


# ── Arithmetic ────────────────────────────────────────────────────────────

_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_CALLS = {"abs": abs, "min": min, "max": max, "round": round, "sum": lambda *v: sum(v, Decimal(0))}


def calculate(expression: str) -> str:
    """One arithmetic expression, read as a syntax tree and never evaluated as code."""
    text = str(expression or "").strip()
    if len(text) > 500:
        raise ValueError("that expression is too long")
    try:
        tree = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise ValueError("that is not an arithmetic expression") from None

    def work_out(node) -> Decimal:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = work_out(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            left, right = work_out(node.left), work_out(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(right) > 100 or abs(left) > 10 ** 6:
                    raise ValueError("that power is too large")
                return left ** right
            if type(node.op) in _BINARY:
                if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                    raise ValueError("division by zero")
                return _BINARY[type(node.op)](left, right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _CALLS \
                and node.args and not node.keywords:
            args = [item for arg in node.args
                    for item in (arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg])]
            values = [work_out(a) for a in args]
            if node.func.id == "round":
                return round(values[0], int(values[1]) if len(values) > 1 else 0)
            if node.func.id == "abs" and len(values) != 1:
                raise ValueError("abs takes one number")
            return Decimal(_CALLS[node.func.id](*values))
        raise ValueError("only numbers, + - * / // % **, brackets, abs, min, max, round and sum are allowed")

    try:
        return _plain(work_out(tree))
    except ArithmeticError as e:
        raise ValueError(f"that cannot be worked out ({type(e).__name__})") from None
