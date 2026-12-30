"""Part of HudCanvas: draws the arc reactor, the status line and the voice spectrum."""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen

from core.ui.drawing import _brush, _font, _pen, _radial
from core.ui.theme import C, _REACTOR_COLORS, qcol


class ReactorPainter:
    """Draws the arc reactor, the status line and the voice spectrum.

    Needs: nothing.
    """

    # ── Arc Reactor ring ────────────────────────────────────────────────────

    def _reactor_state(self) -> str:
        if self.muted:
            return "MUTED"
        if self.speaking:
            return "SPEAKING"
        if self.state in ("THINKING", "PROCESSING"):
            return "THINKING"
        if self.state == "LISTENING":
            return "LISTENING"
        return "IDLE"

    def _step_reactor(self, now: float, voice_fresh: bool, voice: float,
                      dt: float) -> None:
        st = self._reactor_state()
        if st == "SPEAKING" or self._auron_audible:
            lvl = voice if voice_fresh else 0.0
        elif st in ("LISTENING", "IDLE") and now - self._mic_at < 0.35:
            lvl = self.mic_level
        else:
            lvl = 0.0
        # fast attack, slower release so syllables read as pulses
        k = 22.0 if lvl > self._rx_level else 6.0
        self._rx_level += (lvl - self._rx_level) * (1.0 - math.exp(-k * dt))

        tgt = _REACTOR_COLORS[st]
        a = 1.0 - math.exp(-6.0 * dt)
        rgb = self._rx_rgb
        for i in range(3):
            rgb[i] += (tgt[i] - rgb[i]) * a

        spin = {"THINKING": 1.6, "SPEAKING": 0.9, "LISTENING": 0.5}.get(st, 0.25)
        self._rx_spin += dt * (spin + self._rx_level * 2.0)

        L = self._rx_level
        t = self._rx_spin
        bars = self._rx_bars
        n = len(bars)
        ab = 1.0 - math.exp(-16.0 * dt)
        for i in range(n):
            ang = i / n * math.tau
            wave = (0.5 + 0.5 * math.sin(ang * 3 + t * 2.3)) * 0.55 \
                + (0.5 + 0.5 * math.sin(ang * 7 - t * 3.1)) * 0.45
            if st == "THINKING":
                # a sweeping highlight instead of audio while AURON thinks
                d = (ang - t * 1.4) % math.tau
                tgt_h = 0.12 + 0.55 * math.exp(-((min(d, math.tau - d)) ** 2) * 3.0)
            else:
                tgt_h = 0.08 + 0.06 * wave + L * (0.35 + 0.65 * wave)
            bars[i] += (tgt_h - bars[i]) * ab

    def _paint_reactor(self, p: QPainter, cx: float, cy: float, fw: float) -> None:
        r, g, b = (int(v) for v in self._rx_rgb)
        L = self._rx_level
        t = self._rx_spin
        ADD, OVER = self._ADD, self._OVER
        breath = 0.5 + 0.5 * math.sin(self._motion_time * 0.9)
        center = QPointF(cx, cy)

        def col(alpha, white=0.0):
            w = max(0.0, min(1.0, white))
            return QColor(int(r + (255 - r) * w), int(g + (255 - g) * w),
                          int(b + (255 - b) * w), max(0, min(255, int(alpha))))

        def pen(alpha, width, white=0.0, cap=Qt.PenCapStyle.FlatCap):
            pn = QPen(col(alpha, white), width)
            pn.setCapStyle(cap)
            return pn

        # soft halo behind the whole reactor
        halo_r = fw * (0.44 + 0.05 * L)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(_radial(cx, cy, halo_r, [
            (0.0, col(70 + 90 * L)),
            (0.45, col(26 + 40 * L)),
            (1.0, col(0)),
        ])))
        p.drawEllipse(center, halo_r, halo_r)

        # outer ring with tick marks (slow clockwise)
        r_out = fw * 0.40
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen(110, 1.2))
        p.drawEllipse(center, r_out, r_out)
        ticks = 72
        rot = t * 0.15
        for i in range(ticks):
            a = rot + i / ticks * math.tau
            long_ = i % 6 == 0
            r1 = r_out + 3
            r2 = r_out + (11 if long_ else 6)
            ca, sa = math.cos(a), math.sin(a)
            p.setPen(pen(170 if long_ else 90, 1.4 if long_ else 1.0))
            p.drawLine(QPointF(cx + ca * r1, cy + sa * r1),
                       QPointF(cx + ca * r2, cy + sa * r2))

        # two bright outer arcs (counter-rotating)
        r_arc = fw * 0.455
        arc_rect = QRectF(cx - r_arc, cy - r_arc, r_arc * 2, r_arc * 2)
        base = int(-t * 0.35 * 180 / math.pi * 16)
        p.setPen(pen(200 + 55 * L, 2.6, white=0.15, cap=Qt.PenCapStyle.RoundCap))
        p.drawArc(arc_rect, base + 30 * 16, 110 * 16)
        p.drawArc(arc_rect, base + 210 * 16, 110 * 16)

        # radial bars — the voice ring
        r_in = fw * 0.245
        span = fw * 0.13
        n = len(self._rx_bars)
        p.setCompositionMode(ADD)
        bw = max(1.6, fw * 0.0055)
        for i, hgt in enumerate(self._rx_bars):
            a = i / n * math.tau - t * 0.05
            ca, sa = math.cos(a), math.sin(a)
            r2 = r_in + span * min(1.0, hgt)
            p.setPen(pen(110 + 140 * min(1.0, hgt), bw, white=0.25 * hgt))
            p.drawLine(QPointF(cx + ca * r_in, cy + sa * r_in),
                       QPointF(cx + ca * r2, cy + sa * r2))
        p.setCompositionMode(OVER)

        # segmented ring (8 thick segments, slow rotation)
        r_seg = fw * 0.205
        seg_rect = QRectF(cx - r_seg, cy - r_seg, r_seg * 2, r_seg * 2)
        p.setPen(pen(215, max(4.0, fw * 0.02), white=0.05))
        seg0 = int(t * 0.4 * 180 / math.pi * 16)
        for k in range(8):
            p.drawArc(seg_rect, seg0 + k * 45 * 16 + 6 * 16, 33 * 16)

        # inner ring + pulsing core
        r_ring = fw * 0.155
        p.setPen(pen(200, 2.0, white=0.2))
        p.drawEllipse(center, r_ring, r_ring)
        core_r = r_ring * (0.92 + 0.06 * breath + 0.25 * L)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(_radial(cx, cy, core_r, [
            (0.0, col(235, white=0.9)),
            (0.18, col(200 + 40 * L, white=0.55)),
            (0.55, col(110 + 60 * L, white=0.1)),
            (1.0, col(28)),
        ])))
        p.drawEllipse(center, core_r, core_r)
        p.setCompositionMode(ADD)
        hot = r_ring * (0.35 + 0.4 * L)
        p.setBrush(QBrush(_radial(cx, cy, hot, [
            (0.0, col(150 + 100 * L, white=0.95)),
            (1.0, col(0, white=0.5)),
        ])))
        p.drawEllipse(center, hot, hot)
        p.setCompositionMode(OVER)

    def _paint_status(self, p: QPainter, cx: float, cy: float, fw: float, e: float):
        if self.muted:
            txt, col = "MUTED",     C.ERROR
        elif self.speaking:
            txt, col = "SPEAKING",  C.GREEN
        elif self.state == "THINKING":
            txt, col = "THINKING",  C.BLUE
        elif self.state == "PROCESSING":
            txt, col = "PROCESSING", C.BLUE
        elif self.state == "LISTENING":
            txt, col = "LISTENING",  C.GREEN
        else:
            txt, col = self.state, C.BLUE

        sy = cy + fw * 0.42
        f = _font(8, QFont.Weight.DemiBold, ls=1.2)
        fm = QFontMetrics(f)
        pad_x = 34
        pill_w = fm.horizontalAdvance(txt) + pad_x
        pill_h = 26
        pill_x = (self.width() - pill_w) / 2
        pill_y = sy - pill_h / 2

        # soft glow behind capsule — tinted to the active state
        gcol = qcol(col)
        eq = int(e * 11.99) / 12.0
        gg = _radial(pill_x + pill_w / 2, pill_y + pill_h / 2, pill_w * 0.9, [
            (0.0, QColor(gcol.red(), gcol.green(), gcol.blue(), 26 + int(eq * 18))),
            (1.0, QColor(gcol.red(), gcol.green(), gcol.blue(), 0)),
        ])
        p.setBrush(QBrush(gg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(pill_x - pill_w * 0.2, pill_y - pill_h * 0.4,
                             pill_w * 1.4, pill_h * 1.8))

        # capsule
        p.setBrush(_brush(C.GLASS, 185))
        p.setPen(_pen(col, 1.0, 120 if self.muted else 150))
        p.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), pill_h / 2, pill_h / 2)

        # state dot
        dot_r = 3.0
        pulse = 0.6 + 0.4 * math.sin(self._tick * 0.10)
        dot_col = qcol(col, int(120 + 120 * pulse))
        p.setBrush(dot_col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(pill_x + 12, pill_y + pill_h / 2), dot_r, dot_r)

        # text
        p.setPen(_pen(col, 1))
        p.setFont(f)
        p.drawText(QRectF(pill_x + 20, pill_y, pill_w - 24, pill_h),
                   Qt.AlignmentFlag.AlignCenter, txt)

    def _paint_spectrum(self, p: QPainter, cx: float, cy: float, fw: float):
        wy = cy + fw * 0.42 + 24
        N, gap = self._SPEC_N, 2
        bw = 4
        max_h = 14
        total = N * bw + (N - 1) * gap
        wx0 = (self.width() - total) / 2

        # ease each bar toward its target — smooth idle, snappy speech attack
        k = 14.0 if self._auron_audible else (8.0 if not self.muted else 4.0)
        a = 1.0 - math.exp(-k * 0.033)
        prev = self._spec_heights

        for i in range(N):
            left = i < N // 2
            if self.muted:
                tgt = 2.0
                cl = C.MUTED
            elif self._auron_audible:
                # smooth traveling wave (no random flicker) — reads as speech energy
                tgt = 3.0 + max_h * 0.5 + (
                    math.sin(self._motion_time * 2.2 + i * 0.6) * max_h * 0.32
                    + math.sin(self._motion_time * 3.8 + i * 1.7) * max_h * 0.22)
                base = C.BLUE if left else C.GREEN
                cl = base if tgt > max_h * 0.55 else C.TEXT_DIM
            else:
                tgt = 3.0 + 2.2 * math.sin(self._motion_time * 0.8 + i * 0.55)
                base = C.BLUE if left else C.GREEN
                cl = base if tgt > 4.0 else C.TEXT_DIM

            hgt = prev[i] + (tgt - prev[i]) * a
            prev[i] = hgt

            x = wx0 + i * (bw + gap)
            y = wy - hgt / 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_brush(cl, 200))
            p.drawRoundedRect(QRectF(x, y, bw, hgt), 2, 2)
