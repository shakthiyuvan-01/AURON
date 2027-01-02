"""The Settings dialog: every page loads what is saved, checks it, and saves it again."""
import sys
from types import SimpleNamespace

import pytest
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QLabel

import window_kit
from window_kit import ui
from core.safe_store import read_json


@pytest.fixture()
def app(private_files, monkeypatch, qapp):
    folder = window_kit.isolate(private_files, monkeypatch)
    window_kit.threads(monkeypatch)
    monkeypatch.setattr(ui.QTimer, "singleShot", lambda *a: None)
    return folder


@pytest.fixture()
def dialog(app, qapp):
    d = ui.SettingsOverlay()
    d.load_current_values()
    yield d
    d.hide()
    d.deleteLater()
    qapp.processEvents()


def reopen():
    d = ui.SettingsOverlay()
    d.load_current_values()
    return d


# ── saving and loading ──

def test_everything_saved_is_there_the_next_time(dialog, app):
    d = dialog
    d._gem_key.setText("AQ.main")
    d._gem_model.setEditText("gemini-9-new")
    d._add_backup_row("AQ.second")
    d._xk_key.setText("xk-1")
    d._select_data(d._perf_engine, "gemini")
    d._select_data(d._perf_wait, 4.0)
    d._select_data(d._perf_quality, "low")
    d._select_data(d._perf_mode, "local")
    d._name.setText("Asha")
    d._city.setText("Hyderabad")
    d._lang.setEditText("Klingon")
    d._fav.setPlainText("tea\n\n  \ncricket")
    d._speech_speed.setCurrentIndex(0)
    d._set_english_only(False)
    d._select_data(d._hearing, "here")
    d._ig_user.setText("1789")
    applied = []
    d.performance_changed = lambda *a: applied.append(a)
    d._save()
    assert d._status.text() == "Saved" and applied == [("low", "balanced", True)]

    again = reopen()
    assert (again._gem_key.text(), again._gem_model.currentText()) == ("AQ.main", "gemini-9-new")
    assert [ed.text() for _, ed in again._backup_rows] == ["AQ.second"]
    assert again._xk_key.text() == "xk-1"
    assert (again._perf_engine.currentData(), again._perf_wait.currentData()) == ("gemini", 4.0)
    assert (again._perf_quality.currentData(), again._perf_mode.currentData()) == ("low", "local")
    assert (again._name.text(), again._city.text(), again._lang.currentText()) == ("Asha", "Hyderabad", "Klingon")
    assert again._fav.toPlainText().startswith("tea") and again._speech_speed.currentIndex() == 0
    assert again._hearing.currentData() == "here"
    assert again._english_only is False and again._ig_user.text() == "1789"
    assert "AQ.main" not in ui.API_FILE.read_text(encoding="utf-8")     # keys are never stored in the open


@pytest.mark.parametrize("change, message", [
    (lambda d: d._gem_key.setText("AQ. with space"), "The Gemini key contains spaces."),
    (lambda d: d._add_backup_row("a b"), "The Backup key contains spaces."),
    (lambda d: d._gem_model.setEditText("gpt-4"), "Gemini model should look like 'gemini-2.5-flash'."),
    (lambda d: d._xk_model.setEditText("command-a"), "xKiro model needs a 'provider/model' id."),
])
def test_a_wrong_value_is_refused_before_anything_is_saved(dialog, change, message):
    change(dialog)
    dialog._save()
    assert dialog._status.text() == message and not ui.API_FILE.exists()


def test_a_failed_save_is_shown(dialog, monkeypatch):
    from core import settings_store
    monkeypatch.setattr(settings_store, "save_providers", lambda u: {"saved": [], "errors": ["Disk is full"]})
    dialog.performance_changed = lambda *a: 1 / 0         # must not stop the save either
    dialog._save()
    assert dialog._status.text().startswith("Disk is full")


def test_new_colours_ask_for_a_restart(dialog, monkeypatch):
    dialog._accent_swatches[0][2].click()
    monkeypatch.setattr(ui.QColorDialog, "getColor", lambda *a: QColor("#112233"))
    dialog._custom_accent("accent2")
    assert (dialog._accent_val, dialog._accent2_val) == ("#E040FB", "#112233")
    dialog._save()
    assert "restart AURON" in dialog._status.text()
    assert reopen()._accent_val == "#E040FB"
    dialog._set_accents("#00afff", "#00ff88")
    assert dialog._accent_swatches[1].text() == "#00AFFF"


def test_speech_recognition_can_be_downloaded(dialog, monkeypatch):
    from core import local_hearing
    from core.kokoro_setup import Progress
    button, worked = dialog._hearing_download, []

    def download(show):
        show(Progress("Download failed: no internet") if not worked else Progress("Ready"))
        return bool(worked)
    monkeypatch.setattr(local_hearing, "download", download)
    assert "646 MB" in button.text()
    button.click()
    assert button.text() == "Download failed: no internet" and button.isEnabled()      # to try again
    worked.append(1)
    button.click()
    assert "ready on this computer" in button.text() and not button.isEnabled()


def test_unknown_saved_choice_is_kept(dialog):
    dialog._select_data(dialog._perf_engine, "elevenlabs")
    assert dialog._perf_engine.currentText() == "elevenlabs (current)"


# ── keys and models ──

def test_key_tests_report_their_result(dialog, monkeypatch):
    from core import settings_store
    monkeypatch.setattr(settings_store, "test_gemini_key", lambda key, model: (key == "good", f"checked {key}"))
    monkeypatch.setattr(settings_store, "test_xkiro_key", lambda key, model: 1 / 0)
    dialog._gem_key.setText("good")
    dialog._gem_test.click()
    assert dialog._gem_note.text() == "✓ checked good" and dialog._gem_test.isEnabled()
    assert dialog._gem_test.text() == "TEST KEY"
    dialog._xk_test.click()
    assert dialog._xk_note.text().startswith("✕ Test failed")
    dialog._add_backup_row("bad")
    dialog._test_backup(dialog._backup_rows[0][1], None)
    assert dialog._backup_note.text() == "✕ checked bad"


def test_backup_keys_are_limited_and_removable(dialog):
    for i in range(6):
        dialog._add_backup_row(f"k{i}")
    assert len(dialog._backup_rows) == 4 and not dialog._backup_add.isEnabled()
    dialog._remove_backup_row(dialog._backup_rows[1])
    assert [ed.text() for _, ed in dialog._backup_rows] == ["k0", "k2", "k3"] and dialog._backup_add.isEnabled()


def test_model_lists(dialog, monkeypatch):
    from core import settings_store
    dialog._gem_fetch.click()
    dialog._xk_fetch.click()
    assert "Enter a Gemini key first" in dialog._gem_note.text() and "Enter an xKiro key" in dialog._xk_note.text()

    dialog._gem_key.setText("k")
    dialog._gem_model.setEditText("gemini-mine")
    monkeypatch.setattr(settings_store, "list_gemini_models", lambda key: ["gemini-a", "gemini-b"])
    dialog._gem_fetch.click()
    assert dialog._gem_model.count() == 2 and dialog._gem_model.currentText() == "gemini-mine"
    assert "2 models" in dialog._gem_note.text()
    monkeypatch.setattr(settings_store, "list_gemini_models", lambda key: 1 / 0)
    dialog._gem_fetch.click()
    assert "Could not list models" in dialog._gem_note.text() and dialog._gem_fetch.isEnabled()

    import requests
    reply = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"data": [{"id": "b/two"}, {"id": "a/one"}, {}]})
    asked = []
    monkeypatch.setattr(requests, "get", lambda url, headers, timeout: (asked.append(headers), reply)[1])
    dialog._xk_key.setText("xk")
    dialog._xk_fetch.click()
    assert [dialog._xk_model.itemText(i) for i in range(2)] == ["a/one", "b/two"]
    assert asked == [{"Authorization": "Bearer xk"}]


# ── notes ──

def notes_on_page(d):
    return [d._notes_list.itemAt(i).widget().findChildren(QLabel)[0].text() for i in range(d._notes_list.count())]


def test_notes_can_be_added_found_and_deleted(dialog):
    d = dialog
    d._switch(d._nav_buttons[6])
    assert "No notes yet" in d._notes_status.text() and not d._notes_clear_btn.isEnabled()
    d._add_note_from_page()
    for text in ("Buy milk", "Call the dentist"):
        d._note_input.setText(text)
        d._add_note_from_page()
    assert sorted(notes_on_page(d)) == ["Buy milk", "Call the dentist"] and d._notes_status.text() == "2 notes"
    d._note_filter.setText("dentist")
    d._refresh_notes()
    assert notes_on_page(d) == ["Call the dentist"] and d._notes_status.text() == "1 of 2 notes"
    d._note_filter.setText("zebra")
    d._refresh_notes()
    assert "No notes match" in d._notes_status.text()
    d._note_filter.clear()
    from core import quick_notes
    d._delete_note(quick_notes.all_notes()[0]["id"])
    assert d._notes_status.text() == "1 note"
    d._clear_notes()
    assert d._notes_clear_btn.text() == "CLICK TO CONFIRM" and len(quick_notes.all_notes()) == 1
    d._disarm_clear_notes()
    d._clear_notes()
    d._clear_notes()
    assert quick_notes.all_notes() == []


def test_note_problems_are_shown(dialog, monkeypatch):
    from core import quick_notes
    for name in ("add", "delete", "clear", "all_notes"):
        monkeypatch.setattr(quick_notes, name, lambda *a, **k: 1 / 0)
    dialog._note_input.setText("x")
    dialog._add_note_from_page()
    assert "Could not save" in dialog._notes_status.text()
    dialog._delete_note("1")
    assert "Could not delete the note:" in dialog._notes_status.text()
    dialog._clear_notes()
    dialog._clear_notes()
    assert "Could not delete the notes" in dialog._notes_status.text()
    dialog._refresh_notes()
    assert "Could not read notes" in dialog._notes_status.text()


# ── buttons that need a second click ──

def test_reset_and_forget_ask_twice(dialog):
    done = []
    dialog.reset_onboarding_requested = lambda: done.append("reset")
    dialog._on_reset_onboarding()
    assert done == [] and "CONFIRM" in dialog._reset_onb_btn.text()
    dialog._disarm_reset()
    dialog._on_reset_onboarding()
    dialog._on_reset_onboarding()
    assert done == ["reset"]

    dialog._on_forget_phones()
    dialog._on_forget_phones()
    assert "not running" in dialog._forget_note.text()
    for count, text in ((0, "No phone was paired."), (1, "1 phone signed out."), (3, "3 phones signed out.")):
        dialog.forget_phones_requested = lambda n=count: n
        dialog._on_forget_phones()
        dialog._on_forget_phones()
        assert dialog._forget_note.text() == text


def test_auto_start_button_shows_the_state(dialog):
    state = {"on": False}
    dialog.autostart_check = lambda: state["on"]
    dialog.autostart_requested = lambda: state.update(on=not state["on"])
    dialog.refresh_autostart()
    off = dialog._autostart_btn.text()
    dialog._autostart_btn.click()
    assert state["on"] and dialog._autostart_btn.text() != off


# ── lock ──

def test_lock_page_sets_and_removes_a_password(dialog):
    from core import face_lock
    d = dialog
    d._select_data(d._lock_mode, "password")
    d._lock_new.setText("correct horse")
    d._lock_repeat.setText("wrong horse")
    d._apply_lock()
    assert face_lock.lock_mode() == "off" and d._lock_note.text()
    d._lock_repeat.setText("correct horse")
    d._apply_lock()
    assert face_lock.lock_mode() == "password" and "asks for your password" in d._lock_note.text()
    assert d._lock_new.text() == ""
    d._select_data(d._lock_mode, "off")
    d._lock_current.setText("nope nope nope")
    d._apply_lock()
    assert face_lock.lock_mode() == "password"
    d._lock_current.setText("correct horse")
    d._apply_lock()
    assert face_lock.lock_mode() == "off" and d._lock_note.text() == "Lock is off."


# ── social ──

def test_connecting_youtube(dialog, monkeypatch):
    from actions import social_youtube
    from core import settings_store
    monkeypatch.setattr(settings_store, "save_social", lambda u: {"saved": [], "errors": ["Not a client file"]})
    dialog._yt_client.setText("nonsense")
    dialog._connect_youtube()
    assert dialog._yt_status.text() == "Not a client file"
    dialog._yt_client.clear()
    monkeypatch.setattr(social_youtube, "connect", lambda: "Connected.")
    dialog._connect_youtube()
    assert dialog._yt_status.text() == "Connected." and dialog._yt_connect.isEnabled()
    monkeypatch.setattr(social_youtube, "connect", lambda: 1 / 0)
    dialog._connect_youtube()
    assert dialog._yt_status.text().startswith("Not connected:")


# ── updates ──

def row(status, **more):
    return {"status": status, "title": f"{status} change", "sha": "abcdef1234", "date": "2026-12-01T10:00:00Z", **more}


def test_update_history_page(dialog, monkeypatch):
    from core import update_history
    opened = []
    monkeypatch.setattr(ui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    data = {"installed": "v1.0.9", "last_check": {"ok": True, "detail": "up to date", "time": 1}, "last_install": {"ok": False, "time": 1},
            "commits": [row("new", url="https://example.com/c", author="Yuvan"), row("current", installed_at="2026-12-02T10:00:00Z"), row("odd")],
            "local": [{"ok": True, "event": "install", "time": 1}, {"ok": False, "event": "check", "time": 2}]}
    monkeypatch.setattr(update_history, "load", lambda: data)
    dialog._switch(dialog._nav_buttons[14])
    assert dialog._upd_installed.text() == "Installed: v1.0.9"
    assert "up to date" in dialog._upd_last_check.text() and "failed (unknown error)" in dialog._upd_last_install.text()
    assert dialog._upd_status.text() == "3 recent updates, 1 not installed yet." and dialog._upd_list.count() == 3
    first = dialog._upd_list.itemAt(0).widget()
    assert "By Yuvan" in first.toolTip()
    first.mousePressEvent(None)
    assert opened == ["https://example.com/c"] and dialog._upd_log.count() == 2


@pytest.mark.parametrize("data, text", [
    ({"fatal": "no disk"}, "Could not load update history: no disk"),
    ({"installed": "x", "git_checkout": True, "error": "offline"}, "Could not reach GitHub (offline)"),
    ({"installed": "x"}, "GitHub returned no updates."),
    ({"installed": "x", "commits": [row("current")]}, "1 recent updates. AURON is up to date."),
])
def test_update_history_messages(dialog, data, text):
    dialog._on_history_loaded(data)
    assert dialog._upd_status.text().startswith(text)


def test_check_for_updates_button(dialog, monkeypatch):
    from core import update_history
    monkeypatch.setattr(update_history, "load", lambda: 1 / 0)
    dialog._refresh_history()
    assert "Could not load" in dialog._upd_status.text()
    dialog._check_updates_now()
    assert "not running" in dialog._upd_last_check.text()
    asked = []
    dialog.check_updates_requested = lambda: asked.append(1)
    dialog._upd_check_btn.click()
    assert asked == [1] and not dialog._upd_check_btn.isEnabled()


# ── sound, Mac page, closing ──

def test_sound_tests(dialog, monkeypatch):
    import numpy as np
    played = []
    fake = SimpleNamespace(play=lambda tone, **k: played.append(len(tone)),
                           rec=lambda n, **k: np.full((n, 1), 1000, dtype=np.int16))
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    dialog._test_audio_output()
    assert played == [24000] and "Test played" in dialog._status.text()
    dialog._test_audio_input()
    assert "microphone level: 60.0 dBFS" in dialog._status.text()
    fake.play = fake.rec = lambda *a, **k: 1 / 0
    dialog._test_audio_output()
    assert "Test failed" in dialog._status.text()
    dialog._status.clear()
    dialog._test_audio_input()
    assert "Test failed" in dialog._status.text()


def test_whatsapp_page_saves_and_checks(dialog, monkeypatch):
    from core.whatsapp import calls
    d, checked = dialog, []
    d._select_data(d._wa_transport, "web")
    d._select_data(d._wa_verify, False)
    d._select_data(d._wa_launch, 40.0)
    d._wa_app.setText("WhatsApp Beta")
    monkeypatch.setattr(calls, "check", lambda settings: checked.append(settings) or (True, "All good."))
    d._wa_check.click()
    assert checked[0]["transport"] == "web" and checked[0]["app_name"] == "WhatsApp Beta"      # before saving
    assert d._wa_note.text() == "All good." and d._wa_check.isEnabled()
    monkeypatch.setattr(calls, "check", lambda settings: 1 / 0)
    d._wa_check.click()
    assert "The check failed" in d._wa_note.text()
    d._save()
    assert d._status.text() == "Saved"
    assert reopen()._gather_whatsapp() == {"transport": "web", "verify_contact": False, "app_name": "WhatsApp Beta",
                                           "launch_wait": 40.0, "search_wait": 6.0}


def test_a_mac_gets_a_page_about_what_differs(app, monkeypatch, qapp):
    from core import platform_support
    notes = [SimpleNamespace(feature="Face lock", note="Not here", available=False),
             SimpleNamespace(feature="Hotkeys", note="Use Cmd", available=True)]
    monkeypatch.setattr(platform_support, "mac_notes", lambda: notes)
    d = ui.SettingsOverlay()
    shown = [w.text() for w in d._stack.widget(d._stack.count() - 1).findChildren(QLabel)]
    assert "Not here" in shown and "Use Cmd" in shown and len(d._nav_buttons) == 16
    d.deleteLater()


def test_every_page_opens_and_escape_closes(dialog, monkeypatch):
    from core import update_history
    monkeypatch.setattr(update_history, "load", lambda: {"installed": "x"})
    closed = []
    dialog.closed.connect(lambda: closed.append(1))
    dialog.resize(ui.SettingsOverlay._OW, ui.SettingsOverlay._OH)
    pictures = []
    for i, button in enumerate(dialog._nav_buttons):
        button.click()
        assert dialog._stack.currentIndex() == i
        pictures.append(dialog.grab().toImage())
    assert all(one != other for one, other in zip(pictures, pictures[1:]))
    dialog._do_close()
    assert closed == [1] and dialog.isHidden()


def test_saved_files_stay_private(dialog, app):
    dialog._gem_key.setText("AQ.x")
    dialog._save()
    assert ui.API_FILE.is_relative_to(app) and read_json(ui.API_FILE)["gemini_api_key"] == "AQ.x"


# ── chat takeover ──

def test_chat_takeover_choices_are_saved(dialog, app):
    from core.settings_store import load_chat_takeover
    dialog._select_data(dialog._takeover_engine, "rest")
    dialog._select_data(dialog._takeover_poll, 20)
    dialog._select_data(dialog._takeover_minutes, 30)
    dialog._save()
    assert load_chat_takeover() == {"engine": "rest", "poll_seconds": 20, "minutes": 30}
    again = reopen()
    assert (again._takeover_engine.currentData(), again._takeover_minutes.currentText()) == ("rest", "30 minutes")
    assert again._takeover_engine.currentText() == "Gemini requests" and again._takeover_engine.count() == 2


# ── permissions ──

def test_what_is_switched_off_is_saved_at_once_and_shown_the_next_time(dialog, monkeypatch, tmp_path):
    from core import permissions
    monkeypatch.setattr(permissions, "path", lambda: tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_off", None)
    dialog._select_data(dialog._permissions["camera"], False)
    dialog._save()
    assert [k.name for k in permissions.KINDS if not permissions.allowed(k.name)] == ["camera"]
    again = reopen()
    assert {name: box.currentData() for name, box in again._permissions.items()} == {
        "screen": True, "camera": False, "microphone": True, "files": True, "messages": True}


def test_the_user_is_told_when_permissions_could_not_be_saved(dialog, monkeypatch):
    from core import permissions

    def full(_choices):
        raise OSError("disk full")
    monkeypatch.setattr(permissions, "switch", full)
    dialog._save()
    assert "Permissions were not saved" in dialog._status.text()
