"""AURON's main window. It lays out the parts and routes signals to them."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QMainWindow, QMessageBox, QSizePolicy, QVBoxLayout, QWidget,
)

from core.ui.ambient import _AmbientGlow
from core.ui.answer_card import _AnswerCard
from core.ui.buttons import _PanelToggle
from core.ui.clipboard_panel import ClipboardPanel
from core.ui.hud.canvas import HudCanvas
from core.ui.remote_overlay import RemoteKeyOverlay
from core.ui.settings.overlay import SettingsOverlay
from core.ui.status_cards import SysStatusCard
from core.ui.theme import C
from core.ui.window.commands import Commands
from core.ui.window.content import Content
from core.ui.window.devices import Devices
from core.ui.window.first_run import FirstRun
from core.ui.window.header_footer import HeaderFooter
from core.ui.window.settings_control import SettingsControl
from core.ui.window.side_panels import SidePanels


_DEFAULT_W, _DEFAULT_H = 1180, 760
_MIN_W,     _MIN_H     = 900, 620


class MainWindow(
        HeaderFooter, SettingsControl, SidePanels, Commands, Content, Devices, FirstRun,
        QMainWindow):
    _log_sig     = pyqtSignal(str)
    _state_sig   = pyqtSignal(str)
    _invoke_sig  = pyqtSignal(object)   # run a callable on the Qt thread
    _provider_sig = pyqtSignal(str)
    _content_sig = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _clipboard_sig = pyqtSignal(str)      # clipboard text changed (thread-safe)
    _confirm_sig = pyqtSignal(str, str)   # (title, detail) — user approval gate

    def __init__(self, face_path: str):
        super().__init__()
        self.setWindowTitle("I.R.A — V1.0")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width()  - _DEFAULT_W) // 2,
            (screen.height() - _DEFAULT_H) // 2,
        )

        self.on_text_command  = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_forget_phones  = None   # callable: () -> int
        self.on_screen_captured = None  # callable: (image_bytes, mime) -> None
        self.on_interrupt       = None  # callable: () -> None
        self.on_live_screen     = None  # callable: (image_bytes, mime) -> None
        self.on_hand_gesture    = None  # callable: () -> None (toggle gesture control)
        self._muted           = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._settings_overlay: SettingsOverlay | None = None

        # ── Clipboard intelligence panel (Mark-L) ─────────────────────────
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        try:
            QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)
        except Exception:
            pass
        self._settings_dim: QWidget | None = None
        self._gesture_active  = False

        central = QWidget()
        central.setStyleSheet(f"background: {C.BG};")
        self.setCentralWidget(central)

        self._ambient = _AmbientGlow(central)
        self._ambient.lower()

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self._left_panel = self._build_left_panel()
        body.addWidget(self._left_panel, stretch=0)

        # Center column: HUD on top + system status + content panel below
        _center = QWidget()
        _center.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        _center_lay = QVBoxLayout(_center)
        _center_lay.setContentsMargins(0, 0, 0, 0)
        _center_lay.setSpacing(8)
        self.hud = HudCanvas(face_path)
        if self.hud.reactor:
            self._ambient.state_fn = self.hud._reactor_state
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        _center_lay.addWidget(self.hud, stretch=1)

        self._sys_card = SysStatusCard()
        _center_lay.addWidget(self._sys_card)

        self._content_panel = self._build_content_panel()
        _center_lay.addWidget(self._content_panel)
        body.addWidget(_center, stretch=5)

        self._right_panel = self._build_right_panel()
        body.addWidget(self._right_panel, stretch=0)

        root.addLayout(body, stretch=1)
        root.addWidget(self._build_footer())

        # Side panels start closed so the HUD fills the window. A glass tab on
        # each edge of the HUD (half way down) opens its panel; press again to close.
        self._left_toggle = _PanelToggle("left", "Controls", "layout", self.hud)
        self._left_toggle.clicked.connect(lambda: self._toggle_side_panel("left"))
        self._right_toggle = _PanelToggle("right", "Activity", "list", self.hud)
        self._right_toggle.clicked.connect(lambda: self._toggle_side_panel("right"))
        self._answer_card = _AnswerCard(self.hud)
        self.hud.installEventFilter(self)
        self._set_side_panel("left", False)
        self._set_side_panel("right", False)

        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()

        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        self._log_sig.connect(self._log.append_log)
        self._log_sig.connect(self._show_answer_card)
        self._state_sig.connect(self._apply_state)
        self._invoke_sig.connect(lambda fn: fn())
        self._provider_sig.connect(self._apply_ai_provider)
        self._content_sig.connect(self._show_content)
        self._confirm_sig.connect(self._open_confirmation)

        self._overlay: QWidget | None = None
        self._onboard_dim: QWidget | None = None
        self.on_onboarded = None          # callable(greeting) set by main.py
        self._pending_greeting = ""
        self._ready = self._check_config() and not self._needs_onboarding()
        # The lock is optional and off by default (Settings → Security).
        from core import face_lock
        self._face_lock: QWidget | None = None
        self._unlocked = face_lock.lock_mode() == "off"
        if not self._unlocked:
            self._show_face_lock(face_lock.lock_mode())
        elif not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_mouse = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        sc_mouse.activated.connect(self._toggle_mouse_control)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def request_confirmation(self, title: str, detail: str):
        """Queue a native confirmation dialog from any worker thread."""
        self._confirm_sig.emit(title, detail)

    def _open_confirmation(self, title: str, detail: str):
        from core.confirm import resolve, TIMEOUT_SECONDS

        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setWindowTitle("AURON — Confirm action")
        # Plain text: as HTML, a command could hide part of itself from the person approving it.
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(title)
        dialog.setInformativeText(detail)
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.button(QMessageBox.StandardButton.Yes).setText("CONFIRM")
        dialog.button(QMessageBox.StandardButton.No).setText("CANCEL")
        dialog.setStyleSheet(f"""
            QMessageBox {{ background: {C.BG}; color: {C.TEXT}; }}
            QLabel {{ color: {C.TEXT}; min-width: 420px; }}
            QPushButton {{ min-width: 104px; min-height: 34px; padding: 0 12px;
                border-radius: 8px; color: {C.TEXT}; background: #182126;
                border: 1px solid rgba(255,255,255,0.14); }}
            QPushButton:hover {{ border-color: {C.PRI}; }}
        """)
        expiry = QTimer(dialog)
        expiry.setSingleShot(True)
        expiry.timeout.connect(dialog.reject)
        expiry.start(int(TIMEOUT_SECONDS * 1000))
        accepted = dialog.exec() == QMessageBox.StandardButton.Yes
        resolve(accepted)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        toast = getattr(self, '_update_toast', None)
        if toast is not None and toast.isVisible():
            toast.reposition()
        if hasattr(self, '_ambient'):
            self._ambient.setGeometry(cw.rect())
        if getattr(self, '_face_lock', None) is not None:
            self._face_lock.setGeometry(cw.rect())
        if self._overlay and self._overlay.isVisible():
            ow, oh = 460, 420
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._settings_dim and self._settings_dim.isVisible():
            self._settings_dim.setGeometry(cw.rect())
        if getattr(self, "_onboard_dim", None) is not None:
            self._layout_onboarding()
        if self._settings_overlay and self._settings_overlay.isVisible():
            ow, oh = SettingsOverlay._OW, SettingsOverlay._OH
            self._settings_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )

    def eventFilter(self, obj, event):
        if event.type() == event.Type.Resize and obj is getattr(self, "hud", None):
            self._place_hud_overlays()
        if (event.type() == event.Type.Resize and obj is self.centralWidget()
                and getattr(self, "_onboard_dim", None) is not None):
            self._layout_onboarding()
        return super().eventFilter(obj, event)
