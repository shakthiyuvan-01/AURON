"""core/assistant/speech.py — everything AURON says aloud.

Picks the voice (ElevenLabs, Gemini, Kokoro, Edge, then the system's own), falls
back when one fails, and makes sure STOP silences all of them.
"""
from __future__ import annotations

import concurrent.futures
import logging
import re
import sys
import threading
import time

import os as _os

from core import pronunciation
from core.assistant.context import (BASE_DIR, _gemini_retry_delay_seconds, _get_api_key,
                                    _personalize, _user_name)
from core.voice_defaults import gemini_voice, kokoro_voice

log = logging.getLogger("voice")


class Speech:
    """The voice half of JarvisLive.

    Needs: nothing.
    """

    def set_speaking(self, value: bool):
        with self._speaking_lock:
            self._is_speaking = value
        try:
            if value:
                self.ui.set_state("SPEAKING")
            elif not self.ui.muted:
                self.ui.set_state("LISTENING")
        except RuntimeError:
            # A speech worker can finish just after Qt has destroyed the window.
            pass

    @staticmethod
    def _companion_speakable(text: str) -> str:
        """Contractions and plain words, so replies sound said rather than read."""
        try:
            from core.companion import get_companion
            return get_companion().speakable(text)
        except Exception:
            return text

    @staticmethod
    def _companion_delivery(text) -> tuple[float, str]:
        """(speed factor, Gemini style line) fitting this reply and the user's mood.

        A reply still being written (SpeechFeed) is judged on the mood alone,
        so the voice does not change pace halfway through a sentence.
        """
        try:
            from core.companion import get_companion
            _, factor, style = get_companion().delivery(text if isinstance(text, str) else "")
            return factor, style
        except Exception:
            return 1.0, ""

    def speak(self, text: str):
        """Speak cleaned text through expressive Gemini TTS or local fallback."""
        text = self._clean_text_for_speech(_personalize(text))
        if not text or not text.strip():
            return
        text = self._companion_speakable(text)
        from core import tts as _tts
        _tts.note_spoken(text)
        with self._speaking_lock:
            if self._stop_requested or self._closing:
                return
            generation = self._speech_generation
            # Taken now, on the caller's thread: a STOP pressed while this
            # reply is still being synthesised or downloaded cancels it.
            token = _tts.current_token()

        route, tts_config = self._voice_route()
        target = {
            "premium": self._speak_elevenlabs,
            "gemini": self._speak_gemini_tts,
            "configured": self._speak_configured_tts,
        }[route]
        args = ((text, generation, token) if route == "premium" else
                (text.strip(), generation, tts_config, token) if route == "gemini" else
                (text.strip(), tts_config, generation, token))
        # Off the caller's thread: speaking must never block the asyncio loop.
        threading.Thread(target=target, args=args, daemon=True,
                         name=f"AURON-{route}-TTS").start()

    def _voice_route(self) -> tuple[str, dict]:
        """Which voice speaks: ('premium'|'gemini'|'configured', api_keys config)."""
        import json as _json
        try:
            cfg_path = BASE_DIR / "core" / "persona" / "persona_config.json"
            if cfg_path.exists():
                _cfg = _json.loads(cfg_path.read_text(encoding="utf-8"))
                if _cfg.get("tts_mode") == "elevenlabs":
                    return "premium", {}
        except Exception:
            pass
        # Honor the TTS provider selected in api_keys.json.
        try:
            cfg_path = BASE_DIR / "core" / "config" / "api_keys.json"
            from core.safe_store import read_json
            tts_config = read_json(cfg_path)
        except Exception as e:
            print(f"[TTS] Could not load configured voice provider: {e}")
            return "configured", {"tts_engine": "kokoro"}
        # Kokoro (offline, warm) is the default voice; Edge and then the
        # Windows voice take over while it loads or if it cannot run.
        engine_name = str(tts_config.get("tts_engine", "kokoro")).strip().lower()
        if engine_name in {"fishaudio", "elevenlabs", "kokoro", "edgetts"}:
            return "configured", tts_config
        return "gemini", tts_config

    def _start_reply_speech(self):
        """A SpeechFeed for a reply that is still being written by the LLM.

        Text fed into it is spoken as soon as the first phrase is complete,
        while the model keeps writing; speech starts on the first comma or
        sentence instead of after the whole answer. Returns None when AURON
        should stay quiet (STOP pressed, shutting down).
        """
        from core import tts as _tts
        with self._speaking_lock:
            if self._stop_requested or self._closing:
                return None
            generation = self._speech_generation
            token = _tts.current_token()

        def _clean(piece: str) -> str:
            spoken = self._companion_speakable(self._clean_text_for_speech(_personalize(piece)))
            # Cleaning strips a trailing full stop; keep it so each part ends
            # with sentence intonation instead of sounding cut off.
            if spoken and re.search(r"[.!?][\"'”’)\]*_]*\s*$", piece) and spoken[-1] not in ".!?":
                spoken += "."
            return spoken

        feed = _tts.SpeechFeed(
            clean=_clean,
            stop_check=lambda: self._speech_cancelled(generation, token),
        )
        def _run():
            # Wait for the first part before choosing a voice, so a reply that
            # turns out to be only a tool call costs nothing.
            first = feed.get()
            if first is None:
                return
            feed.prepend([first])
            feed.spoken_any.set()
            route, tts_config = self._voice_route()
            if route == "premium":
                for part in feed:
                    if self._speech_cancelled(generation, token):
                        return
                    self._speak_elevenlabs(part, generation, token)
            elif route == "gemini":
                self._speak_gemini_tts(feed, generation, tts_config, token)
            else:
                self._speak_configured_tts(feed, tts_config, generation, token)

        threading.Thread(target=_run, daemon=True, name="AURON-Reply-Speech").start()
        return feed

    @staticmethod
    def _clean_text_for_speech(text: str) -> str:
        """Remove Markdown decoration and symbol noise before synthesizing speech."""
        import html

        spoken = html.unescape(str(text or ""))
        symbol_run_chars = re.escape("!@#$%^&*()-=[]\\;',./_+{}|:\"<>?")
        spoken = re.sub(
            rf"(?<!\w)[{symbol_run_chars}]{{3,}}(?!\w)",
            lambda match: "..." if set(match.group()) == {"."} else " ",
            spoken,
        )
        # A code block belongs in the code note/VS Code, not in spoken audio.
        spoken = re.sub(r"```.*?```", " Code is shown in the code note. ", spoken, flags=re.DOTALL)
        spoken = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", spoken)
        spoken = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", spoken)
        spoken = re.sub(r"(?m)^\s*>\s?", "", spoken)
        spoken = re.sub(r"(?m)^\s*[-*+]\s+", "", spoken)
        # Markdown emphasis, code, strike-through, and table separators are
        # visual formatting; do not pronounce their delimiter characters.
        spoken = spoken.replace("**", "").replace("__", "")
        spoken = spoken.replace("*", "").replace("_", "")
        spoken = spoken.replace("`", "").replace("~~", "")
        spoken = spoken.replace("&", " and ")
        # Ignore symbol characters when they appear in ordinary prose. Keep
        # sentence punctuation for prosody; punctuation-only runs (such as a
        # pasted symbol string) are removed below instead of being read aloud.
        spoken = re.sub(r"[@#$%^()=\[\]\\;/+{}|\"<>]", " ", spoken)
        spoken = spoken.replace("-", " ")
        spoken = re.sub(
            r"(?<!\w)[^\w\s]{2,}(?!\w)",
            lambda match: "..." if len(match.group()) >= 3 and set(match.group()) == {"."} else " ",
            spoken,
        )
        spoken = re.sub(r"(?m)^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$", "", spoken)
        spoken = re.sub(r"\s*\|\s*", ", ", spoken)
        spoken = re.sub(r"\n+", ". ", spoken)
        spoken = re.sub(r"(?:\.\s*){2,}", ". ", spoken)
        spoken = re.sub(r"\s+([,.;!?])", r"\1", spoken)
        spoken = re.sub(r"([,;:])(?=\S)", r"\1 ", spoken)
        spoken = re.sub(r"\s{2,}", " ", spoken).strip(" .\t\r\n")
        return pronunciation.apply(spoken)

    def _speech_cancelled(self, generation: int, token: int | None = None) -> bool:
        """True once STOP, barge-in or shutdown has cancelled this utterance."""
        from core import tts as _tts
        with self._speaking_lock:
            if self._closing or self._stop_requested or generation != self._speech_generation:
                return True
        return _tts.is_stopped(token)

    def _speak_configured_tts(self, text, config: dict, generation: int,
                              token: int | None = None) -> None:
        """Run the configured TTS engine; fall back to Edge voice, then local SAPI.

        `text` is a string or a SpeechFeed (a reply still being written).

        Kokoro is never waited for: on a fresh install its first load downloads
        about 330 MB, which used to leave AURON silent for minutes (and retried on
        every reply when the download failed). It now loads in the background
        and the other voices speak until it is ready.
        """
        from core import tts as _tts
        token = _tts.use_token(token)
        engine_name = str(config.get("tts_engine", "edgetts")).strip().lower()
        try:
            if engine_name == "kokoro":
                player = self._kokoro_player_if_ready(config)
                if player is None:
                    raise RuntimeError(self._kokoro_status_note())
            else:
                player = self._get_configured_tts_player(config)
            if self._speech_cancelled(generation, token):
                return
            with self._tts_lock:
                # Checked again here: replies queued behind the one that was
                # playing used to start speaking right after STOP.
                if self._speech_cancelled(generation, token):
                    return
                self.set_speaking(True)
                engine = player._engine
                base_speed = getattr(engine, "speed", None)
                if isinstance(base_speed, (int, float)):
                    factor, _ = self._companion_delivery(text)
                    engine.speed = base_speed * factor
                try:
                    # Call the engine directly so provider failures propagate
                    # into the fallback chain (TTSPlayer intentionally logs and
                    # suppresses exceptions for its other callers).
                    if isinstance(text, _tts.SpeechFeed):
                        _tts.speak_parts(engine, text)
                    else:
                        engine.speak(text)
                    self._kokoro_failures = 0
                    return
                except Exception:
                    if engine_name == "kokoro":
                        self._note_kokoro_failure(player)
                    raise
                finally:
                    if isinstance(base_speed, (int, float)):
                        engine.speed = base_speed
                    self.set_speaking(False)
        except Exception as e:
            print(f"[TTS] Configured {engine_name or 'voice'} unavailable: {e}")

        if self._speech_cancelled(generation, token):
            return
        # Edge voice needs no download, so it works on a fresh install while
        # Kokoro is still loading. The local Windows voice is the last resort.
        if engine_name != "edgetts" and self._speak_edge_fallback(
                text, generation, token, speed=_tts.speech_speed(config)):
            return
        if not self._speech_cancelled(generation, token):
            if isinstance(text, _tts.SpeechFeed):
                text = text.rest_text()
            if text.strip():
                self._speak_windows_sapi(text, _tts.speech_speed(config))

    def _note_kokoro_failure(self, player) -> None:
        """Load Kokoro afresh after three failures in a row.

        A loaded model can break for good (its files replaced by an update, the
        graphics driver restarted). Kept, it would fail on every reply until
        AURON is restarted.
        """
        self._kokoro_failures = getattr(self, "_kokoro_failures", 0) + 1
        if self._kokoro_failures < 3:
            return
        self._kokoro_failures = 0
        with self._tts_engine_lock:
            if self._configured_tts_player is player:
                self._configured_tts_player = None
                self._configured_tts_signature = None
        log.warning("Kokoro failed three times in a row; loading it again")

    def _speak_edge_fallback(self, text, generation: int, token: int | None = None,
                             speed: float | None = None) -> bool:
        """Speak with the free Edge neural voice. False if it could not be used.

        `text` may be a SpeechFeed; only the parts not yet spoken are read.
        """
        from core import tts as _tts
        try:
            from core.voice_defaults import EDGE_VOICE as edge_voice
        except ImportError:
            edge_voice = "en-GB-RyanNeural"
        try:
            if speed is None:
                engine = _tts.EdgeTTSEngine(voice=edge_voice)
            else:
                engine = _tts.EdgeTTSEngine(voice=edge_voice, speed=speed)
            with self._tts_lock:
                if self._speech_cancelled(generation, token):
                    return True
                self.set_speaking(True)
                try:
                    if isinstance(text, _tts.SpeechFeed):
                        _tts.speak_parts(engine, text)
                    else:
                        engine.speak(text)
                finally:
                    self.set_speaking(False)
            return True
        except Exception as e:
            print(f"[TTS] Edge voice fallback failed: {e}")
            return False

    @staticmethod
    def _tts_signature(config: dict) -> tuple:
        from core.tts import speech_speed
        return (
            str(config.get("tts_engine", "edgetts")).lower(),
            str(config.get("tts_voice", "")),
            speech_speed(config),
            str(config.get("fish_audio_model_id", "")),
        )

    def _get_configured_tts_player(self, config: dict):
        """Create the configured engine once and reuse its loaded model."""
        from core.tts import create_tts_player

        signature = self._tts_signature(config)
        with self._tts_engine_lock:
            if (
                self._configured_tts_player is None
                or self._configured_tts_signature != signature
            ):
                self._configured_tts_player = create_tts_player(config)
                self._configured_tts_signature = signature
            return self._configured_tts_player

    def _kokoro_player_if_ready(self, config: dict):
        """The loaded Kokoro player, or None while it loads in the background.

        After a failed load (no internet, missing package) Kokoro is not tried
        again for 10 minutes, so each reply goes straight to the next voice.
        """
        signature = self._tts_signature(config)
        with self._tts_engine_lock:
            if (
                self._configured_tts_player is not None
                and self._configured_tts_signature == signature
            ):
                return self._configured_tts_player
            if getattr(self, "_kokoro_loading", False):
                return None
            if time.monotonic() < getattr(self, "_kokoro_retry_after", 0.0):
                return None
            self._kokoro_loading = True
        threading.Thread(
            target=self._load_kokoro_background,
            args=(dict(config), signature),
            daemon=True,
            name="AURON-Kokoro-Load",
        ).start()
        return None

    def _load_kokoro_background(self, config: dict, signature: tuple) -> None:
        """Load (and on first run download) Kokoro without holding the voice locks."""
        from core.tts import create_tts_player
        try:
            print("[TTS] Loading Kokoro voice in the background (first run downloads ~350 MB)...")
            self._ensure_offline_voice_files()
            player = create_tts_player(config)
            with self._tts_engine_lock:
                self._configured_tts_player = player
                self._configured_tts_signature = signature
            self._kokoro_error = ""
            print("[TTS] Kokoro voice ready.")
            try:
                from core.kokoro_setup import remove_female_voices
                removed = remove_female_voices()
                if removed:
                    print(f"[TTS] Removed the old female voice: {', '.join(removed)}")
            except Exception as e:
                print(f"[TTS] Could not remove the old female voice: {e}")
            try:
                self.ui.write_log("SYS: Kokoro voice is ready.")
            except Exception:
                pass
        except Exception as e:
            self._kokoro_error = str(e).splitlines()[0][:160] if str(e) else type(e).__name__
            self._kokoro_retry_after = time.monotonic() + 600.0
            print(f"[TTS] Kokoro voice could not load: {e}")
            try:
                self.ui.write_log(
                    f"SYS: Kokoro voice could not load ({self._kokoro_error}); "
                    "using the Edge / Windows voice instead."
                )
            except Exception:
                pass
        finally:
            self._kokoro_loading = False

    @staticmethod
    def _ensure_offline_voice_files() -> None:
        """Fetch the offline voice if setup did not finish it (new PC, failed RETRY)."""
        from core import kokoro_setup
        # The ONNX voice is what AURON speaks with. A PC that only has the
        # older PyTorch Kokoro (is_ready() is True for it) still gets the ONNX
        # files, because PyTorch often fails to load on Windows ("torch" DLL
        # errors) and is about half as fast on a CPU.
        if kokoro_setup.onnx_ready() or not kokoro_setup.can_install():
            return
        last = {"pct": -10}

        def show(p):
            pct = int(p.fraction * 100) if p.total_bytes else -1
            if pct < 0 or pct >= last["pct"] + 10 or pct == 100:
                last["pct"] = max(pct, last["pct"])
                print(f"[TTS] {p.text()}")

        if kokoro_setup.download_onnx(show):
            return
        if kokoro_setup.is_ready():
            return          # the PyTorch voice is there; create_tts_player checks it loads
        if not kokoro_setup.download(show):
            raise RuntimeError("Offline voice is not installed yet (download did not finish)")

    def _kokoro_status_note(self) -> str:
        if getattr(self, "_kokoro_loading", False):
            return "Kokoro is still loading"
        error = getattr(self, "_kokoro_error", "")
        return f"Kokoro failed to load: {error}" if error else "Kokoro is not loaded yet"

    def _prewarm_configured_tts(self) -> None:
        """Warm the configured engine or its local Kokoro fallback at startup."""
        try:
            cfg_path = BASE_DIR / "core" / "config" / "api_keys.json"
            from core.safe_store import read_json
            config = read_json(cfg_path)
            engine_name = str(config.get("tts_engine", "")).strip().lower()
            if engine_name in {"gemini", "kokoro"}:
                kokoro_config = (
                    dict(config, tts_engine="kokoro", tts_voice=kokoro_voice(config.get("tts_voice")))
                    if engine_name == "gemini" else config
                )
                # Starts the background load; replies use other voices meanwhile.
                self._kokoro_player_if_ready(kokoro_config)
            else:
                self._get_configured_tts_player(config)
                print("[TTS] Configured voice ready.")
        except Exception as e:
            print(f"[TTS] Voice warmup failed; fallback will be used: {e}")

    @staticmethod
    def _gemini_tts_style(config: dict | None) -> str:
        """The Gemini voice style, with a pace instruction from the speech speed setting."""
        from core.tts import speech_speed
        from core.voice_defaults import gemini_style
        style = gemini_style((config or {}).get("gemini_tts_style"))
        speed = speech_speed(config)
        if speed >= 1.45:
            pace = "Speak very fast, with short pauses, while staying clear."
        elif speed >= 1.1:
            pace = "Speak at a brisk, quick pace with short pauses."
        elif speed <= 0.9:
            pace = "Speak slowly and calmly."
        else:
            pace = ""
        return f"{style} {pace}".strip()

    def _gemini_tts_audio(self, text: str, config: dict | None):
        """One Gemini TTS request -> (int16 samples, sample rate)."""
        import base64
        import io
        import requests
        import wave
        import numpy as np

        response = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": _get_api_key(), "Content-Type": "application/json"},
            json={
                "model": "gemini-3.8-flash-tts",
                "store": False,
                "input": [{
                    "type": "user_input",
                    "content": [{
                        "type": "text",
                        "text": text,
                        "annotations": [{
                            "type": "speech_metadata",
                            "style": (self._gemini_tts_style(config) + " "
                                      + getattr(self, "_reply_delivery", "")).strip(),
                        }],
                    }],
                }],
                "response_format": {"type": "audio"},
                "generation_config": {
                    "speech_config": [{"voice": gemini_voice((config or {}).get("gemini_tts_voice"))}]
                },
            },
            timeout=(5, 30),
        )
        response.raise_for_status()
        result = response.json()
        audio = (result.get("output_audio") or {}).get("data")
        if not audio:
            for step in reversed(result.get("steps", [])):
                if step.get("type") != "model_output":
                    continue
                for item in reversed(step.get("content", [])):
                    if item.get("type") == "audio" and item.get("data"):
                        audio = item["data"]
                        break
                if audio:
                    break
        if not audio:
            raise RuntimeError("Gemini returned no audio data")
        wav_bytes = base64.b64decode(audio) if isinstance(audio, str) else audio
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
            channels = wav_file.getnchannels()
            sample_rate = wav_file.getframerate()
            sample_width = wav_file.getsampwidth()
            pcm = wav_file.readframes(wav_file.getnframes())
        if sample_width != 2:
            raise RuntimeError(f"Unsupported Gemini audio sample width: {sample_width}")
        samples = np.frombuffer(pcm, dtype="<i2")
        if channels > 1:
            samples = samples.reshape(-1, channels)
        return samples, sample_rate

    @staticmethod
    def _gemini_speech_parts(text: str, max_chars: int = 220) -> list[str]:
        """Split a reply for Gemini voice: a short opening phrase, then groups of sentences.

        The opening phrase comes back from Gemini in about a second, so AURON
        starts talking right away. The rest is requested in sentence groups
        while earlier parts play, instead of one long request for the whole
        reply (which took 10-20 s and left AURON silent after the first words).
        """
        from core.tts import speech_chunks

        chunks = speech_chunks(text, first_words=6)
        if not chunks:
            return []
        parts = [chunks[0]]
        group = ""
        for chunk in chunks[1:]:
            # The part right after the opening phrase stays short too, so it is
            # ready before the opening phrase finishes playing.
            limit = 100 if len(parts) == 1 else max_chars
            if group and len(group) + 1 + len(chunk) > limit:
                parts.append(group)
                group = chunk
            else:
                group = f"{group} {chunk}".strip()
        if group:
            parts.append(group)
        return parts

    def _speak_gemini_tts(self, text, generation: int, config: dict | None = None,
                          token: int | None = None) -> None:
        """Expressive Gemini speech, used only while it is quick.

        `text` is a string or a SpeechFeed (a reply the LLM is still writing).
        The reply is requested in parts (a short opening phrase, then
        sentences), at most two requests ahead, and each part downloads while
        the one before it plays. If Gemini has not returned the first audio
        within gemini_tts_first_audio_seconds (default 0.6 s), or a later part
        is late, the rest goes to the fast local Kokoro voice instead of
        keeping the user waiting, and Gemini voice is skipped for a while.
        """
        from collections import deque
        from concurrent.futures import ThreadPoolExecutor
        from core import tts as _tts

        token = _tts.use_token(token)
        if self._speech_cancelled(generation, token):
            return
        cfg = config or {}

        def _seconds(key: str, default: float) -> float:
            try:
                return max(0.1, float(cfg.get(key, default)))
            except (TypeError, ValueError):
                return default

        first_wait = _seconds("gemini_tts_first_audio_seconds", 0.6)
        next_wait = _seconds("gemini_tts_gap_seconds", 1.0)
        _, self._reply_delivery = self._companion_delivery(text)

        if isinstance(text, _tts.SpeechFeed):
            feed = text
        else:
            feed = _tts.SpeechFeed.from_parts(self._gemini_speech_parts(text))
        if feed.stop_check is None:
            feed.stop_check = lambda: self._speech_cancelled(generation, token)

        pending: "deque[tuple[str, concurrent.futures.Future]]" = deque()
        fallback_to_local = time.monotonic() < getattr(self, "_gemini_tts_until", 0.0)
        if not fallback_to_local:
            with self._tts_lock:
                if self._speech_cancelled(generation, token):
                    return
                # Not a `with` block: on STOP or a slow reply the executor must
                # not hold the voice lock while a download finishes in the background.
                pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gemini-tts")
                played_any = False
                feed_done = False
                try:
                    while True:
                        # Keep up to two requests in flight.
                        while not feed_done and len(pending) < 2:
                            part = feed.get(timeout=0 if pending else 0.1)
                            if part is None:
                                feed_done = True
                            elif part:
                                pending.append((part, pool.submit(self._gemini_tts_audio, part, config)))
                                continue
                            break
                        if self._speech_cancelled(generation, token):
                            return
                        if not pending:
                            if feed_done:
                                break
                            continue          # the LLM is still writing
                        part, future = pending[0]
                        wait = next_wait if played_any else first_wait
                        deadline = time.monotonic() + wait
                        while True:
                            try:
                                samples, sample_rate = future.result(timeout=0.05)
                                break
                            except concurrent.futures.TimeoutError:
                                if self._speech_cancelled(generation, token):
                                    return
                                if time.monotonic() >= deadline:
                                    raise TimeoutError(f"no audio after {wait:.1f}s")
                        if self._speech_cancelled(generation, token):
                            return
                        # Marked as speaking only once there is audio to play.
                        self.set_speaking(True)
                        # device=None deliberately follows the Windows default output device.
                        if not _tts.play(samples, sample_rate, token=token):
                            return
                        played_any = True
                        pending.popleft()
                except Exception as e:
                    message = str(e)
                    if any(code in message for code in ("429", "RESOURCE_EXHAUSTED", "quota", "403")):
                        delay = max(600.0, _gemini_retry_delay_seconds(message))
                        self._gemini_tts_until = time.monotonic() + delay
                        note = f"Gemini voice is rate-limited; using the local voice for {int(delay // 60)} min."
                    elif isinstance(e, TimeoutError):
                        # Gemini is slow right now: keep replies quick for a few minutes.
                        self._gemini_tts_until = time.monotonic() + 180.0
                        note = f"Gemini voice was slow ({message}); using the fast local voice for 3 min."
                    else:
                        note = f"Gemini voice failed ({message[:120]}); switching to the local voice."
                    print(f"[Gemini TTS] {note}")
                    try:
                        self.ui.write_log(f"SYS: {note}")
                    except Exception:
                        pass
                    fallback_to_local = True
                finally:
                    pool.shutdown(wait=False, cancel_futures=True)
                    self.set_speaking(False)
        # Only the words not yet spoken go to the local voice, so nothing repeats.
        if fallback_to_local and not self._speech_cancelled(generation, token):
            feed.prepend([part for part, _ in pending])
            kokoro_config = dict(cfg, tts_engine="kokoro", tts_voice=kokoro_voice(cfg.get("tts_voice")))
            if self._kokoro_is_quick(kokoro_config):
                self._speak_configured_tts(feed, kokoro_config, generation, token)
                return
            # Kokoro on a slower CPU needs several seconds per sentence (10-20 s
            # of silence before a reply); the Edge voice starts in about one.
            speed = _tts.speech_speed(cfg)
            if not self._speak_edge_fallback(feed, generation, token, speed=speed):
                rest = "" if self._speech_cancelled(generation, token) else feed.rest_text()
                if rest.strip():
                    self._speak_windows_sapi(rest, speed)

    # Kokoro is used in place of Gemini voice only when it renders an opening
    # phrase this fast; slower than this, the reply would start late.
    _KOKORO_QUICK_SECONDS = 1.5

    def _kokoro_is_quick(self, config: dict) -> bool:
        """True when Kokoro is loaded and starts speaking quickly on this PC."""
        player = self._kokoro_player_if_ready(config)
        seconds = getattr(getattr(player, "_engine", None), "first_audio_seconds", None)
        return seconds is not None and seconds <= self._KOKORO_QUICK_SECONDS

    def _speak_windows_sapi(self, text: str, speed: float | None = None) -> None:
        """Use the installed Windows voice locally if online speech fails.

        On macOS the built-in ``say`` voice plays the same role."""
        from core import tts as _tts
        if sys.platform == "darwin":
            self._speak_mac_say(text, speed)
            return
        if _os.name != "nt":
            return

        def _cancelled() -> bool:
            return self._sapi_stop_event.is_set() or self._closing or _tts.is_stopped()

        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            if _cancelled():
                return
            self.set_speaking(True)
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            try:   # Windows defaults to a female voice (Zira); pick the best male one
                from core.voice_defaults import SAPI_MALE_VOICES
                found = {v.GetDescription(): v for v in voice.GetVoices()}
                for name in SAPI_MALE_VOICES:
                    match = next((v for d, v in found.items() if name in d), None)
                    if match is not None:
                        voice.Voice = match
                        break
            except Exception:
                pass
            try:
                voice.Rate = _tts.sapi_rate(_tts.speech_speed() if speed is None else speed)
            except Exception:
                pass
            voice.Speak(text, 1)  # async so STOP can purge it promptly
            paused = False
            while not _cancelled():
                if _tts.is_paused() != paused:
                    paused = _tts.is_paused()
                    voice.Pause() if paused else voice.Resume()
                if not paused:
                    _tts.note_output()   # echo reference for barge-in
                if voice.WaitUntilDone(50):
                    break
            if _cancelled():
                if paused:
                    voice.Resume()
                voice.Speak("", 3)  # purge queued speech
        except Exception as e:
            print(f"[Windows TTS] Local speech fallback failed: {e}")
        finally:
            self.set_speaking(False)

    def _speak_mac_say(self, text: str, speed: float | None = None) -> None:
        """macOS's built-in voice: the last fallback when no other voice works."""
        import subprocess
        from core import mac_support
        from core import tts as _tts

        cmd = mac_support.say_command(text, _tts.speech_speed() if speed is None else speed)
        if not cmd:
            return
        try:
            self.set_speaking(True)
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while proc.poll() is None:
                if self._sapi_stop_event.is_set() or self._closing or _tts.is_stopped():
                    proc.terminate()
                    break
                _tts.note_output()   # echo reference for barge-in
                time.sleep(0.05)
        except Exception as e:
            print(f"[macOS TTS] Local speech fallback failed: {e}")
        finally:
            self.set_speaking(False)

    def _speak_elevenlabs(self, text: str, generation: int | None = None, token: int | None = None):
        """Speak text using premium voice, playing on the configured output device."""
        from core import tts as _tts
        token = _tts.use_token(token)
        try:
            import requests
            from pathlib import Path
            import json as _json
            import numpy as np

            # Read API key and voice config
            cfg_path = BASE_DIR / "core" / "persona" / "persona_config.json"
            from core.safe_store import read_json
            api_cfg = read_json(BASE_DIR / "core" / "config" / "api_keys.json")
            api_key = api_cfg.get("elevenlabs_api_key", "")

            if not api_key:
                # Try persona config as fallback
                if cfg_path.exists():
                    _cfg = _json.loads(cfg_path.read_text(encoding="utf-8"))
                    api_key = _cfg.get("elevenlabs_api_key", "")

            if not api_key:
                print("[Premium Voice] No API key configured")
                return

            voice_id = "pNInz6obpgDQGcFmaJgB"  # Default voice (Nicole/Adam depending)

            headers = {
                "xi-api-key": api_key,
                "Content-Type": "application/json",
            }
            payload = {
                "text": text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75,
                                   "speed": max(0.7, min(1.2, _tts.speech_speed(self._voice_route()[1])))},
            }
            resp = requests.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                json=payload, headers=headers, timeout=30,
            )
            resp.raise_for_status()

            # Play on configured output device
            import miniaudio
            decoded = miniaudio.decode(
                resp.content,
                output_format=miniaudio.SampleFormat.FLOAT32,
                nchannels=1,
            )
            samples = np.array(decoded.samples, dtype=np.float32)
            # Fix: import sounddevice properly
            import sounddevice as _sd
            output_device = self._get_audio_device("audio_output_device", default=None)
            if generation is not None and self._speech_cancelled(generation, token):
                return
            self.set_speaking(True)
            try:
                _tts.play(samples, decoded.sample_rate, device=output_device, token=token)
            finally:
                self.set_speaking(False)
        except ImportError:
            print("[Premium Voice] Missing dependency: pip install miniaudio")
        except Exception as e:
            print(f"[Premium Voice] Error: {e}")

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.speak(f"{_user_name()}, {tool_name} encountered an error. {short}")

    def _announce(self, text: str) -> None:
        """Log a long-running job's result and speak its first line."""
        self.ui.write_log(f"AURON: {text}")
        try:
            self.speak(text.splitlines()[0])
        except Exception:
            pass

    def _silence(self) -> None:
        """Cut AURON's voice now and cancel every utterance already requested.

        Audio is never stopped from this thread directly: the playing thread
        sees the stop token change within one 40 ms block and aborts its own
        stream (stopping PortAudio cross-thread crashes it on Windows).
        """
        from core import tts as _tts
        with self._speaking_lock:
            self._speech_generation += 1
            _tts.stop_playback()
        player = self._configured_tts_player
        if player is not None:
            try:
                player.stop()
            except Exception as e:
                print(f"[TTS] Stop request failed: {e}")
        self._barge_paused = False

    def _get_audio_device(self, config_key: str = "audio_output_device", default=None):
        """Always use the operating system default microphone/speaker."""
        return default
