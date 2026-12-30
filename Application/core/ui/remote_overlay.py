"""The QR code and pairing code for the phone remote."""
from __future__ import annotations

import time

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.ui.drawing import _add_glass_shadow, _font
from core.ui.theme import C


class RemoteKeyOverlay(QWidget):
    closed = pyqtSignal()

    _OW, _OH = 400, 560

    def __init__(self, url: str, key: str, auto_login_url: str = "",
                 manual_url: str = "", expiry_secs: int = 600, status: str = "",
                 trust_url: str = "", fingerprint: str = "", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            RemoteKeyOverlay {{
                background: rgba(10, 11, 13, 240);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=40, alpha=160)
        self._expiry          = time.time() + expiry_secs
        self._on_new_key      = None
        self._auto_login_url  = auto_login_url
        self._manual_url      = manual_url or url
        self._trust_url       = trust_url
        self._fingerprint     = fingerprint
        self._trusting        = False
        self._status          = status or "Phone must be on the same Wi-Fi as this PC."

        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 18, 26, 18)
        lay.setSpacing(6)

        def _lbl(txt, fs=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(_font(fs, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            w.setWordWrap(True)
            return w

        lay.addWidget(_lbl("REMOTE ACCESS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep)

        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setFixedSize(178, 178)
        self._qr_label.setStyleSheet(
            "background: white; border-radius: 12px; padding: 4px;"
        )
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self._qr_label)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        self._update_qr(auto_login_url)

        self._scan_lbl = _lbl("", 8, color=C.TEXT_DIM)
        lay.addWidget(self._scan_lbl)
        self._status_lbl = _lbl("", 8, color=C.TEXT_MED)
        self._status_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._status_lbl)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_lbl("Or open this address on the phone and type the key:", 7,
                           color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))

        self._url_lbl = QLabel(self._manual_url)
        self._url_lbl.setFont(QFont("Courier New", 8))
        self._url_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        self._url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._url_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._url_lbl)

        lay.addWidget(_lbl("PAIRING CODE", 7, True, color=C.TEXT_DIM))
        self._key_lbl = QLabel(key)
        self._key_lbl.setFont(_font(28, QFont.Weight.Bold))
        self._key_lbl.setStyleSheet(f"""
            color: {C.PRI};
            background: rgba(16, 18, 20, 0.5);
            border: 1px solid rgba({C.BLUE_RGB}, 0.14);
            border-radius: 14px;
            padding: 6px 4px;
        """)
        self._key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._key_lbl)

        self._timer_lbl = QLabel()
        self._timer_lbl.setFont(_font(8))
        self._timer_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._timer_lbl)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        new_btn = QPushButton("NEW KEY")
        new_btn.setFixedHeight(30)
        new_btn.setFont(_font(7, QFont.Weight.DemiBold))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(16, 18, 20, 0.5);
                color: {C.PRI};
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 9px;
                letter-spacing: 0.6px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.07);
                border: 1px solid rgba({C.BLUE_RGB}, 0.18);
            }}
        """)
        new_btn.clicked.connect(self._refresh_key)
        btn_row.addWidget(new_btn)

        self._trust_btn = QPushButton()
        self._trust_btn.setFixedHeight(30)
        self._trust_btn.setFont(new_btn.font())
        self._trust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._trust_btn.setStyleSheet(new_btn.styleSheet())
        self._trust_btn.clicked.connect(lambda: self._show_trust(not self._trusting))
        self._trust_btn.setVisible(bool(trust_url and fingerprint))
        btn_row.addWidget(self._trust_btn)

        close_btn = QPushButton("DISMISS")
        close_btn.setFixedHeight(30)
        close_btn.setFont(_font(7, QFont.Weight.DemiBold))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 9px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid rgba({C.BLUE_RGB}, 0.14); }}
        """)
        close_btn.clicked.connect(self._do_close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._ctimer = QTimer(self)
        self._ctimer.timeout.connect(self._tick)
        self._ctimer.start(1000)
        self._tick()
        self._show_trust(False)

    def _show_trust(self, on: bool) -> None:
        """Swap between the pairing QR and the one that installs AURON's certificate."""
        self._trusting = on
        self._trust_btn.setText("BACK TO PAIRING" if on else "STOP THE WARNING")
        if on:
            self._scan_lbl.setText("Scan to install this computer's certificate, then pair")
            half = self._fingerprint.replace(":", " ")
            self._status_lbl.setText("Trust it only if the phone shows this SHA-256 fingerprint:\n"
                                     f"{half[:47]}\n{half[48:]}")
        else:
            self._scan_lbl.setText("Scan with your phone camera to connect")
            self._status_lbl.setText(self._status)
        self._update_qr(self._trust_url if on else (self._auto_login_url or self._manual_url))

    def set_new_key_callback(self, fn) -> None:
        self._on_new_key = fn

    def _update_qr(self, url: str) -> None:
        """Draw the QR straight from its module matrix with QPainter.

        No Pillow or image plugins are needed, so the QR shows in the
        installed app too. If the qrcode package is missing, the 6-character
        code below still lets the phone connect.
        """
        self._qr_label.setStyleSheet("background: white; border-radius: 12px; padding: 4px;")
        if not url:
            self._qr_label.setText("—")
            return
        try:
            import qrcode as _qrmod
            qr = _qrmod.QRCode(border=2, error_correction=_qrmod.constants.ERROR_CORRECT_M)
            qr.add_data(url)
            qr.make(fit=True)
            matrix = qr.get_matrix()
        except Exception as e:
            print(f"[Remote] QR not drawn: {e}")
            self._qr_label.setText("QR unavailable\nUse the code below")
            self._qr_label.setFont(_font(9, QFont.Weight.DemiBold))
            self._qr_label.setStyleSheet(
                f"color: {C.TEXT_MED}; background: rgba(16, 18, 20, 0.5);"
                " border: 1px dashed rgba(255, 255, 255, 0.12); border-radius: 12px;")
            return
        n = len(matrix)
        side = 170
        cell = max(1, side // n)
        size = cell * n
        img = QImage(size, size, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        painter = QPainter(img)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("black"))
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.drawRect(x * cell, y * cell, cell, cell)
        painter.end()
        self._qr_label.setPixmap(QPixmap.fromImage(img))

    def _tick(self):
        remaining = max(0, int(self._expiry - time.time()))
        m, s = divmod(remaining, 60)
        self._timer_lbl.setText(f"Key expires in  {m:02d}:{s:02d}")
        if remaining == 0:
            self._do_close()

    def mark_connected(self) -> None:
        self._ctimer.stop()
        self._key_lbl.setText("CONNECTED")
        self._key_lbl.setStyleSheet(f"""
            color: {C.GREEN};
            background: rgba({C.GREEN_RGB}, 0.08);
            border: 1px solid rgba({C.GREEN_RGB}, 0.40);
            border-radius: 9px;
            padding: 6px 4px;
            letter-spacing: 4px;
        """)
        self._qr_label.setText("✓")
        self._qr_label.setFont(QFont("Courier New", 54, QFont.Weight.Bold))
        self._qr_label.setStyleSheet(
            f"color: {C.GREEN}; background: #00140A; border-radius: 12px;"
        )
        self._trust_btn.hide()
        self._timer_lbl.setText("Phone connected — AURON ready")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _refresh_key(self):
        if self._on_new_key:
            result = self._on_new_key()
            if result:
                url    = result[0]
                key    = result[1]
                auto   = result[2] if len(result) >= 3 else ""
                manual = result[3] if len(result) >= 4 else url
                if len(result) >= 5 and result[4]:
                    self._status = result[4]
                if len(result) >= 7:
                    self._trust_url, self._fingerprint = result[5], result[6]
                self._manual_url     = manual or url
                self._url_lbl.setText(self._manual_url)
                self._key_lbl.setText(key)
                self._auto_login_url = auto
                self._qr_label.setStyleSheet(
                    "background: white; border-radius: 12px; padding: 4px;")
                self._trust_btn.setVisible(bool(self._trust_url and self._fingerprint))
                self._show_trust(False)
                self._expiry = time.time() + 600
                self._key_lbl.setStyleSheet(f"""
                    color: {C.ACC};
                    background: rgba(16, 18, 20, 0.5);
                    border: 1px solid rgba({C.BLUE_RGB}, 0.16);
                    border-radius: 14px;
                    padding: 6px 4px;
                """)
                self._timer_lbl.setStyleSheet(
                    f"color: {C.TEXT_MED}; background: transparent;"
                )
                self._ctimer.start(1000)
                self._tick()

    def _do_close(self):
        self._ctimer.stop()
        self.hide()
        self.closed.emit()
