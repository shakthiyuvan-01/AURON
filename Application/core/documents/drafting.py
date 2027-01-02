"""Gets a document's words: the user's own, or a draft from the configured AI."""
from __future__ import annotations

from datetime import date

from core.documents.markup import unfence

_FORMAT = (
    "Write in simple Markdown only: ## headings, paragraphs, - bullets, 1. numbered lists, "
    "| tables |, **bold**. No code fences, no comments about the task, no top-level title. "
    "Where a fact about the user is needed and not given, write a [placeholder]; never invent "
    "names, prices, dates, sources or statistics."
)


class DraftFailed(RuntimeError):
    """No AI provider produced any text."""


def is_finished_text(content: str) -> bool:
    """Whether ``content`` is the text itself rather than a description of it."""
    return len(content) > 600 or content.strip().count("\n") >= 3


def write(kind: str, title: str, brief: str, notes: str = "") -> str:
    """A draft of ``kind`` ("a formal letter", "a report") in AURON's markup."""
    from core.providers import AI

    request = [f"Write {kind} titled: {title}", f"Today is {date.today():%d %B %Y}."]
    if brief:
        request.append(f"What the user asked for:\n{brief}")
    if notes:
        request.append(notes)
    try:
        text = unfence(AI.generate("\n\n".join(request), system=_FORMAT, max_tokens=4000) or "").strip()
    except Exception as error:
        raise DraftFailed(str(error)) from error
    if not text:
        raise DraftFailed("the AI sent back an empty reply")
    return text


def ask_json(prompt: str, system: str = "", max_tokens: int = 4000) -> dict:
    """A JSON object from the AI, or {} when none could be had."""
    from core.providers import AI

    try:
        reply = AI.generate_json(prompt, system=system, max_tokens=max_tokens)
    except Exception:
        return {}
    return reply if isinstance(reply, dict) else {}
