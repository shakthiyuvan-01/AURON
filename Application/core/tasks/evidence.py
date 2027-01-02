"""core/tasks/evidence.py — where a figure came from, and whether an objection holds.

Two questions a language model answers badly and code answers well:

    Is this figure in the report backed by anything?       `unsourced`
    Does this objection point at something in the work?    `standing`

Both only ask for a second look or refuse a pass. Neither can turn a fail into a pass.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from decimal import Decimal, InvalidOperation

from core.tasks.plan import flatten

# A name or a version (A10, v2.1) is not a figure, and neither is a date or a time of day.
_NOT_FIGURES = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\b\d{1,2}([/.])\d{1,2}\1(?:\d{4}|\d{2})\b|\b\d{1,2}:\d{2}(?::\d{2})?\b"
                          r"|\b[^\W\d_]+[-_]?\d[\w.-]*|\b\d+(?:\.\d+){2,}\b(?!,\d)")
_NUMBER = r"\d+(?:[.,]\d+)*"
_FIGURE = re.compile(rf"(?P<money>[$€£₹]\s?)?(?P<number>{_NUMBER})(?P<percent>\s?%)?")
_YEARS = range(1900, 2101)
# Tools whose answers are facts from outside the model.
SOURCES = {"table_query", "calculate", "fetch_page", "search_web", "web_search", "recall_memory", "file_processor"}


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _readings(number: str) -> set[Decimal]:
    """What a written number can mean: 1,826.50 and 1.826,50 are the same amount."""
    texts = {number.replace(",", "")}
    if re.fullmatch(r"\d+(?:\.\d{3})*,\d+", number):
        texts.add(number.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", number):
        texts.add(number.replace(".", ""))
    return {value for text in texts if (value := _decimal(text)) is not None}


def known_values(*texts: str) -> list[Decimal]:
    """Every number in the sources, sorted. Generous: in a table, "4,220.00" may be two cells."""
    out: set[Decimal] = set()
    for text in texts:
        for number in re.findall(_NUMBER, text or ""):
            out |= _readings(number)
            for part in number.split(","):
                out |= _readings(part)
    return sorted(out)


def _backed(value: Decimal, known: list[Decimal]) -> bool:
    """Whether a known number, rounded as this one is written, gives it. 0.25 backs 25%."""
    half = Decimal(5).scaleb(min(0, value.as_tuple().exponent) - 1)

    def between(low: Decimal, high: Decimal) -> bool:
        at = bisect_left(known, low)
        return at < len(known) and known[at] <= high
    return between(value - half, value + half) or between((value - half) / 100, (value + half) / 100)


def unsourced(text: str, known: list[Decimal]) -> list[str]:
    """The figures in `text` that follow from none of the known numbers, as written.

    Only figures a reader would rely on: amounts of money, percentages, decimals, and
    whole numbers from 100. Small whole numbers are mostly counts of words and list numbers."""
    out: list[str] = []
    for match in _FIGURE.finditer(_NOT_FIGURES.sub(" ", str(text or ""))):
        readings = _readings(match["number"])
        if any(_backed(value, known) for value in readings):
            continue
        parts = [r for part in match["number"].split(",") for r in _readings(part)]
        if len(parts) > 1 and all(_backed(value, known) for value in parts):
            continue                       # cells of a table that stand side by side
        if not match["money"] and not match["percent"] and \
                all(v == v.to_integral_value() and (v < 100 or int(v) in _YEARS) for v in readings):
            continue
        if (written := match[0].strip()) not in out:
            out.append(written)
    return out


def sources(pairs, own_files=()) -> list[str]:
    """What the tools answered, as sources for figures. `pairs` are (call, answer text).

    Left out are failed calls, a sum that gives back a number put into it, and tables the
    agent wrote itself: a wrong figure could otherwise vouch for itself."""
    own = {str(f).casefold().removeprefix("files/") for f in own_files}
    out = []
    for call, answer in pairs:
        if call["name"] not in SOURCES or answer.startswith("status="):
            continue
        if call["name"] == "calculate":
            asked, _, answer = answer.rpartition(" = ")
            if _decimal(answer.strip()) in {None, *known_values(asked)}:
                continue
        elif call["name"] == "table_query":
            path = str((call.get("args") or {}).get("path") or "").replace("\\", "/").casefold()
            if path.removeprefix("files/") in own:
                continue
        out.append(answer)
    return out


def _tidy(text) -> str:
    return re.sub(r"[\s\"'`*_#|\\]+", " ", flatten(text)).strip(" .,:;")


def holds(work: str, passage: str) -> bool:
    return _tidy(passage) in _tidy(work)


def as_problem(found: str, correct: str) -> str:
    return f"{str(found).strip()!r} is wrong. It should be: {str(correct).strip() or '(nothing)'}"


def standing(corrections, work: str) -> tuple[list[str], str]:
    """(the corrections that can be true, why the first other one cannot be).

    A correction says which passage of the work is wrong and what belongs there. It cannot
    be true when both are the same, or when the passage is not in the work at all, such as
    a mistake in the user's own file that the work rightly reports."""
    page, kept, objection = _tidy(work), [], ""
    for item in corrections or []:
        found, correct = str(item.get("found") or "").strip(), str(item.get("should_be") or "").strip()
        if not _tidy(found):
            if _tidy(correct) and _tidy(correct) not in page:
                kept.append(f"Missing: {correct}")
            elif correct:
                objection = objection or f"{correct!r} is not missing: it is in the work"
        elif _tidy(found) == _tidy(correct):
            objection = objection or f"{found!r} and {correct!r} are the same, so nothing is wrong there"
        elif _tidy(found) not in page:
            objection = objection or f"{found!r} is not in the work you are checking"
        else:
            kept.append(as_problem(found, correct))
    return kept, objection
