"""Part of SettingsOverlay: the WhatsApp page: how calls are placed, and a check of every way."""
from __future__ import annotations

import sys
import threading

from PyQt6.QtCore import QTimer


class WhatsAppPage:
    """The WhatsApp page: how calls are placed, and a check of every way to place them.

    Needs: _choice, _ghost_btn, _line, _make_field, _note, _page, _page_title,
    _select_data, _set_note.
    """

    _WA_VERIFY = [(True, "On: ask me before calling anyone else"),
                  (False, "Off: call whichever chat opens")]

    def _build_whatsapp_page(self):
        scroll, lay = self._page()
        self._wa_scroll = scroll
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "WHATSAPP CALLS", "Say \"call Mum on WhatsApp\", \"video call Ravi\" or \"hang up\"."))

        app = {"win32": "The WhatsApp app for Windows", "darwin": "The WhatsApp app for Mac"}.get(sys.platform)
        ways = [("auto", "Automatic: the app, or WhatsApp Web without it" if app else "Automatic: WhatsApp Web")]
        ways += [("desktop", app)] if app else []
        ways += [("web", "WhatsApp Web, in AURON's browser window")]
        box, bl = self._make_field("smartphone", "CALL THROUGH",
                                   "WhatsApp Web asks you to scan a QR code with your phone the first time.")
        self._wa_transport = self._choice(ways, "auto")
        bl.addWidget(self._wa_transport)
        lay.addWidget(box)

        box, bl = self._make_field("shield", "CHECK WHO IS CALLED",
                                   "AURON reads the name of the chat that opened before it calls.")
        self._wa_verify = self._choice(self._WA_VERIFY, True)
        bl.addWidget(self._wa_verify)
        lay.addWidget(box)

        box, bl = self._make_field("search", "APP NAME", "Change it only if your computer lists WhatsApp under another name.")
        self._wa_app = self._line(placeholder="WhatsApp")
        bl.addWidget(self._wa_app)
        lay.addWidget(box)

        box, bl = self._make_field("timer", "WAIT FOR WHATSAPP TO OPEN", "Raise it on a slow computer. AURON goes on as soon as it is ready.")
        self._wa_launch = self._choice([(float(s), f"Up to {s} seconds") for s in (10, 20, 40, 60)], 20.0)
        bl.addWidget(self._wa_launch)
        lay.addWidget(box)

        box, bl = self._make_field("timer", "WAIT FOR A CHAT TO OPEN")
        self._wa_search = self._choice([(float(s), f"Up to {s} seconds") for s in (3, 6, 10, 20)], 6.0)
        bl.addWidget(self._wa_search)
        lay.addWidget(box)

        box, bl = self._make_field("activity", "CHECK", "Opens WhatsApp and tries every way to call from this computer. It calls nobody.")
        self._wa_check = self._ghost_btn("CHECK WHATSAPP")
        self._wa_check.clicked.connect(self._check_whatsapp)
        self._wa_note = self._note()
        bl.addWidget(self._wa_check)
        bl.addWidget(self._wa_note)
        lay.addWidget(box)
        lay.addStretch(1)
        self._whatsappChecked.connect(self._on_whatsapp_checked)

    def _gather_whatsapp(self) -> dict:
        return {
            "transport":      self._wa_transport.currentData(),
            "verify_contact": self._wa_verify.currentData(),
            "app_name":       self._wa_app.text().strip(),
            "launch_wait":    self._wa_launch.currentData(),
            "search_wait":    self._wa_search.currentData(),
        }

    def _show_whatsapp(self, saved: dict):
        self._select_data(self._wa_transport, saved["transport"])
        self._select_data(self._wa_verify, saved["verify_contact"])
        self._wa_app.setText(saved["app_name"])
        self._select_data(self._wa_launch, saved["launch_wait"])
        self._select_data(self._wa_search, saved["search_wait"])

    def _check_whatsapp(self):
        """Checks what is chosen on the page, saved or not."""
        from core.settings_store import clean_whatsapp
        chosen = clean_whatsapp(self._gather_whatsapp())
        self._wa_check.setEnabled(False)
        self._set_note(self._wa_note, None, "Checking. WhatsApp may come to the front.")

        def work():
            try:
                from core.whatsapp import calls
                ok, report = calls.check(chosen)
            except Exception as e:
                ok, report = False, f"The check failed: {e}"
            try:
                self._whatsappChecked.emit(ok, report)
            except RuntimeError:
                pass                 # Settings was closed meanwhile
        threading.Thread(target=work, daemon=True, name="AURON-WhatsApp-check").start()

    def _on_whatsapp_checked(self, ok: bool, report: str):
        self._wa_check.setEnabled(True)
        self._set_note(self._wa_note, ok, report)
        # Once it has its new height, or the report would start below the edge.
        QTimer.singleShot(50, lambda: self._wa_scroll.ensureWidgetVisible(self._wa_note))
