"""Asks Windows or macOS for the controls inside a window.

Both systems describe every button, field and menu to screen readers. This is the
same information: a role, a name, a value and a position.
"""
from __future__ import annotations

import sys
import time

MAX_CONTROLS = 600

# Windows' control type ids (UIA_*ControlTypeId) that AURON has a word for.
_WINDOWS_ROLES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link", 50006: "image",
    50007: "listitem", 50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem", 50013: "radio",
    50015: "slider", 50016: "spinner", 50018: "tablist", 50019: "tab", 50020: "text", 50021: "toolbar",
    50024: "treeitem", 50029: "listitem", 50030: "document", 50031: "button", 50032: "window",
}
_MAC_ROLES = {
    "AXButton": "button", "AXCheckBox": "checkbox", "AXComboBox": "combobox", "AXPopUpButton": "combobox",
    "AXTextField": "edit", "AXTextArea": "edit", "AXSearchField": "edit", "AXLink": "link", "AXImage": "image",
    "AXRow": "listitem", "AXCell": "listitem", "AXMenu": "menu", "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menuitem", "AXMenuButton": "button", "AXRadioButton": "radio", "AXSlider": "slider",
    "AXStaticText": "text", "AXDisclosureTriangle": "button", "AXWebArea": "document",
}
# Property ids of Windows UI Automation (UIA_*PropertyId).
_RECT, _TYPE, _NAME, _ENABLED, _PASSWORD, _OFFSCREEN, _VALUE = 30001, 30003, 30005, 30010, 30019, 30022, 30045
_SUBTREE = 7                                # TreeScope: the window and everything in it


def missing_packages() -> list[str]:
    needed = {"win32": ["comtypes"], "darwin": ["ApplicationServices", "Quartz"]}.get(sys.platform, [])
    from importlib.util import find_spec
    return [name for name in (*needed, "mss") if find_spec(name) is None]


def read_windows(handles: list[int]) -> list[dict]:
    """The visible controls in these windows. Slow programs can take seconds."""
    import comtypes
    import comtypes.client
    comtypes.CoInitializeEx()               # the mode importing comtypes chose for this thread
    try:
        api = comtypes.client.GetModule("UIAutomationCore.dll")
        automation = comtypes.client.CreateObject(api.CUIAutomation, interface=api.IUIAutomation)
        # One request carries everything; asking control by control takes minutes.
        request = automation.CreateCacheRequest()
        for prop in (_RECT, _TYPE, _NAME, _ENABLED, _PASSWORD, _VALUE):
            request.AddProperty(prop)
        shown = automation.CreateAndCondition(
            automation.ControlViewCondition, automation.CreatePropertyCondition(_OFFSCREEN, False))
        rows = []
        for handle in handles:
            found = automation.ElementFromHandle(handle).FindAllBuildCache(_SUBTREE, shown, request)
            for index in range(min(found.Length, MAX_CONTROLS - len(rows))):
                read = found.GetElement(index).GetCachedPropertyValue
                left, top, width, height = read(_RECT) or (0, 0, 0, 0)
                secret = bool(read(_PASSWORD))
                rows.append({"role": _WINDOWS_ROLES.get(read(_TYPE), "other"), "name": str(read(_NAME) or ""),
                             "value": "" if secret else str(read(_VALUE) or ""), "enabled": bool(read(_ENABLED)),
                             "secret": secret, "rect": (int(left), int(top), int(width), int(height))})
            del found
        return rows
    finally:
        comtypes.CoUninitialize()


def read_mac(pid: int, seconds: float, *, every_window: bool = False, limit: int = MAX_CONTROLS) -> list[dict]:
    """The controls of the program's front window, read for at most ``seconds``.

    ``every_window``: of all its windows. A row's "element" is the control itself, and
    "window" says which window it is in."""
    import ApplicationServices as ax
    if not ax.AXIsProcessTrusted():
        raise PermissionError("macOS has not allowed it. Turn AURON on in System Settings > Privacy & "
                              "Security > Accessibility")
    app = ax.AXUIElementCreateApplication(pid)
    ax.AXUIElementSetMessagingTimeout(app, 1.0)

    def get(element, name):
        error, value = ax.AXUIElementCopyAttributeValue(element, name, None)
        return None if error else value

    def point(value, kind, first, second):
        if value is None:
            return 0, 0
        worked, pair = ax.AXValueGetValue(value, kind, None)
        return (int(getattr(pair, first)), int(getattr(pair, second))) if worked else (0, 0)

    front = get(app, "AXFocusedWindow") or get(app, "AXMainWindow")
    windows = list(get(app, "AXWindows") or []) if every_window else [front] if front else []
    deadline, rows, waiting = time.monotonic() + seconds, [], list(enumerate(windows))
    while waiting and len(rows) < limit and time.monotonic() < deadline:
        number, element = waiting.pop(0)
        role = str(get(element, "AXRole") or "")
        secret = get(element, "AXSubrole") == "AXSecureTextField"
        value = get(element, "AXValue")
        rows.append({
            "element": element, "window": number,
            "role": _MAC_ROLES.get(role, "other"),
            "name": str(get(element, "AXTitle") or get(element, "AXDescription") or
                        (value if role == "AXStaticText" and value else "") or ""),
            "value": value if isinstance(value, str) and not secret else "", "enabled": get(element, "AXEnabled") is not False,
            "secret": secret, "rect": (*point(get(element, "AXPosition"), ax.kAXValueCGPointType, "x", "y"),
                                       *point(get(element, "AXSize"), ax.kAXValueCGSizeType, "width", "height"))})
        waiting.extend((number, child) for child in get(element, "AXChildren") or [])
    return rows
