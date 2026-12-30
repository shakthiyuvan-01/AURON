"""Desktop tidying, games, flights and the project builder, without real launchers or AI."""
from __future__ import annotations

import json
import os
from datetime import date

import pytest

from actions import desktop, dev_agent, flight_finder, game_updater
from core import undo


# ── Desktop ──────────────────────────────────────────────────────────────────

@pytest.fixture
def desk(tmp_path, monkeypatch):
    folder = tmp_path / "Desktop"
    folder.mkdir()
    for name in ("a.pdf", "b.PNG", "Game.lnk", ".hidden", "odd.xyz"):
        (folder / name).write_text(name)
    monkeypatch.setattr(desktop, "_get_desktop", lambda: folder)
    undo.clear()
    yield folder
    undo.clear()


def names(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_organizing_can_be_undone(desk):
    before = names(desk)
    assert "3 files" in desktop.organize_desktop()
    assert names(desk) == [".hidden", "Documents/a.pdf", "Game.lnk", "Other/odd.xyz", "Pictures/b.PNG"]
    undo.undo_last()
    assert names(desk) == before
    assert not (desk / "Documents").exists()


def test_organizing_by_date_uses_the_month(desk):
    os.utime(desk / "a.pdf", (1_700_000_000,) * 2)
    assert (desk / "a.pdf", desk / "2023-11") in desktop.plan_desktop_organization("by_date")


def test_cleaning_never_replaces_a_file(desk):
    archive, _files = desktop.plan_desktop_clean()
    archive.mkdir()
    (archive / "a.pdf").write_text("older")
    desktop.clean_desktop()
    assert (archive / "a.pdf").read_text() == "older"
    assert (archive / "a (2).pdf").read_text() == "a.pdf"


def test_only_the_approved_files_move(desk):
    plan = desktop.plan_desktop_organization()[:1]
    desktop.desktop_control({"action": "organize", "_approval_plan": plan})
    assert (desk / "Documents" / "a.pdf").exists() and (desk / "b.PNG").exists()


def test_wallpaper_must_be_a_picture(desk):
    assert "not a picture" in desktop.set_wallpaper(str(desk / "a.pdf"))
    assert "can't find" in desktop.set_wallpaper(str(desk / "none.png"))


# ── Games ────────────────────────────────────────────────────────────────────

def manifest(app, name, flags, total=0, done=0):
    return (f'"AppState"\n{{\n"appid" "{app}"\n"name" "{name}"\n"StateFlags" "{flags}"\n'
            f'"SizeOnDisk" "2147483648"\n"BytesToDownload" "{total}"\n"BytesDownloaded" "{done}"\n}}')


@pytest.fixture
def games(tmp_path, monkeypatch):
    steam, second, epic = (tmp_path / n for n in ("steam", "second", "epic"))
    for folder in (steam / "steamapps", second / "steamapps", epic):
        folder.mkdir(parents=True)
    escaped = str(second).replace("\\", "\\\\")
    (steam / "steamapps/libraryfolders.vdf").write_text(f'"libraryfolders" {{ "1" {{ "path" "{escaped}" }} }}')
    (steam / "steamapps/appmanifest_10.acf").write_text(manifest(10, "Chess Deluxe", 4))
    (second / "steamapps/appmanifest_20.acf").write_text(manifest(20, "Racer", 6, 1000, 250))
    (epic / "x.item").write_text(json.dumps({"DisplayName": "Fort", "AppName": "f1", "InstallSize": 5}))
    (epic / "broken.item").write_text("{")
    opened = []
    monkeypatch.setattr(game_updater, "_steam_folder", lambda: steam)
    monkeypatch.setattr(game_updater, "_epic_manifests", lambda: epic)
    monkeypatch.setattr(game_updater, "_open", lambda link: opened.append(link) or True)
    return opened


def test_lists_games_from_every_library(games):
    listed = game_updater.game_updater({"action": "list"})
    assert "3 installed" in listed and "Chess Deluxe (Steam, 2.0 GB)" in listed
    assert "Racer (Steam, 2.0 GB, update waiting)" in listed and "Fort (Epic" in listed


def test_updates_only_what_is_waiting(games):
    game_updater.game_updater({"platform": "steam"})
    assert games == ["steam://validate/20"]


def test_updates_a_named_game(games):
    game_updater.game_updater({"game_name": "chess"})
    assert games == ["steam://validate/10"]
    assert "not among" in game_updater.game_updater({"game_name": "Tetris"})


def test_download_status(games):
    assert "Racer: 25%" in game_updater.game_updater({"action": "download_status"})


def test_install_takes_only_a_numeric_id(games):
    assert "number" in game_updater.game_updater({"action": "install", "app_id": "1 & calc"})
    assert games == []


def test_schedule_refuses_impossible_times(games):
    assert "0 to 23" in game_updater.game_updater({"action": "schedule", "hour": 25})


@pytest.mark.parametrize("busy, shuts_down", [
    (lambda now: 100 < now < 1000, True),       # seen, then finished
    (lambda now: False, False),                 # nothing ever started
    (lambda now: True, False),                  # never finishes
])
def test_shutdown_waits_for_a_download_to_end(busy, shuts_down):
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds
    assert game_updater._wait_for_downloads(lambda: busy(now[0]), sleep, lambda: now[0]) is shuts_down


# ── Flights ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, day", [
    ("2027-03-14", date(2027, 3, 14)), ("March 14, 2027", date(2027, 3, 14)), ("14th March", date(2027, 3, 14)),
    ("31 december", date(2026, 12, 31)), ("tomorrow", date(2026, 12, 31)), ("whenever", None),
])
def test_dates(text, day):
    assert flight_finder.read_date(text, today=date(2026, 12, 30)) == day


TRIP = {"origin": "Chennai", "destination": "Dubai", "date": "2090-01-02"}


def test_flights_come_from_the_page(monkeypatch):
    seen = {}
    monkeypatch.setattr(flight_finder, "_page_text", lambda url: seen.update(url=url) or "Emirates $200")
    monkeypatch.setattr(flight_finder, "_best_flights", lambda text, trip: f"best of {text}")
    answer = flight_finder.flight_finder({**TRIP, "return_date": "2090-01-09", "passengers": 2, "cabin": "business"})
    assert "best of Emirates $200" in answer
    for part in ("Dubai", "2090-01-02", "through+2090-01-09", "2+adults", "business"):
        assert part in seen["url"]


def test_flights_open_in_the_browser_when_the_page_cannot_be_read(monkeypatch):
    from actions import browser_control
    opened = []

    def fail(url):
        raise RuntimeError("no browser")
    monkeypatch.setattr(flight_finder, "_page_text", fail)
    monkeypatch.setattr(browser_control, "open_in_browser", opened.append)
    assert "opened the search" in flight_finder.flight_finder(TRIP)
    assert opened


def test_flights_refuse_impossible_dates():
    assert "passed" in flight_finder.flight_finder({**TRIP, "date": "2001-01-01"})
    assert "before the departure" in flight_finder.flight_finder({**TRIP, "return_date": "2089-01-01"})


# ── Project builder ──────────────────────────────────────────────────────────

@pytest.fixture
def builder(tmp_path, monkeypatch):
    replies = []
    monkeypatch.setattr(dev_agent, "ask_ai", lambda prompt, system: replies.pop(0))
    monkeypatch.setattr(dev_agent, "_new_folder", lambda name: tmp_path)
    monkeypatch.setattr("actions.code_project._open_project", lambda root: None)
    return replies


def plan(*paths, entry="main.py", packages=()):
    return json.dumps({"name": "Demo", "entry": entry, "packages": list(packages),
                       "files": [{"path": p, "purpose": "code"} for p in paths]})


def test_builds_and_runs(builder):
    builder += [plan("main.py", "words.py"), "```python\nWORD = 'hello'\n```", "from words import WORD\nprint(WORD)"]
    result = dev_agent.dev_agent({"description": "say hello"})
    assert "runs" in result and "hello" in result


def test_repairs_a_failing_program(builder):
    builder += [plan("main.py"), "print(1/0)", "=== main.py ===\nprint('fixed')\n=== ../evil.py ===\nx\n"]
    assert "fixed" in dev_agent.dev_agent({"description": "x"})


def test_reports_a_program_it_cannot_repair(builder):
    builder += [plan("main.py"), "print(1/0)", "I give up"]
    assert "still fails" in dev_agent.dev_agent({"description": "x"})


def test_stops_a_program_that_keeps_running(builder, monkeypatch):
    builder += [plan("main.py"), "import time\ntime.sleep(60)"]
    assert "I stopped it" in dev_agent.dev_agent({"description": "x", "timeout": 5})


def test_files_stay_in_the_project(builder, tmp_path):
    builder += [plan("../out.py", entry="../out.py"), "x = 1"]
    assert "couldn't finish" in dev_agent.dev_agent({"description": "x"})
    assert not (tmp_path.parent / "out.py").exists()


def test_only_package_names_are_installed():
    read = dev_agent._read_plan(plan("main.py", packages=["requests", "rich>=13", "--index-url=http://x", "./x", "a b"]))
    assert read.packages == ["requests", "rich>=13"]
