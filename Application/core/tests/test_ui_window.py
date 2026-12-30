"""The real window, off screen: its buttons, side panels, Settings pages and thread-safe API."""
import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWebEngineWidgets")   # must be imported before the app starts
pytest.importorskip("sounddevice", exc_type=OSError)

from core import face_lock, mouse_control, push_to_talk, settings_store  # noqa: E402
from core import ui  # noqa: E402
from core.ui import paths  # noqa: E402
from core.ui.answer_card import _AnswerCard  # noqa: E402
from core.ui.file_drop import _file_category, _fmt_size  # noqa: E402
from core.ui.settings import saving  # noqa: E402
from core.ui.window import commands, main_window  # noqa: E402


def wait_for(app, condition, seconds=5.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "it never happened"
        app.processEvents()
        time.sleep(0.005)


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    """A main window that is unlocked, set up, and reads and writes no real settings."""
    monkeypatch.setattr(face_lock, "lock_mode", lambda: "off")
    monkeypatch.setattr(ui.MainWindow, "_check_config", lambda self: True)
    monkeypatch.setattr(ui.MainWindow, "_needs_onboarding", staticmethod(lambda: False))
    monkeypatch.setattr(ui.MainWindow, "_check_autostart", lambda self: False)
    monkeypatch.setattr(saving, "BASE_DIR", tmp_path)
    monkeypatch.setattr(settings_store, "load_providers", lambda: {
        "gemini_api_key": "AIza-test", "gemini_model": "gemini-2.5-pro",
        "gemini_backup_keys": ["backup-1"], "xkiro_model": "cohere/command-a"})
    monkeypatch.setattr(settings_store, "load_profile", lambda: {"name": "Asha", "city": "Chennai"})
    win = ui.MainWindow()
    win.show()
    yield win
    for timer in (win._clock_tmr, win._metric_tmr, win.hud._tmr):
        timer.stop()
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture
def settings(window):
    window._open_settings()
    return window._settings_overlay


def log_of(window):
    lines = []
    window._log.append_log = lines.append
    return lines


# ── the window ──────────────────────────────────────────────────────────────

def test_side_panels_start_closed_and_toggle(window):
    assert window._left_panel.isHidden() and window._right_panel.isHidden()
    window._toggle_side_panel("left")
    assert not window._left_panel.isHidden() and window._right_panel.isHidden()
    window._toggle_side_panel("left")
    assert window._left_panel.isHidden()


@pytest.mark.parametrize("reactor", [True, False])
@pytest.mark.parametrize("state", ["LISTENING", "THINKING", "SPEAKING", "MUTED"])
def test_both_huds_paint_every_state(window, reactor, state):
    window.hud.reactor = reactor
    window._apply_state(state)
    for _ in range(3):
        window.hud._step()
    assert not window.hud.grab().isNull()


def test_the_header_shows_measured_figures(window, monkeypatch):
    from core import telemetry
    monkeypatch.setattr(telemetry, "last_reply", lambda: 0.25)
    monkeypatch.setattr(telemetry, "memory_mb", lambda: 2048)
    window._update_metrics()
    assert "250 ms" in window._reply_pill.text()
    assert not window._header_cards["AURON MEMORY"].grab().isNull()


def test_mute_changes_the_hud_and_says_so(window):
    lines = log_of(window)
    window._toggle_mute()
    assert window._muted and window.hud.muted and "muted" in lines[-1]
    window._toggle_mute()
    assert not window._muted and not window.hud.muted and "active" in lines[-1]


def test_typed_text_is_sent_once_and_cleared(app, window):
    got = []
    window.on_text_command = got.append
    window._input.setText("  open notepad ")
    window._send()
    window._send()                                   # the box is empty now
    wait_for(app, lambda: got)
    assert got == ["open notepad"] and window._input.text() == ""


def test_a_command_that_fails_is_logged(app, window):
    lines = log_of(window)
    window.on_text_command = lambda _text: 1 / 0
    window._run_text("anything")
    wait_for(app, lambda: lines)
    assert "ZeroDivisionError" in lines[0]


def test_buttons_go_to_their_own_handler_not_to_the_model(app, window, monkeypatch):
    asked, stopped, opened = [], threading.Event(), []
    window.on_text_command = asked.append
    window.on_interrupt = stopped.set
    monkeypatch.setattr(window, "_open_smart_home", lambda: opened.append("home"))
    monkeypatch.setattr(window, "_open_hand_control", lambda: opened.append("hand"))
    for command in ("[STOP]", "[SMART_HOME]", "[HAND_CONTROL]"):
        window._on_feature_command(command)
    assert stopped.wait(5) and opened == ["home", "hand"] and not asked
    window._on_feature_command("what is the news")
    wait_for(app, lambda: asked)
    assert asked == ["what is the news"]


def test_mouse_control_that_is_missing_is_reported(window, monkeypatch):
    lines = log_of(window)
    monkeypatch.setattr(mouse_control, "toggle", lambda: 1 / 0)
    window._toggle_mouse_control()
    assert "unavailable" in lines[-1]


def test_a_chosen_file_is_described_to_the_assistant(app, window, tmp_path):
    got = []
    window.on_text_command = got.append
    file = tmp_path / "report.pdf"
    file.write_bytes(b"x" * 2048)
    window._on_file_selected(str(file))
    wait_for(app, lambda: got)
    assert "name=report.pdf" in got[0] and "type=pdf" in got[0]
    assert window._current_file == str(file) and "report.pdf" in window._file_hint.text()


@pytest.mark.parametrize("pressed, accepted", [("Yes", True), ("No", False)])
def test_confirmation_passes_on_the_answer(window, monkeypatch, pressed, accepted):
    from core import confirm
    box, answers, shown = main_window.QMessageBox, [], []

    def press(dialog):
        shown.append((dialog.textFormat(), dialog.informativeText(), dialog.defaultButton().text()))
        return getattr(box.StandardButton, pressed)
    monkeypatch.setattr(box, "exec", press)
    monkeypatch.setattr(confirm, "resolve", answers.append)
    window._open_confirmation("Run this?", "<b>del</b> file")
    assert answers == [accepted]
    # Shown as plain text, with the safe answer as the default.
    assert shown == [(main_window.Qt.TextFormat.PlainText, "<b>del</b> file", "CANCEL")]


# ── files and folders the split could have moved ────────────────────────────

def test_paths_still_point_at_the_app_folder(window, tmp_path, monkeypatch):
    assert (paths.BASE_DIR / "core" / "main.py").is_file()
    assert os.path.isfile(paths._CHEVRON_DOWN)
    monkeypatch.setattr(commands, "__file__", str(tmp_path / "core" / "ui" / "window" / "commands.py"))
    window._on_snap_captured(b"picture", "image/png")
    saved = list((tmp_path / "Data" / "screen_captures").glob("snap_*.png"))
    assert [p.read_bytes() for p in saved] == [b"picture"]


# ── Settings ────────────────────────────────────────────────────────────────

def test_every_settings_page_opens(settings):
    assert settings._stack.count() >= 10
    for page in range(settings._stack.count()):
        settings._stack.setCurrentIndex(page)
        assert not settings.grab().isNull()


def test_settings_show_what_was_saved(settings):
    assert settings._gem_key.text() == "AIza-test" and settings._name.text() == "Asha"
    providers = settings._gather_providers()
    assert providers["gemini_model"] == "gemini-2.5-pro"
    assert providers["gemini_backup_keys"] == ["backup-1"]
    assert settings._gather_profile()["city"] == "Chennai"


@pytest.mark.parametrize("field, value, problem", [
    ("_gem_key", "two words", "Gemini key contains spaces"),
    ("_gem_model", "gpt-4", "should look like"),
    ("_xk_model", "command-a", "provider/model"),
])
def test_bad_settings_are_not_saved(settings, monkeypatch, field, value, problem):
    saved = []
    monkeypatch.setattr(settings_store, "save_providers", saved.append)
    widget = getattr(settings, field)
    (widget.setText if field == "_gem_key" else widget.setEditText)(value)
    settings._save()
    assert problem in settings._status.text() and not saved


def test_saving_writes_each_group_once(settings, tmp_path, monkeypatch):
    calls = {}
    for name in ("save_providers", "save_profile", "save_social", "save_ui_prefs", "save_speech_speed"):
        def save(value, name=name):
            assert name not in calls
            calls[name] = value
            return {"saved": [], "errors": []}
        monkeypatch.setattr(settings_store, name, save)
    monkeypatch.setattr(push_to_talk, "configure", lambda key: calls.setdefault("push_to_talk", key))
    (tmp_path / "core" / "persona").mkdir(parents=True)
    applied = []
    settings.performance_changed = lambda *prefs: applied.append(prefs)
    settings._name.setText("Ravi")
    settings._save()
    assert calls["save_profile"]["name"] == "Ravi"
    assert calls["save_providers"]["gemini_api_key"] == "AIza-test"
    assert (tmp_path / "core" / "persona" / "persona_config.json").is_file()
    assert len(applied) == 1 and settings._status.text() == "Saved"


# ── small pieces ────────────────────────────────────────────────────────────

def test_files_are_named_by_kind_and_size(tmp_path):
    assert _file_category(tmp_path / "a.PNG") == "image" and _file_category(tmp_path / "a.zzz") == "unknown"
    assert _fmt_size(512) == "512 B" and _fmt_size(2048).endswith("KB")


def test_answer_card_shows_answers_only():
    assert _AnswerCard.answer_from_log("AURON: It is noon.") == "It is noon."
    assert _AnswerCard.answer_from_log("You: what time is it") == ""
    assert _AnswerCard.answer_from_log("AURON: thinking...") == ""
    assert _AnswerCard.answer_from_log("AURON: " + "x" * 5000).endswith("…")


def test_icons_are_drawn_once_and_unknown_ones_are_blank(app):
    assert ui.icon_pm("check") is ui.icon_pm("check")
    assert not ui.icon_pm("no-such-icon").isNull()
    assert all(not ui.icon_pm(name).isNull() for name in ui._ICON_SVG)


# ── JarvisUI, called from worker threads ────────────────────────────────────

def test_the_player_api_is_safe_from_a_worker_thread(app, window):
    player = ui.JarvisUI.__new__(ui.JarvisUI)
    player._win = window
    lines = []
    window._log_sig.connect(lines.append)

    def work():
        player.write_log("AURON: hello")
        player.show_content("Notes", "body")
        player.set_state("THINKING")
        player.muted = True
        player.notes_changed()
    worker = threading.Thread(target=work)
    worker.start()
    worker.join(5)
    wait_for(app, lambda: player.muted)
    assert lines == ["AURON: hello"] and window.hud.muted
    assert not window._content_panel.isHidden()


# ── dialogs over the window ─────────────────────────────────────────────────

def test_the_phone_remote_opens_moves_with_the_window_and_is_replaced(window):
    lines = log_of(window)
    window._open_remote()
    assert "not running" in lines[-1] and window._remote_overlay is None
    window.on_remote_clicked = lambda: None
    window._open_remote()
    assert "no pairing code" in lines[-1] and window._remote_overlay is None
    window.on_remote_clicked = lambda: ("https://a", "K1", "https://a/auto", "https://a", "ok")
    window._open_remote()
    first = window._remote_overlay
    window.notify_phone_connected()
    assert first._code.text() == "CONNECTED"
    window._open_remote()
    assert window._remote_overlay is not first and first.isHidden()
    window.resize(1000, 700)
    middle = window.centralWidget().rect().center()
    assert window._remote_overlay.geometry().center() == middle
    window._remote_overlay.dismiss()
    assert window._remote_overlay is None


def test_smart_home_opens_and_closes(window):
    window._open_smart_home()
    assert window._smart_home_overlay.isVisible()
    window._smart_home_overlay.dismiss()
    assert window._smart_home_overlay is None


def test_a_missing_key_is_asked_for_and_saved(window, tmp_path, monkeypatch):
    from core.safe_store import read_json
    from core.ui.window import first_run
    monkeypatch.setattr(first_run, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(first_run, "API_FILE", tmp_path / "config" / "api_keys.json")
    window._ready = False
    window._show_setup()
    window._overlay._key.setText("AIza-new")
    window._overlay._save()
    assert window._ready and window._overlay is None
    assert read_json(first_run.API_FILE)["gemini_api_key"] == "AIza-new"


def test_a_picked_file_is_described_to_the_model(app, window, tmp_path):
    got = []
    window.on_text_command = got.append
    report = tmp_path / "report.pdf"
    report.write_bytes(b"x" * 2048)
    window._drop_zone.choose(str(report))
    wait_for(app, lambda: got)
    assert f"path={report}" in got[0] and "type=pdf" in got[0] and "2.0 KB" in got[0]
    assert "report.pdf" in window._file_hint.text()


def test_copied_text_reaches_the_panel_and_its_request_the_model(app, window):
    got = []
    window.on_text_command = got.append
    app.clipboard().setText("bonjour")
    app.processEvents()
    assert window._clipboard_panel._copied == "bonjour"
    window._clipboard_panel._buttons["Translate"].click()
    wait_for(app, lambda: got)
    assert got == ["Translate this text to English: bonjour"]


def test_long_answers_show_in_the_panel_under_the_hud(window):
    assert window._content_panel.isHidden()
    window._show_content("news", "line\n" * 100)
    assert not window._content_panel.isHidden()
    assert window._content_title_lbl.text() == "NEWS"
    assert window._content_display.verticalScrollBar().value() == 0
