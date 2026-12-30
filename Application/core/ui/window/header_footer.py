"""Part of MainWindow: the bars at the top and bottom, and the figures shown in them."""
from __future__ import annotations

import time

import psutil
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core import telemetry
from core.ui.buttons import _IconButton
from core.ui.drawing import _font
from core.ui.icons import icon_pm
from core.ui.metrics import _metrics
from core.ui.status_cards import _HeaderCard, _StatusPill
from core.ui.theme import C


class HeaderFooter:
    """The bars at the top and bottom, and the figures shown in them.

    Needs: _on_settings.
    """

    def _update_metrics(self):
        snap = _metrics.snapshot()

        cpu = snap["cpu"]

        gpu = snap["gpu"]

        # uptime
        try:
            boot_t  = psutil.boot_time()
            elapsed = time.time() - boot_t
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            up_text = f"{h:02d}:{m:02d}"
            up_pct  = (elapsed % 86400) / 86400
        except Exception:
            up_text, up_pct = "--:--", 0.0

        # process count
        try:
            proc_count = len(psutil.pids())
        except Exception:
            proc_count = 0

        self._sys_card.update_data({
            "cpu": cpu, "gpu": gpu, "batt": snap["batt"], "stor": snap["stor"],
            "proc": f"{proc_count}", "up_text": up_text, "up_pct": up_pct,
        })

        reply, memory = telemetry.last_reply(), telemetry.memory_mb()
        if reply is not None:
            text = f"{reply * 1000:.0f} ms" if reply < 1 else f"{reply:.1f} s"
            self._header_cards["LAST REPLY"].set_value(text)
            self._reply_pill.setText(f"LAST REPLY  {text}")
        if memory:
            self._header_cards["AURON MEMORY"].set_value(
                f"{memory:.0f} MB" if memory < 1000 else f"{memory / 1024:.1f} GB")

    # ── Header ──────────────────────────────────────────────────────────────

    def _build_header(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(76)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(12)

        # Left: brand + version + online pill
        brand = QHBoxLayout(); brand.setSpacing(9)
        name_col = QVBoxLayout(); name_col.setSpacing(0)
        name = QLabel("AURON")
        name.setFont(_font(16, QFont.Weight.Bold))
        name.setStyleSheet(f"color: {C.WHITE}; background: transparent; letter-spacing: 2px;")
        name_col.addWidget(name)
        ver = QLabel("V1.0  ·  Made by Yuvan")
        ver.setFont(_font(8))
        ver.setStyleSheet(f"color: {C.MUTED}; background: transparent; letter-spacing: 0.4px;")
        name_col.addWidget(ver)
        brand.addLayout(name_col)
        brand.setAlignment(name_col, Qt.AlignmentFlag.AlignVCenter)
        brand.addSpacing(4)
        self._online_pill = _StatusPill()
        brand.addWidget(self._online_pill, alignment=Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(brand)
        lay.setAlignment(brand, Qt.AlignmentFlag.AlignVCenter)

        # Center: four floating glass stat cards
        cards = QHBoxLayout(); cards.setSpacing(8)
        self._header_cards = {}
        for icon, label, value in [
            ("sparkles", "AI MODEL", "Gemini"),
            ("zap",      "LAST REPLY", "--"),
            ("database", "AURON MEMORY", "--"),
            ("waveform", "VOICE",    "Iris"),
        ]:
            card = _HeaderCard(icon, label, value)
            if label == "AI MODEL":
                card.setToolTip("Shows the model used for AURON's latest reply: G = Gemini, X = Xkiro")
            self._header_cards[label] = card
            cards.addWidget(card, stretch=1)
        lay.addLayout(cards, stretch=1)
        lay.setAlignment(cards, Qt.AlignmentFlag.AlignVCenter)

        # Right: clock + date + settings
        right = QHBoxLayout(); right.setSpacing(10)
        clock_col = QVBoxLayout(); clock_col.setSpacing(0)
        self._clock_lbl = QLabel("00:00")
        self._clock_lbl.setFont(_font(22, QFont.Weight.DemiBold))
        self._clock_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 1px;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(_font(8))
        self._date_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._date_lbl)
        right.addLayout(clock_col)
        right.setAlignment(clock_col, Qt.AlignmentFlag.AlignVCenter)
        settings_btn = _IconButton("", "settings", color=C.TEXT_DIM, fixed_h=30, square=True)
        settings_btn.clicked.connect(self._on_settings)
        self._settings_btn = settings_btn
        right.addWidget(settings_btn, alignment=Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(right)
        lay.setAlignment(right, Qt.AlignmentFlag.AlignVCenter)
        return w

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M"))
        self._date_lbl.setText(time.strftime("%a %d %b"))

    def _build_footer(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(28)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(12)

        def _pill(txt, color=C.MUTED):
            l = QLabel(txt)
            l.setFont(_font(8))
            l.setStyleSheet(f"color: {color}; background: transparent; letter-spacing: 0.5px;")
            return l

        lay.addWidget(_pill("F4  MUTE"))
        lay.addWidget(_pill("F11  FULLSCREEN"))
        lay.addStretch()

        dot = QLabel()
        dot.setPixmap(icon_pm("circle", C.GREEN, 7))
        lay.addWidget(dot)
        lay.addWidget(_pill("ACTIVE", C.GREEN))
        self._reply_pill = _pill("", C.BLUE)
        lay.addWidget(self._reply_pill)
        lay.addStretch()

        ver = QLabel("AURON  V1.0")
        ver.setFont(_font(8))
        ver.setStyleSheet(f"color: {C.MUTED}; background: transparent; letter-spacing: 1px;")
        lay.addWidget(ver)
        return w

    def _apply_state(self, state: str):
        self.hud.state    = state
        self.hud.speaking = (state == "SPEAKING")

    def _apply_ai_provider(self, provider: str):
        name = (provider or "").strip().lower()
        if name in {"gemini", "google", "google gemini"}:
            value = "Gemini"
        elif name in {"xkiro", "xkıro"}:
            value = "Xkiro"
        elif name in {"local_gguf", "local", "llama", "llama.cpp"}:
            value = "Local model"
        elif name:
            value = name.replace("_", " ").title()
        else:
            value = "—"
        card = getattr(self, "_header_cards", {}).get("AI MODEL")
        if card:
            card.set_value(value)
