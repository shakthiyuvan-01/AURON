"""The soft moving glow behind the whole window."""
from __future__ import annotations

import math
import random

from PyQt6.QtCore import QPointF, QRect, QRectF, QTimer, Qt
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from core.ui.drawing import _radial
from core.ui.theme import C, _REACTOR_COLORS, _THEME, _WHITE_T, _mix


class _AmbientGlow(QWidget):
    """Full-window ambient light. The four radial fills are rendered ONCE into
    a cached pixmap (debounced 60ms after resize) — painting is a single blit
    instead of four full-window gradient fills per frame, which made window
    dragging stutter."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._bg_cache: QPixmap | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(60)
        self._debounce.timeout.connect(self._rebuild)

        # Arc Reactor mode: the window light takes the ring's state colour
        # (soft edge glow + side wash) and a few faint motes drift upward.
        # state_fn is set by MainWindow to HudCanvas._reactor_state.
        self.state_fn = None
        self._tint_cache: dict[tuple, QPixmap] = {}
        self._tint_state = "IDLE"
        self._tint_prev = "IDLE"
        self._fade = 1.0
        self._motes: list[dict] = []
        self._fx = QTimer(self)
        self._fx.setInterval(50)
        self._fx.timeout.connect(self._fx_step)
        self._fx.start()

    enabled = bool(_THEME.get("ambient_glow", True))
    _NUM_MOTES = 16

    # ── Arc Reactor window glow ────────────────────────────────────────────

    def _tinted_bg(self, state: str) -> QPixmap | None:
        W, H = self.width(), self.height()
        if W <= 1 or H <= 1:
            return None
        key = (state, W, H)
        pm = self._tint_cache.get(key)
        if pm is not None:
            return pm
        if len(self._tint_cache) > 10:
            self._tint_cache.clear()
        rgb = _REACTOR_COLORS.get(state, _REACTOR_COLORS["IDLE"])
        pm = QPixmap(W, H)
        pm.fill(QColor("#050505"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        # side wash, left and right, in the state colour
        for x in (0, W):
            p.setBrush(QBrush(_radial(x, H * 0.45, max(W * 0.6, 1), [
                (0.0, QColor(*rgb, 20)),
                (0.45, QColor(*rgb, 8)),
                (1.0, QColor(*rgb, 0)),
            ])))
            p.drawRect(self.rect())
        # soft glow hugging the window edges
        edge = max(28, int(min(W, H) * 0.06))
        for x1, y1, x2, y2, rect in (
            (0, 0, 0, edge, QRectF(0, 0, W, edge)),
            (0, H, 0, H - edge, QRectF(0, H - edge, W, edge)),
            (0, 0, edge, 0, QRectF(0, 0, edge, H)),
            (W, 0, W - edge, 0, QRectF(W - edge, 0, edge, H)),
        ):
            g = QLinearGradient(x1, y1, x2, y2)
            g.setColorAt(0.0, QColor(*rgb, 30))
            g.setColorAt(1.0, QColor(*rgb, 0))
            p.setBrush(QBrush(g))
            p.drawRect(rect)
        p.setBrush(QBrush(_radial(W * 0.5, H * 0.42, min(W, H) * 0.5, [
            (0.0, QColor(*rgb, 9)),
            (1.0, QColor(*rgb, 0)),
        ])))
        p.drawRect(self.rect())
        p.setBrush(QBrush(_radial(W * 0.5, H * 0.5, max(W, H) * 0.72, [
            (0.55, QColor(0, 0, 0, 0)),
            (1.0, QColor(0, 0, 0, 90)),
        ])))
        p.drawRect(self.rect())
        p.end()
        self._tint_cache[key] = pm
        return pm

    def _new_mote(self, fresh: bool = False) -> dict:
        W, H = max(self.width(), 2), max(self.height(), 2)
        return {
            "x": random.uniform(0, W),
            "y": random.uniform(0, H) if fresh else H + 4,
            "vy": random.uniform(0.25, 0.7),
            "ph": random.uniform(0, math.tau),
            "sz": random.uniform(1.0, 2.2),
            "a": random.uniform(45, 110),
        }

    def _mote_rect(self, m: dict) -> QRect:
        r = int(m["sz"] * 3) + 2
        return QRect(int(m["x"]) - r, int(m["y"]) - r, r * 2, r * 2)

    def _fx_step(self):
        if self.state_fn is None or not _AmbientGlow.enabled or not self.isVisible():
            if self._motes:
                self._motes = []
                self.update()
            return
        try:
            st = self.state_fn()
        except Exception:
            st = "IDLE"
        if st != self._tint_state:
            self._tint_prev, self._tint_state = self._tint_state, st
            self._fade = 0.0
        if self._fade < 1.0:
            self._fade = min(1.0, self._fade + 0.08)
            self.update()          # colour cross-fade: whole window, ~0.6 s
        if not self._motes:
            self._motes = [self._new_mote(fresh=True)
                           for _ in range(_AmbientGlow._NUM_MOTES)]
        W = self.width()
        for i, m in enumerate(self._motes):
            old = self._mote_rect(m)
            m["y"] -= m["vy"]
            m["ph"] += 0.05
            m["x"] += math.sin(m["ph"]) * 0.25
            if m["y"] < -4 or m["x"] < -4 or m["x"] > W + 4:
                m = self._motes[i] = self._new_mote()
            if self._fade >= 1.0:
                self.update(old.united(self._mote_rect(m)))

    def set_enabled(self, on: bool):
        """Settings › Performance: turn the coloured background light on/off."""
        _AmbientGlow.enabled = bool(on)
        self._rebuild()
        self.update()

    def _rebuild(self):
        self._tint_cache.clear()
        W, H = self.width(), self.height()
        if W <= 1 or H <= 1:
            return
        pm = QPixmap(W, H)
        pm.fill(QColor("#050505"))   # central background — ambient sits on top
        if not _AmbientGlow.enabled:
            self._bg_cache = pm
            return
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Blue ambient light from the left
        blue = _radial(0, H * 0.45, max(W * 0.62, 1), [
            (0.0, QColor(*C.BLUE_T, 18)),
            (0.45, QColor(*C.BLUE_T, 7)),
            (1.0, QColor(*C.BLUE_T, 0)),
        ])
        p.setBrush(QBrush(blue))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(self.rect())

        # Green ambient light from the right
        green = _radial(W, H * 0.45, max(W * 0.62, 1), [
            (0.0, QColor(*C.GREEN_T, 15)),
            (0.45, QColor(*C.GREEN_T, 6)),
            (1.0, QColor(*C.GREEN_T, 0)),
        ])
        p.setBrush(QBrush(green))
        p.drawRect(self.rect())

        # Extremely subtle central lift — soft depth behind the AI core
        core = _radial(W * 0.5, H * 0.42, min(W, H) * 0.5, [
            (0.0, QColor(255, 255, 255, 7)),
            (1.0, QColor(255, 255, 255, 0)),
        ])
        p.setBrush(QBrush(core))
        p.drawRect(self.rect())

        # Very subtle vignette — darker, quieter edges
        vg = _radial(W * 0.5, H * 0.5, max(W, H) * 0.72, [
            (0.55, QColor(0, 0, 0, 0)),
            (1.0, QColor(0, 0, 0, 110)),
        ])
        p.setBrush(QBrush(vg))
        p.drawRect(self.rect())
        p.end()

        self._bg_cache = pm
        self.update()

    def resizeEvent(self, e):
        # keep the old cache — paintEvent stretches it while dragging (soft
        # gradients make this invisible) and _rebuild fires 60ms after the
        # drag settles with the exact-size render
        self._debounce.start()
        super().resizeEvent(e)

    def paintEvent(self, ev):
        if self.state_fn is not None and _AmbientGlow.enabled:
            self._paint_reactor_bg(ev.rect())
            return
        c = self._bg_cache
        if c is None:
            self._rebuild()
            c = self._bg_cache
        p = QPainter(self)
        if c is not None and c.size() == self.size():
            p.drawPixmap(0, 0, c)
        elif c is not None:
            # mid-drag with a stale cache — stretch the soft glow (invisible)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), c)
        p.end()

    def _paint_reactor_bg(self, clip: QRect):
        p = QPainter(self)
        cur = self._tinted_bg(self._tint_state)
        if cur is None:
            p.fillRect(self.rect(), QColor("#050505"))
            p.end()
            return
        if self._fade < 1.0:
            prev = self._tinted_bg(self._tint_prev)
            if prev is not None:
                p.drawPixmap(clip, prev, clip)
            p.setOpacity(self._fade)
        p.drawPixmap(clip, cur, clip)
        p.setOpacity(1.0)
        if self._motes:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            r, g, b = _mix(_REACTOR_COLORS.get(self._tint_state,
                                               _REACTOR_COLORS["IDLE"]), _WHITE_T, 0.3)
            for m in self._motes:
                if not clip.intersects(self._mote_rect(m)):
                    continue
                tw = 0.6 + 0.4 * math.sin(m["ph"] * 2.0)
                a = int(m["a"] * tw)
                p.setBrush(QColor(r, g, b, a // 4))
                p.drawEllipse(QPointF(m["x"], m["y"]), m["sz"] * 2.6, m["sz"] * 2.6)
                p.setBrush(QColor(r, g, b, a))
                p.drawEllipse(QPointF(m["x"], m["y"]), m["sz"], m["sz"])
        p.end()
