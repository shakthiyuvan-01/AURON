"""The greeting and the status check when AURON starts."""
from types import SimpleNamespace as NS

from core import startup_briefing as briefing


def test_the_greeting_fits_the_hour():
    assert [briefing.greeting(h) for h in (0, 11, 12, 16, 17, 23)] == \
        ["Good morning."] * 2 + ["Good afternoon."] * 2 + ["Good evening."] * 2
    assert briefing.greeting(9, "Asha") == "Good morning, Asha."


def test_one_failed_check_does_not_hide_the_others(monkeypatch):
    def broken():
        raise OSError("no sensor")
    monkeypatch.setattr(briefing, "_CHECKS", (broken, lambda: None, lambda: briefing.Fact("CPU: 5%")))
    assert [f.shown for f in briefing.facts()] == ["CPU: 5%"]


def test_the_weather_names_the_users_own_city(monkeypatch):
    monkeypatch.setattr("actions.weather_report.current_summary", lambda city: "21 degrees")
    monkeypatch.setattr("core.device_location.get_device_city", lambda default: "Oslo")
    assert briefing._weather().said == "Oslo is 21 degrees."


def test_battery_and_storage(monkeypatch):
    import psutil
    monkeypatch.setattr(psutil, "sensors_battery", lambda: NS(percent=80.4, power_plugged=False), raising=False)
    assert briefing._battery().said == "Battery at 80 percent, on battery."
    assert briefing._storage().shown.startswith("Storage: ")
