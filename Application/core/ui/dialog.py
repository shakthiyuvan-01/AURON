"""What the glass dialogs over the window share: their frame, labels, buttons and place."""
from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QWidget

from core.ui.drawing import _add_glass_shadow, _font
from core.ui.theme import C


def center_over(dialog: QWidget, size: QSize) -> None:
    """Put a dialog in the middle of the widget it covers."""
    place = QRect(0, 0, size.width(), size.height())
    place.moveCenter(dialog.parentWidget().rect().center())
    dialog.setGeometry(place)


class GlassDialog(QWidget):
    """A dark, rounded dialog. Escape closes it, and ``closed`` is sent once when it goes."""

    closed = pyqtSignal()
    SIZE = QSize(400, 400)
    BACKGROUND = "rgba(10, 11, 13, 240)"

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._dismissed = False
        # The rule names this one widget, so that nothing inside it gets the frame too.
        self.setObjectName(type(self).__name__)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"#{self.objectName()} {{ background: {self.BACKGROUND}; border-radius: 22px;"
            " border: 1px solid rgba(255, 255, 255, 0.08); }")
        _add_glass_shadow(self, blur=40, alpha=160)

    def open(self) -> None:
        self.recenter()
        self.show()
        self.raise_()

    def recenter(self) -> None:
        center_over(self, self.SIZE)

    def dismiss(self) -> None:
        if self._dismissed:
            return
        self._dismissed = True
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)


def text_label(text: str, px: int, color: str, *, bold: bool = False, wrap: bool = False,
               centered: bool = True) -> QLabel:
    label = QLabel(text)
    label.setFont(_font(px, QFont.Weight.Bold if bold else QFont.Weight.Normal))
    label.setStyleSheet(f"background: transparent; color: {color};")
    label.setWordWrap(wrap)
    if centered:
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def divider(alpha: float = 0.06) -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"border: none; background: rgba(255, 255, 255, {alpha});")
    return line


def dialog_button(text: str, on_click, *, accent: bool = False, px: int = 9,
                  height: int = 30) -> QPushButton:
    """A button for a dialog. The accent one is the action the dialog is there for."""
    button = QPushButton(text)
    button.setFixedHeight(height)
    button.setFont(_font(px, QFont.Weight.DemiBold))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    color, fill, edge = (
        (C.BLUE, f"rgba({C.BLUE_RGB}, 0.07)", f"rgba({C.BLUE_RGB}, 0.18)") if accent
        else (C.TEXT_MED, "transparent", "rgba(255, 255, 255, 0.08)"))
    button.setStyleSheet(
        f"QPushButton {{ color: {color}; background: {fill}; border: 1px solid {edge};"
        " border-radius: 10px; padding: 0 8px; }"
        f"QPushButton:hover {{ color: {C.TEXT}; border-color: rgba({C.BLUE_RGB}, 0.4); }}")
    button.clicked.connect(lambda: on_click())
    return button
