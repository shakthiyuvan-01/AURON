"""Part of MainWindow: the start-up lock, onboarding and the missing-key screen."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QShortcut
from PyQt6.QtWidgets import QWidget

from core.ui.paths import API_FILE, CONFIG_DIR
from core.ui.setup_overlay import SetupOverlay


class FirstRun:
    """The start-up lock, onboarding and the missing-key screen.

    Needs: _apply_state.
    """

    def _check_config(self) -> bool:
        if not API_FILE.exists(): return False
        try:
            from core.safe_store import read_json
            d = read_json(API_FILE)
            return bool(d.get("gemini_api_key")) and bool(d.get("os_system"))
        except Exception:
            return False

    def _set_covered(self, covered: bool):
        """While locked, nothing under the lock screen takes the keyboard either."""
        for w in self.centralWidget().findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if w is not self._face_lock:
                w.setEnabled(not covered)
        for sc in self.findChildren(QShortcut):
            sc.setEnabled(not covered)

    def _show_face_lock(self, mode: str):
        from core.face_lock_ui import FaceLockOverlay
        cw = self.centralWidget()
        ov = FaceLockOverlay(cw, mode)
        ov.setGeometry(cw.rect())
        ov.unlocked.connect(self._on_face_unlocked)
        self._face_lock = ov
        self._set_covered(True)
        # Shortcuts are created after this, at the end of __init__.
        QTimer.singleShot(0, lambda: self._set_covered(not self._unlocked))
        ov.start()

    def _on_face_unlocked(self, how: str):
        self._unlocked = True
        self._set_covered(False)
        if self._face_lock is not None:
            self._face_lock.hide()
            self._face_lock.deleteLater()
            self._face_lock = None
        from core.user_profile import address_name as _user_name
        msg = {
            "enrolled": f"SYS: Face enrolled. Welcome, {_user_name()}.",
            "face": f"SYS: Face verified. Welcome back, {_user_name()}.",
            "password": "SYS: Unlocked with password.",
        }.get(how)
        if msg:
            self._log.append_log(msg)
        self._show_setup_if_needed()

    @staticmethod
    def _needs_onboarding() -> bool:
        try:
            from core.onboarding import needs_onboarding
            return needs_onboarding()
        except Exception as e:
            print(f"[Onboarding] check failed: {e}")
            return False

    def _show_onboarding(self):
        """First-run (or reset) onboarding: keys, third API, profile, personality."""
        try:
            from core.onboarding_ui import OnboardingOverlay
        except Exception as e:
            print(f"[Onboarding] unavailable, falling back to key setup: {e}")
            self._show_key_setup()
            return
        if self._overlay:
            self._overlay.hide()
        cw = self.centralWidget()
        dim = QWidget(cw)
        dim.setStyleSheet("background: rgba(0, 0, 0, 150);")
        dim.setGeometry(cw.rect())
        dim.show()
        self._onboard_dim = dim
        ov = OnboardingOverlay(cw)
        ow = min(OnboardingOverlay._OW, cw.width() - 32)
        oh = min(OnboardingOverlay._OH, cw.height() - 32)
        ov.setGeometry((cw.width() - ow) // 2, (cw.height() - oh) // 2, ow, oh)
        ov.finished.connect(self._on_onboarding_done)
        ov.show()
        ov.raise_()
        self._overlay = ov
        # Keep the dim + card centred whenever the window resizes (the first
        # run can open before the window reaches its final size).
        cw.installEventFilter(self)
        self._log.append_log("SYS: Welcome! Let's set AURON up for you.")

    def _on_onboarding_done(self, profile: dict):
        if self._overlay:
            self._overlay.hide()
            self._overlay.deleteLater()
            self._overlay = None
        if self._onboard_dim:
            self._onboard_dim.hide()
            self._onboard_dim.deleteLater()
            self._onboard_dim = None
        from core.user_profile import greeting
        text = greeting()
        self._log.append_log(f"AURON: {text}")
        if self._ready and self.on_onboarded:
            # AURON was already running (onboarding was reset from Settings).
            self.on_onboarded(text)
        else:
            self._pending_greeting = text
        self._ready = True
        self._apply_state("LISTENING")

    def _layout_onboarding(self):
        cw = self.centralWidget()
        if self._onboard_dim is not None:
            self._onboard_dim.setGeometry(cw.rect())
        ov = self._overlay
        if ov is not None and type(ov).__name__ == "OnboardingOverlay":
            ow, oh = min(ov._OW, cw.width() - 32), min(ov._OH, cw.height() - 32)
            ov.setGeometry((cw.width() - ow) // 2, (cw.height() - oh) // 2, ow, oh)

    def reset_onboarding(self):
        """Settings -> Profile -> Reset onboarding."""
        from core.user_profile import reset_profile
        backup = reset_profile()
        if backup:
            self._log.append_log(f"SYS: Profile saved aside to {backup.name}; starting onboarding.")
        self._show_onboarding()

    def _show_setup_if_needed(self):
        """Onboarding or the missing Gemini key, or else the third API, which older installs lack."""
        from core import third_api
        if not self._ready:
            self._show_setup()
        elif third_api.should_ask():
            from core.ui.third_api_overlay import ThirdApiOverlay
            self._overlay = ThirdApiOverlay(self.centralWidget())
            self._overlay.closed.connect(lambda: setattr(self, "_overlay", None))
            self._overlay.open()

    def _show_setup(self):
        if self._needs_onboarding():
            self._show_onboarding()
            return
        self._show_key_setup()

    def _show_key_setup(self):
        self._overlay = SetupOverlay(self.centralWidget())
        self._overlay.done.connect(self._on_setup_done)
        self._overlay.open()

    def _on_setup_done(self, key: str, system: str):
        """Keep the key next to the other accounts' keys, and start."""
        from core.safe_store import update_json
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        update_json(API_FILE, {"gemini_api_key": key, "os_system": system})
        if self._overlay is not None:
            self._overlay.dismiss()
            self._overlay = None
        self._ready = True
        self._apply_state("LISTENING")
        self._log.append_log("SYS: Key saved. AURON is online.")
