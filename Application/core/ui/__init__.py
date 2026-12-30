"""AURON's desktop interface.

``core/main.py`` creates one ``JarvisUI`` and talks only to that. Everything
other modules may use is imported here, so ``from core.ui import C, icon_pm`` is
all they need to know. Inside the package, modules import each other directly.

    app                the JarvisUI object, whose methods are safe on any thread
    window/            the main window and its parts
    settings/          the Settings dialog, one module for each group of pages
    hud/               the animated orb and arc reactor
    *_overlay(s)       dialogs shown over the window
    theme, drawing,
    icons, buttons     the look every window shares

``MainWindow``, ``SettingsOverlay`` and ``HudCanvas`` are each joined from parts:
classes that the widget inherits from. A part may use its own methods, plus the
ones listed under "Needs" in its docstring, which the widget or another part
provides. Qt's own event methods and all signals stay on the widget itself.
core/tests/test_ui_parts.py checks this.
"""
from core.ui.app import JarvisUI
from core.ui.buttons import _IconButton
from core.ui.drawing import _add_glass_shadow, _brush, _font, _pen
from core.ui.hud.canvas import HudCanvas
from core.ui.icons import _ICON_SVG, icon_pm
from core.ui.phone_alerts import PhoneAlerts
from core.ui.settings.overlay import SettingsOverlay
from core.ui.theme import C, R, S, T, qcol
from core.ui.window.main_window import MainWindow

__all__ = [
    "C", "HudCanvas", "JarvisUI", "MainWindow", "PhoneAlerts", "R", "S", "SettingsOverlay", "T",
    "_ICON_SVG", "_IconButton", "_add_glass_shadow", "_brush", "_font", "_pen",
    "icon_pm", "qcol",
]
