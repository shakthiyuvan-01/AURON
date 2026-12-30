"""The small panel that offers to translate, summarise, explain or fix text you just copied."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import QApplication, QGridLayout, QWidget

from core.ui.buttons import _IconButton
from core.ui.dialog import dialog_button, text_label
from core.ui.theme import C

_ACTIONS = {
    "Translate": "Translate this text to English:",
    "Summarise": "Summarise this:",
    "Explain": "Explain this:",
    "Fix": "Correct the grammar and spelling of this:",
}
_SENT_AT_MOST = 800         # characters of the copied text that go with a request
_READ_AT_MOST = 300         # characters that the one-line excerpt is made from
_STAYS_MS = 8000
_PADDING = 12
_MARGIN = 24                # gap to the edges of the screen


class ClipboardPanel(QWidget):
    """Sits in the corner of the screen, above other windows, and never takes the keyboard."""

    action_requested = pyqtSignal(str)

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setObjectName("ClipboardPanel")
        self.setStyleSheet(f"#ClipboardPanel {{ background: {C.PANEL2};"
                           f" border: 1px solid rgba({C.BLUE_RGB}, 0.5); }}")
        self._copied = ""
        self._excerpt = text_label("", 12, C.TEXT, centered=False)
        self._excerpt.setTextFormat(Qt.TextFormat.PlainText)
        dismiss = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=20, square=True)
        dismiss.setAccessibleName("Close")
        dismiss.clicked.connect(self.hide)

        grid = QGridLayout(self)
        grid.setContentsMargins(_PADDING, 10, _PADDING, _PADDING)
        grid.setSpacing(6)
        last = len(_ACTIONS) - 1
        grid.addWidget(text_label("You copied", 10, C.MUTED, centered=False), 0, 0, 1, last)
        grid.addWidget(dismiss, 0, last, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self._excerpt, 1, 0, 1, last + 1)
        self._buttons = {}
        for place, name in enumerate(_ACTIONS):
            self._buttons[name] = dialog_button(name, lambda n=name: self._ask(n), px=11,
                                                height=26)
            grid.addWidget(self._buttons[name], 2, place)
        self.setFixedWidth(350)

        self._leave = QTimer(self, singleShot=True, interval=_STAYS_MS)
        self._leave.timeout.connect(self.hide)

    def offer(self, text: str) -> None:
        """Show the panel for newly copied text."""
        self._copied = text
        self._excerpt.setText(QFontMetrics(self._excerpt.font()).elidedText(
            " ".join(text[:_READ_AT_MOST].split()), Qt.TextElideMode.ElideRight,
            self.width() - 2 * _PADDING))
        self.adjustSize()
        corner = QApplication.primaryScreen().availableGeometry().bottomRight()
        self.move(corner.x() - self.width() - _MARGIN, corner.y() - self.height() - _MARGIN)
        self.show()
        self._leave.start()

    def _ask(self, name: str) -> None:
        self.hide()
        self.action_requested.emit(f"{_ACTIONS[name]} {self._copied[:_SENT_AT_MOST]}")
