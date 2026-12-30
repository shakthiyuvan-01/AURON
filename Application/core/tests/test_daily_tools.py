"""Schedules, the clipboard history and the content database. test_content_tools.py has the rest."""
import sys
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from actions import clipboard_manager, scheduler


# ── the database ──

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


def test_mail_and_settings_storage(content_db):
    assert content_db.upsert_mail("1", internal_date=5) and not content_db.upsert_mail("1", internal_date=5)
    content_db.upsert_mail("2", internal_date=9, labels=["inbox"])
    assert [m["id"] for m in content_db.list_mail()] == ["2", "1"] and content_db.get_setting("x", "d") == "d"
    from core.data import database
    assert database.init_db() is content_db
