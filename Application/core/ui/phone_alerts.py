"""Connects a phone for notifications: the QR code, the private name and a test. In Settings and in the welcome setup."""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from core import phone_notify
from core.ui.dialog import dialog_button, text_label
from core.ui.drawing import _font
from core.ui.fields import _INPUT_QSS
from core.ui.remote_overlay import QrView
from core.ui.theme import C

_LINK = f'style="color:{C.PRI}; text-decoration:none"'
_STEPS = (
    "<b>1.</b> Install the free <b>ntfy</b> app on your phone: "
    f'<a {_LINK} href="{phone_notify.ANDROID_APP}">Android</a> or '
    f'<a {_LINK} href="{phone_notify.IPHONE_APP}">iPhone</a>.',
    "<b>2.</b> Scan this code with your phone's camera and follow the page it opens.",
    "<b>3.</b> Press <b>SEND A TEST</b>. This also turns notifications on.",
)


class PhoneAlerts(QWidget):
    """Notifications are on once a test was sent, so AURON never promises one to a phone nobody connected."""

    changed = pyqtSignal()                   # turned on or off
    _tested = pyqtSignal(str, str)           # (name, problem) from the sending thread

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        saved = phone_notify.topic()
        self._qr = QrView(172)
        self._name = QLineEdit(saved or phone_notify.new_topic())
        self._name.setFont(_font(12))
        self._name.setFixedHeight(34)
        self._name.setStyleSheet(_INPUT_QSS)
        self._name.setAccessibleName("Private ntfy name")
        self._name.textChanged.connect(self._show_code)
        self._test = dialog_button("SEND A TEST", self._send_test, accent=True, px=10, height=34)
        self._off = dialog_button("TURN OFF", self._turn_off, px=10, height=34)
        self._note = text_label("", 11, C.MUTED, wrap=True, centered=False)

        steps = QVBoxLayout()
        steps.setSpacing(10)
        for step in _STEPS:
            label = text_label(step, 12, C.TEXT_MED, wrap=True, centered=False)
            label.setOpenExternalLinks(True)
            steps.addWidget(label)
        steps.addStretch(1)
        top = QHBoxLayout()
        top.setSpacing(18)
        top.addWidget(self._qr, 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(steps, 1)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._name, 1)
        buttons.addWidget(self._test)
        buttons.addWidget(self._off)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        column.addLayout(top)
        column.addWidget(text_label("Your private name. No camera? Type it in ntfy under + instead of scanning.",
                                    11, C.MUTED, wrap=True, centered=False))
        column.addLayout(buttons)
        column.addWidget(self._note)

        self._tested.connect(self._on_tested)
        self._show_code()
        self._show_state()

    @property
    def is_on(self) -> bool:
        return bool(phone_notify.topic())

    def _show_state(self) -> None:
        self._off.setVisible(self.is_on)
        self._say("Notifications are on." if self.is_on else "Notifications are off.", C.GREEN if self.is_on else C.MUTED)

    def _say(self, text: str, color: str) -> None:
        self._note.setText(text)
        self._note.setStyleSheet(f"background: transparent; color: {color};")

    def _show_code(self, *_) -> None:
        try:
            self._qr.show_code(phone_notify.phone_link(phone_notify.clean_topic(self._name.text())))
        except ValueError:
            self._qr.show_message("Finish the name\nto see its code.")

    def _send_test(self) -> None:
        try:
            name = phone_notify.clean_topic(self._name.text())
        except ValueError as error:
            self._say(str(error), C.ERROR)
            return
        self._test.setEnabled(False)
        self._say("Sending…", C.MUTED)

        def work() -> None:
            problem = phone_notify.push("AURON is connected", "You'll get a notification here when you say "
                                        "\"notify me when it's done\".", name)
            try:
                self._tested.emit(name, problem)
            except RuntimeError:             # closed meanwhile
                pass
        threading.Thread(target=work, daemon=True, name="AURON-PhoneTest").start()

    def _on_tested(self, name: str, problem: str) -> None:
        self._test.setEnabled(True)
        if not problem:
            problem = self._save(name)
        if problem:
            self._say(problem, C.ERROR)
            return
        self._show_state()
        self._say("Sent, and notifications are on. Nothing on your phone? Check that ntfy lists exactly this name "
                  "and may show notifications, then test again.", C.GREEN)
        self.changed.emit()

    def _turn_off(self) -> None:
        problem = self._save("")
        if problem:
            self._say(problem, C.ERROR)
            return
        self._show_state()
        self.changed.emit()

    @staticmethod
    def _save(name: str) -> str:
        from core.settings_store import save_phone_topic
        try:
            save_phone_topic(name)
        except OSError as error:
            return f"Could not save it: {error}"
        return ""
