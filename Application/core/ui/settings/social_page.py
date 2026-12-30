"""Part of SettingsOverlay: the Social page: Instagram and YouTube accounts."""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton

from core.ui.drawing import _font
from core.ui.theme import C


class SocialPage:
    """The Social page: Instagram and YouTube accounts.

    Needs: _line, _make_field, _page, _page_title, _secret.
    """

    def _build_social_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "SOCIAL", "Let AURON read and post on your own YouTube and Instagram. "
                      "Keys stay on this PC. Posting, uploading and replying always ask you on screen first."))

        # YouTube
        box, bl = self._make_field(
            "youtube", "YOUTUBE · OAUTH CLIENT",
            "Desktop-app OAuth client from Google Cloud. Paste the JSON file's path or its text.")
        self._yt_client = self._line()
        self._yt_client.setPlaceholderText(r"C:\Users\you\Downloads\client_secret_….json")
        bl.addWidget(self._yt_client)

        row = QHBoxLayout(); row.setSpacing(10)
        self._yt_status = QLabel("")
        self._yt_status.setFont(_font(8, QFont.Weight.DemiBold))
        self._yt_status.setWordWrap(True)
        self._yt_status.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        row.addWidget(self._yt_status, 1)
        self._yt_connect = QPushButton("CONNECT YOUTUBE")
        self._yt_connect.setFixedHeight(32)
        self._yt_connect.setFont(_font(7, QFont.Weight.DemiBold))
        self._yt_connect.setCursor(Qt.CursorShape.PointingHandCursor)
        self._yt_connect.setStyleSheet(f"""
            QPushButton {{
                background: rgba(0, 175, 255, 0.10); color: {C.PRI};
                border: 1px solid rgba(0, 175, 255, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 16px;
            }}
            QPushButton:hover {{ background: rgba(0, 175, 255, 0.16); border: 1px solid rgba(0, 175, 255, 0.40); }}
            QPushButton:disabled {{ color: {C.MUTED}; border: 1px solid rgba(255, 255, 255, 0.06); }}
        """)
        self._yt_connect.clicked.connect(self._connect_youtube)
        row.addWidget(self._yt_connect)
        bl.addLayout(row)
        lay.addWidget(box)
        self._socialStatus.connect(self._on_social_status)

        # Instagram
        note = QLabel("Instagram only works with a Business or Creator account. Personal accounts "
                      "can't use Meta's API. Switch for free in the Instagram app: Settings → "
                      "Account type and tools → Switch to professional account.")
        note.setFont(_font(8))
        note.setWordWrap(True)
        note.setStyleSheet(
            "color: #FFC861; background: rgba(255, 180, 0, 0.06);"
            " border: 1px solid rgba(255, 180, 0, 0.20); border-radius: 10px; padding: 9px 12px;")

        box, bl = self._make_field(
            "message", "INSTAGRAM · ACCESS TOKEN",
            "From Meta for Developers. Starts with IGAA (or EAA via a Facebook Page).")
        bl.addWidget(note)
        self._ig_token = self._secret()
        self._ig_token.setPlaceholderText("IGAA…")
        bl.addWidget(self._ig_token)
        self._ig_user = self._line()
        self._ig_user.setPlaceholderText("Instagram user id (optional, found automatically)")
        bl.addWidget(self._ig_user)
        self._ig_page = self._line()
        self._ig_page.setPlaceholderText("Facebook Page id (optional, EAA tokens only)")
        bl.addWidget(self._ig_page)
        lay.addWidget(box)

        lay.addStretch(1)

    def _set_social_status(self, text: str, ok: bool | None):
        color = C.GREEN if ok else (C.ERROR if ok is False else C.MUTED)
        self._yt_status.setText(text)
        self._yt_status.setStyleSheet(f"color: {color}; background: transparent;")

    def _on_social_status(self, text: str, ok: bool):
        self._set_social_status(text, ok)
        self._yt_connect.setEnabled(True)

    def _connect_youtube(self):
        """Save a freshly pasted client first, then run Google's sign-in in the
        browser on a worker thread (it waits for the redirect)."""
        from core.settings_store import save_social
        pasted = self._yt_client.text().strip()
        if pasted:
            r = save_social({"youtube_client_secret": pasted})
            if r["errors"]:
                self._set_social_status("  ".join(r["errors"]), False)
                return
            self._yt_client.clear()
        self._yt_connect.setEnabled(False)
        self._set_social_status("Finish signing in in your browser…", None)

        def _work():
            try:
                from actions import social_youtube
                self._socialStatus.emit(social_youtube.connect(), True)
            except Exception as e:
                self._socialStatus.emit(f"Not connected: {e}", False)

        threading.Thread(target=_work, daemon=True, name="youtube-connect").start()
