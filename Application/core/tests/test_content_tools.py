"""Tasks, expenses, feeds, web pages and drafts, with a pretend AI and no network."""
import json
from datetime import date, timedelta

import pytest

from actions import content_drafter, content_writer, expense_tracker, rss_collector, task_manager, web_scraper
from core.data.database import Database


@pytest.fixture
def db(tmp_path, monkeypatch):
    base = Database(tmp_path / "content.db")
    base.init_schema()
    for module in (content_drafter, expense_tracker, rss_collector, task_manager, web_scraper):
        monkeypatch.setattr(module, "get_db", lambda: base)
    yield base
    base.close()


def test_tasks_from_adding_to_deleting(db):
    todo = task_manager.task_manager
    assert todo({"action": "add", "title": "Pay rent", "due_date": "2020-01-31", "priority": 5}) \
        == "Added: 1. Pay rent (urgent, was due 2020-01-31)"
    todo({"action": "add", "title": "Pay the phone bill"})
    assert "Several tasks match" in todo({"action": "done", "title": "pay"})
    assert todo({"action": "update", "title": "phone", "due_date": "2099-02-01"}) \
        == "Updated: 2. Pay the phone bill (due 2099-02-01)"
    assert todo({"action": "done", "title": "phone"}) == "Done: Pay the phone bill"
    assert todo({}) == "1. Pay rent (urgent, was due 2020-01-31)"
    assert "2. Pay the phone bill" in todo({"status": "done"})
    assert todo({"action": "delete", "task_id": 1}) == "Deleted: Pay rent"
    assert todo({"action": "delete", "task_id": 1}) == "There is no task 1."
    assert "year-month-day" in todo({"action": "add", "title": "x", "due_date": "tomorrow"})


def test_payments_come_from_real_messages_and_only_once(db, monkeypatch):
    today = date.today().isoformat()
    payment = {"message_id": "m1", "type": "expense", "amount": 250, "currency": "inr",
               "category": "Food", "merchant": "Cafe", "date": today}
    reply = json.dumps([payment, {**payment, "message_id": "invented"}, {**payment, "amount": "lots"},
                        {**payment, "message_id": "m2", "type": "income", "amount": 9, "currency": "USD"}])
    monkeypatch.setattr("core.composio_integration.read_recent_gmail", lambda n: '{"messages": ["m1", "m2"]}')
    monkeypatch.setattr(expense_tracker, "chat", lambda prompt, system: f"Sure: {reply}")
    track = expense_tracker.expense_tracker
    assert track({}).startswith("Nothing is recorded")
    assert "250.00 INR expense, Cafe" in track({"action": "sync"})
    assert "no new payments" in track({"action": "sync"})
    summary = track({})
    assert "spending 250.00 INR" in summary and "Income 9.00 USD" in summary and "Food: 250.00 INR" in summary
    assert len(track({"action": "list"}).splitlines()) == 2


def test_old_payments_are_left_out(db):
    db.add_expense("expense", 5, occurred_at=(date.today() - timedelta(days=40)).isoformat())
    assert expense_tracker.expense_tracker({"days": 30}).startswith("Nothing")
    assert "5.00 INR" in expense_tracker.expense_tracker({"days": 60})


def test_sync_says_when_gmail_is_not_connected(db, monkeypatch):
    monkeypatch.setattr("core.composio_integration.read_recent_gmail", lambda n: "Gmail is not connected.")
    assert expense_tracker.expense_tracker({"action": "sync"}) == "Gmail is not connected."


FEED = b"""<rss version="2.0"><channel><title>News</title>
<item><title>One &amp; two</title><link>https://e.com/1</link><description>&lt;b&gt;Hi&lt;/b&gt;</description>
<pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Bad</title><link>javascript:alert(1)</link></item></channel></rss>"""


def test_a_feed_is_saved_once(db, monkeypatch):
    pytest.importorskip("feedparser")
    monkeypatch.setattr(rss_collector, "download", lambda url: (url, FEED, "text/xml", None))
    collect = rss_collector.rss_collector
    assert collect({"url": "e.com/feed", "tags": "a, b"}) == "Saved 1 new from News:\n- One & two"
    row, = db.list_articles()
    assert (row["summary"], row["published_at"], row["topic_tags"]) == ("Hi", "2026-12-07T10:00:00Z", '["a", "b"]')
    assert collect({"url": "e.com/feed"}) == "News has nothing new."


def test_home_devices_are_not_read(db):
    assert "public internet" in rss_collector.rss_collector({"url": "http://192.168.1.1/feed"})
    assert "public internet" in web_scraper.web_scraper({"url": "http://127.0.0.1/"})


def test_a_page_is_read_and_saved(db, monkeypatch):
    monkeypatch.setattr(web_scraper, "fetch_document", lambda url: {"url": url, "title": "T", "text": "Body"})
    assert "Saved" not in web_scraper.web_scraper({"url": "https://e.com"})
    assert db.list_articles() == []
    assert "Saved" in web_scraper.web_scraper({"url": "https://e.com", "save": True})
    assert db.list_articles()[0]["raw_markdown"] == "Body"


def test_a_search_lists_results(monkeypatch):
    monkeypatch.setattr("actions.web_search.results", lambda q, n: [{"title": "A", "url": "u", "snippet": "s"}])
    assert web_scraper.web_scraper({"query": "x"}) == "A\nu\ns"


def test_a_draft_is_refined_and_keeps_its_versions(db, monkeypatch):
    asked = []
    monkeypatch.setattr(content_drafter, "chat", lambda prompt, system: asked.append((prompt, system)) or f"v{len(asked)}")
    draft = content_drafter.content_drafter
    assert draft({"action": "refine", "instruction": "shorter"}) == "There is no draft yet."
    assert draft({"topic": "Tea", "platform": "X"}) == "Draft 1:\n\nv1"
    assert draft({"action": "refine", "instruction": "shorter"}) == "Draft 1, changed:\n\nv2"
    assert "v1" in asked[1][0] and "280" in asked[1][1]
    second = draft({"topic": "Coffee"})
    assert second == "Draft 5:\n\nv3"
    assert draft({"action": "refine", "instruction": "x", "draft_id": 1}).startswith("Draft 1")
    assert "There is no draft 99" in draft({"action": "refine", "instruction": "x", "draft_id": 99})


def test_a_text_is_written_without_replacing_an_earlier_one(tmp_path, monkeypatch):
    monkeypatch.setattr("core.user_paths.desktop_dir", lambda: tmp_path)
    monkeypatch.setattr(content_writer, "chat", lambda prompt, system: "Dear Sir")
    monkeypatch.setattr(content_writer, "show", lambda path: False)
    for _ in range(2):
        assert "saved" in content_writer.content_writer({"topic": "Sick leave: letter"})
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Sick leave letter (2).txt", "Sick leave letter.txt"]
    assert (tmp_path / "Sick leave letter.txt").read_text(encoding="utf-8-sig") == "Dear Sir\n"
