"""The building blocks of AURON's window: log, HUD, cards, drop zone and overlays."""
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl
from PyQt6.QtGui import QColor, QDragEnterEvent, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLineEdit, QPushButton, QWidget

from window_kit import ui

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture()
def keep(qapp):
    """Closes the widgets a test makes, so their timers stop with the test."""
    made = []

    def add(widget, size=None):
        made.append(widget)
        if size:
            widget.resize(*size)
        return widget
    yield add
    for w in made:
        w.close()
        w.deleteLater()
    qapp.processEvents()


def colours(widget):
    img = widget.grab().toImage()
    return {img.pixelColor(x, y).name() for x in range(0, img.width(), 3) for y in range(0, img.height(), 3)}


def button(parent, text):
    return next(b for b in parent.findChildren(QPushButton) if b.text() == text)


# ── colours and sizes ──

def test_colour_helpers():
    assert ui._hex_rgb("#0a0B0c") == (10, 11, 12)
    assert ui._shade("#FFFFFF", 0.5) == "#7F7F7F"
    assert ui._mix((0, 0, 0), (100, 200, 50), 0.5) == (50, 100, 25)
    assert ui.qcol("#102030", 40).alpha() == 40
    assert all(0 <= v <= 255 for v in ui._orb_tint(0.7, 3))


def test_theme_falls_back_to_defaults_when_settings_cannot_be_read(monkeypatch):
    from core import settings_store
    monkeypatch.setattr(settings_store, "load_ui_prefs", lambda: {"accent": "#123456"})
    assert ui._load_theme()["accent"] == "#123456"
    assert ui._load_theme()["hud_fps"] == "balanced"

    def broken():
        raise OSError("locked")
    monkeypatch.setattr(settings_store, "load_ui_prefs", broken)
    assert ui._load_theme()["accent"] == "#00AFFF"


@pytest.mark.parametrize("size, text", [(12, "12 B"), (2048, "2.0 KB"), (3 * 1024**2, "3.0 MB"), (5 * 1024**3, "5.0 GB")])
def test_file_size_text(size, text):
    assert ui._fmt_size(size) == text


@pytest.mark.parametrize("name, kind", [("a.JPG", "image"), ("b.docx", "word"), ("c.py", "code"), ("d.zzz", "unknown")])
def test_file_category(name, kind):
    assert ui._file_category(ui.Path(name)) == kind


def test_icons_are_drawn_and_unknown_names_do_not_crash(qapp):
    icon = ui.icon_pm("settings", "#FF0000", 20)
    assert not icon.isNull()
    assert ui.icon_pm("no-such-icon") is not None


# ── system readings ──

@pytest.fixture()
def metrics(monkeypatch):
    m = ui._SysMetrics.__new__(ui._SysMetrics)
    m._lock = ui.threading.Lock()
    m._last_net = SimpleNamespace(bytes_sent=0, bytes_recv=0)
    m._last_net_t = time.time() - 1
    return m


def test_a_reading_collects_every_value(metrics, monkeypatch):
    monkeypatch.setattr(ui.psutil, "cpu_percent", lambda interval=None: 12.5)
    monkeypatch.setattr(ui.psutil, "net_io_counters", lambda: SimpleNamespace(bytes_sent=1024**2, bytes_recv=1024**2))
    monkeypatch.setattr(ui.psutil, "sensors_battery", lambda: SimpleNamespace(percent=81), raising=False)
    monkeypatch.setattr(metrics, "_get_gpu", lambda: 40.0)
    monkeypatch.setattr(metrics, "_get_temp", lambda: 55.0)
    metrics._update()
    snap = metrics.snapshot()
    assert (snap["cpu"], snap["gpu"], snap["tmp"], snap["batt"]) == (12.5, 40.0, 55.0, 81.0)
    assert snap["net"] == pytest.approx(2.0, abs=0.2)
    assert 0 <= snap["stor"] <= 100


def test_gpu_load_is_the_average_of_the_cards(metrics, monkeypatch):
    monkeypatch.setattr(ui.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout="20\n40\n"))
    assert metrics._get_gpu() == 30.0


@pytest.mark.parametrize("tool, output, load", [
    ("rocm-smi", "device,use\ncard0,37%\n", 37.0),
    ("intel_gpu_top", '{"Render/3D": {"busy": 12.5}}', 12.5),
])
def test_gpu_load_on_linux(metrics, monkeypatch, tool, output, load):
    def run(cmd, **_):
        if cmd[0] != tool:
            raise FileNotFoundError(cmd[0])
        return SimpleNamespace(returncode=0, stdout=output)
    ui.replace(monkeypatch, "_OS", "Linux")
    monkeypatch.setattr(ui.subprocess, "run", run)
    assert metrics._get_gpu() == load


def test_missing_sensors_read_as_minus_one(metrics, monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError
    ui.replace(monkeypatch, "_OS", "Linux")
    monkeypatch.setattr(ui.subprocess, "run", missing)
    monkeypatch.setattr(ui.psutil, "sensors_temperatures", missing, raising=False)
    monkeypatch.setattr(ui.psutil, "sensors_battery", missing, raising=False)
    assert metrics._get_gpu() == metrics._get_temp() == metrics._get_battery() == -1.0


def test_temperature_sources(metrics, monkeypatch):
    entry = [SimpleNamespace(current=61.0)]
    monkeypatch.setattr(ui.psutil, "sensors_temperatures", lambda: {"other": entry}, raising=False)
    assert metrics._get_temp() == 61.0
    monkeypatch.setattr(ui.psutil, "sensors_temperatures", dict, raising=False)
    monkeypatch.setattr(ui.subprocess, "run", lambda cmd, **k: SimpleNamespace(
        returncode=0, stdout="3231.5\n" if cmd[0] == "powershell" else "58.2 C"))
    ui.replace(monkeypatch, "_OS", "Windows")
    assert metrics._get_temp() == pytest.approx(50.0)
    ui.replace(monkeypatch, "_OS", "Darwin")
    assert metrics._get_temp() == 58.2


# ── HUD ──

@pytest.fixture()
def hud(keep):
    h = keep(ui.HudCanvas(""), (420, 420))
    h._tmr.stop()
    return h


@pytest.mark.parametrize("reactor", [True, False])
def test_hud_is_drawn_in_every_state(hud, reactor):
    hud.reactor = reactor
    for state, speaking, muted in (("LISTENING", False, False), ("THINKING", False, False),
                                   ("SPEAKING", True, False), ("LISTENING", False, True), ("ERROR", False, False)):
        hud.state, hud.speaking, hud.muted = state, speaking, muted
        hud.set_voice_level(0.9 if speaking else 0.0)
        for _ in range(6):
            hud._step()
        assert len(colours(hud)) > 10, state


def test_orb_moves_only_while_the_voice_is_heard(hud):
    hud.set_mic_level(1.0)
    for _ in range(10):
        hud._step()
    assert hud._energy == 0 and not hud._auron_audible
    for _ in range(10):
        hud.set_voice_level(1.0)
        hud._step()
    assert hud._energy > 0.5 and hud._auron_audible and not hud._idle_mode
    hud._voice_at -= 10          # both voices stopped a while ago
    hud._mic_at -= 10
    for _ in range(200):
        hud._step()
    assert hud._energy == 0 and hud._idle_mode


def test_levels_are_kept_between_zero_and_one(hud):
    hud.set_mic_level(7)
    hud.set_voice_level(-3)
    assert (hud.mic_level, hud.voice_level) == (1.0, 0.0)


def test_reactor_state_names(hud):
    seen = []
    for state, speaking, muted in (("PROCESSING", False, False), ("LISTENING", False, False), ("x", False, False),
                                   ("x", True, False), ("x", True, True)):
        hud.state, hud.speaking, hud.muted = state, speaking, muted
        seen.append(hud._reactor_state())
    assert seen == ["THINKING", "LISTENING", "IDLE", "SPEAKING", "MUTED"]


def test_performance_setting_changes_particles_and_frame_rate(hud, monkeypatch):
    for name in ("_NUM_PARTICLES", "_IDLE_MS", "_ACTIVE_MS"):
        monkeypatch.setattr(ui.HudCanvas, name, getattr(ui.HudCanvas, name))
    hud.apply_performance("low", "saver")
    assert len(hud._particles) == 450 and hud._tmr.interval() == 100
    hud.apply_performance("high", "smooth")
    assert len(hud._particles) == 1400 and hud._tmr.interval() == 33
    hud.apply_performance("nonsense", "nonsense")
    assert len(hud._particles) == 1400 and hud._tmr.interval() == 33


def test_window_light_follows_the_state_and_can_be_turned_off(keep, monkeypatch):
    monkeypatch.setattr(ui._AmbientGlow, "enabled", True)
    glow = keep(ui._AmbientGlow(), (300, 200))
    glow._fx.stop()
    glow.show()
    glow._rebuild()
    assert len(colours(glow)) > 3
    glow.state_fn = lambda: "SPEAKING"
    for _ in range(20):
        glow._fx_step()
    assert glow._tint_state == "SPEAKING" and glow._fade == 1.0 and len(glow._motes) == 16
    assert len(colours(glow)) > 3
    glow.state_fn = lambda: 1 / 0
    glow._fx_step()
    assert glow._tint_state == "IDLE"
    glow.set_enabled(False)
    glow._fx_step()
    assert glow._motes == [] and colours(glow) == {"#050505"}


# ── small widgets ──

def test_icon_button_text_badge_and_hover(keep):
    b = keep(ui._IconButton("Microphone", "mic", fixed_h=32), (200, 32))
    plain = b.grab().toImage()
    b.set_badge("Muted", ui.C.ERROR)
    b.set_icon_color(ui.C.ERROR)
    assert b.grab().toImage() != plain
    b.set_text("A very long name that cannot fit inside this small button at all")
    b.set_color(ui.C.BLUE)
    b.enterEvent(None)
    for _ in range(12):
        b._hover_tick()
    lit = b.grab().toImage()
    b.leaveEvent(None)
    for _ in range(12):
        b._hover_tick()
    assert b.grab().toImage() != lit


def test_system_card_shows_values_and_missing_readings(keep):
    card = keep(ui.SysStatusCard(), (700, 90))
    data = {"cpu": 50.0, "gpu": -1, "batt": -1, "stor": 40.0, "proc": "120", "up_text": "01:00", "up_pct": 0.1}
    card.update_data(data)
    before = card.grab().toImage()
    card.update_data({**data, "cpu": 97.0, "gpu": 30.0, "batt": 15.0})
    assert card.grab().toImage() != before


def test_header_card_and_status_pill(keep):
    card = keep(ui._HeaderCard("bot", "AI MODEL", "Gemini"), (150, 60))
    old = card.grab().toImage()
    card.set_value("Xkiro")
    assert card.grab().toImage() != old
    card.enterEvent(None)
    for _ in range(12):
        card._hover_tick()
    card.leaveEvent(None)
    for _ in range(12):
        card._hover_tick()
    assert len(colours(keep(ui._StatusPill()))) > 1


def test_nav_button_lights_up_when_active(keep):
    nav = keep(ui._NavButton("user", "Profile"), (150, 36))
    off = nav.grab().toImage()
    nav.set_active(True)
    nav.enterEvent(None)
    for _ in range(12):
        nav._tick()
    assert nav.grab().toImage() != off
    nav.leaveEvent(None)
    for _ in range(12):
        nav._tick()


def test_secret_field_hides_until_revealed(keep):
    field = keep(ui._SecretEdit("hunter2"), (200, 34))
    assert field.echoMode() == QLineEdit.EchoMode.Password
    field._toggle.click()
    assert field.echoMode() == QLineEdit.EchoMode.Normal
    field._toggle.click()
    assert field.echoMode() == QLineEdit.EchoMode.Password


def test_side_tab_clicks_only_when_released_inside(keep):
    tab = keep(ui._PanelToggle("left", "Controls", "layout"))
    clicks = []
    tab.clicked.connect(lambda: clicks.append(1))
    closed = tab.grab().toImage()
    QTest.mouseClick(tab, LEFT)
    assert clicks == [1]
    QTest.mousePress(tab, LEFT)
    QTest.mouseRelease(tab, LEFT, pos=tab.rect().bottomRight() * 3)
    assert clicks == [1]
    tab.set_open(True)
    assert tab.toolTip() == "Close Controls" and tab.grab().toImage() != closed
    tab.enterEvent(None)
    tab.leaveEvent(None)


# ── activity log ──

@pytest.mark.parametrize("line, expected", [
    ("You: hello", ("you", "You", "hello")),
    ("AURON: hi there", ("ai", "AURON", "hi there")),
    ("ERR: no mic", ("err", "Error", "no mic")),
    ("SYS: ready", ("sys", "", "ready")),
    ("A strange error happened", ("err", "", "A strange error happened")),
    ("plain", ("sys", "", "plain")),
])
def test_log_lines_are_sorted_by_who_said_them(line, expected):
    assert ui.LogWidget._classify(line) == expected


def test_log_shows_everything_in_order(keep, wait_for):
    log = keep(ui.LogWidget(), (360, 400))
    for line in ("You: what time is it", "AURON: It is noon.", "FILE: a.txt loaded", "ERR: mic lost", "Meeting: started"):
        log.append_log(line)
    wait_for(lambda: "Meeting: started" in log.toPlainText())
    text = log.toPlainText()
    parts = ["what time is it", "It is noon.", "a.txt loaded", "Error — mic lost", "Meeting: started"]
    assert [text.index(p) for p in parts] == sorted(text.index(p) for p in parts)
    assert not log._typing or not log._queue


# ── answer card ──

@pytest.mark.parametrize("line, answer", [
    ("AURON: The capital is Paris.", "The capital is Paris."), ("You: hi", ""), ("AURON: thinking...", ""),
    ("AURON:", ""), (None, ""), ("AURON: " + "x" * 1000, "x" * 900 + "…"),
])
def test_only_answers_reach_the_answer_card(line, answer):
    assert ui._AnswerCard.answer_from_log(line) == answer


def test_answer_card_fits_its_window_and_a_click_dismisses_it(keep, wait_for):
    host = keep(QWidget(), (900, 600))
    card = ui._AnswerCard(host)
    host.show()
    card.show_answer("Paris. " * 40)
    assert card.isVisible() and host.rect().contains(card.geometry())
    assert card.height() <= 600 * 0.45
    wait_for(lambda: card._fx.opacity() > 0.99)
    assert len(colours(host)) > 5
    QTest.mouseClick(card, LEFT)
    wait_for(lambda: not card.isVisible())
    ui._AnswerCard().reposition()       # without a window there is nowhere to go


# ── files ──

def drop(zone, *paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    args = (Qt.DropAction.CopyAction, mime, LEFT, Qt.KeyboardModifier.NoModifier)
    enter = QDragEnterEvent(QPointF(5, 5).toPoint(), *args)
    zone.dragEnterEvent(enter)
    zone.dropEvent(QDropEvent(QPointF(5, 5), *args))
    return enter


def test_dropping_and_browsing_for_a_file(keep, tmp_path, monkeypatch):
    zone = keep(ui.FileDropZone(), (340, 92))
    picked = []
    zone.file_selected.connect(picked.append)
    idle = zone.grab().toImage()
    zone.enterEvent(None)
    assert zone.grab().toImage() != idle
    zone.leaveEvent(None)

    drop(zone, tmp_path)                 # a folder is not a file
    assert zone.current_file() is None and picked == []
    file = tmp_path / "report.pdf"
    file.write_bytes(b"x" * 2048)
    assert drop(zone, file).isAccepted()
    assert ui.Path(zone.current_file()) == file and len(picked) == 1
    zone._animate()
    assert zone.grab().toImage() != idle

    zone.clear_file()
    assert zone.current_file() is None
    monkeypatch.setattr(ui.QFileDialog, "getOpenFileName", lambda *a, **k: (str(file), ""))
    QTest.mouseClick(zone._canvas, LEFT)
    assert ui.Path(zone.current_file()) == file
    zone._drag_over = True
    zone.grab()
    zone.dragLeaveEvent(None)
    assert zone._drag_over is False
    file.unlink()
    zone.grab()                           # a file deleted meanwhile is still drawn


# ── first key, clipboard and dim ──

def test_setup_asks_for_a_key_before_it_finishes(keep):
    setup = keep(ui.SetupOverlay())
    done = []
    setup.done.connect(lambda key, os_name: done.append((key, os_name)))
    button(setup, "INITIALISE SYSTEMS").click()
    assert done == []
    setup._os_btns["mac"].click()
    setup._key_input.setText("  AQ.abc ")
    button(setup, "INITIALISE SYSTEMS").click()
    assert done == [("AQ.abc", "mac")]


def test_clipboard_panel_offers_actions_on_the_copied_text(keep):
    panel = keep(ui.ClipboardPanel())
    asked = []
    panel.action_requested.connect(asked.append)
    panel.show_clipboard("first line\n" + "x" * 100)
    assert panel.isVisible() and panel._preview.text().endswith("…\"")
    button(panel, "SUMMARISE").click()
    assert asked[0].startswith("Summarise this: first line") and not panel.isVisible()
    panel._clip_text = ""
    button(panel, "FIX").click()
    assert len(asked) == 1


def test_dim_closes_on_a_click(keep):
    dim, closed = keep(ui._Dim(), (50, 50)), []
    dim.closed.connect(lambda: closed.append(1))
    QTest.mouseClick(dim, LEFT)
    assert closed == [1]


# ── phone pairing card ──

FINGERPRINT = ":".join(["AB"] * 32)


def test_pairing_card_shows_code_address_and_certificate(keep):
    card = keep(ui.RemoteKeyOverlay("http://pc", "K7Q2ZD", "http://pc/a?k=1", "http://10.0.0.2:8765", 90,
                                    trust_url="http://pc/cert", fingerprint=FINGERPRINT))
    assert card._key_lbl.text() == "K7Q2ZD" and card._url_lbl.text() == "http://10.0.0.2:8765"
    assert card._timer_lbl.text().endswith(("01:30", "01:29"))
    pairing = card._qr_label.pixmap().toImage()
    assert pairing.pixelColor(8, 8) in (QColor("black"), QColor("white"))
    button(card, "STOP THE WARNING").click()
    assert "AB AB" in card._status_lbl.text() and card._qr_label.pixmap().toImage() != pairing
    button(card, "BACK TO PAIRING").click()
    assert "same Wi-Fi" in card._status_lbl.text()


def test_pairing_card_new_key_connected_and_expired(keep):
    card = keep(ui.RemoteKeyOverlay("http://pc", "OLD123"))
    closed = []
    card.closed.connect(lambda: closed.append(1))
    button(card, "NEW KEY").click()
    assert card._key_lbl.text() == "OLD123"          # nothing can make a key yet
    card.set_new_key_callback(lambda: ("http://pc", "NEW456", "http://pc/n", "http://m", "Use the hotspot.",
                                       "http://pc/cert", FINGERPRINT))
    button(card, "NEW KEY").click()
    assert (card._key_lbl.text(), card._url_lbl.text(), card._status_lbl.text()) == ("NEW456", "http://m", "Use the hotspot.")
    card.mark_connected()
    assert card._key_lbl.text() == "CONNECTED" and not card._ctimer.isActive()
    card._expiry = time.time() - 1
    card._tick()
    assert closed == [1]


def test_pairing_card_without_a_qr_library_still_shows_the_code(keep, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "qrcode", None)
    card = keep(ui.RemoteKeyOverlay("http://pc", "K7Q2ZD", "http://pc/a"))
    assert "Use the code below" in card._qr_label.text() and card._key_lbl.text() == "K7Q2ZD"
    card._update_qr("")
    assert card._qr_label.text() == "—"


# ── hand control ──

class FakeBridge:
    found = True

    def __init__(self):
        self.states, self.started = [], False

    def write_config(self, user):
        self.user = user
        return self.found

    def start_server(self):
        self.started = True

    def set_state(self, state):
        self.states.append(state)

    def server_url(self, page):
        return f"http://127.0.0.1:1/{page}"


class FakeView(QWidget):
    def __init__(self):
        super().__init__()
        self.url = None

    def page(self):
        return SimpleNamespace(loadFinished=SimpleNamespace(connect=lambda fn: None))

    def setUrl(self, url):
        self.url = url.toString()


@pytest.mark.parametrize("found", [True, False])
def test_hand_control_page(keep, monkeypatch, found):
    from core import hand_control_bridge
    ui.replace(monkeypatch, "QWebEngineView", FakeView)
    monkeypatch.setattr(hand_control_bridge, "HandControlBridge", type("B", (FakeBridge,), {"found": found}))
    page = keep(ui.HandControlOverlay("Asha"), (600, 400))
    if not found:
        assert "not found" in page._status.text() and page._view.url is None
        return
    assert page._bridge.user == "Asha" and page._bridge.started and page._view.url.endswith("/stage")
    page._on_load(True)
    assert "live" in page._status.text()
    page._on_load(False)
    assert "failed" in page._status.text()
    page.set_ring_state("speaking")
    closed = []
    page.closed.connect(lambda: closed.append(1))
    QTest.keyClick(page, Qt.Key.Key_A)
    assert closed == []
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert closed == [1] and page._bridge.states == ["idle", "listening", "speaking", "idle"]
