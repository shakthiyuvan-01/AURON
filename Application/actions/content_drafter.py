"""Drafts captions for social media and keeps every version, so one can be refined later."""
from __future__ import annotations

from core.data.database import get_db
from core.llm_client import chat

_PLATFORMS = {
    "instagram": "an Instagram caption: a strong first line, short paragraphs, 3 to 5 fitting hashtags at the end",
    "linkedin": "a LinkedIn post: professional and personal, short paragraphs, at most 3 hashtags",
    "twitter": "one post for X of at most 280 characters",
    "general": "a short social media post that fits any platform",
}
_VOICE = "Clear, confident, and concise."


def _system(platform: str) -> str:
    voice = get_db().get_setting("brand_voice", _VOICE)
    return (f"You write {_PLATFORMS[platform]}. The user's own voice: {voice} "
            "Invent no facts, numbers or quotes. Reply with the text to post and nothing else.")


def _save(draft_id: int | None, request: str, caption: str) -> int:
    """Stores a request and its result. A new draft gets the number of its first row."""
    db = get_db().connect()
    with db:
        for role, content, text in (("user", request, None), ("assistant", caption, caption)):
            row = db.execute("INSERT INTO draft_versions (draft_id, role, content, caption) VALUES (?, ?, ?, ?)",
                             (draft_id or 0, role, content, text)).lastrowid
            if draft_id is None:
                draft_id = row
                db.execute("UPDATE draft_versions SET draft_id = ? WHERE id = ?", (row, row))
    return draft_id


def _latest(draft_id: int | None) -> tuple[int, str] | None:
    """(number, caption) of a draft, or of the newest one."""
    where, values = ("AND draft_id = ?", (draft_id,)) if draft_id else ("", ())
    row = get_db().connect().execute(
        f"SELECT draft_id, caption FROM draft_versions WHERE caption IS NOT NULL {where} "  # fixed text  # nosec B608
        "ORDER BY id DESC LIMIT 1", values).fetchone()
    return (row["draft_id"], row["caption"]) if row else None


def _draft(args: dict) -> str:
    topic = str(args.get("topic") or "").strip()
    if not topic:
        return "What is the post about?"
    platform = str(args.get("platform") or "general").strip().lower()
    platform = {"x": "twitter"}.get(platform, platform)
    if platform not in _PLATFORMS:
        platform = "general"
    caption = chat(topic, system=_system(platform))
    number = _save(None, f"{platform}: {topic}", caption)
    return f"Draft {number}:\n\n{caption}"


def _refine(args: dict) -> str:
    wish = str(args.get("instruction") or "").strip()
    if not wish:
        return "How should I change it?"
    try:
        wanted = int(args["draft_id"]) if args.get("draft_id") else None
    except (TypeError, ValueError):
        return "The draft number has to be a number."
    draft = _latest(wanted)
    if draft is None:
        return f"There is no draft {wanted}." if wanted else "There is no draft yet."
    number, caption = draft
    first = get_db().connect().execute(
        "SELECT content FROM draft_versions WHERE draft_id = ? AND role = 'user' ORDER BY id LIMIT 1",
        (number,)).fetchone()
    platform = str(first["content"]).split(":")[0] if first else ""
    caption = chat(f"The post:\n{caption}\n\nChange it like this: {wish}",
                   system=_system(platform if platform in _PLATFORMS else "general"))
    _save(number, wish, caption)
    return f"Draft {number}, changed:\n\n{caption}"


def content_drafter(parameters: dict | None = None, **_) -> str:
    args = parameters or {}
    refine = str(args.get("action") or "").strip().lower() == "refine"
    try:
        return _refine(args) if refine else _draft(args)
    except RuntimeError as error:
        return f"I couldn't draft that: {error}"
