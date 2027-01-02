"""Input fields, and the styles the Settings fields share."""
from __future__ import annotations

from PyQt6.QtWidgets import QLineEdit

from core.ui.buttons import _IconButton
from core.ui.drawing import _font
from core.ui.paths import _CHEVRON_DOWN
from core.ui.theme import C


_INPUT_QSS = f"""
    QLineEdit {{
        background: rgba(16, 18, 20, 0.82);
        color: {C.TEXT};
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 0 12px;
        selection-background-color: rgba({C.BLUE_RGB}, 0.35);
    }}
    QLineEdit:hover {{ border: 1px solid rgba(255, 255, 255, 0.14); }}
    QLineEdit:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
"""
_TEXT_QSS = f"""
    QTextEdit {{
        background: rgba(16, 18, 20, 0.82);
        color: {C.TEXT};
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 7px 11px;
        selection-background-color: rgba({C.BLUE_RGB}, 0.35);
    }}
    QTextEdit:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
"""
_COMBO_QSS = f"""
    QComboBox {{
        background: rgba(16, 18, 20, 0.82);
        color: {C.TEXT};
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 0 12px;
    }}
    QComboBox:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
    QComboBox:hover {{ border: 1px solid rgba(255, 255, 255, 0.14); }}
    QComboBox::drop-down {{ border: none; width: 30px; }}
    QComboBox::down-arrow {{
        image: url("{_CHEVRON_DOWN}");
        width: 12px; height: 12px;
        margin-right: 10px;
    }}
    QComboBox QAbstractItemView {{
        background: #13161B;
        color: {C.TEXT};
        border: 1px solid rgba(255, 255, 255, 0.10);
        border-radius: 10px;
        selection-background-color: rgba({C.BLUE_RGB}, 0.18);
        selection-color: {C.WHITE};
        outline: none;
    }}
"""


class _SecretEdit(QLineEdit):
    """Password field with an inline reveal toggle (eye / eye-off)."""

    def __init__(self, value="", placeholder="", parent=None):
        super().__init__(value, parent)
        self.setEchoMode(QLineEdit.EchoMode.Password)
        self.setFont(_font(10))
        self.setFixedHeight(34)
        self.setPlaceholderText(placeholder)
        self.setStyleSheet(
            _INPUT_QSS + " QLineEdit { padding-right: 34px; }"
        )
        self._visible = False
        self._toggle = _IconButton("", "eye", color=C.TEXT_DIM, fixed_h=22, square=True)
        self._toggle.setParent(self)
        self._toggle.clicked.connect(self._reveal)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        s = 22
        self._toggle.setGeometry(self.width() - s - 8, (self.height() - s) // 2, s, s)

    def _reveal(self):
        self._visible = not self._visible
        self.setEchoMode(QLineEdit.EchoMode.Normal
                         if self._visible else QLineEdit.EchoMode.Password)
        self._toggle._icon = "eye-off" if self._visible else "eye"
        self._toggle.update()
