"""Reads the small Markdown subset AURON's documents are written in.

Headings, paragraphs, bullet and numbered lists, tables, quotes, rules, and
**bold** or *italic* inside a line. Anything else is kept as plain text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
_BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
_NUMBER = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE_LINE = re.compile(r"^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$")
_INLINE = re.compile(r"\*\*(.+?)\*\*|(?<![\w*])\*([^\s*](?:[^*]*[^\s*])?)\*(?![\w*])")


@dataclass
class Block:
    """``kind`` is heading, text, bullets, numbers, table, quote or rule."""
    kind: str
    text: str = ""
    level: int = 0
    items: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)


@dataclass(frozen=True)
class Run:
    text: str
    bold: bool = False
    italic: bool = False


def runs(text: str) -> list[Run]:
    """One line, cut where its emphasis changes."""
    found, at = [], 0
    for match in _INLINE.finditer(text):
        if match.start() > at:
            found.append(Run(text[at:match.start()]))
        found.append(Run(match[1], bold=True) if match[1] else Run(match[2], italic=True))
        at = match.end()
    if at < len(text):
        found.append(Run(text[at:]))
    return found


def plain(text: str) -> str:
    return "".join(run.text for run in runs(text))


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def unfence(text: str) -> str:
    """An AI reply without the code fence some models put around it."""
    match = re.fullmatch(r"\s*```[\w-]*\n(.*?)\n?```\s*", text, re.S)
    return match[1] if match else text


def parse(text: str) -> list[Block]:
    blocks: list[Block] = []
    paragraph: list[str] = []

    def close_paragraph() -> None:
        if paragraph:
            blocks.append(Block("text", " ".join(paragraph)))
            paragraph.clear()

    def add_item(kind: str, item: str) -> None:
        close_paragraph()
        if not (blocks and blocks[-1].kind == kind):
            blocks.append(Block(kind))
        blocks[-1].items.append(item)

    lines = unfence(str(text or "")).replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        following = lines[i + 1] if i + 1 < len(lines) else ""
        i += 1
        if not line.strip():
            close_paragraph()
        elif _RULE.match(line):
            close_paragraph()
            blocks.append(Block("rule"))
        elif match := _HEADING.match(line):
            close_paragraph()
            blocks.append(Block("heading", plain(match[2]), level=len(match[1])))
        elif "|" in line and "|" in following and _TABLE_LINE.match(following):
            close_paragraph()
            rows = [_cells(line)]
            i += 1
            while i < len(lines) and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            width = len(rows[0])
            blocks.append(Block("table", rows=[(row + [""] * width)[:width] for row in rows]))
        elif match := _BULLET.match(line):
            add_item("bullets", match[1])
        elif match := _NUMBER.match(line):
            add_item("numbers", match[1])
        elif line.lstrip().startswith(">"):
            close_paragraph()
            blocks.append(Block("quote", line.lstrip()[1:].strip()))
        else:
            paragraph.append(line.strip())
    close_paragraph()
    return blocks
