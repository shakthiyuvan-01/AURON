"""The WhatsApp app for Windows, through UI Automation (what screen readers use)."""
from __future__ import annotations

import importlib.util
import sys
import time

from core.screen_controls import _ENABLED, _NAME, _OFFSCREEN, _RECT, _SUBTREE, _TYPE, _WINDOWS_ROLES
from core.whatsapp import screen
from core.whatsapp.desktop import DesktopDriver
from core.whatsapp.driver import WhatsAppError
from core.whatsapp.screen import Control

try:
    from _ctypes import COMError
except ImportError:                         # only Windows has it
    class COMError(Exception):
        pass

# The window closed, did not answer in time, or the control is gone.
_GONE = (COMError, OSError, ValueError)
_ANSWER_MS = 5000                           # a program that hangs is given up on after this
_MAX_CONTROLS = 3000
_MAX_PARENTS = 6
# Ways to press a control (UIA_*PatternId), in the order they are tried.
_INVOKE, _EXPAND, _SELECT, _LEGACY = 10000, 10005, 10010, 10018


class WindowsDriver(DesktopDriver):
    label = "WhatsApp for Windows"

    def __init__(self, settings, log=lambda text: None):
        super().__init__(settings, log)
        self._api = self._automation = None

    @classmethod
    def problem(cls, settings: dict) -> str:
        if sys.platform != "win32":
            return "it needs Windows"
        if importlib.util.find_spec("comtypes") is None:
            return "the comtypes package is missing. Run Setup AURON again to install it"
        return cls._missing(settings["app_name"])

    # Windows ties the connection to the thread that made it, so one driver stays on one thread.
    def _connect(self):
        if self._automation is None:
            import comtypes
            import comtypes.client
            comtypes.CoInitializeEx()
            self._api = comtypes.client.GetModule("UIAutomationCore.dll")
            self._automation = comtypes.client.CreateObject(self._api.CUIAutomation8,
                                                            interface=self._api.IUIAutomation2)
            self._automation.ConnectionTimeout = self._automation.TransactionTimeout = _ANSWER_MS
        return self._automation

    def close(self) -> None:
        if self._automation is not None:
            import gc

            import comtypes
            self._automation = self._api = None
            gc.collect()                    # controls must be let go before the connection
            comtypes.CoUninitialize()

    def read(self) -> list[Control]:
        automation = self._connect()
        request = automation.CreateCacheRequest()
        for prop in (_RECT, _TYPE, _NAME, _ENABLED):
            request.AddProperty(prop)
        shown = automation.CreateAndCondition(
            automation.ControlViewCondition, automation.CreatePropertyCondition(_OFFSCREEN, False))
        controls: list[Control] = []
        for number, window in enumerate(self.windows()):
            try:
                found = automation.ElementFromHandle(window.handle).FindAllBuildCache(_SUBTREE, shown, request)
                for index in range(min(found.Length, _MAX_CONTROLS)):
                    element = found.GetElement(index)
                    read = element.GetCachedPropertyValue
                    left, top, width, height = read(_RECT) or (0, 0, 0, 0)
                    controls.append(Control(_WINDOWS_ROLES.get(read(_TYPE), "other"), str(read(_NAME) or ""),
                                            left, top, width, height, enabled=bool(read(_ENABLED)),
                                            window=number, handle=element))
            except _GONE:
                continue
        return controls

    def press(self, control: Control) -> bool:
        automation = self._connect()
        element = control.handle
        # The text of a chat in the list cannot be pressed; the row around it can.
        climbs = _MAX_PARENTS if control.role in (screen.TEXT, screen.ROW) else 0
        for _ in range(climbs + 1):
            if self._press_element(element):
                return True
            try:
                element = automation.ControlViewWalker.GetParentElement(element)
            except _GONE:
                return False
            if not element:
                return False
        return False

    def _press_element(self, element) -> bool:
        api = self._api
        for pattern, interface, method in (
                (_INVOKE, api.IUIAutomationInvokePattern, "Invoke"),
                (_EXPAND, api.IUIAutomationExpandCollapsePattern, "Expand"),
                (_SELECT, api.IUIAutomationSelectionItemPattern, "Select"),
                (_LEGACY, api.IUIAutomationLegacyIAccessiblePattern, "DoDefaultAction")):
            try:
                found = element.GetCurrentPattern(pattern)
                if not found:
                    continue
                way = found.QueryInterface(interface)
                if pattern == _LEGACY and not way.CurrentDefaultAction:
                    continue
                getattr(way, method)()
                return True
            except _GONE:
                continue
        return False

    def _give_keyboard(self, box: Control) -> bool:
        try:
            box.handle.SetFocus()
            for _ in range(10):
                if box.handle.CurrentHasKeyboardFocus:
                    return True
                time.sleep(0.05)
        except _GONE as error:
            raise WhatsAppError("WhatsApp's search box went away") from error
        return False
