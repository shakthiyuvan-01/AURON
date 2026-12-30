"""The soft light on a widget while the pointer is over it."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QVariantAnimation

_FADE_MS = 180


class HoverFade:
    """Put before the Qt class. ``_hover_amt`` moves between 0.0 and 1.0 and paints each step."""

    _hover_amt = 0.0
    _fade: QVariantAnimation | None = None

    def enterEvent(self, event) -> None:
        self._fade_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._fade_to(0.0)
        super().leaveEvent(event)

    def _fade_to(self, amount: float) -> None:
        if self._fade is None:
            self._fade = QVariantAnimation(self, duration=_FADE_MS)
            self._fade.setEasingCurve(QEasingCurve.Type.OutQuad)
            self._fade.valueChanged.connect(self._set_hover)
        self._fade.stop()
        self._fade.setStartValue(self._hover_amt)
        self._fade.setEndValue(amount)
        self._fade.start()

    def _set_hover(self, amount: float) -> None:
        self._hover_amt = amount
        self.update()
