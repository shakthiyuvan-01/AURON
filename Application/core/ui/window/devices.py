"""Part of MainWindow: opens the phone remote, Smart Home and hand control."""
from __future__ import annotations

from core.ui.device_overlays import HandControlOverlay, SmartHomeOverlay
from core.ui.dialog import GlassDialog
from core.ui.remote_overlay import Pairing, RemoteKeyOverlay


class Devices:
    """Opens the phone remote, Smart Home and hand control.

    Needs: nothing.
    """

    def _open_dialog(self, name: str, dialog: GlassDialog) -> None:
        """Show a dialog and keep it as ``self.<name>`` until it closes. It replaces an open one."""
        earlier = getattr(self, name)
        if earlier is not None:
            earlier.dismiss()
        setattr(self, name, dialog)
        dialog.closed.connect(lambda: setattr(self, name, None))
        dialog.open()

    def notify_phone_connected(self) -> None:
        if self._remote_overlay is not None:
            self._remote_overlay.mark_connected()

    def _open_smart_home(self):
        self._open_dialog("_smart_home_overlay", SmartHomeOverlay(self.centralWidget()))
        self._log.append_log("SYS: Smart Home panel opened")

    def _open_hand_control(self):
        """The barehands air-board, showing the folder of whoever uses AURON."""
        try:
            from core.settings_store import load_profile
            user = (load_profile().get("name") or "").strip()
        except Exception as e:
            print(f"[UI] Profile not read for hand control: {e}")
            user = ""
        user = user or "default"
        self._open_dialog("_hand_control_overlay",
                          HandControlOverlay(user, self.centralWidget()))
        self._log.append_log(f"SYS: Hand Control opened for {user}")

    def _open_remote(self):
        """Ask the phone server for a code and show it."""
        if self.on_remote_clicked is None:
            self._log.append_log("SYS: The phone remote is not running.")
            return
        fields = self.on_remote_clicked()
        if not fields:
            self._log.append_log("SYS: The phone remote gave no pairing code.")
            return
        pairing = Pairing(*fields)
        self._open_dialog("_remote_overlay", RemoteKeyOverlay(
            pairing, self.on_remote_clicked, self.centralWidget()))
        self._log.append_log(f"SYS: Phone remote ready at {pairing.typed_url or pairing.url}")
