"""Part of SettingsOverlay: fills the pages from the saved settings, then checks and saves what was changed."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt

from core.ui.paths import BASE_DIR
from core.ui.theme import C


class Saving:
    """Fills the pages from the saved settings, then checks and saves what was changed.

    Needs: _add_backup_row, _do_close, _gather_whatsapp, _select_data, _set_accents,
    _set_english_only, _set_social_status, _show_whatsapp.
    """

    def _gather_providers(self) -> dict:
        out = {
            "gemini_api_key": self._gem_key.text().strip(),
            "gemini_model":   self._gem_model.currentText().strip(),
            "gemini_backup_keys": [ed.text().strip() for _, ed in self._backup_rows],
            "xkiro_api_key":  self._xk_key.text().strip(),
            "xkiro_model":    self._xk_model.currentText().strip(),
            "provider_mode":  self._perf_mode.currentData(),
            "tts_engine":     self._perf_engine.currentData(),
            "gemini_tts_first_audio_seconds": self._perf_wait.currentData(),
        }
        return {k: v for k, v in out.items() if v not in (None, "")}

    def _gather_ui_prefs(self) -> dict:
        return {
            "accent":       self._accent_val.upper(),
            "accent2":      self._accent2_val.upper(),
            "hud_quality":  self._perf_quality.currentData(),
            "hud_fps":      self._perf_fps.currentData(),
            "ambient_glow": bool(self._perf_glow.currentData()),
        }

    def _validate(self) -> str:
        """Return an error to show, or "" when the form can be saved."""
        keys = [("Gemini", self._gem_key.text()), ("xKiro", self._xk_key.text())]
        keys += [("Backup", ed.text()) for _, ed in self._backup_rows]
        for name, key in keys:
            if key.strip() and any(c.isspace() for c in key.strip()):
                return f"The {name} key contains spaces."
        model = self._gem_model.currentText().strip()
        if model and (" " in model or not model.lower().startswith(("gemini", "models/gemini", "learnlm", "gemma"))):
            return "Gemini model should look like 'gemini-2.5-flash'."
        xm = self._xk_model.currentText().strip()
        if xm and "/" not in xm:
            return "xKiro model needs a 'provider/model' id."
        return ""

    def _gather_profile(self) -> dict:
        fav = "\n".join(l for l in self._fav.toPlainText().splitlines() if l.strip())
        return {
            "name":       self._name.text().strip(),
            "city":       self._city.text().strip(),
            "language":   self._lang.currentText().strip(),
            "dob":        self._dob.text().strip(),
            "favorites":  fav,
            "rules":      self._rules.toPlainText().strip(),
            "news_city":  self._news.text().strip(),
        }

    def _gather_social(self) -> dict:
        return {
            "youtube_client_secret":  self._yt_client.text().strip(),
            "instagram_access_token": self._ig_token.text().strip(),
            "instagram_user_id":      self._ig_user.text().strip(),
            "instagram_page_id":      self._ig_page.text().strip(),
        }

    def _gather_audio(self) -> dict:
        out = {}
        if hasattr(self, '_audio_output'):
            v = self._audio_output.currentText().strip()
            if v:
                out["audio_output_device"] = v
        if hasattr(self, '_audio_input'):
            v = self._audio_input.currentText().strip()
            if v:
                out["audio_input_device"] = v
        if hasattr(self, '_english_only'):
            out["english_only_listening"] = self._english_only
        if hasattr(self, '_ptt_key'):
            out["push_to_talk"] = self._ptt_key.currentData() or "off"
        if hasattr(self, '_hearing'):
            out["hearing"] = self._hearing.currentData()
        return out

    def _save_permissions(self) -> list[str]:
        from core import permissions
        try:
            permissions.switch({name: choice.currentData() for name, choice in self._permissions.items()})
        except OSError as e:
            return [f"Permissions were not saved: {e}"]
        return []

    def _save(self):
        from core.settings_store import save_providers, save_profile, save_ui_prefs

        problem = self._validate()
        if problem:
            self._status.setText(problem)
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return

        prov = self._gather_providers()
        prof = self._gather_profile()
        audio = self._gather_audio()
        ui_prefs = self._gather_ui_prefs()
        r1 = save_providers(prov)
        r2 = save_profile(prof)
        if hasattr(self, "_speech_speed"):
            from core.settings_store import SPEECH_SPEEDS, save_speech_speed
            chosen = dict(SPEECH_SPEEDS).get(self._speech_speed.currentText())
            if chosen is not None:
                r1["errors"] += save_speech_speed(chosen)["errors"]
        from core.settings_store import save_chat_takeover, save_social, save_whatsapp
        r4 = save_social(self._gather_social())
        r4["errors"] += save_chat_takeover({"engine": self._takeover_engine.currentData(),
                                            "poll_seconds": self._takeover_poll.currentData(),
                                            "minutes": self._takeover_minutes.currentData()})["errors"]
        r4["errors"] += save_whatsapp(self._gather_whatsapp())["errors"]
        r3 = save_ui_prefs(ui_prefs)
        if self.performance_changed and not r3["errors"]:
            try:
                self.performance_changed(ui_prefs["hud_quality"], ui_prefs["hud_fps"],
                                         ui_prefs["ambient_glow"])
            except Exception as e:
                print(f"[Settings] Could not apply performance settings: {e}")

        # Save audio devices to persona_config.json
        if audio:
            try:
                from core.safe_store import update_json
                update_json(BASE_DIR / "core" / "persona" / "persona_config.json", audio)
            except Exception as e:
                print(f"[Audio] Failed to save device config: {e}")
            if "push_to_talk" in audio:
                from core import push_to_talk
                push_to_talk.configure(audio["push_to_talk"])

        errs = r1["errors"] + r2["errors"] + r3["errors"] + r4["errors"]
        errs = self._save_permissions() + errs
        if errs:
            self._status.setText("  ".join(errs)[:56])
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return

        colours_changed = any(k in r3["saved"] for k in ("accent", "accent2"))
        self._status.setText("Saved — restart AURON to see the new colours"
                             if colours_changed else "Saved")
        self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        QTimer.singleShot(1800 if colours_changed else 750, self._do_close)

    def load_current_values(self):
        from core.settings_store import load_providers, load_profile, load_whatsapp
        self._show_whatsapp(load_whatsapp())
        p = load_providers()
        prof = load_profile()
        self._gem_key.setText(p.get("gemini_api_key", ""))
        model = p.get("gemini_model", "")
        if model:
            idx = self._gem_model.findText(model, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                self._gem_model.setCurrentIndex(idx)
            else:
                self._gem_model.setEditText(model)
        for key in p.get("gemini_backup_keys", []):
            self._add_backup_row(key)
        self._xk_key.setText(p.get("xkiro_api_key", ""))
        self._xk_model.setEditText(p.get("xkiro_model", "") or self._XKIRO_DEFAULT_MODEL)
        self._select_data(self._perf_mode, p.get("provider_mode", "cloud"))
        self._select_data(self._perf_engine, p.get("tts_engine", "kokoro"))
        self._select_data(self._perf_wait, p.get("gemini_tts_first_audio_seconds", 2.5))
        try:
            from core.settings_store import load_ui_prefs
            prefs = load_ui_prefs()
            self._set_accents(prefs["accent"], prefs["accent2"])
            self._select_data(self._perf_quality, prefs["hud_quality"])
            self._select_data(self._perf_fps, prefs["hud_fps"])
            self._select_data(self._perf_glow, bool(prefs["ambient_glow"]))
        except Exception as e:
            print(f"[Settings] Could not load appearance prefs: {e}")
        self._name.setText(prof.get("name", ""))
        self._city.setText(prof.get("city", ""))
        lang = prof.get("language", "")
        if lang:
            idx = self._lang.findText(lang, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                self._lang.setCurrentIndex(idx)
            else:
                self._lang.setEditText(lang)
        self._dob.setText(prof.get("dob", ""))
        self._fav.setPlainText(prof.get("favorites", ""))
        self._rules.setPlainText(prof.get("rules", ""))
        self._news.setText(prof.get("news_city", ""))
        if hasattr(self, "_speech_speed"):
            from core.settings_store import SPEECH_SPEEDS, load_speech_speed
            current = load_speech_speed()
            label = min(SPEECH_SPEEDS, key=lambda item: abs(item[1] - current))[0]
            self._speech_speed.setCurrentIndex(self._speech_speed.findText(label))

        try:
            from core.settings_store import load_social
            soc = load_social()
            self._yt_client.clear()
            self._ig_token.setText(soc.get("instagram_access_token", ""))
            self._ig_user.setText(soc.get("instagram_user_id", ""))
            self._ig_page.setText(soc.get("instagram_page_id", ""))
            st = soc.get("youtube_status", "")
            self._set_social_status(st, True if st == "Connected." else None)
        except Exception as e:
            print(f"[Social] Could not load settings: {e}")

        # Load audio devices from persona_config.json
        try:
            import json as _json
            cfg_path = BASE_DIR / "core" / "persona" / "persona_config.json"
            if cfg_path.exists():
                cfg = _json.loads(cfg_path.read_text(encoding="utf-8"))
                if hasattr(self, '_english_only_btn'):
                    self._set_english_only(cfg.get("english_only_listening", True))
                self._select_data(self._hearing, cfg.get("hearing", "gemini"))
                out_dev = cfg.get("audio_output_device", "")
                in_dev = cfg.get("audio_input_device", "")
                if hasattr(self, '_ptt_key'):
                    self._select_data(self._ptt_key, cfg.get("push_to_talk", "off"))
                if out_dev and hasattr(self, '_audio_output'):
                    idx = self._audio_output.findText(out_dev, Qt.MatchFlag.MatchFixedString)
                    if idx >= 0:
                        self._audio_output.setCurrentIndex(idx)
                if in_dev and hasattr(self, '_audio_input'):
                    idx = self._audio_input.findText(in_dev, Qt.MatchFlag.MatchFixedString)
                    if idx >= 0:
                        self._audio_input.setCurrentIndex(idx)
        except Exception as e:
            print(f"[Audio] Failed to load device config: {e}")
