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
OPERATIONS = ("list", "count", "sum", "mean", "min", "max")
MAX_READ = 20_000             # characters returned by one read
MAX_BYTES = 20_000_000
MAX_GROUPS = 200
MAX_ROWS = 200                # rows shown by one "list"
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


def unnamed_people(path: Path) -> str:
    """The first row of a CSV file that has "I" or "me" where a name belongs, or ""."""
    if path.suffix.lower() != ".csv":
        return ""
    try:
        rows = read_table(path)[1]
    except (OSError, ValueError):
        return ""
    return next((", ".join(str(v) for v in row.values()) for row in rows
                 if {"I", "me", "Me", "myself"} & {str(v).strip() for v in row.values()}), "")


def defined_names(text: str) -> set[str]:
    """The functions and classes a Python program defines; empty when it does not parse."""
    try:
        return {n.name for n in ast.parse(text).body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set()


def real_newlines(text: str) -> str:
    """Text whose line breaks a model wrote as the two characters \\ and n, put right.
    Small models do that in tool calls. Text that has real line breaks is left alone,
    and so is a line with a Windows path in it, like C:\\new."""
    if "\n" in text or "\\n" not in text or re.search(r"\b[A-Za-z]:\\", text):
        return text
    return text.replace("\\r", "").replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')


def _closed_quotes(text: str) -> str:
    """Docstrings closed with the quotes they were opened with. Small models write
    \"""Prices for the shop.\" in a tool call, where every quote has to be escaped."""
    lines, n = text.split("\n"), 0
    while n < len(lines):
        start = re.match(r"""(\s*)(\"{3}|\'{3}|\"(?!\")|\'(?!\'))(.*)""", lines[n])
        if not start:
            n += 1
            continue
        mark = start[2][0]
        rest = start[3].rstrip()
        if len(start[2]) == 1 and mark in rest:        # an ordinary string
            n += 1
            continue
        lines[n] = f"{start[1]}{mark * 3}{start[3]}"
        end, body = n, rest
        while mark * 3 not in body and not body.endswith(mark) and end + 1 < len(lines):
            end += 1
            body = lines[end].rstrip()
        if mark * 3 not in body and body.endswith(mark):
            lines[end] = lines[end].rstrip().rstrip(mark) + mark * 3
        n = end + 1
    return "\n".join(lines)


def mended_program(text: str) -> str:
    """A Python program whose line breaks or docstring quotes a model got wrong, put right.
    Only what then parses counts: otherwise the text comes back as it was."""
    breaks = text.replace("\\r", "").replace("\\n", "\n").replace('\\"', '"')
    for candidate in (text, real_newlines(text), _closed_quotes(text), breaks, _closed_quotes(breaks),
                      _opening_closed(breaks)):
        try:
            tree = ast.parse(candidate)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        only = tree.body[0] if len(tree.body) == 1 else None
        if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and isinstance(only.value.value, str):
            inside = mended_program(only.value.value)      # the whole program, put in quotes
            for program in (inside, _opening_closed(breaks)):
                if defined_names(program):
                    return program
        return candidate
    return text


def _opening_closed(text: str) -> str:
    """The same for a docstring on the first line that runs on into the program."""
    match = re.match(r"""\s*("{3}|'{3})\s*([^\n"']+)\n(?=\s*(?:def|class|import|from|@)\b)""", text)
    if not match:
        return text
    rest = text[match.end():].rstrip()
    return f"{match[1]}{match[2].strip()}{match[1]}\n{rest.removesuffix(match[1]).rstrip()}\n"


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


def _named(columns: list[str], text: str) -> str | None:
    """The column `text` names, or None."""
    text = text.strip().strip("\"'`[]").strip().lower()
    return next((c for c in columns if c.lower() == text), None)


def _amounts(columns: list[str], text: str):
    """(its name, row -> Decimal or None) for a column, or for arithmetic on columns, like tickets * price."""
    name = _named(columns, text)
    if name:
        return name, lambda row: _number(row.get(name))
    names = sorted((c for c in columns if c), key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, names)) + r")(?!\w)", re.I)
    used = {_column(columns, m) for m in pattern.findall(text)}
    if not used or not re.search(r"[-+*/%]", text):
        _column(columns, text)                  # says which columns there are
    _evaluate(pattern.sub("1", text))           # a mistake in it is reported once, not once for each row

    def work_out(row: dict) -> Decimal | None:
        values = {c: _number(row.get(c)) for c in used}
        if None in values.values():
            return None
        try:
            return _evaluate(pattern.sub(lambda m: f"({values[_column(columns, m[1])]:f})", text))
        except ValueError:                      # a division by zero in this row
            return None
    return " ".join(text.split()), work_out


_COMPARE = {"<=": operator.le, ">=": operator.ge, "!=": operator.ne, "<>": operator.ne, "==": operator.eq,
            "=": operator.eq, "<": operator.lt, ">": operator.gt}
_DATE = re.compile(r"\d{4}-\d\d-\d\d")
_BLANK = {"", "blank", "(blank)", "empty", "null", "none"}


def _condition(columns: list[str], text: str):
    """One condition, like stock < reorder_level, as a test of a row: None when it cannot be compared."""
    found = re.fullmatch(r"\s*(.+?)\s*(<=|>=|!=|<>|==|=|<|>|\bis\s+not\b|\bis\b)\s*(.*?)\s*", text, re.I | re.S)
    if not found:
        raise ValueError(f"where cannot be read at {text.strip()!r}; write it like: region = North and amount > 50")
    name, sign, wanted = _column(columns, found[1].strip("\"'`[]")), found[2].lower(), found[3]
    sign = {"is": "="}.get(sign, "!=" if sign.startswith("is") else sign)
    compare, quoted = _COMPARE[sign], wanted[:1] in "\"'" and wanted[:1] == wanted[-1:] and len(wanted) > 1
    other = None if quoted else _named(columns, wanted)
    wanted = wanted[1:-1] if quoted else wanted
    equal = sign in ("=", "==", "!=", "<>")

    def test(row: dict) -> bool | None:
        left = str(row.get(name) or "").strip()
        right = str(row.get(other) or "").strip() if other else wanted.strip()
        if equal and not other and right.lower() in _BLANK:
            return compare(left.lower() in _BLANK, True)
        a, b = _number(left), _number(right)
        if a is not None and b is not None:
            return compare(a, b)
        if equal:
            return compare(left.casefold(), right.casefold())
        if _DATE.fullmatch(left) and _DATE.fullmatch(right):
            return compare(left, right)
        if b is None and not other and not _DATE.fullmatch(right):
            raise ValueError(f"{right!r} is not a column, a number or a date like 2026-03-31, so nothing can be {sign} it")
        return None
    return name, test


def _conditions(columns: list[str], where: str) -> list:
    """`where` in parts. An "and" counts only before the next condition: a value can hold one too."""
    names = "|".join(re.escape(c) for c in sorted((c for c in columns if c), key=len, reverse=True))
    if re.search(rf"\s+or\s+[\"'`\[]?(?:{names})[\"'`\]]?\s*(?:[<>=!]|is\b)", where, re.I):
        raise ValueError("where takes only 'and', not 'or'; ask once for each side instead")
    parts = re.split(rf"\s+and\s+(?=[\"'`\[]?(?:{names})[\"'`\]]?\s*(?:[<>=!]|is\b))", where, flags=re.I)
    return [_condition(columns, part) for part in parts]


def _row_text(values) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="").writerow(values)
    return out.getvalue()


def table_query(path: Path, operation: str, column: str = "", group_by: str = "", where: str = "") -> str:
    columns, table = read_table(path)
    if operation not in OPERATIONS:
        raise ValueError(f"operation must be one of: {', '.join(OPERATIONS)}")
    rows, unclear, hint = table, 0, ""
    for name, test in _conditions(columns, where) if where.strip() else []:
        tested = [(row, test(row)) for row in rows]
        unclear += sum(1 for _, result in tested if result is None)
        rows = [row for row, result in tested if result]
        if not rows and not hint:
            seen = list(dict.fromkeys(str(r.get(name) or "").strip() or "(blank)" for r in table))
            hint = f"No row matches. Values in {name}: {', '.join(seen[:10])}{', ...' if len(seen) > 10 else ''}"
    if operation not in ("count", "list") and not column.strip():
        raise ValueError(f"{operation} needs a column")
    column, amount = _amounts(columns, column) if column.strip() else ("", None)
    group_by = _column(columns, group_by) if group_by.strip() else ""
    about = f"from {len(rows)} rows" if rows or not where.strip() else f"from 0 of {len(table)} rows"
    about += f"; {unclear} left out, blank or not a number where it is compared" if unclear else ""

    if operation == "list":
        extra = column if column and column not in columns else ""
        lines = [_row_text(columns + ([extra] if extra else []))]
        for row in rows[:MAX_ROWS]:
            value = amount(row) if extra else None
            lines.append(_row_text([str(row.get(c) or "").strip() for c in columns]
                                   + (["" if value is None else _plain(value)] if extra else [])))
        if len(rows) > MAX_ROWS:
            lines.append(f"[{len(rows) - MAX_ROWS} more rows not shown]")
        return "\n".join([*lines, *([hint] if hint else []), f"({about})"])

    groups: dict[str, list] = {}
    skipped = 0
    for row in rows:
        value = amount(row) if amount and operation != "count" else Decimal(1)
        if value is None:
            skipped += 1
            continue
        groups.setdefault(str(row.get(group_by) or "").strip() if group_by else "", []).append((value, row))

    def work_out(pairs: list) -> Decimal:
        values = [value for value, _ in pairs]
        if operation in ("min", "max"):
            return min(values) if operation == "min" else max(values)
        total = sum(values, Decimal(0))
        return total / len(values) if operation == "mean" else total

    what = f"{operation} of {column}" if column else operation
    if not groups:
        lines = [f"{what}: {'0' if operation == 'count' else 'no matching numbers'}", *([hint] if hint else [])]
    elif group_by:
        each = {name or "(blank)": work_out(pairs) for name, pairs in groups.items()}
        lines = [f"{what} by {group_by}:"] + [f"{name}: {_plain(v)}" for name, v in list(each.items())[:MAX_GROUPS]]
        if len(each) > MAX_GROUPS:
            lines.append(f"[{len(each) - MAX_GROUPS} more groups not shown]")
        if len(each) > 1:
            # Seen live: a model read 8490 and 7800, and named the 7800 as the highest.
            for word, best in (("highest", max(each.values())), ("lowest", min(each.values()))):
                lines.append(f"{word}: {', '.join([n for n, v in each.items() if v == best][:10])} ({_plain(best)})")
    else:
        best = work_out(groups[""])
        lines = [f"{what}: {_plain(best)}"]
        if operation in ("min", "max") and len(columns) > 1:
            row = next(row for value, row in groups[""] if value == best)
            lines.append(f"(one row, not a total: {_row_text([str(row.get(c) or '').strip() for c in columns])})")
    about += f"; {skipped} skipped, not a number" if skipped else ""
    return "\n".join([*lines, f"({about})"])


# ── Arithmetic ────────────────────────────────────────────────────────────

_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_CALLS = {"abs": abs, "min": min, "max": max, "round": round, "sum": lambda *v: sum(v, Decimal(0))}


def calculate(expression: str) -> str:
    """One arithmetic expression, worked out exactly."""
    return _plain(_evaluate(expression))


def _evaluate(expression: str) -> Decimal:
    """The expression is read as a syntax tree and never evaluated as code."""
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
        return work_out(tree)
    except ArithmeticError as e:
        raise ValueError(f"that cannot be worked out ({type(e).__name__})") from None
