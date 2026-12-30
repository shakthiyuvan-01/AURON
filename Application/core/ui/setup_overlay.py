"""Asks for the Gemini key when there is none."""
from __future__ import annotations

from PyQt6.QtCore import QSize, pyqtSignal
from PyQt6.QtWidgets import QVBoxLayout

from core.ui.dialog import GlassDialog, dialog_button, text_label
from core.ui.fields import _SecretEdit
from core.ui.paths import _OS, _OS_LABEL
from core.ui.theme import C

# The names core/config keeps for each system.
_SYSTEM_NAMES = {"Windows": "windows", "Darwin": "mac"}


class SetupOverlay(GlassDialog):
    """Sends ``done`` with the key and this computer's system. AURON needs a key, so it stays."""

    done = pyqtSignal(str, str)
    SIZE = QSize(460, 300)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._key = _SecretEdit(placeholder="Paste your key here")
        self._key.setAccessibleName("Gemini API key")
        self._key.returnPressed.connect(self._save)
        self._key.textEdited.connect(lambda _text: self._problem.setText(""))
        self._problem = text_label("", 11, C.ERROR, centered=False)
        self._start = dialog_button("Save and start AURON", self._save, accent=True,
                                    px=12, height=38)

        column = QVBoxLayout(self)
        column.setContentsMargins(32, 26, 32, 26)
        column.setSpacing(8)
        column.addWidget(text_label("One key and AURON is ready", 18, C.TEXT, bold=True))
        column.addWidget(text_label(
            "AURON talks through Google Gemini. A key is free at aistudio.google.com, "
            "and is kept on this computer.", 11, C.SECONDARY, wrap=True))
        column.addStretch()
        column.addWidget(text_label("Gemini API key", 11, C.MUTED, centered=False))
        column.addWidget(self._key)
        column.addWidget(self._problem)
        column.addWidget(self._start)
        column.addWidget(text_label(f"Running on {_OS_LABEL}", 10, C.TEXT_DIM))

    def open(self) -> None:
        super().open()
        self._key.setFocus()

    def keyPressEvent(self, event) -> None:
        event.accept()            # Escape must not leave AURON without a key

    def _save(self) -> None:
        key = self._key.text().strip()
        if key:
            self.done.emit(key, _SYSTEM_NAMES.get(_OS, "linux"))
        else:
            self._problem.setText("Paste a key first.")
            self._key.setFocus()
