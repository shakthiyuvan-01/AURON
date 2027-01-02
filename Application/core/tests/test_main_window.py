"""AURON's main window: buttons, panels, first run, lock, phone pairing and start with the computer."""
import sys
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox, QWidget

import window_kit
from window_kit import ui


@pytest.fixture()
def app(private_files, monkeypatch, qapp):
    monkeypatch.setattr(ui._AmbientGlow, "enabled", True)
    folder = window_kit.isolate(private_files, monkeypatch)
    window_kit.threads(monkeypatch)
    return folder


@pytest.fixture()
def open_window(app, qapp):
    made = []

    def make():
        win = ui.MainWindow()
        made.append(win)
        win.lines = []
        win._log_sig.disconnect()
        win._log_sig.connect(win._show_answer_card)
        win._log.append_log = win.lines.append
        win.show()
        return win
    yield make
    for win in made:
        win.hud._tmr.stop()
        win.close()
        win.deleteLater()
    qapp.processEvents()


@pytest.fixture()
def win(app, open_window):
    window_kit.set_up(app)
    return open_window()


def said(win, text):
    return any(text in line for line in win.lines)


def press(win, name):
    next(b for b in win.findChildren(ui._IconButton) if b._txt == name).click()


# ── talking to AURON ──

def test_a_ready_window_opens_without_any_setup(win):
    assert win._ready and win._unlocked and win._overlay is None


def test_an_older_install_is_asked_for_the_third_api_first(win, monkeypatch):
    monkeypatch.setenv("SANDBASE_API_KEY", "")
    win._show_setup_if_needed()
    assert type(win._overlay).__name__ == "ThirdApiOverlay" and win._ready     # AURON works behind it
    win._overlay._later.click()
    assert win._overlay is None


def test_typing_sends_the_command_and_clears_the_box(win):
    asked = []
    win.on_text_command = asked.append
    win._input.setText("  open notepad ")
    QTest.keyClick(win._input, Qt.Key.Key_Return)
    win._send()                       # an empty box sends nothing
    assert asked == ["open notepad"] and win._input.text() == "" and said(win, "You: open notepad")


def test_a_command_that_fails_is_reported(win):
    def fail(_):
        raise ValueError("no such app")
    win.on_text_command = fail
    win._run_text("open x")
    assert said(win, "Command failed — ValueError: no such app")


@pytest.mark.parametrize("name, command", [("System Status", "Check system status"), ("News", "Search the web for latest news"),
                                           ("PPT", "Create a presentation"), ("Flights", "Search for flights")])
def test_feature_buttons_run_their_command(win, name, command):
    asked = []
    win.on_text_command = asked.append
    press(win, name)
    assert asked == [command]


def test_special_buttons_open_their_feature(win, monkeypatch):
    opened = []
    for name in ("_on_live_screen", "_on_screen_capture", "_open_hand_control", "_open_smart_home"):
        monkeypatch.setattr(win, name, lambda n=name: opened.append(n))
    win.on_interrupt = lambda: opened.append("stop")
    win.on_hand_gesture = lambda: opened.append("gesture")
    for name in ("Live Screen", "Snap", "Hand Control", "Smart Home", "Gestures", "Stop AURON"):
        press(win, name)
    win._on_feature_command("[STOP]")
    assert opened == ["_on_live_screen", "_on_screen_capture", "_open_hand_control", "_open_smart_home",
                      "gesture", "stop", "stop"]
    press(win, "Gestures")
    assert said(win, "Hand gesture control stopped")


def test_mute_button_and_state(win):
    press(win, "Microphone")
    assert win._muted and win.hud.muted and win.hud.state == "MUTED" and win._mute_btn._icon == "mic-off"
    win._on_feature_command("[TOGGLE_MUTE]")
    assert not win._muted and win.hud.state == "LISTENING"


def test_clipboard_text_offers_actions(win):
    asked = []
    win.on_text_command = asked.append
    win._clipboard_panel.offer("bonjour")
    assert not win._clipboard_panel.isHidden()
    win._clipboard_panel._buttons["Translate"].click()
    assert asked == ["Translate this text to English: bonjour"]


def test_answer_card_and_content_panel(win):
    win._log_sig.emit("AURON: It is noon.")
    assert win._answer_card._text.text() == "It is noon."
    win._show_content("Daily news", "Line one")
    assert win._content_title_lbl.text() == "DAILY NEWS" and win._content_display.toPlainText() == "Line one"
    assert not win._content_panel.isHidden()


@pytest.mark.parametrize("provider, shown", [("google", "Gemini"), ("xkiro", "Xkiro"), ("llama.cpp", "Local model"),
                                             ("open_router", "Open Router"), ("", "—")])
def test_header_shows_who_answered(win, provider, shown):
    win._apply_ai_provider(provider)
    assert win._header_cards["AI MODEL"]._value == shown


# ── panels, size and shortcuts ──

def test_side_panels_open_and_close(win):
    assert win._left_panel.isHidden() and win._right_panel.isHidden()
    win._left_toggle.clicked.emit()
    win._right_toggle.clicked.emit()
    assert not win._left_panel.isHidden() and not win._sys_card.isHidden() and not win._right_panel.isHidden()
    win._right_toggle.clicked.emit()
    assert win._right_panel.isHidden()


def test_fullscreen_key(win):
    win._toggle_fullscreen()
    assert win.isFullScreen()
    win._toggle_fullscreen()
    assert not win.isFullScreen()


def test_mouse_control_switch_shows_the_running_step(win, monkeypatch):
    from core import mouse_control
    state = {"on": False}

    def toggle():
        state["on"] = not state["on"]
        return state["on"]
    monkeypatch.setattr(mouse_control, "toggle", toggle)
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: state["on"])
    press(win, "Computer control")
    assert said(win, "Computer control ON") and win._mouse_btn._badge == "On"
    win._task_status = "Step 2: open Paint"
    win._style_mouse_btn()
    assert win._mouse_btn._txt == "Step 2: open Paint" and win._mouse_btn._badge == "Esc stops"
    win._toggle_mouse_control()
    assert win._mouse_btn._badge == "Off"
    monkeypatch.setattr(mouse_control, "toggle", lambda: 1 / 0)
    win._toggle_mouse_control()
    assert said(win, "Mouse control unavailable")


# ── files and the screen ──

def test_a_chosen_file_is_announced(win, tmp_path):
    asked = []
    win.on_text_command = asked.append
    file = tmp_path / "plan.pdf"
    file.write_bytes(b"x" * 2048)
    win._drop_zone.choose(str(file))
    assert "plan.pdf" in win._file_hint.text() and "2.0 KB" in asked[0]
    win._on_file_selected(str(tmp_path / "gone.txt"))
    assert "--" in win._file_hint.text()


def test_see_my_screen_hides_the_window_first(win, monkeypatch):
    from actions import screen_processor
    monkeypatch.setattr(ui.time, "sleep", lambda s: None)
    seen, asked = [], []
    monkeypatch.setattr(screen_processor, "_capture_screen", lambda: (seen.append(win.isVisible()), (b"png", "image/png"))[1])
    win.on_screen_captured = lambda data, mime: seen.append((data, mime))
    win._on_see_screen()
    assert seen == [False, (b"png", "image/png")] and win.isVisible()

    def broken():
        raise OSError("no display")
    monkeypatch.setattr(screen_processor, "_capture_screen", broken)
    win.on_text_command = asked.append
    win._on_see_screen()
    assert asked[0].startswith("Use screen_process") and win.isVisible()


def test_snapping_the_screen_saves_a_picture(win, app, monkeypatch):
    from actions import screen_overlay

    class Button:
        def __init__(self, on_capture=None):
            self.on_capture, self.shown = on_capture, False

        def show_button(self):
            self.shown = True

        def hide_button(self):
            self.shown = False
    monkeypatch.setattr(screen_overlay, "FloatingCaptureButton", Button)
    ui.replace(monkeypatch, "__file__", str(app / "core" / "ui" / "window" / "commands.py"))
    win._on_screen_capture()
    first = win._snap_button
    assert first.shown
    win._on_screen_capture()
    assert win._snap_button is None and not first.shown
    win._on_screen_capture()
    win._snap_button.on_capture(b"data", "image/png")
    saved = list((app / "Data" / "screen_captures").iterdir())
    assert [f.suffix for f in saved] == [".png"] and saved[0].read_bytes() == b"data" and win._snap_button is None


def test_live_screen_sends_the_picture(win, monkeypatch):
    from actions import screen_overlay
    held, sent = {}, []
    monkeypatch.setattr(screen_overlay, "FloatingCaptureButton",
                        SimpleNamespace(show_snap_button=lambda on_capture: held.update(fn=on_capture)))
    win.on_live_screen = lambda data, mime: sent.append(mime)
    win._on_live_screen()
    held["fn"](b"", "image/png")
    held["fn"](b"x", "image/png")
    assert sent == ["image/png"] and win.isMinimized()


# ── asking before acting ──

@pytest.mark.parametrize("answer", [True, False])
def test_confirmation_returns_what_the_person_chose(win, monkeypatch, answer):
    from core import confirm
    shown, got = [], []

    def exec_(dialog):
        shown.append((dialog.text(), dialog.informativeText(), dialog.textFormat(),
                      dialog.defaultButton().text()))
        return QMessageBox.StandardButton.Yes if answer else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "exec", exec_)
    monkeypatch.setattr(confirm, "resolve", got.append)
    win.request_confirmation("Delete it?", "<b>rm</b>")
    assert got == [answer]
    assert shown == [("Delete it?", "<b>rm</b>", Qt.TextFormat.PlainText, "CANCEL")]


# ── phone ──

def test_remote_needs_the_phone_server(win):
    win._open_remote()
    assert said(win, "phone remote is not running") and win._remote_overlay is None
    win.on_remote_clicked = lambda: None
    win._open_remote()
    assert said(win, "no pairing code")


def test_remote_opens_once_and_shows_a_connected_phone(win):
    win.on_remote_clicked = lambda: ("http://pc", "ABC123", "http://pc/a", "http://m")
    win._open_remote()
    win._open_remote()
    card = win._remote_overlay
    assert card._code.text() == "ABC123" and not card.isHidden()
    win.notify_phone_connected()
    assert card._code.text() == "CONNECTED"
    win.resize(1300, 900)
    card.dismiss()
    assert win._remote_overlay is None


# ── other pages ──

class Page(ui.GlassDialog):
    user = ""


class PageFor(Page):
    def __init__(self, user, parent=None):
        super().__init__(parent)
        self.user = user


def test_smart_home_and_hand_control_pages(win, monkeypatch):
    from core import settings_store
    ui.replace(monkeypatch, "SmartHomeOverlay", Page)
    ui.replace(monkeypatch, "HandControlOverlay", PageFor)
    win._open_smart_home()
    first = win._smart_home_overlay
    win._open_smart_home()
    assert first.isHidden() and not win._smart_home_overlay.isHidden()
    monkeypatch.setattr(settings_store, "load_profile", lambda: {"name": "Asha"})
    win._open_hand_control()
    assert win._hand_control_overlay.user == "Asha"
    monkeypatch.setattr(settings_store, "load_profile", lambda: 1 / 0)
    win._open_hand_control()
    assert win._hand_control_overlay.user == "default"


def test_settings_open_once_and_close(win):
    win._settings_btn.click()
    first = win._settings_overlay
    win._open_settings()
    assert win._settings_overlay is first and not first.isHidden()
    win.resize(1200, 800)
    first.performance_changed("low", "saver", False)
    assert len(win.hud._particles) == 450 and ui._AmbientGlow.enabled is False
    win.hud.apply_performance("balanced", "balanced")
    win._settings_dim.closed.emit()
    assert win._settings_overlay is None and win._settings_dim is None


# ── first run ──

def test_first_run_opens_the_welcome_setup(open_window, app, qapp):
    from core.onboarding_ui import OnboardingOverlay
    win = open_window()
    greeted = []
    win.on_onboarded = greeted.append
    assert isinstance(win._overlay, OnboardingOverlay) and not win._ready
    win.resize(1000, 700)
    qapp.processEvents()
    assert win.centralWidget().rect().contains(win._overlay.geometry())
    window_kit.set_up(app)
    win._on_onboarding_done({"name": "Asha"})
    assert win._ready and win._overlay is None and "Asha" in win._pending_greeting and greeted == []
    win.reset_onboarding()
    assert isinstance(win._overlay, OnboardingOverlay) and said(win, "Profile saved aside")
    win._on_onboarding_done({"name": "Asha"})
    assert len(greeted) == 1             # AURON was already running, so it greets at once


def test_only_the_key_is_asked_when_the_profile_exists(open_window, app):
    from core import onboarding, user_profile
    from core.safe_store import read_json
    user_profile.save_profile({"name": "Asha"})
    win = open_window()
    assert isinstance(win._overlay, ui.SetupOverlay)
    win._overlay.done.emit("AQ.new", "windows")
    assert win._ready and win._overlay is None
    assert read_json(ui.API_FILE) == {"gemini_api_key": "AQ.new", "os_system": "windows"}
    assert not onboarding.needs_onboarding()


def test_setup_check_survives_a_broken_onboarding_module(win, monkeypatch):
    from core import onboarding
    monkeypatch.setattr(onboarding, "needs_onboarding", lambda: 1 / 0)
    assert win._needs_onboarding() is False
    monkeypatch.setitem(sys.modules, "core.onboarding_ui", None)
    win._show_onboarding()
    assert isinstance(win._overlay, ui.SetupOverlay)


# ── lock ──

def test_a_locked_window_takes_no_input_until_unlocked(open_window, app, qapp, monkeypatch):
    from core import face_lock, face_lock_ui
    window_kit.set_up(app)
    monkeypatch.setattr(face_lock, "lock_mode", lambda: "password")

    class Lock(QWidget):
        unlocked = ui.pyqtSignal(str)

        def __init__(self, parent, mode):
            super().__init__(parent)

        def start(self):
            pass
    monkeypatch.setattr(face_lock_ui, "FaceLockOverlay", Lock)
    win = open_window()
    qapp.processEvents()
    under = [w for w in win.centralWidget().findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
             if w is not win._face_lock]
    assert not win._unlocked and under and not any(w.isEnabled() for w in under)
    assert not any(s.isEnabled() for s in win.findChildren(ui.QShortcut))
    win.resize(1000, 700)
    win._face_lock.unlocked.emit("face")
    assert win._unlocked and win._face_lock is None and all(w.isEnabled() for w in under)
    assert said(win, "Welcome back, Asha")


# ── start with the computer ──

class FakeRegistry:
    HKEY_CURRENT_USER, KEY_ALL_ACCESS, REG_SZ = "HKCU", 1, 1

    def __init__(self, values):
        self.values = values

    def OpenKey(self, *a):
        return self

    def CloseKey(self, key):
        pass

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], 1

    def SetValueEx(self, key, name, _r, _t, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        del self.values[name]


@pytest.fixture()
def registry(monkeypatch):
    reg = FakeRegistry({})
    monkeypatch.setitem(sys.modules, "winreg", reg)
    monkeypatch.setattr(ui.sys, "platform", "win32")
    return reg.values


def test_auto_start_is_turned_on_and_off(win, registry):
    assert win._check_autostart() is False
    assert win._toggle_autostart() is True
    assert "launch_auron.pyw" in registry["AURON"]
    assert win._toggle_autostart() is False and registry == {}


def test_auto_start_from_the_old_name_is_moved(win, registry):
    registry["IRA"] = r'"C:\IRA\IRA.exe"'
    assert win._check_autostart() is True
    assert registry == {"AURON": r'"C:\IRA\AURON.exe"'}


def test_auto_start_on_a_mac(win, monkeypatch):
    from core import mac_support
    monkeypatch.setattr(ui.sys, "platform", "darwin")
    monkeypatch.setattr(mac_support, "autostart_enabled", lambda: False)
    monkeypatch.setattr(mac_support, "set_autostart", lambda on: on)
    assert win._toggle_autostart() is True

    def refuse(on):
        raise OSError("read only")
    monkeypatch.setattr(mac_support, "set_autostart", refuse)
    assert win._toggle_autostart() is False


# ── the handle the rest of AURON uses ──

def test_the_rest_of_auron_drives_the_window_through_jarvisui(app, qapp, wait_for):
    window_kit.set_up(app)
    face = ui.JarvisUI()
    try:
        win = face._win
        for name in ("on_text_command", "on_remote_clicked", "on_forget_phones", "on_screen_captured",
                     "on_interrupt", "on_live_screen", "on_hand_gesture"):
            marker = object()
            setattr(face, name, marker)
            assert getattr(face, name) is marker is getattr(win, name)
        face.on_text_command = None
        face.wait_for_api_key()
        face.start_speaking()
        assert win.hud.state == "SPEAKING" and win.hud.speaking
        face.stop_speaking()
        assert win.hud.state == "LISTENING"
        face.muted = True
        face.stop_speaking()
        assert face.muted and win.hud.state == "MUTED"
        face.set_input_level(0.4)
        face.set_output_level(0.6)
        assert (win.hud.mic_level, win.hud.voice_level) == (0.4, 0.6)
        face.set_ai_provider("xkiro")
        face.show_content("t" * 60, "body")
        assert win._content_title_lbl.text() == "T" * 48
        face.write_log("SYS: hello")
        wait_for(lambda: "hello" in win._log.toPlainText())
        face.check_for_updates()
        assert face._updates.service.calls == ["start", ("check", True)]
        face.notes_changed()
        face.notify_phone_connected()
        assert face.current_file is None
    finally:
        face._win.hud._tmr.stop()
        face._win.close()
        face._win.deleteLater()
        qapp.processEvents()
