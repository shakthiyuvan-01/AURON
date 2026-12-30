"""The latest answer, shown over the HUD while the side panels are closed."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.ui.buttons import _PanelToggle
from core.ui.drawing import _font, _paint_glass
from core.ui.icons import icon_pm
from core.ui.theme import C, R, S, T


class _AnswerCard(QWidget):
    """A glass card at the bottom of the HUD that shows AURON's latest answer.

    Only AURON's reply is shown (no questions, system lines or errors). It fades
    in, stays for ``HOLD_MS`` and fades out; a newer answer replaces it and
    restarts the clock. Clicking the card dismisses it early.
    """

    HOLD_MS = 20_000
    _MAX_CHARS = 900
    _SKIP = {"thinking...", "thinking…", "(no response)"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to dismiss")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 14, 22, 16)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(S.SM)
        ic = QLabel()
        ic.setPixmap(icon_pm("sparkles", C.BLUE, 12))
        ic.setStyleSheet("background: transparent;")
        head.addWidget(ic)
        cap = QLabel("ANSWER")
        cap.setFont(_font(T.MICRO, QFont.Weight.DemiBold, 1.4))
        cap.setStyleSheet(f"color: {C.BLUE}; background: transparent;")
        head.addWidget(cap)
        head.addStretch()
        lay.addLayout(head)

        self._text = QLabel()
        self._text.setWordWrap(True)
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setFont(_font(T.TITLE))
        self._text.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        lay.addWidget(self._text)

        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(0.0)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._after_fade)

        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self.dismiss)
        self.hide()

    @classmethod
    def answer_from_log(cls, line: str) -> str:
        """The answer text in an activity-log line, or "" if it isn't one."""
        s = str(line or "").strip()
        if not s.lower().startswith("auron:"):
            return ""
        body = s[len("auron:"):].strip()
        if not body or body.lower() in cls._SKIP:
            return ""
        if len(body) > cls._MAX_CHARS:
            body = body[: cls._MAX_CHARS].rstrip() + "…"
        return body

    def show_answer(self, text: str):
        self._text.setText(text)
        self.reposition()
        self.show()
        self.raise_()
        self._fade(1.0)
        self._hold.start(self.HOLD_MS)

    def dismiss(self):
        self._hold.stop()
        if self.isVisible():
            self._fade(0.0)

    def _fade(self, to: float):
        self._anim.stop()
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(to)
        self._anim.start()

    def _after_fade(self):
        if self._fx.opacity() <= 0.01:
            self.hide()

    def reposition(self):
        host = self.parentWidget()
        if host is None:
            return
        w = max(260, min(760, host.width() - 2 * (_PanelToggle._W + 40)))
        self.setFixedWidth(w)
        lay = self.layout()
        m = lay.contentsMargins()
        text_h = self._text.heightForWidth(w - m.left() - m.right())
        h = m.top() + m.bottom() + lay.spacing() + 16 + max(text_h, 20)
        h = min(h, int(host.height() * 0.45))
        self.setFixedHeight(h)
        self.move((host.width() - w) // 2, host.height() - h - 24)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.dismiss()

    def paintEvent(self, _):
        p = QPainter(self)
        _paint_glass(p, QRectF(0.5, 0.5, self.width() - 1, self.height() - 1),
                     R.LG, fill=C.PANEL2, fill_a=238, border_a=0)
        edge = QColor(C.BLUE)
        edge.setAlpha(70)
        p.setPen(QPen(edge, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), R.LG, R.LG)
        p.end()
