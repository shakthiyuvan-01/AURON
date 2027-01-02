"""Part of SettingsOverlay: the Profile and Rules pages, with start-up and onboarding reset."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QPushButton

from core.ui.drawing import _font
from core.ui.theme import C


class ProfilePages:
    """The Profile and Rules pages, with start-up and onboarding reset.

    Needs: _combo, _do_close, _line, _make_field, _page, _page_title, _textarea.
    """

    _LANG_OPTIONS = [
        "English", "Hindi", "Telugu", "Tamil", "Malayalam", "Kannada",
        "Bengali", "Marathi", "Gujarati", "Punjabi", "Urdu", "Spanish",
        "French", "German", "Arabic", "Chinese",
    ]

    def _build_profile_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title("PROFILE", "What AURON knows about you — injected into every conversation."))

        self._name = self._line()
        box, bl = self._make_field("user", "NAME")
        bl.addWidget(self._name)
        lay.addWidget(box)

        self._city = self._line()
        box, bl = self._make_field("map-pin", "CITY / PLACE", "Where you live")
        bl.addWidget(self._city)
        lay.addWidget(box)

        self._lang = self._combo()
        box, bl = self._make_field("globe", "SPOKEN LANGUAGE", "How AURON should respond aloud")
        bl.addWidget(self._lang)
        lay.addWidget(box)

        self._dob = self._line()
        self._dob.setPlaceholderText("YYYY-MM-DD")
        box, bl = self._make_field("calendar", "DATE OF BIRTH")
        bl.addWidget(self._dob)
        lay.addWidget(box)

        self._fav = self._textarea()
        self._fav.setPlaceholderText("One favorite per line")
        box, bl = self._make_field("heart", "FAVORITES")
        bl.addWidget(self._fav)
        lay.addWidget(box)

        # Auto-start on boot (Mark-L)
        self._autostart_btn = QPushButton("AUTO-START: …")
        self._autostart_btn.setFixedHeight(30)
        self._autostart_btn.setFont(_font(11, QFont.Weight.Bold))
        self._autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._autostart_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
            f"border: 1px solid {C.BORDER}; border-radius: 10px; }}"
            f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}"
        )
        self._autostart_btn.clicked.connect(self._on_autostart_click)
        box, bl = self._make_field("power", "AUTO-START ON BOOT", "Launch AURON when you log in")
        bl.addWidget(self._autostart_btn)
        lay.addWidget(box)

        # Re-run first-time setup (keys, third API, name, hobbies, personality).
        self._reset_onb_btn = QPushButton("RESET ONBOARDING")
        self._reset_onb_btn.setFixedHeight(30)
        self._reset_onb_btn.setFont(_font(11, QFont.Weight.Bold))
        self._reset_onb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_onb_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
            f"border: 1px solid {C.BORDER}; border-radius: 10px; }}"
            f"QPushButton:hover {{ color: {C.WARN}; border-color: {C.WARN}; }}"
        )
        self._reset_onb_btn.clicked.connect(self._on_reset_onboarding)
        box, bl = self._make_field(
            "user", "FIRST-TIME SETUP",
            "Run the welcome setup again: API keys, the third API, your name, hobbies, "
            "news and AURON's personality. Your current answers are pre-filled.")
        bl.addWidget(self._reset_onb_btn)
        lay.addWidget(box)
        lay.addStretch(1)

    def _on_reset_onboarding(self):
        if not getattr(self, "_reset_armed", False):
            self._reset_armed = True
            self._reset_onb_btn.setText("CLICK AGAIN TO CONFIRM")
            QTimer.singleShot(4000, self._disarm_reset)
            return
        self._reset_armed = False
        self._do_close()
        if self.reset_onboarding_requested:
            self.reset_onboarding_requested()

    def _disarm_reset(self):
        self._reset_armed = False
        try:
            self._reset_onb_btn.setText("RESET ONBOARDING")
        except RuntimeError:
            pass

    def _on_autostart_click(self):
        if self.autostart_requested:
            self.autostart_requested()
        self.refresh_autostart()

    def refresh_autostart(self):
        if self.autostart_check:
            on = self.autostart_check()
            self._autostart_btn.setText("AUTO-START: ON" if on else "AUTO-START: OFF")

    def _build_rules_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title("RULES", "Standing instructions AURON must follow in every conversation."))
        self._rules = self._textarea()
        self._rules.setPlaceholderText(
            "Never call before 9 am\n"
            "Always confirm before sending emails\n"
            "Keep replies under 3 sentences"
        )
        box, bl = self._make_field("shield", "YOUR RULES")
        bl.addWidget(self._rules)
        lay.addWidget(box)
        lay.addStretch(1)
