"""The Smart Home panel: your devices by room, one device's details, and adding devices.

Everything that may reach a device or the network runs on a background thread, so
a slow or unplugged device never freezes AURON's window.
"""
from __future__ import annotations

import threading
from typing import Any, Callable, NamedTuple

from PyQt6.QtCore import QDateTime, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from core.ui import C, icon_pm
from smart_home import SmartHomeService

_STYLE = f"""
QWidget {{ background: transparent; color: {C.TEXT}; font-size: 13px; }}
QLabel[role="title"] {{ font-size: 24px; font-weight: 800; }}
QLabel[role="heading"] {{ color: {C.MUTED}; font-size: 11px; font-weight: 700; }}
QLabel[role="quiet"] {{ color: {C.SECONDARY}; }}
QLabel[role="error"] {{ color: {C.ERROR}; }}
QFrame[role="card"] {{ background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 14px; }}
QFrame[role="card"][chosen="true"] {{ border-color: {C.BLUE}; }}
QPushButton {{ background: {C.PANEL}; border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 9px; padding: 7px 14px; }}
QPushButton:hover, QPushButton:focus {{ border-color: {C.BLUE}; }}
QPushButton:checked {{ color: {C.GREEN}; border-color: {C.GREEN}; }}
QPushButton:disabled {{ color: {C.TEXT_DIM}; }}
QPushButton[role="main"] {{ background: rgba({C.BLUE_RGB}, 0.18); border-color: {C.BLUE}; }}
QLineEdit, QComboBox {{ background: {C.PANEL}; border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 8px; padding: 7px 10px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {C.BLUE}; }}
QComboBox QAbstractItemView {{ background: {C.PANEL}; }}
QScrollArea {{ border: none; }}
QSlider::groove:horizontal {{ background: rgba(255, 255, 255, 0.14); height: 4px; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {C.BLUE}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {C.TEXT}; width: 14px; margin: -5px 0; border-radius: 7px; }}
"""

_ICONS = {"fan": "fan", "light": "lightbulb", "ac": "snowflake", "tv": "tv",
          "plug": "plug", "switch": "plug", "sensor": "radio"}


class _Dial(NamedTuple):
    """The one adjustable thing a kind of device has, besides on and off."""
    trait: str
    label: str
    low: int
    high: int
    unit: str = ""


_DIALS = {
    "fan": _Dial("speed", "Speed", 1, 6),
    "light": _Dial("brightness", "Brightness", 1, 100, "%"),
    "tv": _Dial("volume", "Volume", 0, 100),
    "ac": _Dial("temperature", "Temperature", 16, 30, " °C"),
}

_FACTS = (("model", "Model"), ("ip", "IP address"), ("mac", "MAC address"), ("battery", "Battery"))


# -- small helpers ---------------------------------------------------------

def _text(words: Any, role: str = "") -> QLabel:
    label = QLabel(str(words))
    label.setTextFormat(Qt.TextFormat.PlainText)   # device names come from outside
    label.setWordWrap(True)
    label.setProperty("role", role)
    return label


def _button(words: str, action: Callable, role: str = "") -> QPushButton:
    button = QPushButton(words)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setProperty("role", role)
    button.clicked.connect(lambda _checked=False: action())
    return button


def _scrolling() -> tuple[QScrollArea, QVBoxLayout]:
    area, inside = QScrollArea(), QWidget()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    column = QVBoxLayout(inside)
    column.setContentsMargins(0, 0, 8, 0)
    column.setAlignment(Qt.AlignmentFlag.AlignTop)
    area.setWidget(inside)
    return area, column


def _empty(layout) -> None:
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget:
            widget.hide()
            widget.deleteLater()


def _dial_value(device: dict[str, Any]) -> tuple[_Dial, int] | None:
    """The device's dial and where it stands; None if the device never reported that trait."""
    dial = _DIALS.get(device["device_type"])
    try:
        return (dial, int(device["traits"][dial.trait])) if dial else None
    except (KeyError, TypeError, ValueError):
        return None


def _summary(device: dict[str, Any]) -> str:
    if not device["is_on"]:
        return "Off"
    found = _dial_value(device)
    return f"On, {found[0].label.lower()} {found[1]}{found[0].unit}" if found else "On"


class _Background(QObject):
    """Runs work on a thread and hands the outcome back on the window's thread."""
    _ready = pyqtSignal(object, object, object)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._ready.connect(lambda then, result, error: then(result, error))

    def run(self, work: Callable[[], Any], then: Callable[[Any, Exception | None], None]) -> None:
        def go():
            result = error = None
            try:
                result = work()
            except Exception as e:
                error = e
            try:
                self._ready.emit(then, result, error)
            except RuntimeError:
                pass    # the panel was closed meanwhile
        threading.Thread(target=go, daemon=True, name="smart-home-panel").start()


# -- pieces of the panel ---------------------------------------------------

class _DeviceRow(QFrame):
    chosen = pyqtSignal(str)
    switched = pyqtSignal(str, bool)

    def __init__(self, device: dict[str, Any], is_chosen: bool):
        super().__init__()
        self._id = device["id"]
        self.setProperty("role", "card")
        self.setProperty("chosen", is_chosen)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        icon = QLabel()
        icon.setPixmap(icon_pm(_ICONS.get(device["device_type"], "settings"),
                               C.GREEN if device["is_on"] else C.MUTED, 20))
        about = QVBoxLayout()
        about.setSpacing(1)
        about.addWidget(_text(device["name"]))
        about.addWidget(_text(_summary(device), "quiet"))
        self.power = QPushButton("On" if device["is_on"] else "Off")
        self.power.setCheckable(True)
        self.power.setChecked(device["is_on"])
        self.power.setFixedWidth(60)
        self.power.setAccessibleName(f"Power for {device['name']}")
        self.power.clicked.connect(lambda on: self.switched.emit(self._id, on))
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 12, 10)
        row.setSpacing(12)
        row.addWidget(icon)
        row.addLayout(about, 1)
        row.addWidget(self.power)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.chosen.emit(self._id)


class _Details(QFrame):
    """Everything about the chosen device. Built anew for each one."""
    adjusted = pyqtSignal(str, str, int)      # device id, trait, value
    renamed = pyqtSignal(str, str)
    restart = pyqtSignal(str)
    forget = pyqtSignal(str)
    closed = pyqtSignal()

    def __init__(self, device: dict[str, Any]):
        super().__init__()
        self._id = device["id"]
        self.setProperty("role", "card")
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 14, 16, 14)
        column.setSpacing(10)

        self.name = QLineEdit(device["name"])
        self.name.setAccessibleName("Device name")
        self.name.setToolTip("Type a new name and press Enter")
        self.name.returnPressed.connect(lambda: self.renamed.emit(self._id, self.name.text()))
        column.addWidget(_text("DEVICE", "heading"))
        column.addWidget(self.name)
        column.addWidget(_text(f"{device['manufacturer']} · {device['room']}\n{_summary(device)}", "quiet"))

        self.slider = None
        found = _dial_value(device)
        if found:
            self._add_dial(column, *found)
        for trait, label in _FACTS:
            if device["traits"].get(trait) not in (None, ""):
                column.addWidget(_text(f"{label}: {device['traits'][trait]}", "quiet"))
        column.addStretch(1)

        column.addWidget(_button("Restart", lambda: self.restart.emit(self._id)))
        self.forget_button = _button("Forget", self._forget_pressed)
        column.addWidget(self.forget_button)
        column.addWidget(_button("Back to activity", self.closed.emit))

    def _add_dial(self, column, dial: _Dial, value: int):
        caption = _text("")
        slider = self.slider = QSlider(Qt.Orientation.Horizontal)
        slider.setAccessibleName(dial.label)
        slider.setRange(dial.low, dial.high)
        slider.setValue(value)
        wait = QTimer(self)        # send where the slider stops, not every step on the way
        wait.setSingleShot(True)
        wait.setInterval(350)
        wait.timeout.connect(lambda: self.adjusted.emit(self._id, dial.trait, slider.value()))

        def moved(now: int):
            caption.setText(f"{dial.label}: {now}{dial.unit}")
        moved(slider.value())
        slider.valueChanged.connect(moved)
        slider.valueChanged.connect(lambda _now: wait.start())
        column.addWidget(caption)
        column.addWidget(slider)

    def _forget_pressed(self):
        if self.forget_button.text() == "Forget":
            self.forget_button.setText("Press again to forget it")
        else:
            self.forget.emit(self._id)


class _AddDevices(QWidget):
    """One form: pick the brand, sign in, look for devices, tick the ones to add."""
    finished = pyqtSignal()

    def __init__(self, service: SmartHomeService, background: _Background):
        super().__init__()
        self._service, self._background = service, background
        self._inputs: dict[str, QLineEdit] = {}
        self._login: dict[str, str] = {}
        self._ticks: dict[str, QCheckBox] = {}

        self.brand = QComboBox()
        self.brand.setAccessibleName("Brand")
        for platform in sorted(service.list_platforms(), key=lambda p: not p.available):
            note = "" if platform.available else "  (sample only, controls nothing real)"
            self.brand.addItem(platform.name + note, platform.key)
        self.label = QLineEdit()
        self.label.setPlaceholderText("Optional, for example Home")
        self._form = QFormLayout()
        self._form.setVerticalSpacing(10)
        self._note = _text("", "quiet")
        self.find = _button("Find devices", self._find, "main")
        self.add = _button("Add", self._add, "main")
        self.cancel = _button("Cancel", self.finished.emit)
        area, self._found = _scrolling()

        buttons = QHBoxLayout()
        buttons.addWidget(self.find)
        buttons.addWidget(self.add)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        column.addWidget(_text("Add devices", "title"))
        column.addWidget(_text("Logins are encrypted and stay on this computer.", "quiet"))
        column.addWidget(self.brand)
        column.addLayout(self._form)
        column.addWidget(self._note)
        column.addWidget(area, 1)
        column.addLayout(buttons)
        self.brand.currentIndexChanged.connect(lambda _i: self.start())

    def start(self):
        """An empty form for the brand that is picked."""
        while self._form.rowCount():
            if self._form.itemAt(0, QFormLayout.ItemRole.FieldRole).widget() is self.label:
                self._form.takeRow(0).labelItem.widget().deleteLater()   # reused below
            else:
                self._form.removeRow(0)
        self._inputs.clear()
        for field in self._service.login_fields(self.brand.currentData()):
            box = self._inputs[field.key] = QLineEdit()
            box.setPlaceholderText(field.hint)
            if field.secret:
                box.setEchoMode(QLineEdit.EchoMode.Password)
            self._form.addRow(field.label, box)
        self.label.clear()
        self._form.addRow("Name for this account", self.label)
        self._show_found([])
        self._say("")

    def _say(self, words: str, error: bool = False):
        self._note.setText(words)
        self._note.setProperty("role", "error" if error else "quiet")
        self._note.style().unpolish(self._note)
        self._note.style().polish(self._note)

    def _busy(self, busy: bool):
        for widget in (self.brand, self.find, self.add):
            widget.setEnabled(not busy)

    def _show_found(self, devices: list[dict[str, Any]]):
        _empty(self._found)
        self._ticks = {}
        for device in devices:
            tick = self._ticks[str(device["external_id"])] = QCheckBox(
                f"{device['name']}  ({device['room']})".replace("&", "&&"))
            tick.setChecked(True)
            self._found.addWidget(tick)
        self.add.setVisible(bool(devices))

    def _find(self):
        brand = self.brand.currentData()
        self._login = {key: box.text() for key, box in self._inputs.items()}
        login = dict(self._login)
        self._show_found([])
        self._busy(True)
        self._say("Looking for devices...")
        self._background.run(lambda: self._service.preview_discovery(brand, login), self._found_devices)

    def _found_devices(self, result, error):
        self._busy(False)
        if error:
            return self._say(str(error), error=True)
        self._show_found(result["devices"])
        self._say("Untick anything you don't want, then press Add." if result["devices"] else "No devices found.")

    def _add(self):
        chosen = [key for key, tick in self._ticks.items() if tick.isChecked()]
        if not chosen:
            return self._say("Tick at least one device.", error=True)
        brand, label, login = self.brand.currentData(), self.label.text().strip(), dict(self._login)
        self._busy(True)
        self._say("Adding...")
        self._background.run(lambda: self._service.connect_devices(brand, label, login, chosen), self._added)

    def _added(self, devices, error):
        self._busy(False)
        if error or not devices:
            return self._say(str(error or "Those devices stopped answering. Try again."), error=True)
        self.finished.emit()


class SmartHomePage(QWidget):
    def __init__(self, parent=None, service: SmartHomeService | None = None):
        super().__init__(parent)
        self._service = service or SmartHomeService()
        self._background = _Background(self)
        self._chosen: str | None = None
        self.rows: dict[str, _DeviceRow] = {}
        self.details: _Details | None = None
        self.setStyleSheet(_STYLE)

        self._views = QStackedWidget()
        self.adding = _AddDevices(self._service, self._background)
        self.adding.finished.connect(self._show_home)
        self._views.addWidget(self._build_home())
        self._views.addWidget(self.adding)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.addWidget(self._views)
        self.refresh()

    def _build_home(self) -> QWidget:
        home = QWidget()
        top = QHBoxLayout()
        self.status = _text("", "quiet")
        heading = QVBoxLayout()
        heading.addWidget(_text("Smart Home", "title"))
        heading.addWidget(self.status)
        top.addLayout(heading, 1)
        self.add_button = _button("Add devices", self._show_adding, "main")
        top.addWidget(self.add_button, alignment=Qt.AlignmentFlag.AlignTop)

        devices, self._device_column = _scrolling()
        side, self._side_column = _scrolling()
        self._side_column.setAlignment(Qt.AlignmentFlag(0))
        side.setFixedWidth(300)
        body = QHBoxLayout()
        body.setSpacing(18)
        body.addWidget(devices, 1)
        body.addWidget(side)

        column = QVBoxLayout(home)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(16)
        column.addLayout(top)
        column.addLayout(body, 1)
        return home

    # -- showing -----------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def _show_adding(self):
        self.adding.start()
        self._views.setCurrentWidget(self.adding)

    def _show_home(self):
        self._views.setCurrentIndex(0)
        self.refresh()

    def _say(self, words: str, error: bool = False):
        self.status.setText(words)
        self.status.setProperty("role", "error" if error else "quiet")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def refresh(self):
        devices = sorted(self._service.list_devices(), key=lambda d: (d["room"].lower(), d["name"].lower()))
        on = sum(d["is_on"] for d in devices)
        self._say(f"{len(devices)} device{'s' * (len(devices) != 1)}, {on} on" if devices else "No devices yet")

        _empty(self._device_column)
        self.rows, room = {}, None
        for device in devices:
            if device["room"] != room:
                room = device["room"]
                self._device_column.addWidget(_text(room.upper(), "heading"))
            row = self.rows[device["id"]] = _DeviceRow(device, device["id"] == self._chosen)
            row.chosen.connect(self._choose)
            row.switched.connect(lambda key, on: self._change(key, "power", {"is_on": on}))
            self._device_column.addWidget(row)
        if not devices:
            self._device_column.addWidget(_text("Add a device to control it here or by voice, for example "
                                                "\"turn off the bedroom fan\".", "quiet"))
        self._show_side(next((d for d in devices if d["id"] == self._chosen), None))

    def _show_side(self, device: dict[str, Any] | None):
        _empty(self._side_column)
        self.details = None
        if device:
            panel = self.details = _Details(device)
            panel.adjusted.connect(lambda key, trait, value: self._change(key, trait, {trait: value}))
            panel.renamed.connect(self._rename)
            panel.restart.connect(lambda key: self._do(lambda: self._service.restart_device(key)))
            panel.forget.connect(self._forget)
            panel.closed.connect(lambda: self._choose(None))
            self._side_column.addWidget(panel)
            return
        self._side_column.addWidget(_text("RECENT ACTIVITY", "heading"))
        entries = self._service.recent_activity(30)
        for entry in entries:
            when = QDateTime.fromMSecsSinceEpoch(entry["created_at"]).toString("d MMM, h:mm AP")
            self._side_column.addWidget(_text(f"{entry['title']} · {when}\n{entry['detail']}", "quiet"))
        if not entries:
            self._side_column.addWidget(_text("Nothing yet.", "quiet"))
        self._side_column.addStretch(1)

    # -- doing -------------------------------------------------------------

    def _choose(self, device_id: str | None):
        self._chosen = device_id
        self.refresh()

    def _do(self, work: Callable[[], Any], device_id: str | None = None):
        """Do something slow, then show how things are now, or what went wrong."""
        if device_id in self.rows:
            self.rows[device_id].power.setEnabled(False)

        def done(_result, error):
            self.refresh()
            if error:
                self._say(str(error), error=True)
        self._background.run(work, done)

    def _change(self, device_id: str, kind: str, payload: dict[str, Any]):
        self._do(lambda: self._service.execute_device_action(device_id, kind, payload), device_id)

    def _rename(self, device_id: str, name: str):
        self._service.rename_device(device_id, name)
        self.refresh()

    def _forget(self, device_id: str):
        self._service.forget_device(device_id)
        self._choose(None)
