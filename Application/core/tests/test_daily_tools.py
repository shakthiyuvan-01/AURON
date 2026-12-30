"""Everyday tools on a private database: tasks, expenses, schedules, clipboard, captions, scraping and feeds."""
import json
import sys
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from actions import (clipboard_manager, content_drafter, content_writer, expense_tracker, rss_collector, scheduler,
                     task_manager, web_scraper)
from core import llm_client


@pytest.fixture()
def model(monkeypatch):
    """The language model: answers with ``model.reply`` (an exception is raised)."""
    model = NS(reply="", asked=[])

    def chat(prompt, system=None, timeout=None, **k):
        model.asked.append((prompt, system))
        if isinstance(model.reply, Exception):
            raise model.reply
        return model.reply
    monkeypatch.setattr(llm_client, "chat", chat)
    return model


# ── tasks ──

def test_tasks_from_adding_to_deleting(content_db):
    run = lambda **a: task_manager.task_manager(a, player=NS(write_log=lambda t: None))
    assert "provide a task title" in run(action="add") and run() == "No tasks found, Yuvan."
    assert 'Added task "Buy milk"' in run(action="add", title="Buy milk", priority=1)
    run(action="add", title="Pay rent", due_date="2030-01-01", priority=2, notes="cash")
    assert run().splitlines()[1:] == ["!! Pay rent (2030-01-01)", f"! Buy milk ({datetime.now():%Y-%m-%d})"]
    assert "marked as done" in run(action="done", title="milk") and "[DONE]" in run(status="done")
    assert run(due_date="1999-01-01") == "No tasks found due 1999-01-01, Yuvan."
    assert 'Updated task "Pay the rent"' in run(action="update", task_id=2, title="Pay the rent", priority=0, notes="n", due_date="2031-01-01")
    assert run(action="complete", task_id=2).startswith('Task "Pay the rent"') and run(action="done", title="zzz") == "Task not found, Yuvan."
    assert run(action="delete", task_id=2) == "Task deleted, Yuvan." and run(action="delete", task_id=2) == "Task not found, Yuvan."
    assert run(action="update", task_id=2, title="x") == "Task not found, Yuvan."
    for action in ("done", "delete", "update"):
        assert "Please provide" in run(action=action)
    assert task_manager.update_task(1)["title"] == "Buy milk"


# ── expenses ──

def mail(db, id, subject, body="", **k):
    db.upsert_mail(id, subject=subject, body=body, from_name="Shop", from_addr="a@b.c", **k)


def test_expenses_are_read_from_mail_once(content_db, monkeypatch):
    now = datetime.now()
    mail(content_db, "1", "Your order", "Rs. 450 paid", internal_date=int(now.timestamp() * 1000))
    mail(content_db, "2", "Hello friend")
    mail(content_db, "3", "Salary credited 5000")
    replies = [{"is_transaction": True, "type": "odd", "amount": 450, "currency": "inr", "category": "Snacks", "occurred_at": "soon"},
               {"is_transaction": True, "type": "income", "amount": "5000", "category": "Salary", "merchant": "Work", "occurred_at": f"{now:%Y-%m-%d}"}]
    texts = iter(["Sure! " + json.dumps(replies[0]) + " ok", json.dumps(replies[1])])
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: next(texts))
    tell = []
    assert expense_tracker.expense_tracker({"action": "sync"}, speak=tell.append) == "Scanned 3 emails and found 2 transactions, Yuvan."
    assert "Scanned 0 emails. No new" in expense_tracker.expense_tracker({"action": "sync"}) and len(tell) == 1
    listing = expense_tracker.expense_tracker({"action": "list"})
    assert "-450.0 INR | Other (Shop) |" in listing and "+5000.0 INR | Salary (Work)" in listing
    assert "Income: 5000.0\nExpense: 450.0\nNet: 4550.0" in expense_tracker.expense_tracker()


@pytest.mark.parametrize("reply", ["no json", "{broken}", '{"is_transaction": false}', '{"is_transaction": true, "amount": 0}', RuntimeError("down")])
def test_mail_that_is_not_a_payment(content_db, model, reply):
    model.reply = reply
    assert expense_tracker.extract_transaction_from_email({"subject": "paid 5", "internal_date": "bad"}) is None
    assert "No transactions found" in expense_tracker.expense_tracker({"action": "list", "days": 7})
    assert "No financial data" in expense_tracker.expense_tracker()


def test_expense_filters(content_db):
    for kind, day in (("income", "2024-01-05"), ("expense", "2024-02-05")):
        content_db.add_expense(kind, 10, occurred_at=day)
    assert len(content_db.list_expenses(type_="income")) == 1
    assert [e["occurred_at"] for e in content_db.list_expenses(from_date="2024-01-01", to_date="2024-01-31")] == ["2024-01-05"]
    assert content_db.expense_summary(to_date="2024-01-31") == {"income": 10, "expense": 0, "net": 10}


# ── schedules ──

@pytest.fixture()
def schedules(private_files):
    private_files(scheduler)
    return lambda **a: scheduler.scheduler(a)


@pytest.mark.parametrize("said, means", [("7", "07:00"), ("7am", "07:00"), ("7.30 pm", "19:30"), ("12am", "00:00"), ("12pm", "12:00"), ("25", None), ("soon", None), ("", None)])
def test_times_are_understood(said, means):
    assert scheduler._norm_time(said) == means


def test_adding_listing_and_cancelling(schedules):
    assert schedules(action="add") == "What should I do on schedule, Yuvan?" and schedules() == "You have no scheduled tasks, Yuvan."
    assert "What time" in schedules(action="add", prompt="x") and "tell me the weekday" in schedules(action="add", prompt="x", time="7", repeat="weekly")
    assert "every day at 07:00" in schedules(action="add", prompt="brief me", time="7am")
    assert "every Monday at 08:00" in schedules(action="add", prompt="plan", time="8", repeat="weekly", day="monday")
    assert "once at 09:00" in schedules(action="add", prompt="call", time="9", repeat="once")
    listing = schedules()
    assert "07:00 daily — brief me" in listing and "08:00 Monday — plan" in listing and "09:00 once — call" in listing
    first = listing.split("[")[1].split("]")[0]
    assert "Cancelled" in schedules(action="cancel", id=first) and "couldn't find" in schedules(action="cancel", id=first)
    assert "Scheduler actions" in schedules(action="dance")


def test_due_tasks_run_once_a_day(schedules, monkeypatch):
    now = datetime(2024, 1, 1, 7, 0)                       # a Monday
    monkeypatch.setattr(scheduler, "datetime", NS(now=lambda: now))
    for repeat, day in (("daily", ""), ("weekly", "monday"), ("weekly", "tuesday"), ("once", "")):
        schedules(action="add", prompt=f"{repeat} {day}".strip(), time="7", repeat=repeat, day=day)
    ran, naps = [], []

    class Stop(BaseException):
        pass

    def sleep(seconds):
        naps.append(seconds)
        if len(naps) == 2:
            raise Stop

    def command(prompt):
        ran.append(prompt)
        raise RuntimeError("one failing task must not stop the others")
    loops = []
    monkeypatch.setattr(scheduler, "time", NS(sleep=sleep))
    monkeypatch.setattr(scheduler, "threading", NS(Thread=lambda target, daemon: NS(start=lambda: loops.append(target))))
    monkeypatch.setattr(scheduler, "_runner_started", False)
    scheduler.start_scheduler(command)
    scheduler.start_scheduler(command)
    assert len(loops) == 1
    with pytest.raises(Stop):
        loops[0]()
    assert ran == ["daily", "weekly monday", "once"] and "once" not in schedules()


# ── clipboard ──

def test_clipboard_history(private_files, monkeypatch):
    private_files(clipboard_manager)
    board = NS(text="first")
    monkeypatch.setitem(sys.modules, "pyperclip", NS(paste=lambda: board.text, copy=lambda t: setattr(board, "text", t)))
    run = lambda **a: clipboard_manager.clipboard(a)
    assert "is empty" in run()
    for board.text in ("first", "first", "second", "  "):
        run(action="save")
    assert run(count="x") == "Recent clipboard items, Yuvan:\n1. second\n2. first"
    assert "Copied clipboard item 2" in run(action="recall", index=2) and board.text == "first"
    assert "doesn't exist" in run(action="recall", index=9) and "Copied clipboard item 1" in run(action="recall", index="x")
    assert "Clipboard actions" in run(action="dance") and "Cleared" in run(action="clear") and "is empty" in run()


def test_the_clipboard_watcher_records_changes(private_files, monkeypatch):
    private_files(clipboard_manager)
    copied = ["a", "a", "b"]

    class Stop(BaseException):
        pass

    def sleep(seconds):
        if not copied:
            raise Stop
    loops = []
    monkeypatch.setitem(sys.modules, "pyperclip", NS(paste=lambda: copied.pop(0)))
    monkeypatch.setattr(clipboard_manager, "time", NS(sleep=sleep))
    monkeypatch.setattr(clipboard_manager, "_watch_started", False)
    monkeypatch.setattr(clipboard_manager.threading, "Thread", lambda target, daemon: NS(start=lambda: loops.append(target)))
    clipboard_manager.start_clipboard_watch()
    clipboard_manager.start_clipboard_watch()
    with pytest.raises(Stop):
        loops[0]()
    assert len(loops) == 1 and clipboard_manager.clipboard() == "Recent clipboard items, Yuvan:\n1. b\n2. a"


# ── writing ──

def test_captions_use_the_brand_voice_and_platform(content_db, model):
    content_db.set_setting("brand_voice", "Playful")
    model.reply = " Hello world! "
    said = []
    reply = content_drafter.content_drafter({"topic": "launch", "platform": "Twitter"}, player=NS(write_log=said.append), speak=said.append)
    assert "Hello world!" in reply and "Playful" in model.asked[0][1] and "under 280 characters" in model.asked[0][1] and len(said) == 2
    model.reply = "Shorter!"
    assert content_drafter.content_drafter({"action": "refine", "draft_id": -1, "instruction": "shorter"}, speak=said.append) == "Revised caption:\nShorter!"
    assert "Current caption:\nHello world!" in model.asked[1][0]
    model.reply = RuntimeError("down")
    assert "Refinement failed: down" in content_drafter.content_drafter({"action": "refine", "draft_id": -1, "instruction": "x"})
    assert "Failed to generate caption" in content_drafter.generate_caption("x", article_context="source")
    assert "Failed to generate image prompt" in content_drafter.generate_image_prompt("x")
    assert "tell me what topic" in content_drafter.content_drafter({}) and "both an instruction" in content_drafter.content_drafter({"action": "refine"})


@pytest.mark.parametrize("system, program", [("Windows", "notepad.exe"), ("Darwin", "open"), ("Linux", "xdg-open")])
def test_written_content_is_saved_and_opened(private_files, model, monkeypatch, system, program):
    private_files(content_writer)
    opened, shown = [], []
    monkeypatch.setattr(content_writer.platform, "system", lambda: system)
    monkeypatch.setattr(content_writer.subprocess, "Popen", lambda command, **k: opened.append(command))
    model.reply = "Dear sir, " * 30
    player = NS(write_log=lambda t: None, show_content=lambda *a: shown.append(a))
    assert "saved to a_sick_leave__letter_" in content_writer.content_writer({"topic": "a sick/leave: letter"}, player=player).replace("sick_leave_ ", "sick_leave__")
    assert opened[0][0] == program and content_writer.Path(opened[0][-1]).read_text(encoding="utf-8") == model.reply and shown
    model.reply = "no"
    assert "could not generate" in content_writer.content_writer({"topic": "x"})
    model.reply = RuntimeError("down")
    assert "Failed to generate content" in content_writer.content_writer({"topic": "x"}) and "Please tell me" in content_writer.content_writer()


# ── the web ──

PAGE = "<html><title> News </title><body><nav>menu</nav><article>Big <b>story</b><script>x</script></article></body></html>"


def web(monkeypatch, text="", error=None):
    def answer(*a, **k):
        if error:
            raise error
        return NS(text=text, raise_for_status=lambda: None)
    monkeypatch.setattr(web_scraper.requests, "get", answer)
    monkeypatch.setattr(web_scraper.requests, "post", answer)


def test_scraping_a_page(content_db, monkeypatch):
    web(monkeypatch, PAGE)
    said = []
    reply = web_scraper.web_scraper({"url": "https://a.b", "save": True}, player=NS(write_log=said.append), speak=said.append)
    assert reply.startswith('Scraped: "News" (9 chars). Summary: Big') and "menu" not in reply and len(said) == 2
    assert content_db.list_articles(status="new")[0]["url"] == "https://a.b"
    web(monkeypatch, "<body>plain</body>")
    assert web_scraper.scrape_url("https://c.d")["title"] == "https://c.d"
    web(monkeypatch, error=web_scraper.requests.exceptions.ConnectionError("offline"))
    assert "Scraping failed: offline" in web_scraper.web_scraper({"url": "x"}) and "Search failed" in web_scraper.web_scraper({"action": "search", "query": "x"})
    assert "provide a URL" in web_scraper.web_scraper() and "What would you like" in web_scraper.web_scraper({"action": "search"})


def test_searching_gives_the_real_addresses(monkeypatch):
    link = '<a class="result__a" href="//duckduckgo.com/l/?uddg=https://real.site&rut=1">Real</a><a class="result__snippet">About</a>'
    web(monkeypatch, link * 7)
    assert web_scraper.search_web("x")["count"] == 5
    said = []
    assert "Real - https://real.site" in web_scraper.web_scraper({"action": "search", "query": "x"}, player=NS(write_log=said.append), speak=said.append)
    web(monkeypatch, "")
    assert "No results found for: x" in web_scraper.web_scraper({"action": "search", "query": "x"})


def test_feeds_become_articles(content_db, monkeypatch):
    entry = {"title": " One ", "link": "https://a/1", "summary": "<p>Hi</p>", "published_parsed": (2024, 1, 2, 3, 4, 5)}
    feed = NS(bozo=False, entries=[entry, {"guid": "https://a/2"}], feed={"title": "Blog"})
    monkeypatch.setattr(rss_collector, "_import_feedparser", lambda: NS(parse=lambda url: feed))
    said = []
    assert 'from "Blog" (2 total found)' in rss_collector.rss_collector({"url": "https://a", "tags": "x, y"}, player=NS(write_log=said.append), speak=said.append)
    one = next(a for a in content_db.list_articles() if a["title"] == "One")
    assert one["summary"] == "Hi" and one["published_at"] == "2024-01-02T03:04:05" and json.loads(one["topic_tags"]) == ["x", "y"]
    content_db.update_article_score(one["id"], 9)
    assert content_db.list_articles(limit=1)[0]["title"] == "One"
    feed.bozo, feed.entries = True, []
    assert "Invalid RSS feed" in rss_collector.rss_collector({"url": "x"})
    monkeypatch.setattr(rss_collector, "_import_feedparser", lambda: None)
    assert "feedparser not installed" in rss_collector.rss_collector({"url": "x"}) and "provide an RSS" in rss_collector.rss_collector()


def test_mail_and_settings_storage(content_db):
    assert content_db.upsert_mail("1", internal_date=5) and not content_db.upsert_mail("1", internal_date=5)
    content_db.upsert_mail("2", internal_date=9, labels=["inbox"])
    assert [m["id"] for m in content_db.list_mail()] == ["2", "1"] and content_db.get_setting("x", "d") == "d"
    from core.data import database
    assert database.init_db() is content_db
