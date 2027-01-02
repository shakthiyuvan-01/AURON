"""Part of SettingsOverlay: the Audio page: voice, microphone, speaker and language."""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from core import local_hearing
from core.ui.drawing import _font
from core.ui.paths import _OS_LABEL
from core.ui.theme import C


class AudioPage:
    """The Audio page: voice, microphone, speaker and language.

    Needs: _choice, _combo, _make_field, _page, _page_title.
    """

    _ENGINES = [("kokoro", "Kokoro — warm local voice (default, offline)"),
                ("gemini", "Gemini voice — cloud"),
                ("edgetts", "Edge voice — online, free")]
    _VOICE_WAIT = [(1.5, "1.5 s — switch to local voice sooner"),
                   (2.5, "2.5 s — balanced"),
                   (4.0, "4 s — wait longer for Gemini voice")]

    _LISTENERS = [(local_hearing.GEMINI, "Gemini, online"),
                  (local_hearing.HERE, "Only this computer — your voice is not sent anywhere")]

    def _build_audio_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "SYSTEM AUDIO",
            f"AURON uses the {_OS_LABEL} default microphone and speaker. When unmuted, microphone audio is sent to Gemini, unless you choose this computer below.",
        ))

        box, bl = self._make_field("speaker", "SPEAKER", f"{_OS_LABEL} default output — no device selection needed")
        bl.addWidget(QLabel("Automatic"))
        lay.addWidget(box)

        box, bl = self._make_field("mic", "MICROPHONE", f"{_OS_LABEL} default input — mute with the microphone button")
        bl.addWidget(QLabel("Automatic"))
        lay.addWidget(box)

        box, bl = self._make_field(
            "shield", "WHO RECOGNISES YOUR SPEECH",
            "Speech recognition on this computer understands English and works without the internet. "
            "Once downloaded, it also takes over whenever Gemini can't listen. The text of what you "
            "say still goes to the AI that answers.")
        self._hearing = self._choice(self._LISTENERS, local_hearing.GEMINI)
        bl.addWidget(self._hearing)
        self._hearing_download = QPushButton()
        self._hearing_download.setFixedHeight(32)
        self._hearing_download.setFont(_font(10, QFont.Weight.DemiBold))
        self._hearing_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hearing_download.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.10); color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 9px; padding: 0 18px;
            }}
            QPushButton:hover {{ border: 1px solid rgba({C.BLUE_RGB}, 0.40); }}
            QPushButton:disabled {{ color: {C.TEXT_MED}; }}
        """)
        self._hearing_download.clicked.connect(self._download_hearing)
        self._hearingProgress.connect(self._hearing_download.setText)
        self._hearingDone.connect(self._on_hearing_done)
        self._on_hearing_done(local_hearing.downloaded())
        bl.addWidget(self._hearing_download)
        lay.addWidget(box)

        from core.settings_store import SPEECH_SPEEDS
        box, bl = self._make_field(
            "volume-2", "SPEECH SPEED",
            "How fast AURON talks. Applies to every voice from the next reply.",
        )
        self._speech_speed = self._combo(
            "Fast (1.2x)", [label for label, _ in SPEECH_SPEEDS], editable=False
        )
        bl.addWidget(self._speech_speed)
        lay.addWidget(box)

        from core import push_to_talk
        box, bl = self._make_field("keyboard", "PUSH-TO-TALK",
                                   "Hold this key to talk; the microphone stays closed otherwise. Works in any app.")
        self._ptt_key = self._choice([(k, name) for k, (name, _codes) in push_to_talk.KEYS.items()],
                                     push_to_talk.saved_key())
        bl.addWidget(self._ptt_key)
        lay.addWidget(box)

        # Test buttons
        test_box = QWidget()
        test_box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        test_lay = QHBoxLayout(test_box)
        test_lay.setContentsMargins(0, 8, 0, 0)
        test_lay.setSpacing(10)

        test_out_btn = QPushButton("TEST OUTPUT")
        test_out_btn.setFixedHeight(32)
        test_out_btn.setFont(_font(10, QFont.Weight.DemiBold))
        test_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_out_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.10);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 18px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.16);
                border: 1px solid rgba({C.BLUE_RGB}, 0.40);
            }}
        """)
        test_out_btn.clicked.connect(self._test_audio_output)
        test_lay.addWidget(test_out_btn)

        test_in_btn = QPushButton("TEST INPUT")
        test_in_btn.setFixedHeight(32)
        test_in_btn.setFont(_font(10, QFont.Weight.DemiBold))
        test_in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_in_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(255, 180, 0, 0.10);
                color: #FFB400;
                border: 1px solid rgba(255, 180, 0, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 18px;
            }}
            QPushButton:hover {{
                background: rgba(255, 180, 0, 0.16);
                border: 1px solid rgba(255, 180, 0, 0.40);
            }}
        """)
        test_in_btn.clicked.connect(self._test_audio_input)
        test_lay.addWidget(test_in_btn)

        test_lay.addStretch(1)
        lay.addWidget(test_box)

        # English-only listening: voice in other languages is ignored.
        self._english_only = True
        self._english_only_btn = QPushButton("ENGLISH-ONLY LISTENING: ON")
        self._english_only_btn.setFixedHeight(30)
        self._english_only_btn.setFont(_font(8, QFont.Weight.Bold))
        self._english_only_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._english_only_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
            f"border: 1px solid {C.BORDER}; border-radius: 10px; }}"
            f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}"
        )
        self._english_only_btn.clicked.connect(self._on_english_only_click)
        box, bl = self._make_field(
            "mic", "ENGLISH-ONLY LISTENING",
            "Only respond to spoken English. Speech in Telugu, Hindi or other "
            "languages is ignored and noted in the log. Typed chat is not affected.")
        bl.addWidget(self._english_only_btn)
        lay.addWidget(box)

        lay.addStretch(1)

    def _download_hearing(self):
        self._hearing_download.setEnabled(False)

        def show(progress):
            self._hearingProgress.emit(progress.text())

        def work():
            try:
                self._hearingDone.emit(local_hearing.download(show))
            except RuntimeError:      # Settings was closed for good; what arrived is kept
                pass

        threading.Thread(target=work, daemon=True, name="AURON-HearingDownload").start()

    def _on_hearing_done(self, ok: bool):
        self._hearing_download.setEnabled(not ok)
        if ok:
            self._hearing_download.setText("Downloaded and ready on this computer")
        elif not self._hearing_download.text():
            self._hearing_download.setText(f"Download speech recognition ({local_hearing.TOTAL_MB} MB)")

    def _on_english_only_click(self):
        self._set_english_only(not self._english_only)

    def _set_english_only(self, on: bool):
        self._english_only = bool(on)
        self._english_only_btn.setText(
            "ENGLISH-ONLY LISTENING: ON" if self._english_only
            else "ENGLISH-ONLY LISTENING: OFF")

    # ── Audio test methods ────────────────────────────────────────────────

    def _test_audio_output(self):
        """Play a test tone through the default output device."""
        try:
            import sounddevice as sd
            import numpy as np
            # Play a 440 Hz tone for 500ms
            sr = 48000
            duration = 0.5
            t = np.arange(int(sr * duration)) / sr
            tone = (np.sin(2 * np.pi * 440 * t) * 32767 * 0.3).astype(np.int16)
            from core.audio_devices import in_use
            with in_use():
                sd.play(tone, samplerate=sr, device=None, blocking=True)
            self._status.setText(f"Test played through the {_OS_LABEL} default speaker")
            self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        except Exception as e:
            self._status.setText(f"Test failed: {e}")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")

    def _test_audio_input(self):
        """Check the default microphone input level."""
        try:
            import sounddevice as sd
            import numpy as np
            # Record 500ms
            sr = 16000
            duration = 0.5
            from core.audio_devices import in_use
            with in_use():
                recording = sd.rec(int(sr * duration), samplerate=sr, channels=1, dtype='int16',
                                   device=None, blocking=True)
            rms = np.sqrt(np.mean(recording.astype(np.float32) ** 2))
            db = 20 * np.log10(max(rms, 1e-10))
            self._status.setText(f"{_OS_LABEL} default microphone level: {db:.1f} dBFS")
            self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        except Exception as e:
            self._status.setText(f"Test failed: {e}")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
