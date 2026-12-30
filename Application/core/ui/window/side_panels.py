"""Part of MainWindow: the Controls and Activity panels on either side of the HUD."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QPalette
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core.ui.activity_log import LogWidget
from core.ui.buttons import _IconButton, _PanelToggle
from core.ui.drawing import _font
from core.ui.file_drop import FileDropZone
from core.ui.icons import icon_pm
from core.ui.theme import C, R, S, T, _SCROLLBAR_QSS, qcol


_BTN_ICON = {
    "Stop": "stop", "Mute": "mic-off", "See Screen": "eye",
    "Live Screen": "video", "Gestures": "hand", "Snap": "camera",
    "Hand Control": "hand-control",
    "System Status": "gauge", "Settings": "settings", "Browser": "globe",
    "Files": "folder", "Terminal": "terminal", "Desktop": "monitor",
    "Web Search": "search", "News": "newspaper", "Scrape": "code",
    "RSS Feeds": "rss", "YouTube": "youtube",
    "Send Message": "send", "Read Gmail": "mail", "Telegram": "send",
    "Discord": "message-sq", "Slack": "hash",
    "Write": "pen", "Images": "image", "Word Doc": "file-text",
    "PDF": "file-text", "PPT": "presentation", "Template PPT": "layout-template",
    "Spreadsheet": "table",
    "Website": "layout",
    "Task Manager": "list", "Expenses": "wallet", "Reminder": "bell",
    "Scheduler": "clock", "Briefing": "sunrise", "Meeting": "users",
    "Code Helper": "code", "Dev Agent": "bot", "Code Engine": "terminal",
    "Flights": "plane", "Games": "gamepad", "Analyze": "pie",
    "Smart Home": "home", "Self Check": "check", "Provider Status": "server",
}
_LEFT_W  = 200
_RIGHT_W = 368   # widened — gives the activity log more room


class SidePanels:
    """The Controls and Activity panels on either side of the HUD.

    Needs: _on_feature_command, _on_file_selected, _on_interrupt, _on_see_screen, _send,
    _toggle_fullscreen, _toggle_mouse_control, _toggle_mute.
    """

    def _make_feature_btn(self, text: str, command: str,
                          color: str = None, bg: str = None) -> QPushButton:
        if color is None:
            color = C.BLUE
        btn = _IconButton(text, _BTN_ICON.get(text, "circle"), color=color, fixed_h=30)
        btn.setToolTip(command if not command.startswith("[") else text)
        btn.clicked.connect(lambda: self._on_feature_command(command))
        return btn

    def _add_btn_group(self, layout, title: str, color: str, buttons: list):
        hdr = QLabel(title.upper())
        hdr.setFont(_font(T.MICRO, QFont.Weight.DemiBold, 1.2))
        hdr.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;"
                          f" padding: {S.LG}px 10px {S.XS}px 10px;")
        layout.addWidget(hdr)
        for text, command in buttons:
            btn = self._make_feature_btn(text, command, C.SECONDARY)
            btn.set_icon_color(color)
            layout.addWidget(btn)

    def _build_left_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_LEFT_W)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(10, 10, 10, 0)
        outer.setSpacing(8)

        # ── Feature controls only — system stats live in the center
        #    SysStatusCard, so no duplicate metric bars in the sidebar ───────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             + _SCROLLBAR_QSS)

        btn_container = QWidget()
        btn_container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        btn_lay = QVBoxLayout(btn_container)
        btn_lay.setContentsMargins(0, 0, 8, 4)
        btn_lay.setSpacing(1)

        # STOP lives once, pinned at the bottom of the sidebar.
        self._add_btn_group(btn_lay, "Controls", C.BLUE, [
            ("Mute", "[TOGGLE_MUTE]"),
            ("See Screen", "Use screen_process to look at my screen and tell me what you see"),
            ("Live Screen", "[LIVE_SCREEN]"),
            ("Gestures", "[TOGGLE_GESTURE]"),
            ("Snap", "[SCREEN_CAPTURE]"),
            ("Hand Control", "[HAND_CONTROL]"),
        ])

        self._add_btn_group(btn_lay, "System", C.BLUE, [
            ("System Status", "Check system status"),
            ("Settings", "Open computer settings"),
            ("Browser", "Open browser"),
            ("Files", "Open file manager"),
            ("Terminal", "Run a command"),
            ("Desktop", "Manage desktop"),
        ])

        self._add_btn_group(btn_lay, "Search", C.BLUE, [
            ("Web Search", "Search the web"),
            ("News", "Search the web for latest news"),
            ("Scrape", "Scrape a website"),
            ("RSS Feeds", "Collect RSS feeds"),
            ("YouTube", "Open YouTube"),
        ])

        self._add_btn_group(btn_lay, "Comms", C.BLUE, [
            ("Send Message", "Send a message"),
            ("Read Gmail", "Check my email"),
            ("Telegram", "Send a Telegram message"),
            ("Discord", "Send a Discord message"),
            ("Slack", "Send a Slack message"),
        ])

        self._add_btn_group(btn_lay, "Create", C.BLUE, [
            ("Write", "Write content"),
            ("Images", "Generate an image"),
            ("Word Doc", "Create a Word document"),
            ("PDF", "Create a PDF"),
            ("PPT", "Create a presentation"),
            ("Template PPT", "Build a PowerPoint with a premium design template"),
            ("Spreadsheet", "Create a spreadsheet"),
            ("Website", "Build a website"),
        ])

        self._add_btn_group(btn_lay, "Tasks", C.BLUE, [
            ("Task Manager", "Show my tasks"),
            ("Expenses", "Track expenses"),
            ("Reminder", "Set a reminder"),
            ("Scheduler", "Schedule an automation"),
            ("Briefing", "Give me the daily briefing"),
            ("Meeting", "Start meeting mode"),
        ])

        self._add_btn_group(btn_lay, "Dev", C.BLUE, [
            ("Code Helper", "Help me with code"),
            ("Dev Agent", "Build a project"),
            ("Code Engine", "Use Code Engine"),
        ])

        self._add_btn_group(btn_lay, "More", C.BLUE, [
            ("Flights", "Search for flights"),
            ("Games", "Update games"),
            ("Analyze", "Analyze a folder"),
            ("Smart Home", "[SMART_HOME]"),
            ("Self Check", "Run a self evaluation"),
            ("Provider Status", "Check AI provider status"),
        ])

        btn_lay.addStretch()
        scroll.setWidget(btn_container)
        outer.addWidget(scroll, stretch=1)

        # ── Bottom: STOP ────────────────────────────────────────────────────
        bottom = QWidget()
        bottom.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        btm_lay = QVBoxLayout(bottom)
        btm_lay.setContentsMargins(0, S.SM, 8, S.MD)
        btm_lay.setSpacing(0)

        self._interrupt_btn = _IconButton("Stop AURON", "stop", color=C.ERROR, fixed_h=34)
        self._interrupt_btn.setToolTip("Interrupt whatever AURON is saying or doing")
        self._interrupt_btn.clicked.connect(self._on_interrupt)
        btm_lay.addWidget(self._interrupt_btn)

        outer.addWidget(bottom)
        return w

    def _build_right_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_RIGHT_W)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        def _sec(txt, icon=None):
            h = QHBoxLayout(); h.setSpacing(S.SM)
            h.setContentsMargins(4, S.XS, 4, 0)
            if icon:
                pm = icon_pm(icon, C.TEXT_DIM, 12)
                _icon = QLabel(); _icon.setPixmap(pm); _icon.setFixedWidth(14)
                _icon.setStyleSheet("background: transparent;")
                h.addWidget(_icon)
            l = QLabel(txt.upper())
            l.setFont(_font(T.MICRO, QFont.Weight.DemiBold, 1.2))
            l.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            h.addWidget(l)
            h.addStretch()
            row_w = QWidget(); row_w.setLayout(h)
            row_w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            row_w.setStyleSheet("background: transparent;")
            return row_w

        self._log = LogWidget()
        try:   # ACTIVITY LOG | SELF IMPROVE tabs (core/self_improve/panel.py)
            from core.self_improve.panel import build_log_tabs
            _tabs, _stack, self._self_improve = build_log_tabs(self._log)
            lay.addWidget(_tabs)
            lay.addWidget(_stack, stretch=1)
        except Exception as e:
            print(f"[UI] Self Improve panel unavailable: {e}")
            lay.addWidget(_sec("ACTIVITY LOG", "list"))
            lay.addWidget(self._log, stretch=1)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("border: none; border-top: 1px solid rgba(255, 255, 255, 0.04); margin: 2px 0;")
        lay.addWidget(sep)

        lay.addWidget(_sec("FILE UPLOAD", "upload"))
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        lay.addWidget(self._drop_zone)

        self._file_hint = QLabel("No file loaded")
        self._file_hint.setFont(_font(T.CAPTION))
        self._file_hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding: 0 4px;")
        self._file_hint.setWordWrap(True)
        lay.addWidget(self._file_hint)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("border: none; border-top: 1px solid rgba(255, 255, 255, 0.04); margin: 2px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_sec("COMMAND INPUT", "terminal"))
        lay.addLayout(self._build_input_row())

        lay.addSpacing(S.XS)
        self._mute_btn = _IconButton("Microphone", "mic",
                                     color=C.SECONDARY, fixed_h=32)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        lay.addWidget(self._mute_btn)

        screen_btn = _IconButton("See my screen", "eye", color=C.SECONDARY, fixed_h=32)
        screen_btn.set_icon_color(C.BLUE)
        screen_btn.setToolTip("Hide AURON, capture the screen and describe it")
        screen_btn.clicked.connect(self._on_see_screen)
        lay.addWidget(screen_btn)

        # Mouse control safety switch: off at every launch; Ctrl+Shift+M flips it.
        self._mouse_btn = _IconButton("Computer control", "mouse-pointer",
                                      color=C.SECONDARY, fixed_h=32)
        self._mouse_btn.setToolTip("Let AURON click, type and scroll on your PC (Ctrl+Shift+M). "
                                   "Esc stops a running task; slam the cursor into a screen "
                                   "corner to stop everything instantly.")
        self._mouse_btn.clicked.connect(self._toggle_mouse_control)
        lay.addWidget(self._mouse_btn)
        try:
            from core import mouse_control
            mouse_control.add_listener(
                lambda on: self._invoke_sig.emit(self._style_mouse_btn))
        except Exception as e:
            print(f"[UI] Mouse control unavailable: {e}")
        # While a task runs, the same button shows which step AURON is on.
        self._task_status = ""
        try:
            from core import task_agent

            def _on_task_status(text):
                def _apply():
                    self._task_status = text
                    self._style_mouse_btn()
                self._invoke_sig.emit(_apply)
            task_agent.add_status_listener(_on_task_status)
        except Exception as e:
            print(f"[UI] Task agent unavailable: {e}")
        self._style_mouse_btn()

        fs_btn = _IconButton("Fullscreen", "maximize", color=C.SECONDARY, fixed_h=32)
        fs_btn.set_icon_color(C.MUTED)
        fs_btn.set_badge("F11", C.MUTED)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(fs_btn)

        return w

    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command or question…")
        self._input.setFont(_font(T.BODY))
        self._input.setFixedHeight(36)
        self._input.setAccessibleName("Command input")
        ph = self._input.palette()
        ph.setColor(QPalette.ColorRole.PlaceholderText, qcol(C.MUTED, 200))
        self._input.setPalette(ph)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: rgba(16, 18, 20, 0.55);
                color: {C.TEXT};
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: {R.MD}px;
                padding: 2px 12px;
                selection-background-color: rgba({C.BLUE_RGB}, 0.35);
            }}
            QLineEdit:hover {{ border: 1px solid rgba(255, 255, 255, 0.14); }}
            QLineEdit:focus {{
                background: rgba(16, 18, 20, 0.78);
                border: 1px solid rgba({C.BLUE_RGB}, 0.55);
            }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input)

        send = _IconButton("", "arrow-right", color=C.TEXT_MED, fixed_h=36, square=True)
        send.setAccessibleName("Send")
        send.setToolTip("Send (Enter)")
        send.clicked.connect(self._send)
        row.addWidget(send)
        return row

    def _style_mouse_btn(self):
        btn = getattr(self, "_mouse_btn", None)
        if btn is None:
            return
        try:
            from core import mouse_control
            on = mouse_control.is_enabled()
        except Exception:
            on = False
        task = getattr(self, "_task_status", "")
        if on and task:
            btn.set_text(task)          # elided to fit by the button
            btn.set_color(C.TEXT)
            btn.set_icon_color(C.WARN)
            btn.set_badge("Esc stops", C.WARN)
            btn.setToolTip(task)
        elif on:
            btn.set_text("Computer control")
            btn.set_color(C.TEXT)
            btn.set_icon_color(C.WARN)
            btn.set_badge("On", C.WARN)
        else:
            btn.set_text("Computer control")
            btn.set_color(C.SECONDARY)
            btn.set_icon_color(C.MUTED)
            btn.set_badge("Off", C.MUTED)

    def _style_mute_btn(self):
        if self._muted:
            self._mute_btn._icon = "mic-off"
            self._mute_btn.set_icon_color(C.ERROR)
            self._mute_btn.set_badge("Muted", C.ERROR)
        else:
            self._mute_btn._icon = "mic"
            self._mute_btn.set_icon_color(C.GREEN)
            self._mute_btn.set_badge("Listening", C.GREEN)
        self._mute_btn.setToolTip("Mute or unmute the microphone (F4)")

    # ── Side panels and the answer card ────────────────────────────────────
    def _toggle_side_panel(self, side: str):
        panel = self._left_panel if side == "left" else self._right_panel
        self._set_side_panel(side, panel.isHidden())

    def _set_side_panel(self, side: str, open_: bool):
        """Open or close a side panel. The left tab also carries the system
        status card, so with both panels closed the HUD has the whole window."""
        if side == "left":
            self._left_panel.setVisible(open_)
            self._sys_card.setVisible(open_)
            self._left_toggle.set_open(open_)
        else:
            self._right_panel.setVisible(open_)
            self._right_toggle.set_open(open_)
        self._place_hud_overlays()

    def _place_hud_overlays(self):
        hud = getattr(self, "hud", None)
        if hud is None or not hasattr(self, "_answer_card"):
            return
        gap = 8
        y = (hud.height() - _PanelToggle._H) // 2
        self._left_toggle.move(gap, y)
        self._right_toggle.move(hud.width() - _PanelToggle._W - gap, y)
        self._left_toggle.raise_()
        self._right_toggle.raise_()
        if self._answer_card.isVisible():
            self._answer_card.reposition()
