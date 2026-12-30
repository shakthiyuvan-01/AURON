"""Part of MainWindow: what the buttons, the text box and a dropped file do."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from core.ui.file_drop import _FILE_ICONS, _file_category, _fmt_size


class Commands:
    """What the buttons, the text box and a dropped file do.

    Needs: _apply_state, _open_hand_control, _open_smart_home, _style_mouse_btn,
    _style_mute_btn.
    """

    def _run_text(self, command: str):
        """Run a text command on a worker thread; log failures instead of dying
        silently (thread exceptions would otherwise vanish into the void)."""

        def _work():
            try:
                self.on_text_command(command)
            except Exception as e:
                self._log.append_log(f"SYS: Command failed — {type(e).__name__}: {e}")

        threading.Thread(target=_work, daemon=True).start()

    def _on_feature_command(self, command: str):
        self._log.append_log(f"CMD: {command}")

        if command == "[STOP]":
            if self.on_interrupt:
                threading.Thread(target=self.on_interrupt, daemon=True).start()
            return
        elif command == "[TOGGLE_MUTE]":
            self._toggle_mute()
            return
        elif command == "[LIVE_SCREEN]":
            self._on_live_screen()
            return
        elif command == "[TOGGLE_GESTURE]":
            self._on_hand_gesture()
            return
        elif command == "[SCREEN_CAPTURE]":
            self._on_screen_capture()
            return
        elif command == "[HAND_CONTROL]":
            self._open_hand_control()
            return
        elif command == "[SMART_HOME]":
            self._open_smart_home()
            return

        if self.on_text_command:
            self._run_text(command)

    def _on_screen_capture(self):
        """Show the floating capture button; a click captures the screen."""
        from actions.screen_overlay import FloatingCaptureButton

        if getattr(self, "_snap_button", None):
            self._snap_button.hide_button()
            self._snap_button = None
            self._log.append_log("SYS: Screen capture closed")
            return
        self._snap_button = FloatingCaptureButton(on_capture=self._on_snap_captured)
        self._snap_button.show_button()
        self._log.append_log("SYS: Screen capture ready — click the crosshair to capture")

    def _on_snap_captured(self, image_bytes: bytes, mime: str):
        """Save a captured screenshot and log it."""
        import datetime as _dt
        from pathlib import Path

        try:
            out_dir = Path(__file__).resolve().parents[3] / "Data" / "screen_captures"
            out_dir.mkdir(parents=True, exist_ok=True)
            ext = "png" if "png" in (mime or "") else "jpg"
            path = out_dir / f"snap_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"
            path.write_bytes(image_bytes)
            print(f"[Snap] saved {path}")
            self._log.append_log(f"SYS: Screen capture saved → {path.name}")
        except Exception as e:
            print(f"[Snap] save error: {e}")
        finally:
            if getattr(self, "_snap_button", None):
                self._snap_button.hide_button()
                self._snap_button = None

    def _on_see_screen(self):
        """
        'See Screen' button: HIDE AURON's own window, capture the screen, restore
        AURON, then send that exact shot to the vision module. Because the window
        is provably hidden at the moment of capture, AURON's own interface is
        excluded — it sees only the rest of the desktop.
        """
        try:
            from actions.screen_processor import _capture_screen
        except Exception as e:
            print(f"[UI] Cannot import screen capture: {e}")
            return

        self.hide()
        QApplication.processEvents()
        time.sleep(0.35)                 # let the OS actually remove the window
        QApplication.processEvents()

        image_bytes = mime = None
        try:
            image_bytes, mime = _capture_screen()
        except Exception as e:
            print(f"[UI] Screen capture failed: {e}")

        self.show()
        self.raise_()
        self.activateWindow()

        if image_bytes and self.on_screen_captured:
            threading.Thread(
                target=self.on_screen_captured,
                args=(image_bytes, mime),
                daemon=True,
            ).start()
        elif self.on_text_command:
            self._run_text(
                "Use screen_process to look at my screen and tell me what "
                "you see, in English, addressing me as Yuvan.")

    def _on_interrupt(self):
        self._log.append_log("SYS: Interrupt requested")
        if self.on_interrupt:
            threading.Thread(target=self.on_interrupt, daemon=True).start()

    def _on_live_screen(self):
        from actions.screen_overlay import FloatingCaptureButton

        def on_capture(image_bytes, mime):
            if image_bytes and self.on_live_screen:
                threading.Thread(
                    target=self.on_live_screen,
                    args=(image_bytes, mime),
                    daemon=True,
                ).start()

        FloatingCaptureButton.show_snap_button(on_capture=on_capture)
        self._log.append_log("SYS: Snap button shown — click it to capture full screen")
        self.showMinimized()

    def _on_hand_gesture(self):
        self._gesture_active = not self._gesture_active
        if self._gesture_active:
            self._log.append_log("SYS: Hand gesture control starting…")
        else:
            self._log.append_log("SYS: Hand gesture control stopped")
        if self.on_hand_gesture:
            threading.Thread(target=self.on_hand_gesture, daemon=True).start()

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon_name, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size = _fmt_size(p.stat().st_size)
        except OSError:
            size = "--"              # file vanished — keep the UI alive, log below
        self._file_hint.setText(f"{icon_name}  {p.name}  ·  {size}  ·  Tell AURON what to do with it")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            self._run_text(msg)

    def _toggle_mute(self):
        self._muted = not self._muted
        self.hud.muted = self._muted
        self._style_mute_btn()
        if self._muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted.")
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active.")

    def _toggle_mouse_control(self):
        try:
            from core import mouse_control
            on = mouse_control.toggle()
        except Exception as e:
            self._log.append_log(f"SYS: Mouse control unavailable: {e}")
            return
        self._style_mouse_btn()
        self._log.append_log("SYS: Computer control ON — say \"computer control off\" or press Ctrl+Shift+M to stop."
                             if on else "SYS: Computer control OFF.")

    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        _si = getattr(self, "_self_improve", None)
        if _si is not None and _si.isVisible():   # Self Improve tab is open
            _si.handle(txt)
            return
        self._log.append_log(f"You: {txt}")
        if self.on_text_command:
            self._run_text(txt)
