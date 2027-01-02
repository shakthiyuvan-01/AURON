"""The Smart Home and hand-control dialogs."""
from __future__ import annotations

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QFont
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from core.ui.buttons import _IconButton
from core.ui.dialog import GlassDialog, center_over
from core.ui.drawing import _font
from core.ui.icons import icon_pm
from core.ui.theme import C


class SmartHomeOverlay(GlassDialog):
    """The Smart Home page in a dialog."""

    SIZE = QSize(980, 640)

    def __init__(self, parent=None):
        super().__init__(parent)
        from smart_home_page import SmartHomePage
        room = QVBoxLayout(self)
        room.setContentsMargins(12, 12, 12, 12)
        room.addWidget(SmartHomePage())


class HandControlOverlay(GlassDialog):
    """Full-window AURON Hand Control — embeds the barehands air-board stage.

    The stage (hand-tracked 3D notes/3D-models board) is served by the external
    barehands server; AURON brands it (ring = AURON) and points its orbs at the
    active user's per-user folder. We render it inside a QWebEngineView so it
    is a true in-app panel (Approach A). barehands code is NOT copied into AURON.
    """

    BACKGROUND = "rgba(8, 9, 11, 246)"

    def __init__(self, user: str, parent=None):
        super().__init__(parent)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # ── Header (AURON brand, status, close) ──
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        chip = QLabel()
        chip.setPixmap(icon_pm("hand-control", C.PRI, 18))
        hdr.addWidget(chip)
        t = QLabel("HAND CONTROL")
        t.setFont(_font(12, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 1.5px;")
        hdr.addWidget(t)
        s = QLabel(f"Air-board for {user} — allow camera, then use your hands")
        s.setFont(_font(9))
        s.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        hdr.addWidget(s)
        hdr.addStretch()
        self._status = QLabel("connecting…")
        self._status.setFont(_font(8, QFont.Weight.DemiBold))
        self._status.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        hdr.addWidget(self._status)
        x_btn = _IconButton("", "x", color=C.TEXT_MED, fixed_h=26, square=True)
        x_btn.clicked.connect(self.dismiss)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        # ── Web view (the barehands stage) ──
        self._view = QWebEngineView()
        self._view.setStyleSheet("border-radius: 16px; background: #050505;")
        self._view.page().loadFinished.connect(self._on_load)
        lay.addWidget(self._view, stretch=1)

        self._user = user
        from core.hand_control_bridge import HandControlBridge
        self._bridge = HandControlBridge()
        self._load_stage()

    def _load_stage(self):
        from PyQt6.QtCore import QUrl
        from core import permissions
        off = permissions.off_message(permissions.CAMERA)
        if off:
            self._status.setText(off)
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return
        if not self._bridge.write_config(self._user):
            self._status.setText("barehands not found at D:/barehands")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return
        self._bridge.start_server()
        self._bridge.set_state("idle")
        self._view.setUrl(QUrl(self._bridge.server_url("stage")))

    def _on_load(self, ok: bool):
        if ok:
            self._status.setText("live — camera ready")
            self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
            self._bridge.set_state("listening")
        else:
            self._status.setText("stage failed to load")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")

    def set_ring_state(self, state: str):
        """Let AURON drive the ring (its face on the board)."""
        self._bridge.set_state(state)

    def recenter(self) -> None:
        """Fill the window, but for a margin."""
        center_over(self, self.parentWidget().size() - QSize(48, 48))

    def dismiss(self) -> None:
        self._bridge.set_state("idle")
        super().dismiss()          # deleting the web view also lets go of the camera
