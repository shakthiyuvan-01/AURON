"""Part of HudCanvas: creates and moves the orb's particles, and draws the sprites they are painted with."""
from __future__ import annotations

import math
import random
import time

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPixmap, QRadialGradient

from core.ui.drawing import _radial
from core.ui.theme import C, _WHITE_T, _mix, _orb_tint


class OrbParticles:
    """Creates and moves the orb's particles, and draws the sprites they are painted with.

    Needs: _step_reactor.
    """

    # ── Particle generation ─────────────────────────────────────────────────

    def _init_particles(self, count: int) -> list[dict]:
        particles = []
        for _ in range(count):
            theta = random.uniform(0, 2 * math.pi)
            phi = math.acos(2 * random.uniform(0, 1) - 1)
            # three radial bands: a soft inner core (denser centre), a clustered
            # mid shell, and the outer organic shell — keeps the volume alive
            roll = random.random()
            if roll < 0.14:
                r_base = random.uniform(0.52, 0.78)
            elif roll < 0.49:
                r_base = 0.92 + random.uniform(-0.06, 0.08)
            else:
                r_base = 1.0
            wf1 = random.uniform(1.5, 4.0)
            wf2 = random.uniform(2.0, 5.0)
            wa  = random.uniform(0.02, 0.06)
            da  = random.uniform(0.0, 0.15)
            df  = random.uniform(0.3, 1.0)
            dp  = random.uniform(0, 2 * math.pi)
            dt  = random.uniform(0, 2 * math.pi)
            dphi = math.acos(2 * random.uniform(0, 1) - 1)
            particles.append({
                "theta": theta,
                "phi": phi,
                "r_factor": r_base + random.uniform(-0.06, 0.06),
                "size": (
                    random.uniform(4.0, 5.5) if random.random() < 0.13
                    else random.uniform(2.8, 3.8) if random.random() < 0.25
                    else random.uniform(1.6, 2.4)
                ),
                "color_blend": random.uniform(0, 1),
                "br": random.uniform(0.50, 1.0),
                "use_glow": random.random() < 0.24,
                "phase": random.uniform(0, 2 * math.pi),
                "wf1": wf1,
                "wf2": wf2,
                "wa": wa,
                "da": da,
                "df": df,
                "dp": dp,
                "dt": dt,
                "dphi": dphi,
                # static trig precomputed once — saves ~8 trig calls per
                # particle per frame in the paint hot path
                "ct": math.cos(theta), "st": math.sin(theta),
                "cp": math.cos(phi), "sp": math.sin(phi),
                "cdt": math.cos(dt), "sdt": math.sin(dt),
                "cdp": math.cos(dphi), "sdp": math.sin(dphi),
                "tw1": theta * wf1, "tw2": phi * wf2,
                "tp": (theta + phi) * 2.5,
            })
        return particles

    @staticmethod
    def _init_orbit_rings() -> list[tuple[float, float, float, float, float]]:
        """Three tilted rings around the sphere: (radius, cos/sin of the tilt,
        cos/sin of the node angle). Precomputed so the paint path is just mults."""
        rings = []
        for radius, incl, node in ((1.26, 1.18, 0.35), (1.36, -0.92, 2.2), (1.14, 0.34, 4.1)):
            rings.append((radius, math.cos(incl), math.sin(incl),
                          math.cos(node), math.sin(node)))
        return rings

    def _init_orbit(self, count: int) -> list[dict]:
        orbit = []
        for i in range(count):
            ring = i % len(self._orbit_rings)
            orbit.append({
                "ring": ring,
                "a": random.uniform(0, 2 * math.pi),
                # alternate rings spin opposite ways; jitter keeps them loose
                "w": (1 if ring != 1 else -1) * random.uniform(0.7, 1.3),
                "rj": random.uniform(-0.05, 0.05),
                "yj": random.uniform(-0.035, 0.035),
                "size": random.uniform(3.0, 4.8) if random.random() < 0.2
                        else random.uniform(1.6, 2.6),
                "cb": int(random.uniform(0, 7.99)),
                "tw": random.uniform(0, 2 * math.pi),
            })
        return orbit

    @staticmethod
    def _new_mote(fresh: bool = False) -> dict:
        return {
            "ang": random.uniform(0, 2 * math.pi),
            # radius as a fraction of the widget's short side
            "r": random.uniform(0.20, 0.44) if fresh else random.uniform(0.20, 0.30),
            "vr": random.uniform(0.0004, 0.0014),
            "va": random.uniform(-0.004, 0.004),
            "life": random.uniform(0.2, 1.0) if fresh else 1.0,
            "size": random.uniform(1.0, 2.6),
            "cb": int(random.uniform(0, 7.99)),
            "tw": random.uniform(0, 2 * math.pi),
        }

    def _get_bloom(self, r: int, eb: int) -> QPixmap:
        """Bright core bloom sprite: white-hot centre fading through cyan into
        a blue/green halo. Cached per (radius, energy bucket)."""
        key = (r, eb)
        pm = self._bloom_cache.get(key)
        if pm is None:
            if len(self._bloom_cache) > 48:
                self._bloom_cache.clear()
            d = r * 2 + 2
            pm = QPixmap(d, d)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            eq = eb / 7.0
            g = QRadialGradient(d / 2, d / 2, r)
            g.setColorAt(0.0,  QColor(*_mix(C.BLUE_T, _WHITE_T, 0.85), 130 + int(eq * 60)))
            g.setColorAt(0.06, QColor(*_mix(C.BLUE_T, _WHITE_T, 0.55), 95 + int(eq * 45)))
            g.setColorAt(0.22, QColor(*_mix(C.BLUE_T, _WHITE_T, 0.10), 45 + int(eq * 25)))
            g.setColorAt(0.55, QColor(*_mix(C.BLUE_T, C.GREEN_T, 0.55), 14 + int(eq * 12)))
            g.setColorAt(1.0,  QColor(*C.GREEN_T, 0))
            q.setBrush(QBrush(g))
            q.setPen(Qt.PenStyle.NoPen)
            q.drawEllipse(QPointF(d / 2, d / 2), r, r)
            q.end()
            self._bloom_cache[key] = pm
        return pm

    def _rotate(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        cos_y, sin_y = math.cos(self._rot_y), math.sin(self._rot_y)
        x, z = x * cos_y + z * sin_y, -x * sin_y + z * cos_y
        cos_x, sin_x = math.cos(self._rot_x), math.sin(self._rot_x)
        y, z = y * cos_x - z * sin_x, y * sin_x + z * cos_x
        return x, y, z

    def _get_glow_sprite(self, size: int) -> QPixmap:
        key = min(max(size, 2), 40)
        if key not in self._glow_cache:
            d = key * 2 + 4
            pm = QPixmap(d, d)
            pm.fill(Qt.GlobalColor.transparent)
            qp = QPainter(pm)
            qp.setRenderHint(QPainter.RenderHint.Antialiasing)
            g = QRadialGradient(key + 2, key + 2, key)
            g.setColorAt(0.0, QColor(255, 255, 255, 255))
            g.setColorAt(0.2, QColor(255, 255, 255, 120))
            g.setColorAt(0.6, QColor(255, 255, 255, 30))
            g.setColorAt(1.0, QColor(255, 255, 255, 0))
            qp.setBrush(QBrush(g))
            qp.setPen(Qt.PenStyle.NoPen)
            qp.drawEllipse(QPointF(key + 2, key + 2), key, key)
            qp.end()
            self._glow_cache[key] = pm
        return self._glow_cache[key]

    def _get_tinted_glow(self, size: int, cb: int, eb: int) -> QPixmap:
        """Tinted halo sprite (halo + core merged) for shell glow particles —
        keyed by (size, blend, energy) so the per-frame path is one blit."""
        key = (min(max(size, 2), 40), cb, eb)
        pm = self._glow_cache.get(key)
        if pm is None:
            d = key[0] * 2 + 4
            pm = QPixmap(d, d)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            blend = cb / 7.0
            r_, g_, b_ = _orb_tint(blend, eb)
            c = QColor(r_, g_, b_)
            hi = QColor(min(255, r_ + 70), min(255, g_ + 70), min(255, b_ + 70))
            g = QRadialGradient(d / 2, d / 2, key[0])
            g.setColorAt(0.0, QColor(hi.red(), hi.green(), hi.blue(), 255))
            g.setColorAt(0.2, QColor(c.red(), c.green(), c.blue(), 190))
            g.setColorAt(0.6, QColor(c.red(), c.green(), c.blue(), 60))
            g.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            q.setBrush(QBrush(g))
            q.setPen(Qt.PenStyle.NoPen)
            q.drawEllipse(QPointF(d / 2, d / 2), key[0], key[0])
            q.end()
            self._glow_cache[key] = pm
        return pm

    def _render_ambient(self, W: int, H: int, cx: float, cy: float,
                        fw: float, eq: float) -> QPixmap:
        """Pre-render the volumetric glow layer into a half-resolution pixmap
        once per (size, energy-bucket). The layer is pure soft gradient — the
        half-res render is visually identical and costs 1/4 the fill work."""
        sw, sh = max(1, W // 2), max(1, H // 2)
        pm = QPixmap(sw, sh)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.scale(sw / W, sh / H)   # draw in widget coords, rasterised at 0.5×

        glow_r = fw * 0.46
        gi = 22 + int(eq * 30)
        q.setBrush(QBrush(_radial(cx, cy, glow_r, [
            (0.0,  QColor(*_mix(C.BLUE_T, _WHITE_T, 0.45), gi)),
            (0.35, QColor(*C.BLUE_T, max(0, gi - 5))),
            (0.75, QColor(*C.GREEN_T, max(0, gi - 12))),
            (1.0,  QColor(*C.GREEN_T, 0)),
        ])))
        q.setPen(Qt.PenStyle.NoPen)
        q.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        side_r = fw * 0.5
        q.setBrush(QBrush(_radial(cx - fw * 0.24, cy + fw * 0.10, side_r, [
            (0.0, QColor(*C.BLUE_T, 14 + int(eq * 12))),
            (1.0, QColor(*C.BLUE_T, 0)),
        ])))
        q.drawEllipse(QPointF(cx, cy), side_r, side_r)
        q.setBrush(QBrush(_radial(cx + fw * 0.24, cy + fw * 0.10, side_r, [
            (0.0, QColor(*C.GREEN_T, 12 + int(eq * 12))),
            (1.0, QColor(*C.GREEN_T, 0)),
        ])))
        q.drawEllipse(QPointF(cx, cy), side_r, side_r)
        q.end()
        return pm

    def _make_dot_sprite(self, sb: int, cb: int, eb: int) -> QPixmap:
        """Pre-render a soft round particle sprite, colour-bucketed by
        (size, blend, energy) — replaces the per-particle AA ellipse."""
        d = sb * 2 + 4
        pm = QPixmap(d, d)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        blend = cb / 7.0
        r_, g_, b_ = _orb_tint(blend, eb)
        c = QColor(r_, g_, b_)
        hi = QColor(min(255, r_ + 70), min(255, g_ + 70), min(255, b_ + 70))
        grad = QRadialGradient(d / 2, d / 2, sb + 1)
        grad.setColorAt(0.0, QColor(hi.red(), hi.green(), hi.blue(), 255))
        grad.setColorAt(0.45, QColor(c.red(), c.green(), c.blue(), 235))
        grad.setColorAt(0.75, QColor(c.red(), c.green(), c.blue(), 110))
        grad.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
        q.setBrush(QBrush(grad))
        q.setPen(Qt.PenStyle.NoPen)
        q.drawEllipse(QPointF(d / 2, d / 2), sb, sb)
        q.end()
        return pm

    def _step(self):
        self._tick += 1

        # The orb moves only while AURON's voice is actually coming out of the
        # speakers (levels reported by the audio player). It stays calm while
        # the user talks, while AURON is thinking or downloading speech, and
        # while AURON's voice is paused because the user spoke over her.
        now = time.monotonic()
        voice_fresh = now - self._voice_at < 0.35
        voice = self.voice_level if voice_fresh else 0.0
        self._auron_audible = voice_fresh and voice > 0.0
        if self._auron_audible:
            target, drive_target, k_up = 0.45 + voice * 0.55, 0.0, 12.0
        else:
            target, drive_target, k_up = 0.0, 0.0, 9.0
        k = k_up if target >= self._energy else 5.0
        frame_seconds = max(self._tmr.interval() / 1000.0, 0.001)
        self._energy += (target - self._energy) * (1.0 - math.exp(-k * frame_seconds))
        if abs(target - self._energy) < 0.002:
            self._energy = target
        kd = 18.0 if drive_target >= self._drive else 4.0
        self._drive += (drive_target - self._drive) * (1.0 - math.exp(-kd * frame_seconds))

        e = self._energy
        d = self._drive

        if self.reactor:
            self._step_reactor(now, voice_fresh, voice, frame_seconds)
        should_be_idle = e < 0.05 and d < 0.02 and self._rx_level < 0.03
        if should_be_idle != self._idle_mode:
            self._idle_mode = should_be_idle
            # Keep the orb responsive while leaving more UI-thread time for
            # input, audio state changes, and the rest of the dashboard.
            self._tmr.setInterval(self._IDLE_MS if should_be_idle else self._ACTIVE_MS)

        # Advance only this center HUD's animation clock: slow while idle,
        # close to real time while AURON speaks, and faster still while the user
        # speaks. The rest of the interface is not tied to this clock.
        self._motion_time += (self._tmr.interval() / 1000.0) * (0.08 + e * 1.08 + d * 1.6)

        speed = 0.18 + e * 3.75 + d * 4.5
        # steady spin + a slow organic wander so the shell never reads as rigid
        self._rot_y += 0.005 * speed + 0.0012 * math.sin(self._motion_time * 0.2)
        self._rot_x += 0.002 * speed + 0.0006 * math.cos(self._motion_time * 0.26)

        # live voice level, smoothed — pulses the core bloom with each syllable
        self._pulse += ((voice if self._auron_audible else 0.0) - self._pulse) * 0.45

        # orbit sparks: a lazy drift at idle, whipping round while AURON speaks
        ow = (self._tmr.interval() / 1000.0) * (0.22 + e * 1.6)
        for o in self._orbit:
            o["a"] += o["w"] * ow

        # halo dust: drifts slowly outward, fades, respawns near the shell
        mote_k = 1.0 + e * 2.5
        for i, m in enumerate(self._motes):
            m["r"] += m["vr"] * mote_k
            m["ang"] += m["va"] * mote_k
            m["life"] -= 0.004 * mote_k
            if m["life"] <= 0 or m["r"] > 0.5:
                self._motes[i] = self._new_mote()

        # sparks thrown off the shell — a faint trickle at idle, a steady
        # spray while speaking (several per frame at peak), hard-capped
        rate = 0.04 + e * 0.9
        n_new = int(rate) + (1 if random.random() < rate - int(rate) else 0)
        n_new = min(n_new, self._MAX_BURST - len(self._burst_particles))
        for _ in range(max(0, n_new)):
            theta = random.uniform(0, 2 * math.pi)
            phi = math.acos(2 * random.uniform(0, 1) - 1)
            speed_out = random.uniform(1.2, 2.4) + random.uniform(2.0, 5.0) * e
            self._burst_particles.append({
                "x": math.sin(phi) * math.cos(theta),
                "y": math.sin(phi) * math.sin(theta),
                "z": math.cos(phi),
                "vx": math.sin(phi) * math.cos(theta) * speed_out,
                "vy": math.sin(phi) * math.sin(theta) * speed_out,
                "vz": math.cos(phi) * speed_out,
                "life": 1.0,
                "size": random.uniform(1.4, 4.2),
                "color_blend": random.uniform(0, 1),
            })

        dt = 0.033
        decay = 0.022 + e * 0.035
        alive = []
        for bp in self._burst_particles:
            bp["life"] -= decay
            if bp["life"] <= 0:
                continue
            bp["x"] += bp["vx"] * dt
            bp["y"] += bp["vy"] * dt
            bp["z"] += bp["vz"] * dt
            alive.append(bp)
        self._burst_particles = alive

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0

        self.update()
