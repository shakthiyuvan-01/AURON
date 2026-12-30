"""Buttons, the side-panel tabs and the dimmer behind a dialog."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QPushButton, QWidget

from core.ui.drawing import _brush, _font, _paint_glass, _pen
from core.ui.icons import icon_pm
from core.ui.theme import C, R, T


class _IconButton(QPushButton):
    def __init__(self, text: str, icon: str | None = None,
                 color: str = C.TEXT_MED, fixed_h: int = 30,
                 square: bool = False, parent=None):
        super().__init__(parent)
        self._txt = text
        self._icon = icon
        self._color = color
        self._hover = False
        self._hover_amt = 0.0
        self._icon_color: str | None = None
        self._badge = ""
        self._badge_color = C.MUTED
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if text:
            self.setAccessibleName(text)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        if square:
            self.setFixedSize(fixed_h, fixed_h)
        else:
            self.setFixedHeight(fixed_h)
        self._isize = max(14, min(16, fixed_h - 14))
        # smooth hover fade — the timer only runs while a transition is in flight
        self._hover_tmr = QTimer(self)
        self._hover_tmr.setInterval(16)
        self._hover_tmr.timeout.connect(self._hover_tick)

    def _hover_tick(self):
        target = 1.0 if self._hover else 0.0
        d = target - self._hover_amt
        if abs(d) < 0.02:
            self._hover_amt = target
            self._hover_tmr.stop()
        else:
            self._hover_amt += d * 0.28
        self.update()

    # public API used by the mute toggle / dynamic labels
    def set_color(self, color: str):
        self._color = color
        self.update()

    def set_text(self, text: str):
        self._txt = text
        self.setAccessibleName(text)
        self.update()

    def set_icon_color(self, color: str | None):
        """Tint the icon separately from the label (None = follow label)."""
        self._icon_color = color
        self.update()

    def set_badge(self, text: str, color: str = C.MUTED):
        """Small right-aligned status chip, e.g. "On", "Muted", "F11"."""
        self._badge, self._badge_color = text, color
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self._hover_tmr.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._hover_tmr.start()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        r = min(11, H / 2 - 1)

        down = self.isDown()
        ha = self._hover_amt
        if down or ha > 0.01:
            p.setBrush(_brush(C.WHITE, 22 if down else int(12 * ha)))
            p.setPen(_pen(C.WHITE, 1.0, 26 if down else int(16 * ha)))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), r, r)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(_pen(C.BLUE, 1.2, 170))
            p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), r, r)

        # label brightens toward white on hover; the icon keeps its tint
        draw_color = self._color
        if ha > 0.01 or down:
            c = QColor(self._color)
            t = 1.0 if down else ha
            draw_color = QColor(
                int(c.red() + (255 - c.red()) * 0.55 * t),
                int(c.green() + (255 - c.green()) * 0.55 * t),
                int(c.blue() + (255 - c.blue()) * 0.55 * t)).name()
        icon_color = self._icon_color or draw_color
        if self._icon:
            size = self._isize
            pm = icon_pm(self._icon, icon_color, size)
            if self._txt:
                p.drawPixmap(10, int((H - size) / 2), pm)
                tx = 10 + size + 10
            else:
                p.drawPixmap(int((W - size) / 2), int((H - size) / 2), pm)
                tx = W
        else:
            tx = 12

        right = W - 10
        if self._badge:
            bf = _font(T.CAPTION, QFont.Weight.DemiBold, 0.2)
            bw = QFontMetrics(bf).horizontalAdvance(self._badge) + 14
            bh = min(18, H - 8)
            br = QRectF(W - 8 - bw, (H - bh) / 2, bw, bh)
            p.setBrush(_brush(self._badge_color, 30))
            p.setPen(_pen(self._badge_color, 1.0, 70))
            p.drawRoundedRect(br, bh / 2, bh / 2)
            p.setFont(bf)
            p.setPen(_pen(self._badge_color, 1))
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, self._badge)
            right = br.left() - 8

        if self._txt and tx < right:
            p.setPen(_pen(draw_color, 1))
            f = _font(T.SMALL, QFont.Weight.Medium)
            p.setFont(f)
            txt = QFontMetrics(f).elidedText(self._txt, Qt.TextElideMode.ElideRight,
                                             int(right - tx))
            p.drawText(QRectF(tx, 0, right - tx, H),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)


class _NavButton(QPushButton):
    """Checkable nav item for the Settings rail — custom-painted icon + label."""

    def __init__(self, icon: str, text: str, parent=None):
        super().__init__(text, parent)
        self._icon = icon
        self._active = False
        self._hover = False
        self._hover_amt = 0.0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(38)
        self._tmr = QTimer(self)
        self._tmr.setInterval(16)
        self._tmr.timeout.connect(self._tick)

    def set_active(self, v: bool):
        self._active = bool(v)
        self.setChecked(v)
        self.update()

    def _tick(self):
        target = 1.0 if self._hover else 0.0
        d = target - self._hover_amt
        if abs(d) < 0.02:
            self._hover_amt = target
            self._tmr.stop()
        else:
            self._hover_amt += d * 0.28
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self._tmr.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._tmr.start()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        ha = self._hover_amt

        if self._active:
            p.setBrush(_brush(C.PRI, 26))
            p.setPen(_pen(C.PRI, 1.0, 80))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 11, 11)
        elif ha > 0.01:
            p.setBrush(_brush(C.WHITE, int(9 * ha)))
            p.setPen(_pen(C.WHITE, 1.0, int(20 * ha)))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 11, 11)

        col = C.PRI if self._active else (C.TEXT_MED if ha > 0.01 else C.TEXT_DIM)
        pm = icon_pm(self._icon, col, 15)
        p.drawPixmap(14, int((H - 15) / 2), pm)

        p.setPen(_pen(col, 1))
        p.setFont(_font(T.SMALL, QFont.Weight.DemiBold if self._active else QFont.Weight.Normal))
        p.drawText(QRectF(40, 0, W - 44, H),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.text())


class _PanelToggle(QWidget):
    """A glass button on the HUD's left or right edge, half way down.

    Press it to open its side panel; press it again to close the panel. While
    the panel is open the button lights up in the accent colour.
    """

    clicked = pyqtSignal()
    _W, _H = 64, 64

    def __init__(self, side: str, label: str, icon: str, parent=None):
        super().__init__(parent)
        self._side = side            # "left" or "right"
        self._label = label.upper()
        self._icon = icon
        self._open = False
        self._hover = False
        self._down = False
        self.setFixedSize(self._W, self._H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_open(self, on: bool):
        self._open = bool(on)
        verb = "Close" if self._open else "Open"
        self.setToolTip(f"{verb} {self._label.title()}")
        self.update()

    def enterEvent(self, _e):
        self._hover = True
        self.update()

    def leaveEvent(self, _e):
        self._hover = False
        self._down = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._down = True
            self.update()

    def mouseReleaseEvent(self, e):
        was_down, self._down = self._down, False
        self.update()
        if (was_down and e.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(e.position().toPoint())):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        inset = 1.5 if self._down else 0.5
        r = QRectF(inset, inset, self.width() - 2 * inset, self.height() - 2 * inset)
        lit = self._open or self._hover
        _paint_glass(p, r, R.LG, fill=C.PANEL, fill_a=210 if lit else 165,
                     border_a=0)
        border = QColor(C.BLUE) if lit else QColor(255, 255, 255)
        border.setAlpha(170 if self._open else (100 if self._hover else 36))
        p.setPen(QPen(border, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, R.LG, R.LG)

        col = C.BLUE if lit else C.SECONDARY
        pm = icon_pm(self._icon, col, 20)
        p.drawPixmap(int((self.width() - 20) / 2), 12, pm)
        p.setFont(_font(T.MICRO - 1, QFont.Weight.DemiBold, 0.8))
        p.setPen(QColor(col))
        p.drawText(QRectF(0, 38, self.width(), 16), Qt.AlignmentFlag.AlignCenter, self._label)
        p.end()


class _Dim(QWidget):
    """Full-window scrim behind the settings dialog — click to dismiss."""
    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background: rgba(4, 5, 6, 172);")

    def mousePressEvent(self, _):
        self.closed.emit()
