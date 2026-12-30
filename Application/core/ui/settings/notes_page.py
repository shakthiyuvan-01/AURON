"""Part of SettingsOverlay: the Notes page: what AURON was asked to remember."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.ui.buttons import _IconButton
from core.ui.drawing import _font
from core.ui.theme import C


class NotesPage:
    """The Notes page: what AURON was asked to remember.

    Needs: _ghost_btn, _line, _make_field, _note, _page, _page_title, _row, _set_note.
    """

    # ── Notes ("remember this ...") ───────────────────────────────────────

    def _build_notes_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        self._notes_page = scroll
        lay.addLayout(self._page_title(
            "NOTES", "Things you asked AURON to remember. Say \u201cremember this \u2026\u201d to add one, "
                     "or \u201cwhat did I ask you to remember?\u201d to hear them back."))

        box, bl = self._make_field("pen", "NEW NOTE", "Type a note and press Enter.")
        self._note_input = self._line(placeholder="e.g. The spare key is under the blue pot")
        self._note_input.returnPressed.connect(self._add_note_from_page)
        add_btn = self._ghost_btn("ADD NOTE", 110)
        add_btn.clicked.connect(self._add_note_from_page)
        bl.addLayout(self._row(self._note_input, add_btn))
        lay.addWidget(box)

        box2, bl2 = self._make_field("file-text", "SAVED NOTES", "Newest first. Stored only on this PC.")
        self._note_filter = self._line(placeholder="Search notes")
        self._note_filter.textChanged.connect(lambda _t: self._refresh_notes())
        bl2.addWidget(self._note_filter)
        self._notes_list = QVBoxLayout()
        self._notes_list.setSpacing(6)
        bl2.addLayout(self._notes_list)
        self._notes_status = self._note("")
        self._notes_clear_btn = self._ghost_btn("DELETE ALL", 130)
        self._notes_clear_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; letter-spacing: 0.6px;"
            f" border: 1px solid rgba(255, 255, 255, 0.07); border-radius: 10px; padding: 0 12px; }}"
            f"QPushButton:hover {{ color: {C.WARN}; border-color: {C.WARN}; }}"
            f"QPushButton:disabled {{ color: {C.TEXT_DIM}; }}"
        )
        self._notes_clear_btn.clicked.connect(self._clear_notes)
        self._notes_clear_armed = False
        bl2.addSpacing(2)
        bl2.addLayout(self._row(self._notes_status, self._notes_clear_btn))
        lay.addWidget(box2)
        lay.addStretch(1)

    def _note_row(self, note: dict, when: str) -> QWidget:
        w = QWidget()
        w.setObjectName("noteRow")
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        w.setStyleSheet(f"""
            #noteRow {{
                background: rgba(16, 18, 20, 0.70);
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 10px;
            }}
            #noteRow:hover {{ border: 1px solid rgba({C.BLUE_RGB}, 0.30); }}
        """)
        h = QHBoxLayout(w)
        h.setContentsMargins(12, 9, 8, 9)
        h.setSpacing(10)
        col = QVBoxLayout(); col.setSpacing(3)
        text = QLabel(note["text"])
        text.setFont(_font(12))
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        col.addWidget(text)
        source = {"voice": "by voice", "chat": "in chat", "settings": "typed here"}.get(note.get("source"), "")
        meta = QLabel("  \u00b7  ".join(x for x in (f"Saved {when}" if when else "", source) if x))
        meta.setFont(_font(10))
        meta.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        col.addWidget(meta)
        h.addLayout(col, 1)
        delete = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=28, square=True)
        delete.setAccessibleName("Delete note")
        delete.setToolTip("Delete this note")
        delete.clicked.connect(lambda _=False, nid=note["id"]: self._delete_note(nid))
        h.addWidget(delete, 0, Qt.AlignmentFlag.AlignTop)
        return w

    def _refresh_notes(self):
        if not hasattr(self, "_notes_list"):
            return
        try:
            from core import quick_notes
            notes = quick_notes.all_notes()
            query = self._note_filter.text().strip()
            shown = quick_notes.search(query, limit=len(notes)) if query else notes
        except Exception as e:
            self._set_note(self._notes_status, False, f"Could not read notes: {e}")
            return
        while self._notes_list.count():
            old = self._notes_list.takeAt(0).widget()
            if old is not None:
                old.hide()          # gone at once, not on the next event-loop pass
                old.deleteLater()
        for note in shown:
            self._notes_list.addWidget(self._note_row(note, quick_notes.when(note)))
        if not notes:
            text = "No notes yet. Say \u201cAuron, remember this \u2026\u201d and it will show up here."
        elif query and not shown:
            text = f"No notes match \u201c{query}\u201d."
        elif query:
            text = f"{len(shown)} of {len(notes)} notes"
        else:
            text = f"{len(notes)} note" + ("" if len(notes) == 1 else "s")
        self._set_note(self._notes_status, None, text)
        self._notes_clear_btn.setEnabled(bool(notes))
        self._disarm_clear_notes()

    def _add_note_from_page(self):
        text = self._note_input.text().strip()
        if not text:
            return
        try:
            from core import quick_notes
            quick_notes.add(text, source="settings")
        except Exception as e:
            self._set_note(self._notes_status, False, f"Could not save the note: {e}")
            return
        self._note_input.clear()
        self._refresh_notes()

    def _delete_note(self, note_id: str):
        try:
            from core import quick_notes
            quick_notes.delete(note_id)
        except Exception as e:
            self._set_note(self._notes_status, False, f"Could not delete the note: {e}")
            return
        self._refresh_notes()

    def _clear_notes(self):
        if not self._notes_clear_armed:
            self._notes_clear_armed = True
            self._notes_clear_btn.setText("CLICK TO CONFIRM")
            QTimer.singleShot(4000, self._disarm_clear_notes)
            return
        self._notes_clear_armed = False
        try:
            from core import quick_notes
            quick_notes.clear()
        except Exception as e:
            self._set_note(self._notes_status, False, f"Could not delete the notes: {e}")
            return
        self._refresh_notes()

    def _disarm_clear_notes(self):
        self._notes_clear_armed = False
        try:
            self._notes_clear_btn.setText("DELETE ALL")
        except RuntimeError:
            pass
