"""Part of MainWindow: longer answers, the answer card and the clipboard panel."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QTextEdit, QVBoxLayout, QWidget,
)

from core.ui.answer_card import _AnswerCard
from core.ui.buttons import _IconButton
from core.ui.dialog import divider, text_label
from core.ui.drawing import _font
from core.ui.icons import icon_pm
from core.ui.theme import C, T, _SCROLLBAR_QSS


class Content:
    """Longer answers, the answer card and the clipboard panel.

    Needs: _run_text.
    """

    def _offer_clipboard(self):
        """Something was copied: offer to work on it if it is text."""
        text = QApplication.clipboard().text().strip()
        if text:
            self._clipboard_panel.offer(text)

    def _on_clipboard_action(self, request: str):
        self._log.append_log(f"CMD: {request[:80]}")
        if self.on_text_command:
            self._run_text(request)

    def _build_content_panel(self) -> QWidget:
        """The panel under the HUD for longer answers. It stays hidden until there is one."""
        panel = QWidget()
        panel.setObjectName("ContentPanel")
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        panel.setStyleSheet(f"#ContentPanel {{ background: rgba(16, 18, 20, 0.4);"
                            f" border: 1px solid rgba({C.BLUE_RGB}, 0.1); border-radius: 16px; }}")
        mark = QLabel()
        mark.setPixmap(icon_pm("sparkles", C.BLUE, 14))
        self._content_title_lbl = text_label("", 11, C.BLUE, bold=True)
        self._content_ts_lbl = text_label("", 9, C.MUTED)
        close = _IconButton("", "x", color=C.MUTED, fixed_h=20, square=True)
        close.setAccessibleName("Close the answer")
        close.clicked.connect(panel.hide)
        top = QHBoxLayout()
        top.setSpacing(8)
        for part in (mark, self._content_title_lbl):
            top.addWidget(part)
        top.addStretch()
        for part in (self._content_ts_lbl, close):
            top.addWidget(part)

        self._content_display = QTextEdit(readOnly=True)
        self._content_display.setFixedHeight(140)
        self._content_display.setFont(_font(T.SMALL))
        self._content_display.setStyleSheet(
            f"QTextEdit {{ color: {C.TEXT}; background: rgba(7, 7, 7, 0.35);"
            f" border: none; border-radius: 12px; padding: 8px 12px; }}{_SCROLLBAR_QSS}")

        column = QVBoxLayout(panel)
        column.setContentsMargins(18, 12, 18, 14)
        column.addLayout(top)
        column.addWidget(divider())
        column.addWidget(self._content_display)
        panel.hide()
        return panel

    def _show_content(self, title: str, text: str):
        self._content_title_lbl.setText(title[:48].upper())
        self._content_ts_lbl.setText(f"{datetime.now():%H:%M:%S}")
        self._content_display.setPlainText(text)       # this also scrolls back to the top
        self._content_panel.show()

    def _show_answer_card(self, line: str):
        answer = _AnswerCard.answer_from_log(line)
        if answer:
            self._answer_card.show_answer(answer)
