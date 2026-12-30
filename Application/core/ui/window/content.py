"""Part of MainWindow: longer answers, the answer card and the clipboard panel."""
from __future__ import annotations

import time

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QTextEdit, QVBoxLayout, QWidget,
)

from core.ui.answer_card import _AnswerCard
from core.ui.drawing import _font
from core.ui.icons import icon_pm
from core.ui.theme import C


class Content:
    """Longer answers, the answer card and the clipboard panel.

    Needs: _run_text.
    """

    # ── Clipboard intelligence (Mark-L) ───────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if text:
                self._clipboard_sig.emit(text)
        except Exception:
            pass

    def _show_clipboard_panel(self, text: str):
        if self._clipboard_panel:
            self._clipboard_panel.show_clipboard(text)

    def _on_clipboard_action(self, cmd: str):
        self._log.append_log(f"CMD: {cmd[:80]}")
        if self.on_text_command:
            self._run_text(cmd)

    def _build_content_panel(self) -> QWidget:
        """
        Collapsible panel below the HUD — shows search results, news, briefings.
        Hidden by default; appears when show_content() is called.
        """
        w = QWidget()
        w.setObjectName("ContentPanel")
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        w.setStyleSheet(f"""
            QWidget#ContentPanel {{
                background: rgba(16, 18, 20, 0.40);
                border: 1px solid rgba({C.BLUE_RGB}, 0.10);
                border-radius: 16px;
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 12, 18, 14)
        lay.setSpacing(6)

        hdr = QHBoxLayout(); hdr.setSpacing(8)

        dot = QLabel()
        dot.setPixmap(icon_pm("sparkles", C.BLUE, 14))
        hdr.addWidget(dot)

        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(_font(10, QFont.Weight.DemiBold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()

        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(_font(8))
        self._content_ts_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        hdr.addWidget(self._content_ts_lbl)

        dismiss = QLabel()
        dismiss.setPixmap(icon_pm("x", C.MUTED, 12))
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.mousePressEvent = lambda _e: w.hide()
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"border: none; border-top: 1px solid rgba({C.BLUE_RGB}, 0.08);")
        lay.addWidget(sep)

        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(_font(9))
        self._content_display.setFixedHeight(140)
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: rgba(7, 7, 7, 0.35);
                color: {C.TEXT};
                border: 1px solid rgba({C.BLUE_RGB}, 0.06);
                border-radius: 12px;
                padding: 8px 12px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG}; width: 4px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: rgba({C.BLUE_RGB}, 0.15); border-radius: 2px; min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none;
            }}
        """)
        lay.addWidget(self._content_display)

        return w

    def _show_content(self, title: str, text: str):
        self._content_title_lbl.setText(title.upper()[:48])
        self._content_ts_lbl.setText(time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        self._content_panel.show()

    def _show_answer_card(self, line: str):
        answer = _AnswerCard.answer_from_log(line)
        if answer:
            self._answer_card.show_answer(answer)
