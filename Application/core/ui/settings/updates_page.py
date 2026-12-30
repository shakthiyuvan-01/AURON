"""Part of SettingsOverlay: the Updates page and its history, and the page of what a Mac can't do."""
from __future__ import annotations

import threading

from PyQt6.QtCore import QTimer, QUrl, Qt
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.ui.drawing import _font
from core.ui.theme import C


class UpdatesPage:
    """The Updates page and its history, and the page of what a Mac can't do.

    Needs: _clear_layout, _ghost_btn, _make_field, _note, _page, _page_title, _row,
    _set_note.
    """

    # ── Updates › history ─────────────────────────────────────────────────

    _HIST_STATUS = {          # status -> (label colour, pill rgb)
        "current":  (C.GREEN, C.GREEN_RGB),
        "included": (C.SECONDARY, "184, 189, 197"),
        "new":      (C.PRI, C.BLUE_RGB),
        "failed":   (C.ERROR, "224, 85, 85"),
        "unknown":  (C.MUTED, "122, 127, 135"),
    }

    def _build_mac_page(self, notes):
        """macOS only: what AURON can't do here, or does differently than on Windows."""
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "ON THIS MAC", "What AURON can't do on a Mac, or does differently than on Windows."))
        for heading, available in (("NOT AVAILABLE ON MACOS", False), ("WORKS DIFFERENTLY", True)):
            title = QLabel(heading)
            title.setFont(_font(10, QFont.Weight.Bold))
            title.setStyleSheet(f"color: {C.PRI if available else C.WARN}; background: transparent; "
                                "letter-spacing: 0.8px;")
            lay.addWidget(title)
            for n in notes:
                if n.available == available:
                    box, _ = self._make_field("monitor", n.feature, n.note)
                    lay.addWidget(box)
        lay.addStretch(1)

    def _build_updates_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        self._updates_page = scroll
        self._history_loaded = False
        self._history_busy = False
        lay.addLayout(self._page_title(
            "UPDATES", "What changed in each AURON update, when it reached this PC, "
                       "and whether it installed."))

        card = QWidget()
        card.setObjectName("updCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setStyleSheet(f"""
            #updCard {{
                background: rgba({C.BLUE_RGB}, 0.05);
                border: 1px solid rgba({C.BLUE_RGB}, 0.14);
                border-radius: 14px;
            }}
        """)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(6)
        self._upd_installed = QLabel("Installed: …")
        self._upd_installed.setFont(_font(12, QFont.Weight.DemiBold))
        self._upd_installed.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        cl.addWidget(self._upd_installed)
        self._upd_last_check = self._note("")
        self._upd_last_install = self._note("")
        cl.addWidget(self._upd_last_check)
        cl.addWidget(self._upd_last_install)
        self._upd_check_btn = self._ghost_btn("CHECK FOR UPDATES")
        self._upd_check_btn.clicked.connect(self._check_updates_now)
        self._upd_refresh_btn = self._ghost_btn("REFRESH", 110)
        self._upd_refresh_btn.clicked.connect(self._refresh_history)
        cl.addSpacing(4)
        cl.addLayout(self._row(self._upd_check_btn, self._upd_refresh_btn))
        lay.addWidget(card)

        box, bl = self._make_field(
            "refresh", "UPDATE HISTORY",
            "Newest first. Each line is the update's own description from GitHub. "
            "Hover for details, click to open it.")
        self._upd_list = QVBoxLayout()
        self._upd_list.setSpacing(6)
        bl.addLayout(self._upd_list)
        self._upd_status = self._note("Open this page to load the history.")
        bl.addWidget(self._upd_status)
        lay.addWidget(box)

        box2, bl2 = self._make_field("clock", "ACTIVITY ON THIS PC",
                                     "Every check, download and install, with its result.")
        self._upd_log = QVBoxLayout()
        self._upd_log.setSpacing(3)
        bl2.addLayout(self._upd_log)
        lay.addWidget(box2)
        lay.addStretch(1)

    def _check_updates_now(self):
        if callable(self.check_updates_requested):
            self.check_updates_requested()
            self._set_note(self._upd_last_check, None, "Checking for updates…")
            self._upd_check_btn.setEnabled(False)
            QTimer.singleShot(8000, lambda: (self._upd_check_btn.setEnabled(True),
                                             self._refresh_history()))
        else:
            self._set_note(self._upd_last_check, False, "The updater is not running.")

    def _refresh_history(self):
        if self._history_busy:
            return
        self._history_busy = True
        self._history_loaded = True
        self._upd_refresh_btn.setEnabled(False)
        self._set_note(self._upd_status, None, "Reading updates from GitHub…")

        def work():
            try:
                from core import update_history
                data = update_history.load()
            except Exception as e:
                data = {"fatal": str(e)}
            self._historyDone.emit(data)
        threading.Thread(target=work, daemon=True, name="AURON-UpdateHistory").start()

    def _history_row(self, row: dict, fmt_time, labels) -> QWidget:
        fg, rgb = self._HIST_STATUS.get(row["status"], self._HIST_STATUS["unknown"])
        w = QWidget()
        w.setObjectName("updRow")
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        w.setStyleSheet(f"""
            #updRow {{
                background: rgba(16, 18, 20, 0.70);
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 10px;
            }}
            #updRow:hover {{ border: 1px solid rgba({C.BLUE_RGB}, 0.30); }}
        """)
        h = QHBoxLayout(w)
        h.setContentsMargins(12, 9, 12, 9)
        h.setSpacing(12)
        col = QVBoxLayout(); col.setSpacing(3)
        title = QLabel(row["title"])
        title.setFont(_font(12, QFont.Weight.DemiBold))
        title.setWordWrap(True)
        title.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        col.addWidget(title)
        meta = [f"Published {fmt_time(row.get('date'))}"]
        if row.get("installed_at"):
            meta.append(f"installed here {fmt_time(row['installed_at'])}")
        meta.append(row["sha"][:7])
        m = QLabel("  ·  ".join(meta))
        m.setFont(_font(10))
        m.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        col.addWidget(m)
        h.addLayout(col, 1)
        pill = QLabel(labels.get(row["status"], row["status"]).upper())
        pill.setFont(_font(9, QFont.Weight.DemiBold))
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill.setFixedHeight(22)
        pill.setStyleSheet(f"""
            color: {fg}; background: rgba({rgb}, 0.10);
            border: 1px solid rgba({rgb}, 0.30); border-radius: 11px;
            padding: 0 10px; letter-spacing: 0.5px;
        """)
        h.addWidget(pill, 0, Qt.AlignmentFlag.AlignTop)
        tip = row.get("details") or row["title"]
        if row.get("author"):
            tip += f"\n\nBy {row['author']}"
        w.setToolTip(tip)
        if row.get("url"):
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            url = row["url"]
            w.mousePressEvent = lambda _e, u=url: QDesktopServices.openUrl(QUrl(u))
        return w

    def _on_history_loaded(self, data: dict):
        self._history_busy = False
        self._upd_refresh_btn.setEnabled(True)
        if data.get("fatal"):
            self._set_note(self._upd_status, False, f"Could not load update history: {data['fatal']}")
            return
        from core import update_history as uh
        self._upd_installed.setText(f"Installed: {data['installed']}")

        lc = data.get("last_check")
        if lc:
            self._set_note(self._upd_last_check, bool(lc.get("ok")),
                           f"Last check {uh.fmt_time(lc.get('time'))}: "
                           + ((lc.get("detail") or "done") if lc.get("ok")
                              else f"failed ({lc.get('detail') or 'unknown error'})"))
        elif data.get("git_checkout"):
            self._set_note(self._upd_last_check, None,
                           "This folder is a git checkout, so it is updated with git, "
                           "not automatically.")
        else:
            self._set_note(self._upd_last_check, None, "No update check has run yet.")
        li = data.get("last_install")
        if li:
            self._set_note(self._upd_last_install, bool(li.get("ok")),
                           f"Last update {uh.fmt_time(li.get('time'))}: "
                           + ("installed" if li.get("ok")
                              else f"failed ({li.get('detail') or 'unknown error'})"))
        else:
            self._set_note(self._upd_last_install, None, "No update has been installed on this PC yet.")

        self._clear_layout(self._upd_list)
        rows = data.get("commits") or []
        for r in rows:
            self._upd_list.addWidget(self._history_row(r, uh.fmt_time, uh.STATUS_LABEL))
        if data.get("error"):
            self._set_note(self._upd_status, False,
                           f"Could not reach GitHub ({data['error']}). Showing this PC's log only.")
        elif not rows:
            self._set_note(self._upd_status, None, "GitHub returned no updates.")
        else:
            waiting = sum(1 for r in rows if r["status"] in ("new", "failed"))
            self._set_note(self._upd_status, None,
                           f"{len(rows)} recent updates, {waiting} not installed yet."
                           if waiting else f"{len(rows)} recent updates. AURON is up to date.")

        self._clear_layout(self._upd_log)
        local = (data.get("local") or [])[:15]
        if not local:
            self._upd_log.addWidget(self._note("Nothing yet."))
        for e in local:
            lb = self._note(f"{uh.fmt_time(e.get('time'))}   {uh.describe(e)}")
            self._set_note(lb, True if e.get("ok") and e.get("event") == "install"
                           else (None if e.get("ok") else False), lb.text())
            self._upd_log.addWidget(lb)
