"""The WhatsApp app for macOS, through Accessibility (what VoiceOver uses)."""
from __future__ import annotations

import importlib.util
import sys
import time

from core.whatsapp import screen
from core.whatsapp.desktop import DesktopDriver
from core.whatsapp.screen import Control

_READ_S = 4.0
_MAX_CONTROLS = 2000
_MAX_PARENTS = 6
_NO_PERMISSION = ("macOS has not allowed it. Turn AURON on in System Settings > Privacy & Security > "
                  "Accessibility")


class MacDriver(DesktopDriver):
    label = "WhatsApp for Mac"

    @classmethod
    def problem(cls, settings: dict) -> str:
        if sys.platform != "darwin":
            return "it needs a Mac"
        if importlib.util.find_spec("ApplicationServices") is None:
            return "the pyobjc packages are missing. Run install-mac.sh again to install them"
        return cls._missing(settings["app_name"])

    def allowed(self) -> str:
        import ApplicationServices as ax
        return super().allowed() or ("" if ax.AXIsProcessTrusted() else _NO_PERMISSION)

    def read(self) -> list[Control]:
        from core.screen_controls import read_mac
        controls = []
        for pid in dict.fromkeys(window.pid for window in self.windows()):
            for row in read_mac(pid, _READ_S, every_window=True, limit=_MAX_CONTROLS):
                controls.append(Control(row["role"], row["name"], *row["rect"], enabled=row["enabled"],
                                        window=row["window"], handle=row["element"]))
        return controls

    def press(self, control: Control) -> bool:
        import ApplicationServices as ax
        element = control.handle
        climbs = _MAX_PARENTS if control.role in (screen.TEXT, screen.ROW) else 0
        for _ in range(climbs + 1):
            if ax.AXUIElementPerformAction(element, "AXPress") == 0:
                return True
            error, element = ax.AXUIElementCopyAttributeValue(element, "AXParent", None)
            if error or element is None:
                return False
        return False

    def _give_keyboard(self, box: Control) -> bool:
        import ApplicationServices as ax
        ax.AXUIElementSetAttributeValue(box.handle, "AXFocused", True)
        for _ in range(10):
            error, focused = ax.AXUIElementCopyAttributeValue(box.handle, "AXFocused", None)
            if not error and focused:
                return True
            time.sleep(0.05)
        return False
