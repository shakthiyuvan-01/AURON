"""Excel workbooks."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

# "007" and long digit strings are codes and phone numbers, not amounts.
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14}|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d+)?")
_FORMULA = re.compile(r"=(?:SUM|AVERAGE|COUNT|MIN|MAX|ROUND|IF)\([A-Z0-9:$,.<>=+\-*/ ]*\)|=[A-Z]{1,3}\d+(?:[-+*/][A-Z]{1,3}\d+)+")


def cell_value(value):
    """A number where the text is one, a simple formula as it is, everything else as text."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = str(value).strip()
    if _NUMBER.fullmatch(text):
        number = float(text.replace(",", ""))
        return int(number) if number.is_integer() and "." not in text else number
    return text


def rows_from(data, headers: list[str]) -> tuple[list[str], list[list]]:
    """Headers and rows out of JSON (lists or objects), or CSV text. No rows if it is neither."""
    if isinstance(data, str):
        text = data.strip()
        try:
            data = json.loads(text)
        except ValueError:
            lines = text.splitlines()
            if len(lines) < 2 or not any(mark in lines[0] and mark in lines[1] for mark in ",;\t"):
                return headers, []
            mark = max(",;\t", key=lines[0].count)
            data = [row for row in csv.reader(io.StringIO(text), delimiter=mark) if any(row)]
            if not headers:
                headers, data = data[0], data[1:]
    if isinstance(data, dict):
        inner = next((v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], (list, dict))), None)
        headers = headers or [str(h) for h in data.get("headers") or []]
        data = inner if inner is not None else [[key, value] for key, value in data.items()]
    if not isinstance(data, list):
        return headers, []

    objects = [row for row in data if isinstance(row, dict)]
    if objects and not headers:
        headers = list(dict.fromkeys(str(key) for row in objects for key in row))
    rows = []
    for row in data:
        if isinstance(row, dict):
            by_name = {str(key).lower(): value for key, value in row.items()}
            rows.append([by_name.get(header.lower()) for header in headers])
        else:
            rows.append(list(row) if isinstance(row, (list, tuple)) else [row])
    return headers, rows


def _write(cell, value) -> None:
    value = cell_value(value)
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    cell.value = value
    # Other text that starts with "=" could run commands when the file is opened.
    if isinstance(value, str) and value.startswith("=") and not _FORMULA.fullmatch(value):
        cell.data_type = "s"


def save(path: Path, title: str, headers: list[str], rows: list[list]) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = re.sub(r"[\[\]:*?/\\']", " ", title).strip()[:31] or "Sheet1"
    width = max([len(headers), *(len(row) for row in rows)])
    names: list[str] = []
    for index in range(width):
        name = str(headers[index]).strip() if index < len(headers) else ""
        name = name or f"Column {index + 1}"
        names.append(name if name not in names else f"{name} {index + 1}")

    for column, name in enumerate(names, 1):
        cell = sheet.cell(1, column)
        cell.value, cell.data_type = name, "s"
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E79")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for at, row in enumerate(rows, 2):
        for column, value in enumerate(row, 1):
            _write(sheet.cell(at, column), value)

    for column in range(1, width + 1):
        longest = max(len(str(sheet.cell(row, column).value or "")) for row in range(1, sheet.max_row + 1))
        sheet.column_dimensions[get_column_letter(column)].width = min(max(longest + 3, 10), 60)
    sheet.freeze_panes = "A2"
    if rows:
        table = Table(displayName="Data", ref=f"A1:{get_column_letter(width)}{len(rows) + 1}")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
        sheet.add_table(table)
    book.properties.title, book.properties.creator = title, "AURON"
    book.save(str(path))
