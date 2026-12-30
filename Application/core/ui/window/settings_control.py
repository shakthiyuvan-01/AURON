"""Part of MainWindow: opens Settings and applies what is changed there, including start with the computer."""
from __future__ import annotations

import sys
from pathlib import Path

from core.ui.buttons import _Dim
from core.ui.settings.overlay import SettingsOverlay


class SettingsControl:
    """Opens Settings and applies what is changed there, including start with the computer.

    Needs: _open_remote, reset_onboarding.
    """

    def _on_settings(self):
        self._open_settings()

    def _open_settings(self):
        if self._settings_overlay and self._settings_overlay.isVisible():
            self._settings_overlay._focus()
            return
        cw = self.centralWidget()

        dim = _Dim(cw)
        dim.setGeometry(cw.rect())
        dim.closed.connect(self._close_settings)
        dim.show()
        dim.raise_()
        self._settings_dim = dim

        ov = SettingsOverlay(parent=cw)
        ov.closed.connect(self._close_settings)
        ov.remoteRequested.connect(
            lambda: (self._close_settings(), self._open_remote())
        )
        ov.autostart_check = self._check_autostart
        ov.autostart_requested = self._toggle_autostart
        ov.reset_onboarding_requested = self.reset_onboarding
        ov.performance_changed = self._apply_performance
        ov.forget_phones_requested = self.on_forget_phones
        ov.check_updates_requested = (lambda: self._updates.check_now()) \
            if getattr(self, "_updates", None) else None
        ov.refresh_autostart()
        ow, oh = SettingsOverlay._OW, SettingsOverlay._OH
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.load_current_values()
        ov.show()
        ov.raise_()
        ov._focus()
        self._settings_overlay = ov

    def _apply_performance(self, quality: str, fps: str, glow: bool):
        """Live-apply Settings › Performance to the HUD and background."""
        self.hud.apply_performance(quality, fps)
        self._ambient.set_enabled(glow)

    def _close_settings(self):
        if self._settings_dim:
            self._settings_dim.hide()
            self._settings_dim = None
        if self._settings_overlay:
            self._settings_overlay.hide()
            self._settings_overlay = None

    # ── Auto-start on boot (Mark-L) ───────────────────────────────────────────

    def _check_autostart(self) -> bool:
        """True if auto-start is registered (HKCU Run, or a LaunchAgent on macOS)."""
        if sys.platform == "darwin":
            from core import mac_support
            return mac_support.autostart_enabled()
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
            try:
                winreg.QueryValueEx(key, "AURON")
                return True
            except FileNotFoundError:
                pass
            # Auto-start set up when AURON was called IRA: move it to the new name.
            try:
                old_cmd, _ = winreg.QueryValueEx(key, "IRA")
            except FileNotFoundError:
                return False
            new_cmd = (old_cmd.replace("launch_ira.pyw", "launch_auron.pyw")
                              .replace("IRA.exe", "AURON.exe"))
            winreg.SetValueEx(key, "AURON", 0, winreg.REG_SZ, new_cmd)
            winreg.DeleteValue(key, "IRA")
            return True
        except Exception:
            return False

    def _toggle_autostart(self) -> bool:
        """Toggle auto-start-on-boot; returns the new state."""
        currently_on = self._check_autostart()
        if sys.platform == "darwin":
            from core import mac_support
            try:
                return mac_support.set_autostart(not currently_on)
            except OSError as e:
                print(f"[Autostart] toggle failed: {e}")
                return currently_on
        try:
            import winreg
            reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
            if currently_on:
                winreg.DeleteValue(reg, "AURON")
            else:
                if getattr(sys, "frozen", False):   # installed AURON.exe
                    cmd = f'"{sys.executable}"'
                else:
                    # launch_auron.pyw sets the working folder and the log, like the Desktop icon.
                    launcher = Path(__file__).resolve().parents[3] / "launch_auron.pyw"
                    script = str(launcher if launcher.exists()
                                 else Path(__file__).resolve().parents[2] / "main.py")
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    cmd = f'"{exe}" "{script}"'
                winreg.SetValueEx(reg, "AURON", 0, winreg.REG_SZ, cmd)
            winreg.CloseKey(reg)
            return not currently_on
        except Exception as e:
            print(f"[Autostart] toggle failed: {e}")
            return currently_on
