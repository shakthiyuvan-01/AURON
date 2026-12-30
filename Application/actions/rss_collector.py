"""Saves the articles of an RSS or Atom feed in AURON's article list."""
from __future__ import annotations

import time

from core.data.database import get_db
from core.tasks.web import FetchError, Refused, download

_MAX_ARTICLES = 50


def _plain(html: str) -> str:
    from bs4 import BeautifulSoup
    return " ".join(BeautifulSoup(html or "", "html.parser").get_text(" ").split())


def _published(entry) -> str | None:
    when = entry.get("published_parsed") or entry.get("updated_parsed")
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", when) if when else None


def rss_collector(parameters: dict | None = None, **_) -> str:
    args = parameters or {}
    address = str(args.get("url") or "").strip()
    if not address:
        return "Which feed? Give me its address."
    try:
        import feedparser
        address, content, _kind, _encoding = download(address)
    except ImportError:
        return "Reading feeds needs the feedparser package. Run 'Setup AURON.bat'."
    except (Refused, FetchError) as error:
        return f"I couldn't read the feed: {error}"

    feed = feedparser.parse(content)              # bytes, so it never opens an address itself
    entries = [e for e in feed.entries if str(e.get("link", "")).startswith(("http://", "https://"))]
    if not entries:
        return "There are no articles at that address. Is it an RSS or Atom feed?"
    name = _plain(feed.feed.get("title", "")) or address
    tags = [t.strip() for t in str(args.get("tags") or "").split(",") if t.strip()]
    db = get_db()
    known = {row["url"] for row in db.list_articles(limit=100_000)}
    new = [e for e in entries[:_MAX_ARTICLES] if e["link"] not in known]
    for entry in new:
        db.add_article(_plain(entry.get("title", "")) or entry["link"], entry["link"],
                       summary=_plain(entry.get("summary", ""))[:1000], source=name, topic_tags=tags,
                       published_at=_published(entry))
    if not new:
        return f"{name} has nothing new."
    titles = "\n".join(f"- {_plain(e.get('title', '')) or e['link']}" for e in new[:5])
    more = f"\nand {len(new) - 5} more" if len(new) > 5 else ""
    return f"Saved {len(new)} new from {name}:\n{titles}{more}"
