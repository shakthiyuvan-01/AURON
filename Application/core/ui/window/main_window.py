"""AURON's main window. It lays out the parts and routes signals to them."""
from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QMainWindow, QMessageBox, QVBoxLayout, QWidget,
)

from core.ui.ambient import _AmbientGlow
from core.ui.answer_card import _AnswerCard
from core.ui.buttons import _PanelToggle
from core.ui.clipboard_panel import ClipboardPanel
from core.ui.device_overlays import HandControlOverlay, SmartHomeOverlay
from core.ui.dialog import GlassDialog, center_over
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


_FIRST_SIZE = 1180, 760
_SMALLEST = 900, 620


class MainWindow(
        HeaderFooter, SettingsControl, SidePanels, Commands, Content, Devices, FirstRun,
        QMainWindow):
    _log_sig     = pyqtSignal(str)
    _state_sig   = pyqtSignal(str)
    _invoke_sig  = pyqtSignal(object)   # run a callable on the Qt thread
    _provider_sig = pyqtSignal(str)
    _content_sig = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _confirm_sig = pyqtSignal(str, str)   # (title, detail) — user approval gate

    def __init__(self):
        super().__init__()
        self.setWindowTitle("AURON")
        self.setMinimumSize(*_SMALLEST)
        frame = QRect(QPoint(), QSize(*_FIRST_SIZE))
        frame.moveCenter(QApplication.primaryScreen().availableGeometry().center())
        self.setGeometry(frame)

        # What main.py and app.py plug in. Each stays None until then.
        self.on_text_command = None      # (text)
        self.on_remote_clicked = None    # () -> the fields of remote_overlay.Pairing, or None
        self.on_forget_phones = None     # () -> how many phones were unpaired
        self.on_screen_captured = None   # (image bytes, mime type)
        self.on_live_screen = None       # (image bytes, mime type)
        self.on_interrupt = None         # ()
        self.on_hand_gesture = None      # (), switches gesture control on or off
        self.on_onboarded = None         # (greeting)

        self._muted = False
        self._gesture_active = False
        self._current_file: str | None = None
        self._pending_greeting = ""
        # Dialogs and the shades behind them, while they are open.
        self._overlay: QWidget | None = None           # onboarding, or the missing key
        self._onboard_dim: QWidget | None = None
        self._settings_overlay: SettingsOverlay | None = None
        self._settings_dim: QWidget | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._smart_home_overlay: SmartHomeOverlay | None = None
        self._hand_control_overlay: HandControlOverlay | None = None
        self._face_lock: QWidget | None = None

        self._lay_out()
        self._connect_signals()
        self._metric_tmr = self._repeat(2000, self._update_metrics)
        self._clock_tmr = self._repeat(1000, self._tick_clock)
        self._open_first_screen()
        for keys, action in (("F4", self._toggle_mute),
                             ("F11", self._toggle_fullscreen),
                             ("Ctrl+Shift+M", self._toggle_mouse_control)):
            QShortcut(QKeySequence(keys), self, activated=action)

    def _lay_out(self):
        """Header, then the HUD between its two side panels, then the footer."""
        page = QWidget()
        page.setStyleSheet(f"background: {C.BG};")
        self.setCentralWidget(page)
        self._ambient = _AmbientGlow(page)
        self._ambient.lower()

        self.hud = HudCanvas()
        self._sys_card = SysStatusCard()
        self._content_panel = self._build_content_panel()
        middle = QVBoxLayout()
        middle.setSpacing(8)
        middle.addWidget(self.hud, 1)
        middle.addWidget(self._sys_card)
        middle.addWidget(self._content_panel)

        self._left_panel = self._build_left_panel()
        self._right_panel = self._build_right_panel()
        across = QHBoxLayout()
        across.setSpacing(0)
        across.addWidget(self._left_panel)
        across.addLayout(middle, 1)
        across.addWidget(self._right_panel)

        rows = QVBoxLayout(page)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        rows.addWidget(self._build_header())
        rows.addLayout(across, 1)
        rows.addWidget(self._build_footer())

        # The side panels start closed, so the HUD has the room. A glass tab half way
        # down each edge of the HUD opens its panel and closes it again.
        self._left_toggle = self._panel_tab("left", "Controls", "layout")
        self._right_toggle = self._panel_tab("right", "Activity", "list")
        self._answer_card = _AnswerCard(self.hud)
        self.hud.installEventFilter(self)
        self._set_side_panel("left", False)
        self._set_side_panel("right", False)
        if self.hud.reactor:
            self._ambient.state_fn = self.hud._reactor_state

    def _panel_tab(self, side: str, label: str, icon: str) -> _PanelToggle:
        tab = _PanelToggle(side, label, icon, self.hud)
        tab.clicked.connect(lambda: self._toggle_side_panel(side))
        return tab

    def _connect_signals(self):
        """Everything that other threads may ask for arrives here as a signal."""
        for signal, action in ((self._log_sig, self._log.append_log),
                               (self._log_sig, self._show_answer_card),
                               (self._state_sig, self._apply_state),
                               (self._invoke_sig, lambda call: call()),
                               (self._provider_sig, self._apply_ai_provider),
                               (self._content_sig, self._show_content),
                               (self._confirm_sig, self._open_confirmation)):
            signal.connect(action)
        self._clipboard_panel = ClipboardPanel()
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._offer_clipboard)

    def _repeat(self, every_ms: int, action) -> QTimer:
        """Call ``action`` now, and again every ``every_ms``."""
        timer = QTimer(self, interval=every_ms)
        timer.timeout.connect(action)
        timer.start()
        action()
        return timer

    def _open_first_screen(self):
        """The lock screen, onboarding or the key screen, if this start needs one."""
        from core import face_lock
        self._ready = self._check_config() and not self._needs_onboarding()
        lock = face_lock.lock_mode()       # off by default (Settings > Security)
        self._unlocked = lock == "off"
        if not self._unlocked:
            self._show_face_lock(lock)
        elif not self._ready:
            self._show_setup()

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
        area = self.centralWidget().rect()
        for cover in (self._ambient, self._face_lock, self._settings_dim):
            if cover is not None:
                cover.setGeometry(area)
        for dialog in (self._overlay, self._remote_overlay, self._smart_home_overlay,
                       self._hand_control_overlay):
            if isinstance(dialog, GlassDialog):
                dialog.recenter()
        if self._settings_overlay is not None:
            center_over(self._settings_overlay,
                        QSize(SettingsOverlay._OW, SettingsOverlay._OH))
        self._layout_onboarding()
        toast = getattr(self, "_update_toast", None)      # app.py adds it after the window
        if toast is not None and toast.isVisible():
            toast.reposition()

    def eventFilter(self, obj, event):
        if event.type() == event.Type.Resize and obj is getattr(self, "hud", None):
            self._place_hud_overlays()
        if (event.type() == event.Type.Resize and obj is self.centralWidget()
                and getattr(self, "_onboard_dim", None) is not None):
            self._layout_onboarding()
        return super().eventFilter(obj, event)
