"""The dialogs, the drop area, the clipboard panel and the figures, off screen."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWebEngineWidgets")   # must be imported before the app starts

from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QKeyEvent, QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QWidget  # noqa: E402

from core.ui import file_drop, metrics, remote_overlay, setup_overlay  # noqa: E402
from core.ui.buttons import _IconButton  # noqa: E402
from core.ui.clipboard_panel import ClipboardPanel  # noqa: E402
from core.ui.remote_overlay import Pairing, RemoteKeyOverlay  # noqa: E402

PAIRING = Pairing("https://192.168.1.5:8080", "K7QX2M", "https://192.168.1.5:8080/auto-login?key=K7QX2M",
                  "https://192.168.1.5:8080", "Same Wi-Fi, please.", "http://192.168.1.5:8081/ca",
                  ":".join(["AB"] * 16 + ["CD"] * 16))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(app):
    page = QWidget()
    page.resize(1000, 700)
    page.show()
    yield page
    page.close()


def press(widget, key):
    widget.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


def click(widget, x, y=20, button=Qt.MouseButton.LeftButton):
    at = QPointF(x, y)
    widget.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, at, at, button, button,
                                       Qt.KeyboardModifier.NoModifier))


# ── the phone remote ────────────────────────────────────────────────────────

@pytest.fixture
def remote(page):
    dialog = RemoteKeyOverlay(PAIRING, lambda: None, page)
    dialog.open()
    dialog.shown = []
    dialog._qr.show_code = dialog.shown.append
    return dialog


def test_the_pairing_is_shown_in_the_middle(page, remote):
    assert remote._code.text() == "K7QX2M" and remote._address.text() == PAIRING.typed_url
    assert remote._note.text() == "Same Wi-Fi, please."
    assert abs(remote.geometry().center().x() - 500) <= 1 and not remote.grab().isNull()


def test_the_certificate_and_its_whole_fingerprint_can_be_shown(remote):
    remote._switch_trust()
    assert remote.shown[-1] == PAIRING.trust_url
    assert remote._note.text().split()[-32:] == PAIRING.fingerprint.split(":")
    remote._switch_trust()
    assert remote.shown[-1] == PAIRING.scan_url


def test_without_a_certificate_there_is_no_button_for_it(page):
    dialog = RemoteKeyOverlay(Pairing("http://x", "ABC123"), lambda: None, page)
    dialog.open()
    assert dialog._trust.isHidden() and "Wi-Fi" in dialog._note.text()


def test_a_new_key_replaces_the_old_one_and_a_failed_one_does_not(remote):
    remote._renew()
    assert remote._code.text() == "K7QX2M"
    remote._new_pairing = lambda: ("https://b", "NEWKEY", "https://b/auto")
    remote._renew()
    assert remote._code.text() == "NEWKEY" and remote.shown[-1] == "https://b/auto"


def test_the_dialog_closes_once_when_the_key_runs_out(remote, monkeypatch):
    closed = []
    remote.closed.connect(lambda: closed.append(1))
    later = time.monotonic() + 601
    monkeypatch.setattr(remote_overlay.time, "monotonic", lambda: later)
    remote._count_down()
    remote.dismiss()
    assert closed == [1] and remote.isHidden()


def test_a_connected_phone_stops_the_countdown(remote):
    remote.mark_connected()
    assert remote._code.text() == "CONNECTED" and not remote._countdown.isActive()


def test_escape_closes_the_remote(remote):
    press(remote, Qt.Key.Key_Escape)
    assert remote.isHidden()


def test_a_qr_code_that_cannot_be_made_says_so(app, monkeypatch):
    monkeypatch.setattr(remote_overlay, "qr_modules", lambda _text: None)
    view = remote_overlay.QrView()
    view.show_code("https://x")
    assert "Type the code" in view._message and not view.grab().isNull()


def test_the_painted_qr_code_can_be_read(app):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    pytest.importorskip("qrcode")
    view = remote_overlay.QrView(240)
    view.show_code(PAIRING.scan_url)
    image = view.grab().toImage().convertToFormat(view.grab().toImage().Format.Format_RGB888)
    bits = image.bits()
    bits.setsize(image.sizeInBytes())
    pixels = np.frombuffer(bytes(bits), np.uint8).reshape(image.height(), image.bytesPerLine())
    pixels = pixels[:, :image.width() * 3].reshape(image.height(), image.width(), 3).copy()
    assert cv2.QRCodeDetector().detectAndDecode(pixels)[0] == PAIRING.scan_url


# ── the missing key ─────────────────────────────────────────────────────────

def test_setup_needs_a_key_and_trims_it(page, monkeypatch):
    monkeypatch.setattr(setup_overlay, "_OS", "Darwin")
    dialog, got = setup_overlay.SetupOverlay(page), []
    dialog.done.connect(lambda *answer: got.append(answer))
    dialog.open()
    dialog._save()
    assert not got and dialog._problem.text()
    press(dialog, Qt.Key.Key_Escape)
    assert not dialog.isHidden()
    dialog._key.setText("  AIza-1 ")
    dialog._start.click()
    assert got == [("AIza-1", "mac")]


# ── dropping a file ─────────────────────────────────────────────────────────

@pytest.fixture
def zone(app):
    zone = file_drop.FileDropZone()
    zone.resize(340, 92)
    zone.got = []
    zone.file_selected.connect(zone.got.append)
    return zone


def drop(zone, *paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) if not str(p).startswith("http") else QUrl(p)
                  for p in paths])
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    enter = QDragEnterEvent(QPointF(5, 5).toPoint(), Qt.DropAction.CopyAction, mime, left, none)
    enter.ignore()
    zone.dragEnterEvent(enter)
    zone.grab()
    zone.dropEvent(QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, left, none))
    return enter.isAccepted()


def test_a_dropped_file_is_taken_and_folders_and_links_are_not(zone, tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("hello")
    assert not drop(zone, tmp_path, "https://example.com/a.txt") and not zone.got
    assert drop(zone, tmp_path, note)
    assert zone.got == [str(note)] == [zone.current_file()] and zone._size == "5 B"
    assert not zone._march.isActive() and not zone.grab().isNull()


def test_the_cross_lets_go_and_the_rest_opens_the_dialog(zone, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a: asked.append(a) or (str(tmp_path / "gone.pdf"), ""))
    click(zone, 330)                          # nothing to let go of yet, so this browses
    assert zone.current_file().endswith("gone.pdf") and zone._size == "--"
    click(zone, 330)
    assert zone.current_file() is None and len(asked) == 1
    click(zone, 20, button=Qt.MouseButton.RightButton)
    assert len(asked) == 1


def test_the_file_dialog_offers_every_kind():
    offered = file_drop._dialog_filter()
    assert offered.startswith("All files (*)")
    assert "Spreadsheets (*.ods *.xls *.xlsx)" in offered and "*.webm" in offered


# ── copied text ─────────────────────────────────────────────────────────────

def test_copied_text_is_offered_and_sent_with_the_request(app):
    panel, asked = ClipboardPanel(), []
    panel.action_requested.connect(asked.append)
    text = "line one\n{braces} " + "x" * 1000
    panel.offer(text)
    assert panel.isVisible() and "\n" not in panel._excerpt.text()
    assert panel._excerpt.sizeHint().width() <= 326 and panel._excerpt.text().endswith("…")
    panel._buttons["Summarise"].click()
    assert panel.isHidden() and asked == ["Summarise this: " + text[:800]]


# ── hovering and figures ────────────────────────────────────────────────────

def test_a_button_lights_up_and_goes_dark_again(app):
    button = _IconButton("Mute", "mic")
    for target in (1.0, 0.0):
        button._fade_to(target)
        end = time.monotonic() + 3
        while button._hover_amt != target and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        assert button._hover_amt == target


def test_figures_a_computer_cannot_give_are_unknown(monkeypatch):
    from actions import system_monitor
    monkeypatch.setattr(system_monitor, "gpu_percent", lambda: None)
    monkeypatch.setattr(metrics.psutil, "sensors_battery", lambda: None, raising=False)
    monkeypatch.setattr(metrics.psutil, "cpu_percent", lambda: 1 / 0)
    now = metrics.measure()
    assert (now.gpu, now.battery, now.cpu) == (metrics.UNKNOWN, metrics.UNKNOWN, 0.0)
    assert 0 < now.disk <= 100


def test_the_sampler_measures_in_the_background(monkeypatch):
    monkeypatch.setattr(metrics, "measure", lambda: metrics.Readings(cpu=42.0))
    sampler = metrics.Sampler(seconds_between=0.01)
    sampler.latest()
    end = time.monotonic() + 3
    while sampler.latest().cpu != 42.0 and time.monotonic() < end:
        time.sleep(0.005)
    sampler.stop()
    assert sampler.latest().cpu == 42.0
