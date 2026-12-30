"""The Smart Home and hand-control dialogs."""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.ui.buttons import _IconButton
from core.ui.drawing import _add_glass_shadow, _font
from core.ui.icons import icon_pm
from core.ui.theme import C


class SmartHomeOverlay(QWidget):
    closed = pyqtSignal()

    _OW, _OH = 980, 640

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SmartHomeOverlay {{
                background: rgba(10, 11, 13, 242);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=40, alpha=160)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(0)
        from smart_home_page import SmartHomePage
        self._page = SmartHomePage()
        lay.addWidget(self._page, 1)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._do_close()
        else:
            super().keyPressEvent(event)

    def _do_close(self):
        self.closed.emit()
        self.close()


class HandControlOverlay(QWidget):
    """Full-window AURON Hand Control — embeds the barehands air-board stage.

    The stage (hand-tracked 3D notes/3D-models board) is served by the external
    barehands server; AURON brands it (ring = AURON) and points its orbs at the
    active user's per-user folder. We render it inside a QWebEngineView so it
    is a true in-app panel (Approach A). barehands code is NOT copied into AURON.
    """

    closed = pyqtSignal()

    def __init__(self, user: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            HandControlOverlay {{
                background: rgba(8, 9, 11, 246);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=44, alpha=170)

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
        x_btn.clicked.connect(self._do_close)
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

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._do_close()
        else:
            super().keyPressEvent(event)

    def _do_close(self):
        self._bridge.set_state("idle")
        self.closed.emit()
        self.close()
