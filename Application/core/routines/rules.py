"""When a timed routine runs next.

A rule is a small dict, as it is saved in routines.json:
    {"type": "once", "at_ts": 1798797600.0}
    {"type": "weekly", "time": "09:00", "days": [1, 3]}              1 = Monday
    {"type": "monthly", "day": 31, "time": "08:00"}                  the last day in shorter months
    {"type": "interval", "minutes": 30, "start": "09:00", "end": "17:00", "days": [...]}

All times are the computer's local time, so a routine stays at nine o'clock when
the clocks change.
"""
from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta

EVERY_DAY = [1, 2, 3, 4, 5, 6, 7]
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def clock(value) -> time:
    match = re.fullmatch(r"\s*(\d{1,2})[:.](\d{1,2})\s*", str(value or ""))
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        raise ValueError(f"{value!r} is not a time like 09:30")
    return time(int(match[1]), int(match[2]))


def span(value) -> tuple[time, time]:
    """The two ends of "22:00-07:00"."""
    ends = re.split(r"\s*(?:-|–|to)\s*", str(value or "").strip())
    if len(ends) != 2:
        raise ValueError(f"{value!r} is not a period like 09:00-17:00")
    return clock(ends[0]), clock(ends[1])


def _days(value) -> list[int]:
    if not value:
        return list(EVERY_DAY)
    days = {int(day) for day in value}
    if not days <= set(EVERY_DAY):
        raise ValueError("days are numbers from 1 (Monday) to 7 (Sunday)")
    return sorted(days)


def from_args(args: dict, now: datetime | None = None) -> dict:
    """The rule for the routines tool's arguments. Raises ValueError with the reason."""
    now = now or datetime.now()
    if args.get("at"):
        try:
            at = datetime.fromisoformat(str(args["at"]).strip())
        except ValueError:
            raise ValueError("'at' must be a date and time like 2027-01-31 18:30") from None
        if at.timestamp() <= now.timestamp():
            raise ValueError("that time has already passed")
        return {"type": "once", "at_ts": at.timestamp()}
    if args.get("every_minutes"):
        minutes = int(args["every_minutes"])
        if not 1 <= minutes <= 1440:
            raise ValueError("every_minutes must be between 1 and 1440")
        start, end = span(args["between"]) if args.get("between") else (time(0, 0), time(23, 59))
        if end <= start:
            raise ValueError("the period must end after it starts, on the same day")
        return {"type": "interval", "minutes": minutes, "start": f"{start:%H:%M}", "end": f"{end:%H:%M}",
                "days": _days(args.get("days"))}
    at = f"{clock(args.get('time')):%H:%M}"
    if args.get("monthly_day"):
        day = int(args["monthly_day"])
        if not 1 <= day <= 31:
            raise ValueError("monthly_day must be between 1 and 31")
        return {"type": "monthly", "day": day, "time": at}
    return {"type": "weekly", "time": at, "days": _days(args.get("days"))}


def _times_on(rule: dict, day: date):
    """The times ``rule`` runs on ``day``, in order."""
    if rule["type"] == "monthly":
        if day.day == min(rule["day"], monthrange(day.year, day.month)[1]):
            yield datetime.combine(day, clock(rule["time"]))
    elif day.isoweekday() not in rule["days"]:
        return
    elif rule["type"] == "weekly":
        yield datetime.combine(day, clock(rule["time"]))
    else:
        at, end = (datetime.combine(day, clock(rule[k])) for k in ("start", "end"))
        while at <= end:
            yield at
            at += timedelta(minutes=rule["minutes"])


def next_time(rule: dict, after: float) -> float:
    """The first time after ``after`` (both as timestamps), or 0 when there is none."""
    if rule["type"] == "once":
        return rule["at_ts"] if rule["at_ts"] > after else 0.0
    first = datetime.fromtimestamp(after).date()
    for offset in range(63):                    # long enough for any day of a month
        for at in _times_on(rule, first + timedelta(days=offset)):
            if at.timestamp() > after:
                return at.timestamp()
    return 0.0


def describe(rule: dict) -> str:
    kind = rule["type"]
    if kind == "once":
        return f"once, {datetime.fromtimestamp(rule['at_ts']):%Y-%m-%d %H:%M}"
    if kind == "monthly":
        return f"on day {rule['day']} of the month at {rule['time']}"
    days = "every day" if rule["days"] == EVERY_DAY else " ".join(_DAY_NAMES[d - 1] for d in rule["days"])
    if kind == "weekly":
        return f"{days} at {rule['time']}"
    return f"every {rule['minutes']} minutes from {rule['start']} to {rule['end']}, {days}"
