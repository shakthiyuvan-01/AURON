"""Writes a text the user asks for, saves it on the Desktop and opens it."""
from __future__ import annotations

from core.documents.files import destination, log, show
from core.llm_client import chat

_SYSTEM = (
    "You write texts for the user: letters, essays, poems, notes, code, anything they describe. "
    "Reply with the finished text and nothing around it. Plain text, without Markdown. Where only the "
    "user knows a fact, such as a name or a date, leave a short [placeholder] instead of inventing it."
)


def content_writer(parameters: dict | None = None, player=None, **_) -> str:
    topic = str((parameters or {}).get("topic") or "").strip()
    if not topic:
        return "What should I write?"
    log(player, f"[Writer] {topic[:80]}")
    try:
        text = chat(topic, system=_SYSTEM)
        path = destination(topic[:60], ".txt")
        # Notepad and old editors recognise UTF-8 by this mark.
        path.write_text(text + "\n", encoding="utf-8-sig")
    except (RuntimeError, OSError) as error:
        return f"I couldn't write that: {error}"
    opened = " It's open now." if show(path) else ""
    return f"Written and saved to {path}.{opened}"
