"""Routines: when they run, quiet hours, and what survives a restart."""
from __future__ import annotations

from datetime import datetime

import pytest

from core.routines import rules
from core.routines.engine import RoutineEngine

NOW = datetime(2027, 1, 15, 8, 0)               # a Friday


def at(rule, after=NOW):
    return datetime.fromtimestamp(rules.next_time(rule, after.timestamp()))


@pytest.mark.parametrize("args, first", [
    ({"at": "2027-01-15 18:30"}, datetime(2027, 1, 15, 18, 30)),
    ({"time": "09:00"}, datetime(2027, 1, 15, 9)),
    ({"time": "8:00"}, datetime(2027, 1, 16, 8)),
    ({"time": "09:00", "days": [1]}, datetime(2027, 1, 18, 9)),
    ({"time": "09:00", "monthly_day": 3}, datetime(2027, 2, 3, 9)),
    ({"every_minutes": 45, "between": "09:00-10:00"}, datetime(2027, 1, 15, 9)),
])
def test_the_first_time(args, first):
    assert at(rules.from_args(args, NOW)) == first


def test_day_31_means_the_last_day_of_a_short_month():
    rule = rules.from_args({"time": "09:00", "monthly_day": 31}, NOW)
    assert at(rule, datetime(2027, 2, 1)) == datetime(2027, 2, 28, 9)


def test_an_interval_stays_inside_its_period():
    rule = rules.from_args({"every_minutes": 45, "between": "09:00-10:00"}, NOW)
    assert at(rule, datetime(2027, 1, 15, 9, 0)) == datetime(2027, 1, 15, 9, 45)
    assert at(rule, datetime(2027, 1, 15, 9, 45)) == datetime(2027, 1, 16, 9, 0)


@pytest.mark.parametrize("args", [
    {}, {"time": "25:00"}, {"at": "soon"}, {"at": "2020-01-01 10:00"}, {"time": "09:00", "days": [0]},
    {"every_minutes": 5, "between": "17:00-09:00"}, {"time": "09:00", "monthly_day": 32},
])
def test_impossible_times_are_refused(args):
    with pytest.raises(ValueError):
        rules.from_args(args, NOW)


class Host:
    def __init__(self):
        self.did, self.idle = [], 0

    def ready(self):
        return True

    def idle_seconds(self):
        return self.idle

    def __getattr__(self, name):
        return lambda *args, **kw: self.did.append((name, args[0]))


@pytest.fixture
def rig(tmp_path):
    class Rig:
        now, host, path = NOW.timestamp(), Host(), tmp_path / "routines.json"

        def make(self):
            self.engine = RoutineEngine(self.path, self.host, log=lambda m: None, clock=lambda: self.now)
            return self.engine

        def later(self, minutes):
            self.now += minutes * 60
            self.engine.tick()
            did, self.host.did = self.host.did, []
            return did
    rig = Rig()
    rig.make()
    return rig


def timed(**args):
    return {"type": "time", "rule": rules.from_args(args, NOW)}


def test_a_daily_routine_runs_once_a_day(rig):
    rig.engine.add("water", "say", timed(time="09:00"), text="Drink water")
    assert rig.later(59) == []
    assert rig.later(1) == [("say", "Drink water")]
    assert rig.later(10) == []
    assert rig.later(24 * 60 - 10) == [("say", "Drink water")]


def test_a_reminder_runs_late_but_a_daily_one_waits_for_its_next_turn(rig):
    rig.engine.add("call", "say", timed(at="2027-01-15 09:00"), text="Call mum")
    rig.engine.add("news", "prompt", timed(time="09:00"), text="Read the news")
    rig.make()                                   # AURON was closed and starts again
    assert rig.later(5 * 60) == [("say", "Call mum")]
    assert rig.later(1) == []


def test_quiet_hours_silence_only_the_routines_that_ask_for_it(rig):
    rig.engine.set_quiet_hours("22:00-9:30")
    rig.engine.add("loud", "say", timed(time="09:00"), text="loud", quiet=False)
    rig.engine.add("soft", "say", timed(time="09:00"), text="soft", quiet=True)
    assert rig.later(60) == [("say", "loud")]
    assert rig.engine.set_quiet_hours("off") == ""


def test_idle_and_startup(rig):
    rig.engine.add("in", "builtin", {"type": "startup"}, builtin="greeting")
    rig.engine.add("nudge", "builtin", {"type": "idle", "minutes": 15, "cooldown": 20}, builtin="checkin")
    rig.engine.session_started()
    assert rig.later(1) == [("builtin", "greeting")]
    assert rig.later(1) == []
    rig.host.idle = 16 * 60
    assert rig.later(1) == [("builtin", "checkin")]
    assert rig.later(5) == []
    assert rig.later(16) == [("builtin", "checkin")]


def test_a_failing_routine_is_noted_and_does_not_stop_the_rest(rig):
    def broken(text):
        raise RuntimeError("no voice")
    rig.host.say = broken
    item = rig.engine.add("x", "say", timed(time="09:00"), text="x")
    rig.engine.add("y", "prompt", timed(time="09:00"), text="y")
    assert rig.later(60) == [("prompt", "y")]
    assert "no voice" in next(r for r in rig.engine.list() if r["id"] == item["id"])["last_result"]


def test_the_tool_and_a_restart(rig, monkeypatch):
    from actions.routines import routines
    from core.routines import auron_adapter
    monkeypatch.setattr(auron_adapter, "_engine", rig.engine)
    assert "created" in routines({"action": "add", "kind": "say", "text": "Stretch", "time": "10:00", "days": [1, 2]})
    assert "Mon Tue at 10:00" in routines({"action": "list"})
    assert "couldn't" in routines({"action": "add", "kind": "say", "text": "x", "time": "99:00"})
    routine = rig.make().list()[0]
    assert routine["text"] == "Stretch"
    monkeypatch.setattr(auron_adapter, "_engine", rig.engine)
    assert "removed" in routines({"action": "remove", "id": routine["id"]})


def test_the_old_news_watch_and_briefing_are_cleared_away(rig):
    from core.routines import auron_adapter
    rig.engine.add("news", "builtin", {"type": "idle", "minutes": 1, "cooldown": 1}, builtin="news_watch")
    rig.engine.add("Opening briefing", "builtin", {"type": "startup"}, builtin="briefing", enabled=False)
    rig.engine.mark_seeded()
    auron_adapter._seed(rig.engine)
    assert [(r["builtin"], r["enabled"]) for r in rig.engine.list()] == [("greeting", True)]
    rig.engine.remove(rig.engine.list()[0]["id"])       # the user's choice stays
    auron_adapter._seed(rig.engine)
    assert rig.engine.list() == []


def test_a_new_install_greets_and_checks_in(rig):
    from core.routines import auron_adapter
    auron_adapter._seed(rig.engine)
    assert [r["builtin"] for r in rig.engine.list()] == ["greeting", "checkin"]
