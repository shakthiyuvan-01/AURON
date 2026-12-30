"""Part of SettingsOverlay: the labels, fields and switches the Settings pages are made of."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QTextEdit,
    QVBoxLayout, QWidget,
)

from core.ui.buttons import _NavButton
from core.ui.drawing import _font
from core.ui.fields import _SecretEdit
from core.ui.icons import icon_pm
from core.ui.theme import C, _SCROLLBAR_QSS


class FormParts:
    """The labels, fields and switches the Settings pages are made of.

    Needs: _refresh_history, _refresh_notes.
    """

    # ── field helpers ─────────────────────────────────────────────────────

    def _make_field(self, icon: str, title: str, subtitle: str = ""):
        box = QWidget()
        box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        hdr = QHBoxLayout(); hdr.setSpacing(9)
        ic = QLabel()
        ic.setPixmap(icon_pm(icon, C.TEXT_DIM, 13))
        ic.setFixedSize(13, 13)
        hdr.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout(); col.setSpacing(1)
        t = QLabel(title)
        t.setFont(_font(11, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color: {C.SECONDARY}; background: transparent; letter-spacing: 0.5px;")
        col.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setFont(_font(10))
            s.setWordWrap(True)
            s.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
            col.addWidget(s)
        hdr.addLayout(col, 1)
        lay.addLayout(hdr)
        return box, lay

    def _line(self, value="", placeholder=""):
        ed = QLineEdit(value)
        ed.setFont(_font(12))
        ed.setFixedHeight(34)
        ed.setPlaceholderText(placeholder)
        ed.setStyleSheet(self._INPUT_QSS)
        return ed

    def _secret(self, value="", placeholder=""):
        return _SecretEdit(value, placeholder)

    def _textarea(self, value="", placeholder="", height=86):
        te = QTextEdit(value)
        te.setFont(_font(12))
        te.setFixedHeight(height)
        te.setPlaceholderText(placeholder)
        te.setStyleSheet(self._TEXT_QSS)
        return te

    def _combo(self, value="", items=None, editable=True):
        cb = QComboBox()
        cb.setFont(_font(12))
        cb.setFixedHeight(34)
        cb.setEditable(editable)
        cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        cb.addItems(items or self._LANG_OPTIONS)
        if value:
            idx = cb.findText(value, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            else:
                cb.setEditText(value)
        cb.setStyleSheet(self._COMBO_QSS)
        return cb

    def _page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             + _SCROLLBAR_QSS)

        body = QWidget()
        body.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        body.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 14, 24, 16)
        lay.setSpacing(14)
        scroll.setWidget(body)
        return scroll, lay

    def _page_title(self, title: str, subtitle: str):
        col = QVBoxLayout(); col.setSpacing(2)
        t = QLabel(title)
        t.setFont(_font(12, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 0.8px;")
        col.addWidget(t)
        s = QLabel(subtitle)
        s.setFont(_font(11))
        s.setWordWrap(True)
        s.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        col.addWidget(s)
        return col

    # ── pages ─────────────────────────────────────────────────────────────

    # small styled buttons shared by the new pages
    def _ghost_btn(self, text: str, width: int = 0) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(34)
        if width:
            b.setFixedWidth(width)
        b.setFont(_font(10, QFont.Weight.DemiBold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.08); color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 10px;
                letter-spacing: 0.6px; padding: 0 12px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.16);
                border: 1px solid rgba({C.BLUE_RGB}, 0.42);
            }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: rgba(255,255,255,0.06); }}
        """)
        return b

    def _note(self, text: str = "") -> QLabel:
        lb = QLabel(text)
        lb.setFont(_font(10))
        lb.setWordWrap(True)
        lb.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        return lb

    def _set_note(self, lb: QLabel, ok: bool | None, text: str):
        col = C.MUTED if ok is None else (C.GREEN if ok else C.ERROR)
        lb.setText(text)
        lb.setStyleSheet(f"color: {col}; background: transparent;")

    def _choice(self, options, current) -> QComboBox:
        """Non-editable combo over (value, label) pairs; value in itemData."""
        cb = QComboBox()
        cb.setFont(_font(12))
        cb.setFixedHeight(34)
        cb.setStyleSheet(self._COMBO_QSS)
        for value, label in options:
            cb.addItem(label, value)
        self._select_data(cb, current)
        return cb

    @staticmethod
    def _select_data(cb: QComboBox, value):
        for i in range(cb.count()):
            d = cb.itemData(i)
            if d == value or (isinstance(d, float) and isinstance(value, (int, float))
                              and abs(d - float(value)) < 1e-6):
                cb.setCurrentIndex(i)
                return
        if value not in (None, ""):
            cb.addItem(f"{value} (current)", value)
            cb.setCurrentIndex(cb.count() - 1)

    def _row(self, *widgets, stretch_first=True) -> QHBoxLayout:
        r = QHBoxLayout(); r.setSpacing(8)
        for i, w in enumerate(widgets):
            r.addWidget(w, 1 if (i == 0 and stretch_first) else 0)
        return r

    # ── behaviour ─────────────────────────────────────────────────────────

    def _switch(self, btn: _NavButton):
        for i, b in enumerate(self._nav_buttons):
            active = b is btn
            b.set_active(active)
            if active:
                self._stack.setCurrentIndex(i)
                if self._stack.widget(i) is self._updates_page and not self._history_loaded:
                    self._refresh_history()
                elif self._stack.widget(i) is self._notes_page:
                    self._refresh_notes()

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _focus(self):
        self.raise_()
        self.activateWindow()
