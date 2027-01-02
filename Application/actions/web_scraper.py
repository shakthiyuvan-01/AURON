"""Reads the text of a web page, or looks something up on the web."""
from __future__ import annotations

from core.data.database import get_db
from core.tasks.web import FetchError, Refused, fetch_document, format_page


def _read(url: str, save: bool) -> str:
    try:
        page = fetch_document(url)
    except (Refused, FetchError) as error:
        return f"I couldn't read {url}: {error}"
    if save:
        get_db().add_article(page["title"], page["url"], summary=page["text"][:300],
                             raw_markdown=page["text"], source="web")
    return format_page(page, 8000) + ("\n\nSaved to your articles." if save else "")


def _search(query: str) -> str:
    from actions.web_search import results
    try:
        found = results(query, 5)
    except Exception as error:
        return f"The search didn't work: {error}"
    return "\n\n".join("\n".join(str(r[k]) for k in ("title", "url", "snippet") if r.get(k)) for r in found) \
        or f"Nothing found for {query}."


def web_scraper(parameters: dict | None = None, **_) -> str:
    args = parameters or {}
    url, query = (str(args.get(name) or "").strip() for name in ("url", "query"))
    if str(args.get("action") or "").strip().lower() == "search" or (query and not url):
        return _search(query) if query else "What should I search for?"
    return _read(url, args.get("save") is True) if url else "Give me the address of the page."
