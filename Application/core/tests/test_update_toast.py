"""The "update ready" card and the automatic restart into a downloaded update."""
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QMainWindow, QWidget

import window_kit
from core import update_toast, updater
from core.safe_store import read_json


class Window(QMainWindow):
    _invoke_sig = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.setCentralWidget(QWidget())
        self.resize(900, 600)
        self._invoke_sig.connect(lambda fn: fn())
        self.lines = []
        self._log = SimpleNamespace(append_log=self.lines.append)
        self.hud = SimpleNamespace(state="LISTENING", speaking=False)


@pytest.fixture()
def clock(monkeypatch):
    now = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(update_toast, "time", SimpleNamespace(monotonic=lambda: now.value))
    return now


@pytest.fixture()
def updates(private_files, monkeypatch, qapp, clock):
    private_files(updater)
    monkeypatch.setattr(updater, "UpdateService", window_kit.FakeUpdateService)
    monkeypatch.setattr(updater, "auto_update_enabled", lambda: True)
    monkeypatch.setattr(updater, "auto_install_allowed", lambda sha: True)
    monkeypatch.setattr(updater, "note_auto_attempt", lambda sha: None)
    win = Window()
    win.show()
    control = update_toast.attach(win)
    control.win, control.launched, control.quits = win, [], []
    monkeypatch.setattr(updater, "launch_apply", lambda info, relaunch: control.launched.append((info.sha, relaunch)))
    monkeypatch.setattr(type(qapp), "quit", staticmethod(lambda: control.quits.append(1)))
    yield control
    control._auto_timer.stop()
    qapp.aboutToQuit.disconnect(control._on_quit)
    win.close()
    win.deleteLater()
    qapp.processEvents()


def info(**k):
    return updater.UpdateInfo(sha="abc", version="1.0.42", url="", **k)


def ready(control):
    control.service.ready = info()
    control._on_event("ready", control.service.ready, None)


def test_countdown_then_installs_when_auron_is_quiet(updates, clock):
    ready(updates)
    card = updates.toast
    assert not card.isHidden() and card._title.text() == "Installing update" and "AURON restarts by itself" in card._body.text()
    assert updates.win.centralWidget().rect().contains(card.geometry()) and not card.grab().isNull()
    clock.value += updater.AUTO_INSTALL_DELAY_S
    updates.win.hud.speaking = True
    updates._auto_tick()
    assert "finishes speaking" in card._body.text() and updates.launched == []
    updates.win.hud.speaking = False
    updates._auto_tick()
    clock.value += updater.AUTO_INSTALL_IDLE_S
    updates._auto_tick()
    assert updates.launched == [("abc", True)] and updates.quits == [1]
    updates._on_quit()
    assert "apply_on_exit" not in updates.service.calls


def test_not_now_puts_it_off(updates, clock, wait_for):
    ready(updates)
    updates.toast._secondary.click()
    assert any("postponed for" in line for line in updates.win.lines)
    wait_for(updates.toast.isHidden)
    clock.value += updater.AUTO_INSTALL_DELAY_S + 60
    updates._auto_tick()
    assert updates.launched == []
    updates._on_quit()
    assert updates.service.calls[-1] == "apply_on_exit"


def test_restart_now_button(updates, wait_for):
    ready(updates)
    updates.toast._primary.click()
    assert updates.toast._primary.text() == "Restarting..."
    updates.toast.show_countdown(info(), 5, None, None)       # must not re-enable the button
    assert not updates.toast._primary.isEnabled()
    wait_for(lambda: updates.launched)


def test_a_failed_start_is_shown_and_tried_again(updates, monkeypatch):
    def fail(*a, **k):
        raise OSError("file is in use")
    monkeypatch.setattr(updater, "launch_apply", fail)
    updates._restart_now()
    ready(updates)
    updates._restart_now()
    assert updates.toast._body.text() == "file is in use" and updates._auto.armed and updates.quits == []


def test_with_automatic_updates_off_it_only_offers(updates, monkeypatch):
    monkeypatch.setattr(updater, "auto_update_enabled", lambda: False)
    ready(updates)
    assert updates.toast._title.text() == "Update ready" and "v1.0.42" in updates.toast._body.text()
    updates._auto_tick()
    assert not updates._auto.armed


def test_answers_to_a_manual_check(updates):
    updates._handle("error", None, "offline")
    assert updates.toast.isHidden()              # a background check fails quietly
    updates.check_now()
    updates._handle("error", None, "offline")
    assert updates.toast._title.text() == "Could not check for updates"
    updates._handle("uptodate", None, "v1.0.41")
    assert "v1.0.41" in updates.toast._body.text()
    updates._handle("available", info(), None)
    assert "downloading AURON update v1.0.42" in updates.win.lines[-1]


@pytest.mark.parametrize("result, title", [({"ok": True}, "AURON is up to date"), ({"error": "No space"}, "Update was not installed")])
def test_the_last_update_is_announced_once(updates, result, title):
    import json
    updates._announce_last_update()
    assert updates.toast.isHidden()
    updater.UPDATES_DIR.mkdir(parents=True)
    file = updater.UPDATES_DIR / "last_result.json"
    file.write_text(json.dumps(result))
    updates._announce_last_update()
    assert updates.toast._title.text() == title and read_json(file)["shown"] is True
    updates.toast._title.clear()
    updates._announce_last_update()
    assert updates.toast._title.text() == ""


def test_a_window_without_a_hud_is_never_busy(updates):
    updates.win.hud = None
    assert updates._busy() is False


def test_updates_that_cannot_start_leave_auron_running(monkeypatch):
    monkeypatch.setattr(updater, "UpdateService", lambda cb: 1 / 0)
    assert update_toast.attach(None) is None
