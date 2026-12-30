"""Part of MainWindow: opens the phone remote, Smart Home and hand control."""
from __future__ import annotations

from core.ui.device_overlays import HandControlOverlay, SmartHomeOverlay
from core.ui.remote_overlay import RemoteKeyOverlay


class Devices:
    """Opens the phone remote, Smart Home and hand control.

    Needs: nothing.
    """

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_smart_home(self):
        """Left-panel Smart Home button -> dedicated Smart Home overlay."""
        if getattr(self, "_smart_home_overlay", None):
            self._smart_home_overlay._do_close()
        cw = self.centralWidget()
        ow, oh = SmartHomeOverlay._OW, SmartHomeOverlay._OH
        ov = SmartHomeOverlay(parent=cw)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, "_smart_home_overlay", None))
        self._smart_home_overlay = ov
        ov.show()
        ov.raise_()
        self._log.append_log("SYS: Smart Home panel opened")

    def _open_hand_control(self):
        """Left-panel Hand Control button -> embedded barehands air-board."""
        if getattr(self, "_hand_control_overlay", None):
            self._hand_control_overlay._do_close()
        try:
            from core.settings_store import load_profile
            user = (load_profile().get("name") or "default").strip() or "default"
        except Exception:
            user = "default"
        cw = self.centralWidget()
        ow, oh = cw.width() - 48, cw.height() - 48
        ov = HandControlOverlay(user=user, parent=cw)
        ov.setGeometry(
            (cw.width() - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, "_hand_control_overlay", None))
        self._hand_control_overlay = ov
        ov.show()
        ov.raise_()
        self._log.append_log(f"SYS: Hand Control opened for {user}")

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        status = result[4] if len(result) >= 5 else ""
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, status=status,
                               trust_url=result[5] if len(result) >= 7 else "",
                               fingerprint=result[6] if len(result) >= 7 else "", parent=cw)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        ov.raise_()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")
