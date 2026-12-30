"""JarvisUI: the one object the rest of AURON talks to. Its methods are safe on any thread."""
from __future__ import annotations

import sys
import time

from PyQt6.QtWidgets import QApplication

from core.ui.window.main_window import MainWindow


class _EventLoop:
    """What main.py calls ``ui.root``. ``mainloop`` runs until the window is closed."""

    def __init__(self, app: QApplication):
        self.mainloop = app.exec


class _WindowCallback:
    """An attribute of JarvisUI that main.py sets and MainWindow calls, under the same name."""

    def __set_name__(self, _owner, name):
        self._name = name

    def __get__(self, ui, _owner=None):
        return self if ui is None else getattr(ui._win, self._name)

    def __set__(self, ui, callback):
        setattr(ui._win, self._name, callback)


class JarvisUI:
    on_text_command = _WindowCallback()       # (text)
    on_remote_clicked = _WindowCallback()     # () -> the fields of remote_overlay.Pairing, or None
    on_forget_phones = _WindowCallback()      # () -> how many phones were unpaired
    on_screen_captured = _WindowCallback()    # (image bytes, mime type)
    on_live_screen = _WindowCallback()        # (image bytes, mime type)
    on_interrupt = _WindowCallback()          # ()
    on_hand_gesture = _WindowCallback()       # (), switches gesture control on or off

    def __init__(self):
        try:
            from core.branding import set_windows_app_id
            set_windows_app_id()
        except Exception:
            pass
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        self._app.setApplicationName("AURON")
        try:
            from core.branding import app_icon
            self._app.setWindowIcon(app_icon())
        except Exception as e:
            print(f"[Branding] icon not loaded: {e}")
        self._win = MainWindow()
        self._win.setWindowIcon(self._app.windowIcon())
        self._win.show()
        self.root = _EventLoop(self._app)
        # Self-updater: checks GitHub, downloads quietly, offers a restart.
        from core.update_toast import attach as _attach_updater
        self._updates = _attach_updater(self._win)
        self._win._update_toast = self._updates.toast if self._updates else None
        self._win._updates = self._updates

    def check_for_updates(self) -> None:
        """Manual check (e.g. from a voice command); shows the result as a toast."""
        if self._updates:
            self._win._invoke_sig.emit(self._updates.check_now)

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        # Widgets may only be touched on the Qt thread; callers are often workers.
        def _apply():
            if v != self._win._muted:
                self._win._toggle_mute()
        self._win._invoke_sig.emit(_apply)

    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()

    def notify_phone_connected(self) -> None:
        self._win._invoke_sig.emit(self._win.notify_phone_connected)

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def set_input_level(self, level: float):
        """Microphone loudness 0..1; makes the orb move fast while the user talks."""
        self._win.hud.set_mic_level(level)

    def set_output_level(self, level: float):
        """AURON's speech loudness 0..1; makes the orb pulse with the voice."""
        self._win.hud.set_voice_level(level)

    def set_ai_provider(self, provider: str):
        """Thread-safe update of the model badge in the AURON header."""
        self._win._provider_sig.emit(provider)

    def request_confirmation(self, title: str, detail: str):
        """Show a user-controlled confirmation dialog on the Qt thread."""
        self._win.request_confirmation(title, detail)

    def write_log(self, text: str):
        self._win._log_sig.emit(text)

    def notes_changed(self) -> None:
        """A note was saved or deleted by voice: refresh Settings > Notes if it is open."""
        def _apply():
            overlay = self._win._settings_overlay
            if overlay is not None:
                try:
                    overlay._refresh_notes()
                except RuntimeError:
                    pass
        self._win._invoke_sig.emit(_apply)

    def wait_for_api_key(self):
        while not (self._win._ready and self._win._unlocked):
            time.sleep(0.1)

    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:50000])

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        self.set_state("MUTED" if self.muted else "LISTENING")
