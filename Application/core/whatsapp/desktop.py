"""What the WhatsApp apps for Windows and macOS have in common: finding, starting and typing."""
from __future__ import annotations

import time

from core.whatsapp import screen
from core.whatsapp.driver import Driver, WhatsAppError
from core.whatsapp.screen import Control


class DesktopDriver(Driver):
    """The app is found by the name in Settings, "WhatsApp" unless changed."""

    key = "desktop"

    @property
    def app_name(self) -> str:
        return self.settings["app_name"]

    @staticmethod
    def _missing(app_name: str) -> str:
        from actions.open_app import find_app
        from core import appidentity
        if appidentity.running(app_name) or find_app(app_name.lower()):
            return ""
        return f"{app_name} isn't installed on this computer"

    def allowed(self) -> str:
        from core import mouse_control
        return mouse_control.refusal()

    def windows(self):
        from core import appidentity
        return appidentity.running(self.app_name)

    def running(self) -> bool:
        return bool(self.windows())

    def show(self) -> None:
        from actions.open_app import launch
        from core import appidentity
        if not self.windows():
            self.log(f"CALL: starting {self.app_name}")
            launch(self.app_name)
        deadline = time.monotonic() + self.settings["launch_wait"]
        opened = False
        while time.monotonic() < deadline:
            if any(appidentity.focus(window) for window in self.windows()):
                opened = True
                if screen.search_box(self.read()):          # it has drawn itself
                    return
            time.sleep(0.4)
        if opened:
            raise WhatsAppError(f"{self.app_name} is open, but I can't see its search box. Is it signed in?")
        raise WhatsAppError(f"{self.app_name} did not open in {self.settings['launch_wait']:g} seconds")

    def open_number(self, number: str) -> None:
        from core import mac_support
        link = "whatsapp://send?phone=" + number
        if mac_support.IS_MAC:
            opened = mac_support.open_with(link)
        else:
            import os
            os.startfile(link)                      # noqa: S606 - a fixed scheme and digits
            opened = True
        if not opened:
            raise WhatsAppError("WhatsApp did not take the phone number")

    def _give_keyboard(self, box: Control) -> bool:
        """Put the cursor in the box, and say whether it is really there."""
        raise NotImplementedError

    def _cursor_in(self, box: Control) -> None:
        # Anywhere else, the name could replace a document or be sent as a message.
        from core import appidentity
        for window in self.windows():
            if appidentity.focus(window) and self._give_keyboard(box):
                return
        raise WhatsAppError("I couldn't put the cursor in WhatsApp's search box")

    def search(self, box: Control, text: str) -> None:
        from core import screenact
        self._cursor_in(box)
        typed = screenact.type_text(text, clear_first=True, paste=True)
        if not typed:
            raise WhatsAppError(f"I couldn't type in WhatsApp's search box: {typed.error}")

    def open_first_result(self, box: Control) -> None:
        from core import screenact
        self._cursor_in(box)
        pressed = screenact.press("enter")
        if not pressed:
            raise WhatsAppError(f"I couldn't open the search result: {pressed.error}")
