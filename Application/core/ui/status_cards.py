"""The small cards that show the state of the computer and of AURON."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt
from PyQt6.QtGui import QBrush, QFont, QFontMetrics, QPainter
from PyQt6.QtWidgets import QGridLayout, QWidget

from core.ui.drawing import _brush, _font, _paint_glass, _pen
from core.ui.icons import icon_pm
from core.ui.theme import C, qcol


class _StatCell(QWidget):
    def __init__(self, label: str, icon: str, color: str, parent=None):
        super().__init__(parent)
        self._label = label.upper()
        self._icon  = icon
        self._color = color
        self._value = "--"
        self._pct   = 0.0
        self.setMinimumHeight(38)

    def set(self, value: str, pct: float):
        self._value = value
        self._pct   = max(0.0, min(1.0, pct))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        # value
        p.setPen(_pen(C.TEXT, 1))
        p.setFont(_font(13, QFont.Weight.Bold))
        p.drawText(QRectF(0, 0, W, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._value)

        # label
        p.setPen(_pen(C.MUTED, 1))
        p.setFont(_font(7, QFont.Weight.DemiBold))
        p.drawText(QRectF(0, 17, W, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label)

        # icon
        pm = icon_pm(self._icon, self._color, 11)
        p.drawPixmap(W - 14, 2, pm)

        # thin progress
        bar_y = H - 3
        p.setBrush(_brush(C.WHITE, 12))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0, bar_y, W, 1.8), 1, 1)
        if self._pct > 0:
            p.setBrush(_brush(self._color, 200))
            p.drawRoundedRect(QRectF(0, bar_y, W * self._pct, 1.8), 1, 1)


class SysStatusCard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(112)
        self.setMinimumWidth(360)

        lay = QGridLayout(self)
        lay.setContentsMargins(20, 14, 20, 12)
        lay.setHorizontalSpacing(26)
        lay.setVerticalSpacing(6)

        self._cells: dict[str, _StatCell] = {}
        specs = [
            ("cpu",  "CPU",     "cpu",   C.BLUE),
            ("gpu",  "GPU",     "chip",  C.BLUE),
            ("batt", "BATTERY", "battery", C.GREEN),
            ("stor", "STORAGE", "database", C.GREEN),
            ("proc", "PROCESS", "list",  C.BLUE),
            ("up",   "UPTIME",  "clock", C.GREEN),
        ]
        for i, (key, label, icon, color) in enumerate(specs):
            cell = _StatCell(label, icon, color)
            self._cells[key] = cell
            lay.addWidget(cell, i // 3, i % 3)

    def paintEvent(self, _):
        p = QPainter(self)
        _paint_glass(p, QRectF(0, 0, self.width(), self.height()), 16,
                     fill=C.PANEL, fill_a=120, border_a=20)

    def update_data(self, d: dict):
        self._cells["cpu"].set(f"{d['cpu']:.0f}%", d["cpu"] / 100)
        gpu = d["gpu"]
        if gpu >= 0:
            self._cells["gpu"].set(f"{gpu:.0f}%", gpu / 100)
        else:
            self._cells["gpu"].set("N/A", 0)
        batt = d["batt"]
        if batt >= 0:
            self._cells["batt"].set(f"{batt:.0f}%", batt / 100)
        else:
            self._cells["batt"].set("AC", 0.4)
        self._cells["stor"].set(f"{d['stor']:.0f}%", d["stor"] / 100)
        self._cells["proc"].set(d.get("proc", "--"), 0)
        self._cells["up"].set(d.get("up_text", "--"), d.get("up_pct", 0))


class _StatusPill(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(20)
        # width depends only on the fixed "ONLINE" label — compute once here
        # instead of mutating geometry inside paintEvent
        fm = QFontMetrics(_font(8, QFont.Weight.DemiBold))
        self._tw = fm.horizontalAdvance("ONLINE")
        self.setFixedWidth(int(self._tw) + 24)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        tw = self._tw
        r = QRectF(0.5, 0.5, w - 1, 19)

        p.setBrush(_brush(C.GREEN, 12))
        p.setPen(_pen(C.GREEN, 1.0, 60))
        p.drawRoundedRect(r, 10, 10)

        dot_r = 2.6
        p.setBrush(_brush(C.GREEN, 230))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(10, 10), dot_r, dot_r)

        p.setPen(_pen(C.GREEN, 1))
        p.setFont(_font(8, QFont.Weight.DemiBold))
        p.drawText(QRectF(16, 0, tw, 20),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "ONLINE")


class _HeaderCard(QWidget):
    def __init__(self, icon: str, label: str, value: str, parent=None):
        super().__init__(parent)
        self._icon = icon
        self._label = label.upper()
        self._value = value
        self._hover = False
        self._hover_amt = 0.0
        self.setFixedHeight(54)   # identical card heights — optical centre in header
        self._hover_tmr = QTimer(self)
        self._hover_tmr.setInterval(16)
        self._hover_tmr.timeout.connect(self._hover_tick)

    def set_value(self, value: str):
        if self._value != value:
            self._value = value
            self.update()

    def _hover_tick(self):
        target = 1.0 if self._hover else 0.0
        d = target - self._hover_amt
        if abs(d) < 0.02:
            self._hover_amt = target
            self._hover_tmr.stop()
        else:
            self._hover_amt += d * 0.28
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
        R = 16

        _paint_glass(p, QRectF(0.5, 0.5, W - 1, H - 1), R,
                     fill=C.GLASS, fill_a=130, border_a=24)
        if self._hover_amt > 0.01:
            ha = self._hover_amt
            p.setBrush(QBrush(qcol(C.BLUE, int(8 * ha))))
            p.setPen(_pen(C.BLUE, 1.0, int(30 * ha)))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), R, R)

        pad = 12
        # icon
        pm = icon_pm(self._icon, C.BLUE, 15)
        p.drawPixmap(pad, 9, pm)

        # value (large)
        p.setPen(_pen(C.TEXT, 1))
        p.setFont(_font(12, QFont.Weight.Bold))
        p.drawText(QRectF(pad, 25, W - pad * 2, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._value)

        # label (small)
        p.setPen(_pen(C.MUTED, 1))
        p.setFont(_font(7, QFont.Weight.DemiBold))
        p.drawText(QRectF(pad, 40, W - pad * 2, 11),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label)
