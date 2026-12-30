"""The QR code and pairing code for the phone remote."""
from __future__ import annotations

import time
from typing import Callable, NamedTuple

from PyQt6.QtCore import QRectF, QSize, QTimer, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from core.ui.dialog import GlassDialog, dialog_button, divider, text_label
from core.ui.drawing import _brush, _font, _pen
from core.ui.theme import C

_KEY_LASTS = 600          # seconds; the phone server forgets a key after the same time


class Pairing(NamedTuple):
    """What the phone server hands out for one pairing, in the order it returns it."""
    url: str
    key: str
    scan_url: str = ""         # signs the phone in by itself
    typed_url: str = ""        # short enough to type
    note: str = ""             # how the phone gets here (same Wi-Fi, tunnel, ...)
    trust_url: str = ""        # downloads this computer's certificate
    fingerprint: str = ""


def qr_modules(text: str) -> list[list[bool]] | None:
    """The dark squares of a QR code, or None when it cannot be made."""
    try:
        import qrcode
        code = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
        code.add_data(text)
        return code.get_matrix()
    except Exception as e:
        print(f"[Remote] QR not drawn: {e}")
        return None


class QrView(QWidget):
    """Paints a QR code itself, so the installed app needs no picture library for it."""

    def __init__(self, side: int = 180):
        super().__init__()
        self.setFixedSize(side, side)
        self._modules: list[list[bool]] | None = None
        self._message = ""

    def show_code(self, text: str) -> None:
        self._modules = qr_modules(text) if text else None
        self._message = "" if self._modules else "No QR code.\nType the code below."
        self.update()

    def show_message(self, message: str) -> None:
        self._modules, self._message = None, message
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if self._modules is None:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(_pen(C.WHITE, 1.0, 30))
            p.setBrush(_brush(C.GLASS, 130))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
            p.setPen(_pen(C.SECONDARY))
            p.setFont(_font(12))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._message)
            return
        p.fillRect(self.rect(), QColor("white"))
        count = len(self._modules)
        cell = self.width() // count               # whole pixels keep the edges sharp
        start = (self.width() - cell * count) // 2
        for row, squares in enumerate(self._modules):
            for column, dark in enumerate(squares):
                if dark:
                    p.fillRect(start + column * cell, start + row * cell, cell, cell,
                               QColor("black"))


class RemoteKeyOverlay(GlassDialog):
    """Shows one pairing until the phone connects, the key runs out or it is closed."""

    SIZE = QSize(400, 560)

    def __init__(self, pairing: Pairing, new_pairing: Callable, parent=None):
        super().__init__(parent)
        self._new_pairing = new_pairing
        self._trusting = False

        self._qr = QrView()
        self._hint = text_label("", 11, C.MUTED, wrap=True)
        self._note = text_label("", 11, C.SECONDARY, wrap=True)
        self._address = text_label("", 11, C.BLUE, wrap=True)
        for label in (self._note, self._address):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._code = text_label("", 28, C.BLUE, bold=True)
        self._time_left = text_label("", 11, C.SECONDARY)
        self._trust = dialog_button("", self._switch_trust)

        column = QVBoxLayout(self)
        column.setContentsMargins(26, 20, 26, 18)
        column.setSpacing(8)
        column.addWidget(text_label("Connect your phone", 16, C.TEXT, bold=True))
        column.addWidget(self._qr, alignment=Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(self._hint)
        column.addWidget(self._note)
        column.addStretch()
        column.addWidget(divider())
        column.addWidget(text_label("Or open this address and type the code", 11, C.MUTED))
        column.addWidget(self._address)
        column.addWidget(self._code)
        column.addWidget(self._time_left)
        buttons = QHBoxLayout()
        buttons.addWidget(dialog_button("NEW KEY", self._renew, accent=True))
        buttons.addWidget(self._trust)
        buttons.addWidget(dialog_button("DISMISS", self.dismiss))
        column.addLayout(buttons)

        self._countdown = QTimer(self, interval=1000)
        self._countdown.timeout.connect(self._count_down)
        self._use(pairing)

    def _use(self, pairing: Pairing) -> None:
        self._pairing = pairing
        self._runs_out = time.monotonic() + _KEY_LASTS
        self._address.setText(pairing.typed_url or pairing.url)
        self._set_code(pairing.key, C.BLUE)
        self._trust.setVisible(bool(pairing.trust_url and pairing.fingerprint))
        self._trusting = False
        self._show_scan()
        self._countdown.start()
        self._count_down()

    def _set_code(self, text: str, color: str) -> None:
        self._code.setText(text)
        self._code.setStyleSheet(f"color: {color}; background: rgba(16, 18, 20, 0.5);"
                                 " border-radius: 14px; padding: 6px;")

    def _renew(self) -> None:
        answer = self._new_pairing()
        if answer:
            self._use(Pairing(*answer))

    def _switch_trust(self) -> None:
        self._trusting = not self._trusting
        self._show_scan()

    def _show_scan(self) -> None:
        """The code that pairs the phone, or the one that gives it this computer's certificate."""
        pairing = self._pairing
        self._trust.setText("BACK TO PAIRING" if self._trusting else "STOP THE WARNING")
        if self._trusting:
            pairs = pairing.fingerprint.split(":")
            half = len(pairs) // 2
            self._hint.setText("Scan to install this computer's certificate, then pair")
            self._note.setText("Trust it only if the phone shows this SHA-256 fingerprint:\n"
                               f"{' '.join(pairs[:half])}\n{' '.join(pairs[half:])}")
            self._qr.show_code(pairing.trust_url)
        else:
            self._hint.setText("Scan with your phone camera to connect")
            self._note.setText(pairing.note or "Phone must be on the same Wi-Fi as this PC.")
            self._qr.show_code(pairing.scan_url or pairing.typed_url or pairing.url)

    def _count_down(self) -> None:
        left = round(self._runs_out - time.monotonic())
        if left <= 0:
            self.dismiss()
        else:
            self._time_left.setText(f"This code works for {left // 60}:{left % 60:02d} more")

    def mark_connected(self) -> None:
        self._countdown.stop()
        self._trust.hide()
        self._qr.show_message("Your phone is connected")
        self._hint.setText("")
        self._note.setText("")
        self._set_code("CONNECTED", C.GREEN)
        self._time_left.setText("You can close this now")

    def dismiss(self) -> None:
        self._countdown.stop()
        super().dismiss()
