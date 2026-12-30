"""Which major festival is close, from dates kept in AURON itself.

Nothing is asked of the user, not even their religion: every festival here can
come up. The moving dates are India's, taken from the `holidays` package
(v0.111, MIT) for 2026 to 2035. Eid and Milad-un-Nabi follow the moon and can fall
a day either side. After 2035 only the festivals with a fixed date are known.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

DAYS_AHEAD = 3

_FIXED = {
    "New Year": (1, 1),
    "Republic Day": (1, 26),
    "Tamil New Year, Vishu and Baisakhi": (4, 14),
    "Independence Day": (8, 15),
    "Christmas": (12, 25),
}

_MOVING = {
    "Pongal and Sankranti": (
        "2026-01-14 2027-01-15 2028-01-15 2029-01-14 2030-01-14 "
        "2031-01-15 2032-01-15 2033-01-14 2034-01-14 2035-01-15"
    ),
    "Maha Shivaratri": (
        "2026-02-15 2027-03-06 2028-02-23 2029-02-11 2030-03-02 "
        "2031-02-20 2032-03-10 2033-02-27 2034-02-17 2035-03-08"
    ),
    "Holi": (
        "2026-03-04 2027-03-23 2028-03-11 2029-03-01 2030-03-20 "
        "2031-03-09 2032-03-27 2033-03-16 2034-03-05 2035-03-24"
    ),
    "Ugadi and Gudi Padwa": (
        "2026-03-19 2027-04-07 2028-03-27 2029-04-14 2030-04-03 "
        "2031-03-24 2032-04-11 2033-03-31 2034-03-21 2035-04-09"
    ),
    "Eid al-Fitr": (
        "2026-03-21 2027-03-10 2028-02-27 2029-02-15 2030-02-05 "
        "2031-01-25 2032-01-15 2033-01-03 2033-12-24 2034-12-13 "
        "2035-12-02"
    ),
    "Ram Navami": (
        "2026-03-26 2027-04-15 2028-04-03 2029-04-22 2030-04-12 "
        "2031-04-01 2032-04-19 2033-04-07 2034-03-28 2035-04-16"
    ),
    "Easter": (
        "2026-04-05 2027-03-28 2028-04-16 2029-04-01 2030-04-21 "
        "2031-04-13 2032-03-28 2033-04-17 2034-04-09 2035-03-25"
    ),
    "Buddha Purnima": (
        "2026-05-01 2027-05-20 2028-05-08 2029-05-27 2030-05-17 "
        "2031-05-07 2032-05-25 2033-05-14 2034-05-03 2035-05-22"
    ),
    "Bakrid": (
        "2026-05-27 2027-05-17 2028-05-06 2029-04-25 2030-04-14 "
        "2031-04-03 2032-03-23 2033-03-12 2034-03-02 2035-02-19"
    ),
    "Raksha Bandhan": (
        "2026-08-28 2027-08-17 2028-08-05 2029-08-23 2030-08-13 "
        "2031-08-02 2032-08-20 2033-08-10 2034-08-29 2035-08-18"
    ),
    "Krishna Janmashtami": (
        "2026-09-04 2027-08-25 2028-08-13 2029-09-01 2030-08-21 "
        "2031-08-10 2032-08-28 2033-08-17 2034-09-06 2035-08-26"
    ),
    "Ganesh Chaturthi": (
        "2026-09-14 2027-09-04 2028-08-23 2029-09-11 2030-09-01 "
        "2031-09-20 2032-09-08 2033-08-28 2034-09-16 2035-09-05"
    ),
    "Onam": (
        "2026-08-26 2027-09-12 2028-09-01 2029-08-22 2030-09-09 "
        "2031-08-30 2032-08-20 2033-09-06 2034-08-28 2035-09-14"
    ),
    "Milad-un-Nabi": (
        "2026-08-26 2027-08-15 2028-08-04 2029-07-25 2030-07-14 "
        "2031-07-03 2032-06-21 2033-06-10 2034-05-31 2035-05-21"
    ),
    "Dasara": (
        "2026-10-20 2027-10-09 2028-09-27 2029-10-16 2030-10-06 "
        "2031-10-25 2032-10-14 2033-10-03 2034-10-22 2035-10-11"
    ),
    "Diwali": (
        "2026-11-08 2027-10-29 2028-10-17 2029-11-05 2030-10-26 "
        "2031-11-14 2032-11-02 2033-10-22 2034-11-10 2035-10-30"
    ),
    "Guru Nanak Jayanti": (
        "2026-11-24 2027-11-14 2028-11-02 2029-11-21 2030-11-10 "
        "2031-11-28 2032-11-17 2033-11-06 2034-11-25 2035-11-15"
    ),
    "Lunar New Year": (
        "2026-02-17 2027-02-06 2028-01-26 2029-02-13 2030-02-03 "
        "2031-01-23 2032-02-11 2033-01-31 2034-02-19 2035-02-08"
    ),
}


@dataclass(frozen=True)
class Festival:
    name: str
    days_away: int      # 0 on the day itself

    @property
    def when(self) -> str:
        return {0: "today", 1: "tomorrow", 2: "the day after tomorrow"}.get(self.days_away, f"in {self.days_away} days")


def _dates() -> dict[date, list[str]]:
    found: dict[date, list[str]] = {}
    for name, days in _MOVING.items():
        for day in days.split():
            found.setdefault(date.fromisoformat(day), []).append(name)
    return found


_CALENDAR = _dates()


def on(day: date) -> list[str]:
    """The festivals that fall on one day."""
    return [name for name, fixed in _FIXED.items() if (day.month, day.day) == fixed] + _CALENDAR.get(day, [])


def next_festival(today: date) -> Festival | None:
    """The closest festival from today to three days ahead. Two on one day come as one."""
    for days_away in range(DAYS_AHEAD + 1):
        names = on(date.fromordinal(today.toordinal() + days_away))
        if names:
            return Festival(" and ".join(names), days_away)
    return None
