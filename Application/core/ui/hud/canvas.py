"""The animated centre of the window: the particle orb or the arc reactor."""
from __future__ import annotations

import math
import time

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QSizePolicy, QWidget

from core.ui.hud.orb import OrbParticles
from core.ui.hud.reactor import ReactorPainter
from core.ui.theme import _REACTOR_COLORS, _THEME


class HudCanvas(OrbParticles, ReactorPainter, QWidget):
    _PARTICLES_BY_QUALITY = {"low": 450, "balanced": 900, "high": 1400}
    _INTERVALS_BY_FPS = {"saver": (100, 50), "balanced": (66, 33), "smooth": (33, 16)}
    _NUM_PARTICLES = _PARTICLES_BY_QUALITY.get(_THEME.get("hud_quality"), 900)
    _IDLE_MS, _ACTIVE_MS = _INTERVALS_BY_FPS.get(_THEME.get("hud_fps"), (66, 33))
    _NUM_ORBIT = 132        # sparks riding three tilted orbit rings
    _NUM_MOTES = 64         # faint dust drifting in the halo around the core
    _MAX_BURST = 90         # cap on live burst sparks (keeps frames cheap)
    _ADD = QPainter.CompositionMode.CompositionMode_Plus
    _OVER = QPainter.CompositionMode.CompositionMode_SourceOver
    _SPEC_N = 44
    _RX_BARS = 96

    def __init__(self, face_path: str, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"

        self._tick       = 0
        self._blink      = True
        self._blink_tick = 0
        self._rot_x      = 0.0
        self._rot_y      = 0.0
        self._motion_time = 0.0

        self._particles = self._init_particles(HudCanvas._NUM_PARTICLES)
        self._glow_cache: dict[int, QPixmap] = {}
        self._dot_cache: dict[tuple, QPixmap] = {}
        self._ambient_cache: dict[int, QPixmap] = {}
        self._ambient_size = (0, 0)
        self._energy = 0.0
        self._target_energy = 0.0
        self._burst_particles: list[dict] = []
        self._orbit_rings = self._init_orbit_rings()
        self._orbit = self._init_orbit(HudCanvas._NUM_ORBIT)
        self._motes = [self._new_mote(fresh=True) for _ in range(HudCanvas._NUM_MOTES)]
        self._bloom_cache: dict[tuple, QPixmap] = {}
        self._pulse = 0.0   # smoothed live voice level, drives the core bloom
        self._spec_heights: list[float] = [0.0] * HudCanvas._SPEC_N

        # Live audio levels (0..1), written from audio threads, read each frame.
        # mic_level: the user's voice; voice_level: AURON's own speech output.
        self.mic_level = 0.0
        self.voice_level = 0.0
        self._mic_at = 0.0
        self._voice_at = 0.0
        self._drive = 0.0      # kept for paint code; the user's voice no longer drives the orb
        self._auron_audible = False  # True only while AURON's voice is coming out

        # Arc Reactor ring (Settings file ui_settings.json "hud_style": "orb" brings
        # the particle sphere back). _rx_level: smoothed mic/voice level,
        # _rx_rgb: current ring colour easing toward the state colour.
        self.reactor = _THEME.get("hud_style", "reactor") != "orb"
        self._rx_level = 0.0
        self._rx_rgb = list(_REACTOR_COLORS["IDLE"])
        self._rx_spin = 0.0
        self._rx_bars: list[float] = [0.0] * HudCanvas._RX_BARS

        self._idle_mode = True
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(HudCanvas._IDLE_MS)

    def apply_performance(self, quality: str, fps: str) -> None:
        """Settings › Performance: change particle count and frame rate live."""
        count = HudCanvas._PARTICLES_BY_QUALITY.get(quality, HudCanvas._NUM_PARTICLES)
        HudCanvas._IDLE_MS, HudCanvas._ACTIVE_MS = HudCanvas._INTERVALS_BY_FPS.get(
            fps, (HudCanvas._IDLE_MS, HudCanvas._ACTIVE_MS))
        if count != len(self._particles):
            HudCanvas._NUM_PARTICLES = count
            self._particles = self._init_particles(count)
        self._tmr.setInterval(HudCanvas._IDLE_MS if self._idle_mode else HudCanvas._ACTIVE_MS)

    def set_mic_level(self, level: float) -> None:
        self.mic_level = max(0.0, min(1.0, float(level)))
        self._mic_at = time.monotonic()

    def set_voice_level(self, level: float) -> None:
        self.voice_level = max(0.0, min(1.0, float(level)))
        self._voice_at = time.monotonic()

    # ── Rendering ───────────────────────────────────────────────────────────

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)
        t = self._motion_time
        e = self._energy

        # ── Volumetric ambient behind the sphere (two-tone + bright core) ──
        # Pre-rendered per (size, energy-bucket): these three radial fills are
        # the heaviest static content on screen — render once per bucket and
        # blit, instead of filling three large AA ellipses every frame.
        if self.reactor:
            self._paint_reactor(p, cx, cy, fw)
            self._paint_status(p, cx, cy, fw, e)
            self._paint_spectrum(p, cx, cy, fw)
            return

        eb = int(e * 11.99)
        if self._ambient_size != (W, H):
            self._ambient_cache.clear()
            self._ambient_size = (W, H)
        amb = self._ambient_cache.get(eb)
        if amb is None:
            amb = self._render_ambient(W, H, cx, cy, fw, (eb + 0.5) / 12.0)
            self._ambient_cache[eb] = amb
        # no SmoothPixmapTransform: the layer is pure soft gradient, an exact
        # 2x integer stretch is visually identical and far cheaper
        p.drawPixmap(QRectF(0, 0, W, H), amb,
                     QRectF(0, 0, amb.width(), amb.height()))

        # ── Breathing ───────────────────────────────────────────────────────
        # idle breathing — a slow dominant breath plus a barely-there harmonic
        breath_idle = 1.0 + 0.016 * math.sin(t * 0.5) + 0.004 * math.sin(t * 0.13 + 2.0)
        pulse_idle  = 1.0 + 0.008 * math.sin(t * 1.0 + 1.0) + 0.003 * math.sin(t * 0.31)
        breath_speak = 1.0 + 0.04 * math.sin(t * 0.8)
        pulse_speak  = 1.0 + 0.025 * math.sin(t * 1.4 + 0.5)
        if self.muted:
            breath_idle = 1.0 + 0.005 * math.sin(t * 0.3)
            pulse_idle  = 1.0 + 0.003 * math.sin(t * 0.5)
            breath_speak = breath_idle
            pulse_speak  = pulse_idle
        breath = breath_idle + (breath_speak - breath_idle) * e
        pulse  = pulse_idle + (pulse_speak - pulse_idle) * e
        sphere_r = fw * 0.30 * breath * pulse
        pv = self._pulse
        ADD, OVER = HudCanvas._ADD, HudCanvas._OVER

        # ── Core bloom: additive white-hot heart that swells with the voice ─
        if not self.muted:
            br_r = int(fw * (0.30 + 0.05 * e + 0.05 * pv) * breath / 4) * 4
            bloom = self._get_bloom(max(8, br_r), int(e * 7.99))
            p.setCompositionMode(ADD)
            p.setOpacity(min(1.0, 0.50 + 0.12 * e + 0.30 * pv
                             + 0.06 * math.sin(t * 0.9)))
            p.drawPixmap(int(cx - bloom.width() / 2), int(cy - bloom.height() / 2), bloom)
            p.setOpacity(1.0)
            p.setCompositionMode(OVER)

        # rotation trig hoisted once per frame — the old per-particle
        # _rotate() call re-computed 4 trig calls × 2000 particles/frame
        cy_, sy_ = math.cos(self._rot_y), math.sin(self._rot_y)
        cx_, sx_ = math.cos(self._rot_x), math.sin(self._rot_x)
        _sin = math.sin
        _cos = math.cos

        # ── Project particles ───────────────────────────────────────────────
        draw_list: list[tuple[float, float, float, float, float, float, bool]] = []
        # idle: half the field per frame — the drift is slow enough that the
        # shell reads identically at 20fps, at half the draw + sort cost
        stride = 2 if e < 0.05 else 1
        for i in range(0, len(self._particles), stride):
            pt = self._particles[i]
            wave_mul = 1.0 + e * 3.0 + self._drive * 3.5
            wave = wave_mul * (pt["wa"] * _sin(pt["tw1"] + t * 0.6 + e * 2.0)
                    + pt["wa"] * 0.7 * _sin(pt["tw2"] + t * 0.8 + e * 1.5)
                    + pt["wa"] * 0.5 * _sin(pt["tp"] + t * 0.4))
            r = pt["r_factor"] + wave

            x = r * pt["sp"] * pt["ct"]
            y = r * pt["sp"] * pt["st"]
            z = r * pt["cp"]

            drift = pt["da"] * (1.0 + e * 4.0) * _sin(t * (pt["df"] + e * 1.5) + pt["dp"])
            if abs(drift) > 0.001:
                x += drift * pt["sdp"] * pt["cdt"]
                y += drift * pt["sdp"] * pt["sdt"]
                z += drift * pt["cdp"]

            # inline rotation
            xx = x * cy_ + z * sy_
            zz = -x * sy_ + z * cy_
            yy = y * cx_ - zz * sx_
            z  = y * sx_ + zz * cx_
            x, y = xx, yy

            depth_val = z + 2.5
            persp     = 2.5 / depth_val
            px = cx + x * sphere_r * persp
            py = cy - y * sphere_r * persp

            # organic sway — phase is tied to each particle's depth so the shell
            # undulates gently instead of rotating as one rigid body
            px += _sin(t * 0.18 + z) * fw * 0.010
            py += _cos(t * 0.22 + 1.7 + z) * fw * 0.007

            d3 = (z + 1.5) / 3.0
            if d3 < 0.3:
                depth_fac = 0.3
            elif d3 > 1.0:
                depth_fac = 1.0
            else:
                depth_fac = d3
            psize = pt["size"] * persp * depth_fac

            if psize < 0.4 or px < -20 or px > W + 20 or py < -20 or py > H + 20:
                continue
            draw_list.append((z, px, py, psize, depth_fac,
                              pt["color_blend"], pt["use_glow"], pt["br"]))

        draw_list.sort()   # z is the first tuple element — no key lambda

        glow_boost = 1.0 + e * 0.8
        eb_dot = int(e * 2.99)

        # ── Orbit rings: project once, split into behind / in front ────────
        orbit_back: list[tuple] = []
        orbit_front: list[tuple] = []
        rings = self._orbit_rings
        tail_step = 0.045 + e * 0.05
        for o in self._orbit:
            R, ci, si, cn, sn = rings[o["ring"]]
            rr = R + o["rj"]
            yl = o["yj"]
            tw = 0.65 + 0.35 * _sin(t * 2.3 + o["tw"])
            # head + two fading ghosts trailing behind along the ring
            for k in range(3):
                a = o["a"] - o["w"] * tail_step * k
                xl = _cos(a) * rr
                zl = _sin(a) * rr
                y1 = yl * ci - zl * si
                z1 = yl * si + zl * ci
                x2 = xl * cn + z1 * sn
                z2 = -xl * sn + z1 * cn
                xx = x2 * cy_ + z2 * sy_
                zz = -x2 * sy_ + z2 * cy_
                yy = y1 * cx_ - zz * sx_
                z = y1 * sx_ + zz * cx_
                persp = 2.5 / (z + 2.5)
                px = cx + xx * sphere_r * persp
                py = cy - yy * sphere_r * persp
                d3 = (z + 1.5) / 3.0
                depth_fac = 0.25 if d3 < 0.25 else (1.0 if d3 > 1.0 else d3)
                fade = (1.0, 0.45, 0.18)[k]
                size = o["size"] * persp * (1.0 - 0.25 * k)
                item = (px, py, size, depth_fac * tw * fade, o["cb"])
                (orbit_back if z < 0 else orbit_front).append(item)

        def _draw_orbit(items):
            p.setCompositionMode(ADD)
            for px, py, size, op, cb in items:
                gs = self._get_tinted_glow(int(size * (2.0 + e * 0.8)) + 1, cb, eb_dot)
                p.setOpacity(min(1.0, op * (1.0 + 0.4 * e)))
                p.drawPixmap(int(px - gs.width() * 0.5), int(py - gs.height() * 0.5), gs)
            p.setOpacity(1.0)
            p.setCompositionMode(OVER)

        if not self.muted:
            _draw_orbit(orbit_back)
        for _z, px, py, psize, depth_fac, color_blend, use_glow, br in draw_list:
            de = depth_fac
            # per-particle brightness × depth falloff → richer tonal variation
            bri = br * (0.72 + 0.28 * de)
            opacity = de * bri * glow_boost
            cb = int(color_blend * 7.99)

            # glow particles: one tinted halo sprite (halo + core merged) —
            # a single blit instead of two, and the colour carries the warmth
            if use_glow and psize >= 1.5:
                # additive blit — overlapping halos stack into real bloom
                gs = self._get_tinted_glow(int(psize * (1.8 + e * 0.6)), cb, eb_dot)
                p.setCompositionMode(ADD)
                p.setOpacity(min(1.0, de * (0.85 + e * 0.15) * bri))
                p.drawPixmap(int(px - gs.width() * 0.5),
                             int(py - gs.height() * 0.5), gs)
                p.setCompositionMode(OVER)
            else:
                # cached soft-dot sprite instead of a per-particle AA ellipse —
                # a pixmap blit is ~20x cheaper than drawEllipse + antialiasing
                p.setOpacity(opacity)
                sb = psize * 1.4
                if sb < 1.0:
                    sb = 1
                elif sb > 8.0:
                    sb = 8
                else:
                    sb = int(sb)
                dkey = (sb, cb, eb_dot)
                spr = self._dot_cache.get(dkey)
                if spr is None:
                    spr = self._make_dot_sprite(sb, cb, eb_dot)
                    self._dot_cache[dkey] = spr
                p.drawPixmap(int(px - spr.width() / 2),
                             int(py - spr.height() / 2), spr)

        p.setOpacity(1.0)

        if not self.muted:
            _draw_orbit(orbit_front)

        # ── Halo dust: faint twinkling motes drifting outward ───────────────
        p.setCompositionMode(ADD)
        mote_boost = 0.55 + 0.45 * e
        for m in self._motes:
            life = m["life"]
            # fade in over the first 15% of life, out over the rest
            env = (1.0 - life) / 0.15 if life > 0.85 else life / 0.85
            op = env * mote_boost * (0.5 + 0.5 * _sin(t * 3.1 + m["tw"]))
            if op < 0.03:
                continue
            mx = cx + _cos(m["ang"]) * m["r"] * fw
            my = cy + _sin(m["ang"]) * m["r"] * fw * 0.94
            sb = max(1, int(m["size"]))
            dkey = (sb, m["cb"], eb_dot)
            spr = self._dot_cache.get(dkey)
            if spr is None:
                spr = self._make_dot_sprite(sb, m["cb"], eb_dot)
                self._dot_cache[dkey] = spr
            p.setOpacity(min(1.0, op))
            p.drawPixmap(int(mx - spr.width() / 2), int(my - spr.height() / 2), spr)
        p.setOpacity(1.0)

        # ── Burst particles ─────────────────────────────────────────────────
        for bp in self._burst_particles:
            bx, by, bz = self._rotate(bp["x"], bp["y"], bp["z"])
            depth_val = bz + 2.5
            persp = 2.5 / depth_val
            bpx = cx + bx * sphere_r * 1.0 * persp
            bpy = cy - by * sphere_r * 1.0 * persp
            bsize = bp["size"] * persp
            bdepth = max(0.3, min(1.0, (bz + 1.5) / 3.0))
            balpha = int(180 * bp["life"] * bdepth * glow_boost)
            col_blend = bp["color_blend"]
            bg = int((1.0 - col_blend * 0.314) * 255 * bdepth)
            bb = int((0.533 + col_blend * 0.467) * 255 * bdepth)

            sprite = self._get_tinted_glow(int(bsize * 3.0) + 1,
                                           int(col_blend * 7.99), eb_dot)
            p.setCompositionMode(ADD)
            p.setOpacity(min(1.0, bp["life"] * 0.9))
            p.drawPixmap(int(bpx - sprite.width() / 2),
                         int(bpy - sprite.height() / 2), sprite)
            p.setOpacity(1.0)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(
                min(255, int(60 * bdepth)),
                min(255, bg + 80),
                min(255, bb + 80),
                balpha,
            ))
            core_sz_b = max(0.5, bsize * 0.5)
            p.drawEllipse(QPointF(bpx, bpy), core_sz_b, core_sz_b)
            p.setCompositionMode(OVER)

        # ── Status capsule ──────────────────────────────────────────────────
        self._paint_status(p, cx, cy, fw, e)

        # ── Audio spectrum ──────────────────────────────────────────────────
        self._paint_spectrum(p, cx, cy, fw)
