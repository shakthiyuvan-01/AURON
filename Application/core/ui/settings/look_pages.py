"""Part of SettingsOverlay: the Appearance and Performance pages."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QColorDialog, QHBoxLayout, QLabel, QPushButton

from core.ui.drawing import _font
from core.ui.theme import C, _THEME, _hex_rgb


class LookPages:
    """The Appearance and Performance pages.

    Needs: _choice, _ghost_btn, _make_field, _page, _page_title.
    """

    # (label, hex) swatches offered for each accent
    _ACCENT_PRESETS = [
        ("Cyan", "#00AFFF"), ("Violet", "#8B5CF6"), ("Magenta", "#E040FB"),
        ("Amber", "#FFB300"), ("Coral", "#FF5A5F"), ("Ice", "#9AD8FF"),
    ]
    _ACCENT2_PRESETS = [
        ("Mint", "#00FF88"), ("Teal", "#14E0C8"), ("Lime", "#B6FF3B"),
        ("Gold", "#FFD54A"), ("Rose", "#FF7AB6"), ("Sky", "#4FC3F7"),
    ]
    _QUALITY = [("low", "Low — 450 particles (lightest)"),
                ("balanced", "Balanced — 900 particles"),
                ("high", "High — 1400 particles")]
    _FPS = [("saver", "Battery saver — 10 / 20 fps"),
            ("balanced", "Balanced — 15 / 30 fps"),
            ("smooth", "Smooth — 30 / 60 fps")]
    _MODES = [("cloud", "Cloud first — Gemini, then xKiro, then Sandbase"),
              ("local", "Local first — your own GGUF model, then cloud")]

    # ── Appearance ────────────────────────────────────────────────────────

    def _build_appearance_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "APPEARANCE",
            "Colours of the HUD orb, buttons, highlights and glow. Applied the next time AURON starts."))

        self._accent_val = C.BLUE
        self._accent2_val = C.GREEN
        box, bl = self._make_field("palette", "PRIMARY ACCENT", "Buttons, highlights, AI chat and the orb's main colour")
        self._accent_swatches = self._swatch_row(bl, self._ACCENT_PRESETS, "accent")
        lay.addWidget(box)

        box, bl = self._make_field("palette", "SECONDARY ACCENT", "Speaking state, success messages and the orb's second colour")
        self._accent2_swatches = self._swatch_row(bl, self._ACCENT2_PRESETS, "accent2")
        lay.addWidget(box)

        box, bl = self._make_field("eye", "PREVIEW")
        self._preview = QLabel()
        self._preview.setFixedHeight(64)
        bl.addWidget(self._preview)
        reset = self._ghost_btn("RESET TO DEFAULT COLOURS")
        reset.clicked.connect(lambda: self._set_accents("#00AFFF", "#00FF88"))
        r = QHBoxLayout(); r.addWidget(reset); r.addStretch(1)
        bl.addLayout(r)
        lay.addWidget(box)
        lay.addStretch(1)
        self._refresh_swatches()

    def _swatch_row(self, layout, presets, which):
        row = QHBoxLayout(); row.setSpacing(8)
        buttons = []
        for name, hexv in presets:
            b = QPushButton()
            b.setFixedSize(34, 34)
            b.setToolTip(f"{name}  {hexv}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setProperty("hex", hexv)
            b.clicked.connect(lambda _, h=hexv, w=which: self._pick_accent(w, h))
            row.addWidget(b)
            buttons.append(b)
        custom = self._ghost_btn("CUSTOM…")
        custom.clicked.connect(lambda _, w=which: self._custom_accent(w))
        row.addWidget(custom)
        hexlbl = QLabel()
        hexlbl.setFont(_font(11, QFont.Weight.DemiBold))
        row.addWidget(hexlbl)
        row.addStretch(1)
        layout.addLayout(row)
        return buttons, hexlbl

    def _pick_accent(self, which, hexv):
        if which == "accent":
            self._accent_val = hexv.upper()
        else:
            self._accent2_val = hexv.upper()
        self._refresh_swatches()

    def _custom_accent(self, which):
        cur = self._accent_val if which == "accent" else self._accent2_val
        col = QColorDialog.getColor(QColor(cur), self, "Pick a colour")
        if col.isValid():
            self._pick_accent(which, col.name())

    def _set_accents(self, a, a2):
        self._accent_val, self._accent2_val = a.upper(), a2.upper()
        self._refresh_swatches()

    def _refresh_swatches(self):
        for (buttons, lbl), cur in ((self._accent_swatches, self._accent_val),
                                    (self._accent2_swatches, self._accent2_val)):
            for b in buttons:
                h = b.property("hex")
                sel = h.upper() == cur.upper()
                b.setStyleSheet(
                    f"QPushButton {{ background: {h}; border-radius: 17px;"
                    f" border: {'3px solid #FFFFFF' if sel else '1px solid rgba(255,255,255,0.15)'}; }}"
                    f"QPushButton:hover {{ border: 2px solid rgba(255,255,255,0.7); }}")
            lbl.setText(cur.upper())
            lbl.setStyleSheet(f"color: {cur}; background: transparent; padding-left: 6px;")
        a, a2 = _hex_rgb(self._accent_val), _hex_rgb(self._accent2_val)
        self._preview.setStyleSheet(
            "border-radius: 12px; border: 1px solid rgba(255,255,255,0.08);"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
            f" stop:0 rgba({a[0]},{a[1]},{a[2]},0.35), stop:0.5 rgba(11,12,15,0.9),"
            f" stop:1 rgba({a2[0]},{a2[1]},{a2[2]},0.30));")
        self._preview.setText(
            f"<span style='color:{self._accent_val};font-weight:600'>● LISTENING</span>"
            f"&nbsp;&nbsp;&nbsp;<span style='color:{self._accent2_val};font-weight:600'>● SPEAKING</span>")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

    # ── Performance ───────────────────────────────────────────────────────

    def _build_performance_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "PERFORMANCE",
            "Trade visual detail and voice quality for speed. HUD changes apply as soon as you save."))

        box, bl = self._make_field("sparkles", "HUD ORB DETAIL", "Fewer particles = less CPU on slower PCs")
        self._perf_quality = self._choice(self._QUALITY, _THEME.get("hud_quality"))
        bl.addWidget(self._perf_quality)
        lay.addWidget(box)

        box, bl = self._make_field("activity", "HUD FRAME RATE", "Idle / while AURON speaks")
        self._perf_fps = self._choice(self._FPS, _THEME.get("hud_fps"))
        bl.addWidget(self._perf_fps)
        lay.addWidget(box)

        box, bl = self._make_field("sunrise", "BACKGROUND GLOW", "The coloured light behind the HUD")
        self._perf_glow = self._choice([(True, "On"), (False, "Off — flat black, lighter")],
                                       bool(_THEME.get("ambient_glow", True)))
        bl.addWidget(self._perf_glow)
        lay.addWidget(box)

        box, bl = self._make_field("server", "AI BRAIN ORDER",
                                   "Which brain answers first. Local needs llama-server and a GGUF model file.")
        self._perf_mode = self._choice(self._MODES, "cloud")
        bl.addWidget(self._perf_mode)
        lay.addWidget(box)

        box, bl = self._make_field("speaker", "VOICE ENGINE", "How AURON's replies are spoken")
        self._perf_engine = self._choice(self._ENGINES, "kokoro")
        bl.addWidget(self._perf_engine)
        lay.addWidget(box)

        box, bl = self._make_field("timer", "CLOUD VOICE WAIT",
                                   "How long to wait for Gemini voice before the local voice takes over")
        self._perf_wait = self._choice(self._VOICE_WAIT, 2.5)
        bl.addWidget(self._perf_wait)
        lay.addWidget(box)
        lay.addStretch(1)
