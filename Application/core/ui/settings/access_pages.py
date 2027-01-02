"""Part of SettingsOverlay: the Remote, Notifications, Permissions and Security pages."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from core.ui.drawing import _font
from core.ui.phone_alerts import PhoneAlerts
from core.ui.theme import C


class AccessPages:
    """The Remote, Notifications, Permissions and Security pages: paired phones, phone alerts, what
    AURON may use, and the start-up lock.

    Needs: _choice, _ghost_btn, _line, _make_field, _note, _page, _page_title, _secret,
    _set_note.
    """

    def _build_remote_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title("REMOTE & NEWS", "Control AURON from your phone, and set your news region."))

        self._news = self._line()
        self._news.setPlaceholderText("e.g. Kothagudem, Telangana")
        box, bl = self._make_field("rss", "NEWS CITY", "City used for local news & weather")
        bl.addWidget(self._news)
        lay.addWidget(box)

        rbox = QWidget()
        rbox.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        rbox.setStyleSheet(f"""
            background: rgba({C.BLUE_RGB}, 0.05);
            border: 1px solid rgba({C.BLUE_RGB}, 0.14);
            border-radius: 14px;
        """)
        rl = QVBoxLayout(rbox)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(8)
        field_box, _ = self._make_field("smartphone", "REMOTE CONTROL", "Scan a QR from your phone to control this desktop")
        rl.addWidget(field_box)
        btn = QPushButton("OPEN REMOTE CONTROL")
        btn.setFixedHeight(34)
        btn.setFont(_font(11, QFont.Weight.DemiBold))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.12);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.30); border-radius: 10px;
                letter-spacing: 0.6px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.20);
                border: 1px solid rgba({C.BLUE_RGB}, 0.50);
            }}
        """)
        btn.clicked.connect(self.remoteRequested.emit)
        rl.addWidget(btn)
        lay.addWidget(rbox)

        box, bl = self._make_field(
            "x", "PAIRED PHONES",
            "Lost a phone, or lent one? This signs every phone out at once. "
            "A phone that isn't used for 30 days is forgotten on its own.")
        self._forget_btn = self._ghost_btn("FORGET PAIRED PHONES")
        self._forget_btn.clicked.connect(self._on_forget_phones)
        self._forget_armed = False
        self._forget_note = self._note()
        bl.addWidget(self._forget_btn)
        bl.addWidget(self._forget_note)
        lay.addWidget(box)
        lay.addStretch(1)

    def _on_forget_phones(self):
        if not self._forget_armed:
            self._forget_armed = True
            self._forget_btn.setText("CLICK TO CONFIRM")
            QTimer.singleShot(4000, self._disarm_forget)
            return
        self._disarm_forget()
        if not self.forget_phones_requested:
            self._set_note(self._forget_note, False, "The phone remote is not running.")
            return
        n = self.forget_phones_requested()
        self._set_note(self._forget_note, True,
                       f"{n} phone{'s' if n != 1 else ''} signed out." if n else "No phone was paired.")

    def _disarm_forget(self):
        self._forget_armed = False
        try:
            self._forget_btn.setText("FORGET PAIRED PHONES")
        except RuntimeError:          # settings closed meanwhile
            pass

    def _build_notifications_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "NOTIFICATIONS", "Add \"and notify me when it's done\" to a request, and AURON sends the result to your "
                             "phone. It works away from home too."))
        self._phone_alerts = PhoneAlerts()
        lay.addWidget(self._phone_alerts)
        lay.addWidget(self._note(
            "Free, without an account. The title and the beginning of the result pass through ntfy.sh, which keeps "
            "them for some hours. Anyone who knows your private name can read them, so don't share it."))
        lay.addStretch(1)

    def _build_permissions_page(self):
        from core import permissions
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "PERMISSIONS", "Choose what AURON may use. AURON has no tool to switch something back on, so neither the "
                           "AI nor a website it reads can do it."))
        self._permissions = {}
        for kind in permissions.KINDS:
            box, bl = self._make_field(kind.icon, kind.title.removeprefix("the ").upper(), kind.about)
            choice = self._choice([(True, "Allowed"), (False, "Off")], permissions.allowed(kind.name))
            self._permissions[kind.name] = choice
            bl.addWidget(choice)
            lay.addWidget(box)
        lay.addWidget(self._note(
            "This works at once when you save, also for background tasks. A Telegram, Discord or Slack bot of your own "
            "still takes your requests. With files off, AURON can still click in an open app: switch off Computer "
            "control too if you don't want that. Skills you added yourself may use files without asking here."))
        lay.addStretch(1)

    _LOCKS = [("off", "Off — AURON opens straight away"),
              ("password", "Password"),
              ("face", "Face, or the password")]

    def _build_security_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "SECURITY", "Keep other people who use this computer out of AURON."))

        from core import face_lock
        box, bl = self._make_field(
            "lock", "START-UP LOCK",
            "AURON does not listen, answer or connect to your phone until it is unlocked. "
            "Face scans stay on this computer; a photo of you may fool the camera, so "
            "choose Password if that matters.")
        self._lock_mode = self._choice(self._LOCKS, face_lock.lock_mode())
        bl.addWidget(self._lock_mode)
        lay.addWidget(box)

        self._lock_current = self._secret(placeholder="Current password")
        self._lock_new = self._secret(placeholder=f"New password ({face_lock.MIN_PASSWORD} characters or more)")
        self._lock_repeat = self._secret(placeholder="New password again")
        box, bl = self._make_field("key", "PASSWORD", "Leave the new password empty to keep the one you have.")
        for field in (self._lock_current, self._lock_new, self._lock_repeat):
            bl.addWidget(field)
        lay.addWidget(box)

        apply_btn = self._ghost_btn("APPLY LOCK")
        apply_btn.clicked.connect(self._apply_lock)
        self._lock_note = self._note()
        lay.addWidget(apply_btn)
        lay.addWidget(self._lock_note)
        self._sync_lock()
        lay.addStretch(1)

    def _sync_lock(self):
        from core import face_lock
        self._lock_current.setVisible(face_lock.lock_mode() != "off")
        for field in (self._lock_current, self._lock_new, self._lock_repeat):
            field.clear()

    def _apply_lock(self):
        from core import face_lock
        mode = self._lock_mode.currentData()
        try:
            face_lock.set_lock(mode, self._lock_new.text(), self._lock_repeat.text(),
                               self._lock_current.text())
        except (ValueError, OSError) as e:
            self._set_note(self._lock_note, False, str(e))
            return
        self._sync_lock()
        self._set_note(self._lock_note, True, {
            "off": "Lock is off.",
            "password": "AURON asks for your password the next time it starts.",
            "face": "The next time AURON starts, enter your password once and it records your face.",
        }[mode] if mode != "face" or not face_lock.is_enrolled()
            else "AURON looks for your face the next time it starts.")
