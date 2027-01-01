"""The form for the user's Sandbase key, and the dialog that shows it first after an update."""
from __future__ import annotations

import threading

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core import third_api
from core.ui.dialog import GlassDialog, dialog_button, text_label
from core.ui.fields import _SecretEdit
from core.ui.theme import C


class ThirdApiForm(QWidget):
    """A key field with CONNECT. The key is tried first and kept only when it works."""

    connected = pyqtSignal()
    _answered = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy, self._tried = False, ""
        self._key = _SecretEdit(placeholder="sb-…")
        self._key.setAccessibleName("Sandbase API key")
        self._key.returnPressed.connect(self.connect_key)
        self._button = dialog_button("CONNECT", self.connect_key, accent=True, px=10, height=34)
        self._button.setFixedWidth(110)
        self._note = text_label("", 11, C.MUTED, wrap=True, centered=False)
        link = QLabel(f'<a style="color:{C.PRI}; text-decoration:none" href="{third_api.KEY_URL}">'
                      "Get a free key at Sandbase ↗</a>")
        link.setOpenExternalLinks(True)
        link.setStyleSheet("background: transparent;")
        link.setFont(self._note.font())

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._key, 1)
        row.addWidget(self._button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(link, alignment=Qt.AlignmentFlag.AlignLeft)
        column.addLayout(row)
        column.addWidget(self._note)
        self._answered.connect(self._show_answer)
        if third_api.has_key():
            self._say("✓ Connected. Paste a new key to replace it.", C.GREEN)

    def has_untried_key(self) -> bool:
        key = self._key.text().strip()
        return bool(key) and key != self._tried

    def connect_key(self) -> None:
        if self._busy:
            return
        self._busy, self._tried = True, self._key.text().strip()
        self._button.setEnabled(False)
        self._say("Connecting…", C.TEXT_MED)
        key = self._tried

        def work():
            try:
                answer = third_api.connect(key)
            except Exception as error:             # the key could not be saved
                answer = False, f"The key could not be saved: {type(error).__name__}"
            try:
                self._answered.emit(*answer)
            except RuntimeError:
                pass                               # closed meanwhile
        threading.Thread(target=work, daemon=True, name="AURON-ThirdAPI").start()

    def _show_answer(self, ok: bool, text: str) -> None:
        self._busy = False
        self._button.setEnabled(True)
        self._say(("✓ " if ok else "") + text, C.GREEN if ok else C.WARN)
        if ok:
            self.connected.emit()

    def _say(self, text: str, color: str) -> None:
        self._note.setText(text)
        self._note.setStyleSheet(f"color: {color}; background: transparent;")


class ThirdApiOverlay(GlassDialog):
    """Shown at start to people who set AURON up before it had a third API."""

    SIZE = QSize(480, 330)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._form = ThirdApiForm()
        self._form.connected.connect(self._finish)
        self._never = dialog_button("DON'T ASK AGAIN", self._decline, px=10, height=34)
        self._later = dialog_button("LATER", self.dismiss, px=10, height=34)

        column = QVBoxLayout(self)
        column.setContentsMargins(32, 26, 32, 24)
        column.setSpacing(12)
        column.addWidget(text_label("New: a third API for AURON", 18, C.TEXT, bold=True))
        column.addWidget(text_label(
            "Sandbase answers when Gemini and your other keys are busy. It takes the place of "
            "Ollama, which AURON no longer uses. Sign in there, create a free key and paste it "
            "here. What you ask it goes over the internet.", 11, C.SECONDARY, wrap=True))
        column.addWidget(self._form)
        column.addStretch()
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._never)
        buttons.addStretch()
        buttons.addWidget(self._later)
        column.addLayout(buttons)

    def open(self) -> None:
        super().open()
        self._form._key.setFocus()

    def _finish(self) -> None:
        self._never.hide()
        self._later.setText("DONE")

    def _decline(self) -> None:
        third_api.stop_asking()
        self.dismiss()
