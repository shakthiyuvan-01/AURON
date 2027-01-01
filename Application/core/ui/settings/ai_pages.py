"""Part of SettingsOverlay: the Gemini and xKiro pages: keys, models and connection tests."""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from core.ui.buttons import _IconButton
from core.ui.fields import _SecretEdit
from core.ui.theme import C


class AiPages:
    """The Gemini and xKiro pages: keys, models and connection tests.

    Needs: _combo, _ghost_btn, _make_field, _note, _page, _page_title, _row, _secret,
    _set_note.
    """

    _GEMINI_MODELS = [
        "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro",
    ]
    _XKIRO_DEFAULT_MODEL = "cohere/command-a"
    _MAX_BACKUP_KEYS = 4

    # ── Gemini ────────────────────────────────────────────────────────────

    def _build_gemini_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "GEMINI",
            "Powers live voice, transcription and AURON's main brain. Keys stay on this PC."))

        box, bl = self._make_field("key", "API KEY", "From Google AI Studio — starts with 'AQ.' (older keys: 'AIza')")
        self._gem_key = self._secret(placeholder="AQ.…")
        self._gem_test = self._ghost_btn("TEST KEY", 104)
        self._gem_test.clicked.connect(self._test_gemini)
        bl.addLayout(self._row(self._gem_key, self._gem_test))
        self._gem_note = self._note()
        bl.addWidget(self._gem_note)
        lay.addWidget(box)

        box, bl = self._make_field("chip", "MODEL",
                                   "Used for typed chat and tool calls. Pick one, or type any model id.")
        self._gem_model = self._combo(items=self._GEMINI_MODELS, editable=True)
        self._gem_model.lineEdit().setPlaceholderText("gemini-2.5-flash")
        self._gem_fetch = self._ghost_btn("LIST MODELS", 104)
        self._gem_fetch.setToolTip("Ask Google which models this key can use")
        self._gem_fetch.clicked.connect(self._fetch_gemini_models)
        bl.addLayout(self._row(self._gem_model, self._gem_fetch))
        lay.addWidget(box)

        box, bl = self._make_field(
            "shield", "BACKUP KEYS",
            "When the main key runs out of quota, AURON switches to the next backup key "
            "automatically instead of pausing Gemini.")
        self._backup_wrap = QVBoxLayout(); self._backup_wrap.setSpacing(6)
        bl.addLayout(self._backup_wrap)
        self._backup_rows: list[tuple[QWidget, _SecretEdit]] = []
        self._backup_add = self._ghost_btn("+ ADD BACKUP KEY")
        self._backup_add.clicked.connect(lambda: self._add_backup_row(""))
        add_row = QHBoxLayout(); add_row.addWidget(self._backup_add); add_row.addStretch(1)
        bl.addLayout(add_row)
        self._backup_note = self._note()
        bl.addWidget(self._backup_note)
        lay.addWidget(box)
        lay.addStretch(1)

    def _add_backup_row(self, value: str):
        if len(self._backup_rows) >= self._MAX_BACKUP_KEYS:
            return
        row = QWidget(); row.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(8)
        ed = self._secret(value, f"Backup key {len(self._backup_rows) + 1}")
        test = self._ghost_btn("TEST", 64)
        rm = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=34, square=True)
        rm.setToolTip("Remove this backup key")
        h.addWidget(ed, 1); h.addWidget(test); h.addWidget(rm)
        entry = (row, ed)
        test.clicked.connect(lambda: self._test_backup(ed, test))
        rm.clicked.connect(lambda: self._remove_backup_row(entry))
        self._backup_rows.append(entry)
        self._backup_wrap.addWidget(row)
        self._backup_add.setEnabled(len(self._backup_rows) < self._MAX_BACKUP_KEYS)

    def _test_backup(self, ed: QLineEdit, button: QPushButton):
        from core.settings_store import test_gemini_key
        key = ed.text()
        self._run_test("backup", lambda: test_gemini_key(key, ""), button)

    def _remove_backup_row(self, entry):
        if entry in self._backup_rows:
            self._backup_rows.remove(entry)
            entry[0].setParent(None)
            entry[0].deleteLater()
        self._backup_add.setEnabled(True)

    # ── xKiro ─────────────────────────────────────────────────────────────

    def _build_xkiro_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "XKIRO",
            "Cloud fallback brain — answers with tools when Gemini is busy or out of quota."))

        box, bl = self._make_field("key", "API KEY", "From your xKiro account (xkiro.com)")
        self._xk_key = self._secret(placeholder="xk-…")
        self._xk_test = self._ghost_btn("TEST KEY", 104)
        self._xk_test.clicked.connect(self._test_xkiro)
        bl.addLayout(self._row(self._xk_key, self._xk_test))
        self._xk_note = self._note()
        bl.addWidget(self._xk_note)
        lay.addWidget(box)

        box, bl = self._make_field("chip", "MODEL",
                                   "Must be a tool-capable model id like 'cohere/command-a'.")
        self._xk_model = self._combo(items=[self._XKIRO_DEFAULT_MODEL], editable=True)
        self._xk_model.lineEdit().setPlaceholderText(self._XKIRO_DEFAULT_MODEL)
        self._xk_fetch = self._ghost_btn("LIST MODELS", 104)
        self._xk_fetch.clicked.connect(self._fetch_xkiro_models)
        bl.addLayout(self._row(self._xk_model, self._xk_fetch))
        lay.addWidget(box)

        from core.ui.third_api_overlay import ThirdApiForm
        box, bl = self._make_field("bot", "THIRD API", "Sandbase, asked when the AIs before it do not answer")
        bl.addWidget(ThirdApiForm())
        lay.addWidget(box)
        lay.addStretch(1)

    # ── key tests (run off the UI thread) ─────────────────────────────────

    def _run_test(self, which: str, fn, button: QPushButton | None = None):
        if button is not None:
            button.setEnabled(False)
            button.setProperty("_label", button.text())
            button.setText("TESTING…")
        self._test_buttons = getattr(self, "_test_buttons", {})
        self._test_buttons[which] = button

        def work():
            try:
                ok, msg = fn()
            except Exception as e:
                ok, msg = False, f"Test failed: {e}"
            try:
                self._testDone.emit(which, ok, msg)
            except RuntimeError:
                pass   # dialog closed meanwhile
        threading.Thread(target=work, daemon=True, name=f"AURON-KeyTest-{which}").start()

    def _on_test_done(self, which: str, ok: bool, msg: str):
        btn = getattr(self, "_test_buttons", {}).pop(which, None)
        if btn is not None:
            try:
                btn.setEnabled(True)
                btn.setText(btn.property("_label") or "TEST")
            except RuntimeError:
                pass
        target = {"gemini": self._gem_note, "xkiro": self._xk_note,
                  "backup": self._backup_note}.get(which)
        if target is not None:
            self._set_note(target, ok, ("✓ " if ok else "✕ ") + msg)

    def _test_gemini(self):
        from core.settings_store import test_gemini_key
        key, model = self._gem_key.text(), self._gem_model.currentText()
        self._run_test("gemini", lambda: test_gemini_key(key, model), self._gem_test)

    def _test_xkiro(self):
        from core.settings_store import test_xkiro_key
        key, model = self._xk_key.text(), self._xk_model.currentText()
        self._run_test("xkiro", lambda: test_xkiro_key(key, model), self._xk_test)

    def _fetch_models(self, which, fn, button):
        button.setEnabled(False)

        def work():
            try:
                models, err = fn(), ""
            except Exception as e:
                models, err = [], str(e)
            try:
                self._modelsDone.emit(which, models, err)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name=f"AURON-Models-{which}").start()

    def _fetch_gemini_models(self):
        from core.settings_store import list_gemini_models
        key = self._gem_key.text().strip()
        if not key:
            self._set_note(self._gem_note, False, "✕ Enter a Gemini key first.")
            return
        self._fetch_models("gemini", lambda: list_gemini_models(key), self._gem_fetch)

    def _fetch_xkiro_models(self):
        key = self._xk_key.text().strip()
        if not key:
            self._set_note(self._xk_note, False, "✕ Enter an xKiro key first.")
            return

        def fetch():
            import requests
            from core.providers.xkiro import _base_url
            r = requests.get(f"{_base_url()}/models",
                             headers={"Authorization": f"Bearer {key}"}, timeout=8)
            r.raise_for_status()
            return sorted({m.get("id", "") for m in r.json().get("data", []) if m.get("id")})
        self._fetch_models("xkiro", fetch, self._xk_fetch)

    def _on_models_done(self, which: str, models: list, err: str):
        cb, btn, note = ((self._gem_model, self._gem_fetch, self._gem_note) if which == "gemini"
                         else (self._xk_model, self._xk_fetch, self._xk_note))
        try:
            btn.setEnabled(True)
        except RuntimeError:
            return
        if err or not models:
            self._set_note(note, False, f"✕ Could not list models: {err or 'none returned'}"[:160])
            return
        current = cb.currentText().strip()
        cb.clear()
        cb.addItems(models)
        if current:
            idx = cb.findText(current, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            else:
                cb.setEditText(current)
        self._set_note(note, True, f"✓ {len(models)} models available for this key.")
