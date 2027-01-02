"""The Settings dialog: its frame, page list and footer."""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from core.ui.buttons import _IconButton, _NavButton
from core.ui.drawing import _add_glass_shadow, _font
from core.ui.fields import _COMBO_QSS, _INPUT_QSS, _TEXT_QSS
from core.ui.icons import icon_pm
from core.ui.settings.access_pages import AccessPages
from core.ui.settings.ai_pages import AiPages
from core.ui.settings.audio_page import AudioPage
from core.ui.settings.form import FormParts
from core.ui.settings.look_pages import LookPages
from core.ui.settings.notes_page import NotesPage
from core.ui.settings.profile_pages import ProfilePages
from core.ui.settings.saving import Saving
from core.ui.settings.social_page import SocialPage
from core.ui.settings.updates_page import UpdatesPage
from core.ui.settings.whatsapp_page import WhatsAppPage
from core.ui.theme import C


class SettingsOverlay(
        FormParts, AiPages, LookPages, ProfilePages, NotesPage, AudioPage, AccessPages,
        SocialPage, WhatsAppPage, UpdatesPage, Saving, QWidget):
    """Modal settings dialog — the one place for AURON's configuration:
    Gemini, xKiro, appearance, performance, profile, rules, audio, remote."""
    closed = pyqtSignal()
    remoteRequested = pyqtSignal()
    _socialStatus = pyqtSignal(str, bool)   # (text, ok) from the YouTube sign-in thread
    _whatsappChecked = pyqtSignal(bool, str)     # (ok, report) from the check's thread
    _testDone = pyqtSignal(str, bool, str)       # (which, ok, message) from worker threads
    _modelsDone = pyqtSignal(str, list, str)     # (which, models, error)
    _hearingProgress = pyqtSignal(str)           # the speech recognition download, from its thread
    _hearingDone = pyqtSignal(bool)
    _historyDone = pyqtSignal(object)            # update_history.load() result
    autostart_check = None      # callable: () -> bool (set by MainWindow)
    autostart_requested = None  # callable: () -> bool
    reset_onboarding_requested = None  # callable: () -> None
    performance_changed = None  # callable: (quality, fps, ambient_glow) -> None
    check_updates_requested = None  # callable: () -> None (runs the updater now)
    forget_phones_requested = None  # callable: () -> int (phones that were unpaired)

    _OW, _OH = 820, 600

    # onboarding_ui.py styles its own fields with these.
    _INPUT_QSS = _INPUT_QSS
    _TEXT_QSS = _TEXT_QSS
    _COMBO_QSS = _COMBO_QSS

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SettingsOverlay {{
                background: rgba(11, 12, 15, 246);
                border: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=48, alpha=170)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addLayout(self._build_header())
        root.addLayout(self._build_body(), stretch=1)
        root.addLayout(self._build_footer())

        QShortcut(QKeySequence("Escape"), self, activated=self._do_close)
        self._testDone.connect(self._on_test_done)
        self._modelsDone.connect(self._on_models_done)
        self._historyDone.connect(self._on_history_loaded)

    # ── construction ─────────────────────────────────────────────────────

    def _build_header(self) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setContentsMargins(24, 18, 18, 10)
        h.setSpacing(12)

        brand = QHBoxLayout(); brand.setSpacing(10)
        chip = QLabel()
        chip.setFixedSize(32, 32)
        chip.setPixmap(icon_pm("settings", C.PRI, 17))
        chip.setStyleSheet(
            f"background: rgba({C.BLUE_RGB}, 0.10); border: 1px solid rgba({C.BLUE_RGB}, 0.22);"
            " border-radius: 10px;"
        )
        chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(chip)

        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel("SETTINGS")
        t.setFont(_font(13, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 1.2px;")
        col.addWidget(t)
        s = QLabel("Configure AURON — AI keys, models, colours, performance & profile")
        s.setFont(_font(11))
        s.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        col.addWidget(s)
        brand.addLayout(col)
        h.addLayout(brand)
        h.addStretch(1)

        close = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=28, square=True)
        close.clicked.connect(self._do_close)
        h.addWidget(close)
        return h

    def _build_body(self) -> QHBoxLayout:
        body = QHBoxLayout()
        body.setContentsMargins(18, 2, 18, 4)
        body.setSpacing(0)

        # Nav rail
        nav = QVBoxLayout()
        nav.setContentsMargins(4, 6, 14, 6)
        nav.setSpacing(4)
        self._nav_buttons = []
        from core import platform_support
        mac_notes = platform_support.mac_notes()
        for icon, label in [("sparkles", "Gemini"),
                            ("bot", "xKiro"),
                            ("palette", "Appearance"),
                            ("gauge", "Performance"),
                            ("user", "Profile"),
                            ("shield", "Rules"),
                            ("file-text", "Notes"),
                            ("volume-2", "Audio"),
                            ("smartphone", "Remote"),
                            ("bell", "Notifications"),
                            ("eye", "Permissions"),
                            ("lock", "Security"),
                            ("users", "Social"),
                            ("message", "WhatsApp"),
                            ("refresh", "Updates"),
                            *([("monitor", "On this Mac")] if mac_notes else [])]:
            btn = _NavButton(icon, label)
            btn.setFixedWidth(150)
            btn.clicked.connect(lambda _, b=btn: self._switch(b))
            nav.addWidget(btn)
            self._nav_buttons.append(btn)
        nav.addStretch(1)
        body.addLayout(nav)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: rgba(255, 255, 255, 0.06);")
        body.addWidget(sep)

        self._stack = QStackedWidget()
        self._stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self._build_gemini_page()
        self._build_xkiro_page()
        self._build_appearance_page()
        self._build_performance_page()
        self._build_profile_page()
        self._build_rules_page()
        self._build_notes_page()
        self._build_audio_page()
        self._build_remote_page()
        self._build_notifications_page()
        self._build_permissions_page()
        self._build_security_page()
        self._build_social_page()
        self._build_whatsapp_page()
        self._build_updates_page()
        if mac_notes:
            self._build_mac_page(mac_notes)
        body.addWidget(self._stack, stretch=1)

        self._nav_buttons[0].set_active(True)
        return body

    def _build_footer(self) -> QHBoxLayout:
        f = QHBoxLayout()
        f.setContentsMargins(24, 10, 24, 16)
        f.setSpacing(10)

        self._status = QLabel("")
        self._status.setFont(_font(11, QFont.Weight.DemiBold))
        self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        f.addWidget(self._status)
        f.addStretch(1)

        discard = QPushButton("DISCARD")
        discard.setFixedHeight(32)
        discard.setFont(_font(10, QFont.Weight.DemiBold))
        discard.setCursor(Qt.CursorShape.PointingHandCursor)
        discard.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid rgba(255, 255, 255, 0.07); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 16px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid rgba({C.BLUE_RGB}, 0.16); }}
        """)
        discard.clicked.connect(self._do_close)
        f.addWidget(discard)

        save = QPushButton("SAVE CHANGES")
        save.setFixedHeight(32)
        save.setFont(_font(10, QFont.Weight.DemiBold))
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.10);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 18px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.16);
                border: 1px solid rgba({C.BLUE_RGB}, 0.40);
            }}
        """)
        save.clicked.connect(self._save)
        f.addWidget(save)
        return f

    def _do_close(self):
        self.hide()
        self.closed.emit()
