"""core/assistant/listening.py — the microphone, transcription and barge-in.

Streams the microphone to Gemini, or to the recogniser on this computer, hands what was said to the chat, and lets the
user interrupt AURON by talking over it.
"""
from __future__ import annotations

import asyncio
import threading
import time

import numpy as np
from google import genai
from google.genai import types

from core import permissions, push_to_talk
from core.assistant.context import API_CONFIG_PATH, _get_api_key


class Listening:
    """The hearing half of JarvisLive.

    Needs: _on_text_command, _silence, set_speaking.
    """

    def _transcription_config(self):
        """Transcriber settings: hint English when English-only listening is on.

        Older google-genai builds reject language_codes on the Gemini
        Developer API; then the hint is dropped and the transcript filter
        (_passes_language_gate) does the work on its own.
        """
        try:
            from core.language_gate import english_only_enabled
            english_only = english_only_enabled()
        except Exception:
            english_only = True
        if english_only and self._stt_language_hint:
            try:
                return types.AudioTranscriptionConfig(language_codes=["en-US"])
            except Exception as e:
                print(f"[Gemini microphone] English hint not available in this SDK: {e}")
                self._stt_language_hint = False
        return types.AudioTranscriptionConfig()

    def _passes_language_gate(self, text: str) -> bool:
        """English-only listening: drop voice transcripts in other languages.

        Only voice goes through this; typed chat is never filtered. Dropped
        speech is not sent to the model, not spoken back, and is logged so
        the user can see what was ignored.
        """
        try:
            from core.language_gate import should_accept
            verdict = should_accept(text)
        except Exception as e:
            print(f"[LanguageGate] check failed, letting speech through: {e}")
            return True
        if verdict.english:
            return True
        print(f"[LanguageGate] Ignored non-English speech ({verdict.reason}): {text!r}")
        self.ui.write_log(f"SYS: Ignored non-English speech ({verdict.reason}): {text}")
        return False

    def _note_barge_false_alarm(self) -> None:
        """AURON's own voice through the speakers kept pausing her ("hi ... hello ...").

        After two short false alarms within 30 s, stop pausing for her echo
        for 15 minutes (barge_in_echo_hold_seconds), so her replies play
        smoothly. STOP still works, and the detector has meanwhile learned to
        expect more echo.
        """
        now = time.monotonic()
        alarms = [t for t in getattr(self, "_barge_false_alarms", []) if now - t < 30.0]
        alarms.append(now)
        self._barge_false_alarms = alarms
        if len(alarms) >= 2:
            self._barge_false_alarms = []
            hold = getattr(self, "_barge_echo_hold_s", 900.0)
            self._barge_echo_hold_until = now + hold
            print(f"[Barge-in] mic keeps hearing AURON's own voice; "
                  f"not pausing for {hold / 60:.0f} min")

    def _english_only_listening(self) -> bool:
        try:
            from core.language_gate import english_only_enabled
            return english_only_enabled()
        except Exception:
            return False

    def _cancel_reply_for_user(self) -> None:
        """Stop AURON's current reply because the user said something new."""
        from core import tts as _tts
        self._silence()
        _tts.resume_playback()
        self.set_speaking(False)
        self.ui.write_log("SYS: You spoke over AURON, so she stopped to listen.")

    def _cancel_reply_for_english_speech(self, text: str) -> None:
        """English-only barge-in: an English request spoken over AURON ends her reply."""
        if not (self._barge_in_enabled and self._barge_paused):
            return
        if not self._english_only_listening():
            return   # the voice-length rule in _on_user_voice already handled it
        print(f"[Barge-in] English request over AURON; reply cancelled: {text!r}")
        self._cancel_reply_for_user()

    def _on_user_voice(self, event, vad=None) -> None:
        """React to the microphone's voice detector (runs on the audio thread)."""
        from core import tts as _tts
        if not self._barge_in_enabled or self._closing:
            return
        if event.speaking and not self._barge_paused:
            with self._speaking_lock:
                auron_talking = self._is_speaking
            if auron_talking or _tts.is_playing():
                if time.monotonic() < getattr(self, "_barge_echo_hold_until", 0.0):
                    return   # the mic keeps hearing AURON herself; don't chop her up
                if event.duration < getattr(self, "_barge_pause_s", 0.35):
                    return   # wait: a short burst is usually her own echo
                self._barge_paused = True
                _tts.pause_playback()
                self.ui.set_output_level(0.0)
                self.ui.set_state("LISTENING")
                print("[Barge-in] user speaking; AURON paused")
            return
        if (self._barge_paused and event.speaking and event.duration >= self._barge_cut_s
                and not self._english_only_listening()):
            # Not a cough or an "mm-hm": the user is saying something new.
            # With English-only listening the reply is only cancelled once an
            # English transcript arrives (see _cancel_reply_for_english_speech),
            # so Telugu/Hindi talk or a TV in the room just pauses AURON.
            print(f"[Barge-in] user spoke {event.duration:.1f}s; reply cancelled")
            self._cancel_reply_for_user()
            return
        if event.ended and self._barge_paused:
            self._barge_paused = False
            if vad is not None and vad.speech_seconds(event) < 0.7:
                vad.false_alarm()   # likely AURON's own echo; be less sensitive to it
                self._note_barge_false_alarm()
            _tts.resume_playback()
            with self._speaking_lock:
                still_talking = self._is_speaking
            if still_talking:
                self.ui.set_state("SPEAKING")
            print("[Barge-in] user quiet; AURON resumed")

    # Live models for microphone transcription, tried in order: (model, reply modality).
    _GEMINI_MIC_MODELS = (
        ("gemini-3.5-transcribe-live", "TEXT"),
        ("gemini-3.8-live", "AUDIO"),
        ("gemini-2.5-flash-native-audio-latest", "AUDIO"),
    )

    def _gemini_mic_models(self) -> list[tuple[str, str]]:
        """Microphone Live models; a "gemini_live_model" in api_keys.json goes first."""
        models = list(self._GEMINI_MIC_MODELS)
        try:
            from core.safe_store import read_json
            custom = str(read_json(API_CONFIG_PATH).get("gemini_live_model", "") or "").strip()
        except Exception:
            custom = ""
        if custom.startswith("models/"):
            custom = custom[len("models/"):]
        if custom:
            models = [m for m in models if m[0] != custom]
            models.insert(0, (custom, "TEXT" if "transcribe" in custom else "AUDIO"))
        return models

    @staticmethod
    def _gemini_mic_model_missing(error: Exception) -> bool:
        """True when the Live API rejected the model itself (404 / not found / unsupported)."""
        message = str(error).lower()
        return (
            "404" in message
            or "not found" in message
            or "is not supported" in message
            or ("unsupported" in message and "model" in message)
        )

    def _connect_gemini(self, key: str, model: str, modality: str):
        """Open a Gemini Live session that transcribes."""
        # Pinned to v1beta: the Live API is not served on "v1", which
        # google-genai 3.x uses by default (HTTP 404 on a fresh install).
        client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta"))
        config = types.LiveConnectConfig(
            # The transcribe model answers in text; the native-audio
            # fallbacks only accept AUDIO (their replies are ignored,
            # AURON only reads the user's transcript).
            response_modalities=[modality],
            # No language_codes: the Gemini Developer API only accepts
            # the empty config, so English-only listening relies on
            # the transcript filter (_passes_language_gate).
            input_audio_transcription=self._transcription_config(),
        )
        return client.aio.live.connect(model=model, config=config)

    async def _run_microphone(self) -> None:
        """Turn what the default microphone hears into text, with Gemini or on this computer."""
        from core.audio_devices import MicStream

        live_session: dict = {}

        def on_talk_key(held: bool) -> None:
            # Releasing the push-to-talk key closes the microphone mid-stream;
            # tell the transcriber the utterance is over instead of letting it
            # wait for silence that will never arrive.
            session, loop = live_session.get("session"), live_session.get("loop")
            if held or session is None or loop is None:
                return
            try:
                asyncio.run_coroutine_threadsafe(
                    session.send_realtime_input(audio_stream_end=True), loop)
            except Exception as e:
                print(f"[PushToTalk] could not end the utterance: {e}")

        push_to_talk.on_change(on_talk_key)

        from core import audio_devices, local_hearing
        from core.mic_recovery import (SETTLED_S, SILENT_HINT, ConnectionEnded, ListenElsewhere,
                                       MicrophoneChanged, MicrophoneLost, Recovery)
        recovery = Recovery()
        stand_in = local_hearing.StandIn()
        told_stand_in = False
        silence_told = False

        while True:
            if not permissions.allowed(permissions.MICROPHONE):
                self.ui.write_log("SYS: " + permissions.off_message(permissions.MICROPHONE))
                while not permissions.allowed(permissions.MICROPHONE) and not self._closing:
                    await asyncio.sleep(1)
                if self._closing:
                    return
                self.ui.write_log("SYS: The microphone is switched on again.")
            mic = None
            workers: list[asyncio.Task] = []
            connected_at = None
            retry_wait, rescan_devices, used_key = 0.0, False, ""
            loop = asyncio.get_running_loop()
            audio_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=48)
            first_audio_frame = threading.Event()
            from collections import deque
            from core import tts as _tts
            from core.voice_activity import VoiceActivityDetector
            vad = VoiceActivityDetector(sample_rate=16000)
            preroll: deque[bytes] = deque(maxlen=5)   # ~0.3 s before speech is detected

            def mic_open_to_user() -> bool:
                """Send audio for transcription unless it would only be AURON's own voice."""
                if self.ui.muted or self._closing:
                    return False
                if not push_to_talk.mic_allowed():
                    return False
                if not self._is_speaking:
                    return True
                # While AURON talks the mic hears her too; only the user's
                # speech goes through, once she has gone quiet for it (barge-in).
                return self._barge_paused

            def enqueue_frame(frame: bytes) -> None:
                if not mic_open_to_user():
                    return
                if audio_queue.full():
                    try:
                        audio_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                audio_queue.put_nowait(frame)

            def on_first_frame() -> None:
                if recovery.heard():
                    self.ui.write_log("SYS: Microphone connected; listening on the default input.")

            def on_audio(frame, _frames, _time_info, _status) -> None:
                if frame and not first_audio_frame.is_set():
                    first_audio_frame.set()
                    try:
                        loop.call_soon_threadsafe(on_first_frame)
                    except RuntimeError:
                        pass
                if self.ui.muted or self._closing:
                    return
                if not push_to_talk.mic_allowed() or not permissions.allowed(permissions.MICROPHONE):
                    return
                try:
                    event = vad.process(frame, echo_ref=_tts.recent_output_rms())
                    if (event.started or event.ended or self._barge_paused
                            or (event.speaking and _tts.is_playing())):
                        self._on_user_voice(event, vad)
                    if event.started and self._is_speaking:
                        # Hand the words spoken just before detection to
                        # transcription, so the start of the request is kept.
                        for earlier in tuple(preroll):
                            loop.call_soon_threadsafe(enqueue_frame, earlier)
                    preroll.append(frame)
                except RuntimeError:
                    return
                except Exception as e:
                    print(f"[Barge-in] voice detector error: {e}")
                if self._is_speaking and not mic_open_to_user():
                    return
                try:
                    # Loudness for the orb: fast and hard while the user talks.
                    samples = np.frombuffer(frame, dtype=np.int16)
                    if samples.size:
                        rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
                        self.ui.set_input_level(max(0.0, (rms - 250.0) / 3000.0))
                except Exception:
                    pass
                try:
                    loop.call_soon_threadsafe(enqueue_frame, frame)
                except RuntimeError:
                    pass

            mic_models = self._gemini_mic_models()
            mic_index = getattr(self, "_gemini_mic_model_index", 0) % len(mic_models)
            mic_model, mic_modality = mic_models[mic_index]
            only_here = local_hearing.only_here()
            here = only_here or bool(stand_in.reason)
            listener = "this computer" if here else mic_model
            try:
                try:
                    used_key = _get_api_key()
                except Exception:
                    if not here:
                        raise
                async with (local_hearing.connect() if here
                            else self._connect_gemini(used_key, mic_model, mic_modality)) as session:
                    mic = MicStream(
                        callback=on_audio,
                        samplerate=16000,
                        channels=1,
                        dtype="int16",
                        blocksize=1024,
                        device=None,
                    )
                    try:
                        mic.start()
                    except Exception as e:
                        raise MicrophoneLost(str(e)) from e
                    self._mic_stream = mic
                    live_session.update(session=session, loop=loop)
                    connected_at = time.monotonic()
                    print(f"[Microphone] connected ({listener})")
                    if told_stand_in and not here:
                        told_stand_in = False
                        self.ui.write_log("SYS: Gemini is listening again.")

                    async def send_microphone_audio() -> None:
                        while True:
                            frame = await audio_queue.get()
                            if not mic_open_to_user():
                                continue
                            await session.send_realtime_input(
                                audio=types.Blob(
                                    data=frame,
                                    mime_type="audio/pcm;rate=16000",
                                )
                            )

                    async def read_transcripts() -> None:
                        # receive() ends after every turn. Leaving the session then
                        # would close the microphone while the user keeps talking.
                        while True:
                            answered = False
                            async for response in session.receive():
                                answered = True
                                server = getattr(response, "server_content", None)
                                transcription = getattr(server, "input_transcription", None)
                                text = (getattr(transcription, "text", "") or "").strip()
                                if text and not self.ui.muted:
                                    if _tts.is_own_echo(text):
                                        # The mic heard AURON through the speakers.
                                        print(f"[Echo] Ignored AURON's own voice: {text!r}")
                                        continue
                                    if not self._passes_language_gate(text):
                                        continue
                                    self._cancel_reply_for_english_speech(text)
                                    self._spoke_until = vad.last_voice
                                    self._on_text_command(text)
                            if not answered:
                                raise ConnectionEnded("Gemini closed the voice session")

                    async def watch_microphone() -> None:
                        nonlocal silence_told
                        while True:
                            await asyncio.sleep(1)
                            problem = mic.problem()
                            if problem == audio_devices.DEFAULT_CHANGED:
                                raise MicrophoneChanged(problem)
                            if problem:
                                raise MicrophoneLost(problem)
                            if (not silence_told and mic.only_silence and not self.ui.muted
                                    and time.monotonic() - connected_at > 20):
                                silence_told = True
                                self.ui.write_log(f"SYS: {SILENT_HINT}")

                    async def watch_who_listens() -> None:
                        """Hand over when the setting changes, or when Gemini may be back."""
                        while True:
                            await asyncio.sleep(1)
                            if not permissions.allowed(permissions.MICROPHONE):
                                raise ListenElsewhere("the microphone was switched off")
                            if local_hearing.only_here() != only_here:
                                raise ListenElsewhere("the setting was changed")
                            if vad.speaking or self._is_speaking:
                                continue            # never in the middle of a sentence
                            if stand_in.reason and not only_here:
                                try:
                                    new_key = _get_api_key() != used_key
                                except Exception:
                                    new_key = False
                                if new_key or await stand_in.gemini_may_be_back():
                                    raise ListenElsewhere("trying Gemini again")

                    workers = [asyncio.create_task(job()) for job in
                               (send_microphone_audio, read_transcripts, watch_microphone,
                                watch_who_listens)]
                    done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()         # none of them ends without an error
            except asyncio.CancelledError:
                raise
            except ListenElsewhere as e:
                print(f"[Microphone] {listener} stops listening: {e}")
                stand_in.try_gemini()
            except Exception as e:
                if self._closing:
                    return
                print(f"[Microphone] {listener}: {e}")
                if not here and self._gemini_mic_model_missing(e) and len(mic_models) > 1:
                    # This key or region cannot use this Live model: try the next one.
                    self._gemini_mic_model_index = (mic_index + 1) % len(mic_models)
                    next_model = mic_models[self._gemini_mic_model_index][0]
                    self.ui.write_log(
                        f"SYS: Gemini microphone model {mic_model} is not available "
                        f"for this API key; trying {next_model}."
                    )
                    # A full round of failures waits longer before retrying.
                    retry_wait = 30 if self._gemini_mic_model_index == 0 else 1
                    if retry_wait == 30 and stand_in.take_over("other"):
                        retry_wait = 0.0
                else:
                    lasted = time.monotonic() - connected_at if connected_at else 0.0
                    kind, retry_wait, message = recovery.failed(e, lasted)
                    rescan_devices = kind == "mic"
                    if here and not only_here and kind != "mic":
                        stand_in.failed()
                    elif not here and lasted >= SETTLED_S:
                        stand_in.gemini_worked()
                    elif (not here and (kind in ("offline", "key", "quota") or
                                        kind == "other" and recovery.keeps_failing)
                          and stand_in.take_over(kind)):
                        retry_wait, message = 0.0, ""
                    if message:
                        self.ui.write_log(f"SYS: {message}")
            finally:
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                if mic:
                    mic.stop()
                self._mic_stream = None
                live_session.clear()
                if self._barge_paused:
                    # The user "stopped talking" only in that the mic is gone:
                    # without this AURON's voice would stay on hold for good.
                    self._barge_paused = False
                    _tts.resume_playback()

            # Only reached with the microphone closed.
            if stand_in.reason and not only_here and not told_stand_in:
                told_stand_in = True
                self.ui.write_log("SYS: Gemini can't listen right now, so this computer recognises "
                                  "what you say until it can.")
            if rescan_devices:
                try:
                    audio_devices.rescan()
                except Exception as e:
                    print(f"[Mic] could not look for devices again: {e}")
            retry_at = time.monotonic() + retry_wait
            while time.monotonic() < retry_at and not self._closing:
                await asyncio.sleep(min(1.0, retry_wait))
                if local_hearing.only_here() != only_here:
                    break
                try:
                    if _get_api_key() != used_key:
                        break                 # a new key was saved: try it now
                except Exception:
                    pass
            if self._closing:
                return
