"""The running log of the conversation."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QFont, QTextBlockFormat
from PyQt6.QtWidgets import QTextEdit

from core.ui.drawing import _font
from core.ui.theme import C, R, T, _SCROLLBAR_QSS, qcol


class LogWidget(QTextEdit):
    """Conversation + activity feed.

    AURON and the user get chat bubbles (AURON left, user right) with a small
    "Name · time" caption above. System, command and error lines are quiet
    centred captions. AURON's replies are typed in; everything else lands at once.
    """

    _sig = pyqtSignal(str)

    # prefix -> (kind, caption). Prefixes are stripped from the shown text.
    _PREFIXES = (
        ("you:", "you", "You"),
        ("auron:", "ai", "AURON"),
        ("err:", "err", "Error"),
        ("cmd:", "cmd", ""),
        ("file:", "file", ""),
        ("sys:", "sys", ""),
        ("meeting:", "sys", "Meeting"),
        ("gesture:", "sys", "Gesture"),
    )
    _TYPE_MS = 12          # typewriter cadence for AURON replies
    _TYPE_CHUNK = 2        # characters per tick: keeps long replies snappy

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(_font(T.BODY))
        # bound the document so long sessions never degrade into a slow QTextEdit
        self.document().setMaximumBlockCount(1200)
        self.document().setDocumentMargin(10)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(f"""
            QTextEdit {{
                background: rgba(16, 18, 20, 0.42);
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: {R.LG}px;
                padding: 4px 2px;
                selection-background-color: rgba({C.BLUE_RGB}, 0.28);
            }}
            {_SCROLLBAR_QSS}
        """)
        self._queue: list[str] = []
        self._typing = False
        self._text = ""
        self._pos = 0
        self._cell_cur = None
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    # ── public ──────────────────────────────────────────────────────────────
    def append_log(self, text: str):
        self._sig.emit(text)

    # ── queue ───────────────────────────────────────────────────────────────
    def _enqueue(self, text: str):
        self._queue.append(str(text))
        if not self._typing:
            self._next()

    @classmethod
    def _classify(cls, text: str) -> tuple[str, str, str]:
        tl = text.lstrip().lower()
        for prefix, kind, caption in cls._PREFIXES:
            if tl.startswith(prefix):
                return kind, caption, text.lstrip()[len(prefix):].strip()
        if "error" in tl or tl.startswith("err"):
            return "err", "", text.strip()
        return "sys", "", text.strip()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        kind, caption, body = self._classify(self._queue.pop(0))
        if kind in ("you", "ai"):
            self._insert_bubble(kind, caption, body)
        else:
            self._insert_caption(kind, caption, body)
            QTimer.singleShot(0, self._next)

    # ── rendering ───────────────────────────────────────────────────────────
    def _end_cursor(self):
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        return cur

    def _new_block(self, cur, align):
        bf = QTextBlockFormat()
        bf.setAlignment(align)
        bf.setTopMargin(0)
        bf.setBottomMargin(0)
        if self.document().isEmpty():
            cur.setBlockFormat(bf)
        else:
            cur.insertBlock(bf)

    def _scroll_end(self):
        sb = self.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _insert_caption(self, kind: str, caption: str, body: str):
        colours = {"err": C.ERROR, "file": C.BLUE, "cmd": C.SECONDARY}
        colour = colours.get(kind, C.MUTED)
        text = f"{caption}: {body}" if caption and kind != "err" else body
        if kind == "err" and caption:
            text = f"{caption} \u2014 {body}" if body else caption

        cur = self._end_cursor()
        self._new_block(cur, Qt.AlignmentFlag.AlignHCenter)
        bf = cur.blockFormat()
        bf.setTopMargin(6)
        bf.setBottomMargin(6)
        cur.setBlockFormat(bf)
        cf = cur.charFormat()
        cf.setFont(_font(T.CAPTION))
        cf.setForeground(QBrush(qcol(colour)))
        cur.insertText(text, cf)
        self._scroll_end()

    def _insert_bubble(self, kind: str, caption: str, body: str):
        from datetime import datetime
        from PyQt6.QtGui import QTextTableFormat, QTextLength, QTextFrameFormat

        mine = kind == "you"
        align = Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft
        cur = self._end_cursor()

        # caption: "You · 14:02" / "AURON · 14:02"
        self._new_block(cur, align)
        bf = cur.blockFormat()
        bf.setTopMargin(10)
        bf.setBottomMargin(4)
        cur.setBlockFormat(bf)
        cf = cur.charFormat()
        cf.setFont(_font(T.CAPTION, QFont.Weight.DemiBold, 0.3))
        cf.setForeground(QBrush(qcol(C.SECONDARY if mine else C.BLUE)))
        cur.insertText(caption, cf)
        cf.setFont(_font(T.CAPTION))
        cf.setForeground(QBrush(qcol(C.MUTED)))
        cur.insertText("  \u00b7  " + datetime.now().strftime("%H:%M"), cf)

        # bubble: a one-cell table sized to its content, aligned to its side
        tf = QTextTableFormat()
        tf.setBorder(0)
        tf.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_None)
        tf.setCellPadding(9)
        tf.setCellSpacing(0)
        tf.setMargin(0)
        tf.setAlignment(align)
        tf.setBackground(QBrush(qcol("#FFFFFF", 14) if mine else qcol(C.BLUE, 24)))
        tf.setWidth(QTextLength(QTextLength.Type.VariableLength, 0))
        table = cur.insertTable(1, 1, tf)
        cell = table.cellAt(0, 0)
        cell_fmt = cell.format()
        cell_fmt.setBackground(tf.background())
        cell.setFormat(cell_fmt)
        self._cell_cur = cell.firstCursorPosition()
        cbf = self._cell_cur.blockFormat()
        cbf.setLineHeight(130, 1)   # ProportionalHeight
        self._cell_cur.setBlockFormat(cbf)
        self._cell_fmt = self._cell_cur.charFormat()
        self._cell_fmt.clearBackground()
        self._cell_fmt.setFont(_font(T.BODY))
        self._cell_fmt.setForeground(QBrush(qcol(C.CHAT_USER if mine else "#D6ECFF")))

        self._text = body
        if mine:
            # what the user said is already known: show it at once
            self._cell_cur.insertText(body, self._cell_fmt)
            self._finish_bubble()
        else:
            self._pos = 0
            self._tmr.start(self._TYPE_MS)

    def _step(self):
        if self._pos < len(self._text):
            chunk = self._text[self._pos:self._pos + self._TYPE_CHUNK]
            self._cell_cur.insertText(chunk, self._cell_fmt)
            self._pos += len(chunk)
            self._scroll_end()
        else:
            self._tmr.stop()
            self._finish_bubble()

    def _finish_bubble(self):
        self._cell_cur = None
        self._scroll_end()
        QTimer.singleShot(16, self._next)
