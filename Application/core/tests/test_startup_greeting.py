"""The greeting, the festival calendar and the offer to go on with the last chat."""
from datetime import date

import pytest

from core import festivals, startup_greeting as greet
from core.festivals import Festival, next_festival


def test_the_greeting_fits_the_hour():
    said = {hour: greet.greeting(hour, "Praveen") for hour in (2, 5, 11, 12, 16, 17, 23)}
    assert [said[h] for h in (5, 11)] == ["Good morning, Praveen."] * 2
    assert [said[h] for h in (12, 16)] == ["Good afternoon, Praveen."] * 2
    assert [said[h] for h in (17, 23, 2)] == ["Good evening, Praveen."] * 3


@pytest.mark.parametrize("today, name, days", [
    (date(2026, 12, 30), "New Year", 2),            # across the end of the year
    (date(2027, 1, 1), "New Year", 0),
    (date(2027, 1, 12), "Pongal and Sankranti", 3),
    (date(2027, 3, 9), "Eid al-Fitr", 1),
    (date(2027, 10, 8), "Dasara", 1),
    (date(2027, 10, 26), "Diwali", 3),
    (date(2027, 12, 23), "Christmas", 2),
    (date(2027, 8, 14), "Independence Day and Milad-un-Nabi", 1),
])
def test_the_next_festival(today, name, days):
    assert next_festival(today) == Festival(name, days)


def test_no_festival_is_close():
    assert next_festival(date(2026, 12, 21)) is None and next_festival(date(2027, 1, 11)) is None


def test_every_moving_festival_has_a_date_every_year():
    for name, days in festivals._MOVING.items():
        assert {date.fromisoformat(d).year for d in days.split()} == set(range(2026, 2036)), name


def test_festival_questions():
    assert "new clothes" in greet.festival_prompt(Festival("Dasara", 1), "Asha")
    assert "become" in greet.festival_prompt(Festival("New Year", 2), "Asha")
    assert "Wish them" in greet.festival_prompt(Festival("Diwali", 0), "Asha")
    assert greet.festival_fallback(Festival("Diwali", 0)).startswith("Happy Diwali!")
    assert greet.festival_fallback(Festival("New Year", 1)).startswith("The new year is tomorrow.")
    assert greet.festival_fallback(Festival("Dasara", 3)) == "Dasara is in 3 days. How are you preparing for it?"


def test_the_last_conversation_skips_what_auron_said_by_itself():
    chat = [{"role": "Asha", "text": "Fix the login page"}, {"role": "AURON", "text": "Done, the form is next."},
            {"role": "AURON", "text": "Good morning, Asha."}]
    assert greet.last_conversation(chat) == "Asha: Fix the login page\nAURON: Done, the form is next."
    assert greet.last_conversation(chat[1:]) == "" and greet.last_conversation([]) == ""


def test_a_recent_project_is_offered_without_an_ai():
    now = 10 ** 9
    assert "robot arm" in greet.continue_fallback([("robot arm", {"last_touched": now - 86400})], now)
    assert greet.continue_fallback([("robot arm", {"last_touched": now - 30 * 86400})], now) == ""
    assert greet.continue_fallback([]) == ""
