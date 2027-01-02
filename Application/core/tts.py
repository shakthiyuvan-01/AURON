"""
core/tts.py: AURON's speech output.

Voices
  * Edge      Microsoft neural voices over the internet, no key needed
  * Kokoro    offline neural voice (ONNX Runtime first, PyTorch otherwise)
  * ElevenLabs, Fish Audio   cloud voices with the user's own API key

Playback rules
  * Every request carries a stop token. stop_playback() advances the token,
    so anything asked for earlier is refused or cut off, even audio that is
    still being synthesised.
  * pause_playback() / resume_playback() hold the voice while the user talks
    over AURON (barge-in) without losing words.
  * Only the thread that plays a sound touches its PortAudio stream: stopping
    a stream from another thread can crash the process on Windows.
"""
from __future__ import annotations

import asyncio
import os
import queue as _queue
import threading
import time
from collections import deque
from typing import Callable, Iterable, Optional

import numpy as np
import sounddevice as sd

from core.speech_text import (  # noqa: F401 - the rest of AURON finds these here
    DEFAULT_SPEECH_SPEED, MAX_SPEECH_SPEED, MIN_SPEECH_SPEED, SpeechFeed, _spoken_log, edge_rate,
    is_own_echo, note_spoken, sapi_rate, speech_chunks, speech_speed,
)
from core.voice_defaults import KOKORO_VOICE, kokoro_voice

os.environ.setdefault("USE_TF", "0")                  # keep TensorFlow out of transformers
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


# ---------------------------------------------------------------------------
# Loudness hook (the HUD orb follows AURON's voice)
# ---------------------------------------------------------------------------

_level_listener: Optional[Callable[[float], None]] = None


def set_level_hook(hook: Optional[Callable[[float], None]]) -> None:
    """Call `hook(level)` with AURON's speech loudness, 0..1, while she talks."""
    global _level_listener
    _level_listener = hook


def _level(value: float) -> None:
    listener = _level_listener
    if listener is not None:
        try:
            listener(value)
        except Exception:
            pass


def report_levels(samples, sample_rate: int) -> None:
    """No-op kept for old callers; play() reports levels itself."""


# ---------------------------------------------------------------------------
# Stop tokens, pause and shutdown
# ---------------------------------------------------------------------------

class _Control:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.generation = 0
        self.closed = False
        self.running = threading.Event()      # set while sound is coming out
        self.go = threading.Event()           # cleared while paused for barge-in
        self.go.set()
        self.loudness: "deque[tuple[float, float]]" = deque(maxlen=64)
        self.per_thread = threading.local()


_ctl = _Control()
_device_lock = threading.Lock()               # one sound at a time


def current_token() -> int:
    """Token for speech requested now; hand it to use_token() in the worker thread."""
    with _ctl.lock:
        return _ctl.generation


def use_token(token: Optional[int] = None) -> int:
    """Bind a stop token to the calling thread; play() on this thread honours it."""
    value = current_token() if token is None else int(token)
    _ctl.per_thread.token = value
    return value


def thread_token() -> Optional[int]:
    return getattr(_ctl.per_thread, "token", None)


def is_stopped(token: Optional[int] = None) -> bool:
    """True after shutdown, or once stop_playback() ran after `token` was taken."""
    if token is None:
        token = thread_token()
    with _ctl.lock:
        if _ctl.closed:
            return True
        return token is not None and token != _ctl.generation


def stop_playback() -> None:
    """Cancel everything said or queued so far. Safe from any thread."""
    with _ctl.lock:
        _ctl.generation += 1
    _ctl.go.set()                              # a paused sound must wake up to notice
    _level(0.0)


def pause_playback() -> None:
    """Hold the voice where it is (the user started talking)."""
    _ctl.go.clear()
    _level(0.0)


def resume_playback() -> None:
    _ctl.go.set()


def is_paused() -> bool:
    return not _ctl.go.is_set()


def is_playing() -> bool:
    """True while sound is actually reaching the speakers."""
    return _ctl.running.is_set()


def recent_output_rms(window: float = 0.7) -> float:
    """Loudest output RMS (int16 scale) in the last `window` seconds: echo reference."""
    since = time.monotonic() - window
    values = [rms for when, rms in tuple(_ctl.loudness) if when >= since]
    return max(values) if values else 0.0


def note_output(rms: float = 3000.0) -> None:
    """Record that a voice played outside play() (e.g. Windows SAPI) is audible now."""
    _ctl.loudness.append((time.monotonic(), float(rms)))
    _level(0.55)


def shutdown(timeout: float = 1.5) -> None:
    """Silence AURON for good; later play() calls return at once."""
    with _ctl.lock:
        _ctl.closed = True
    stop_playback()
    if _device_lock.acquire(timeout=timeout):
        try:
            _out.close()
        finally:
            _device_lock.release()


# ---------------------------------------------------------------------------
# Audio helpers
# ---------------------------------------------------------------------------

def _to_numpy(samples) -> np.ndarray:
    """numpy array from a numpy array, a list, or a (CPU or GPU) torch tensor."""
    if isinstance(samples, np.ndarray):
        return samples
    detach = getattr(samples, "detach", None)
    if callable(detach):
        return detach().cpu().numpy()
    return np.asarray(samples)


def _float_frames(samples) -> np.ndarray:
    """Contiguous float32 frames shaped (n, channels); int16 is scaled to -1..1."""
    arr = _to_numpy(samples)
    if arr.dtype.kind in "iu":
        arr = arr.astype(np.float32) / 32768.0
    else:
        arr = arr.astype(np.float32, copy=False)
    if arr.ndim == 1:
        arr = arr[:, None]
    return np.ascontiguousarray(arr)


def _compress_silence(arr: np.ndarray, sample_rate: int = 24_000,
                      max_silence_ms: int = 280, threshold: float = 0.01) -> np.ndarray:
    """Trim quiet ends and shorten quiet gaps inside a sentence to `max_silence_ms`."""
    arr = np.asarray(arr, dtype=np.float32).reshape(-1)
    loud = np.abs(arr) > threshold
    if not loud.any():
        return arr[:0]
    idx = np.flatnonzero(loud)
    arr = arr[idx[0]:idx[-1] + 1]
    idx = idx - idx[0]
    limit = int(sample_rate * max_silence_ms / 1000)
    gaps = np.flatnonzero(np.diff(idx) - 1 > limit)
    if gaps.size == 0:
        return arr
    keep = np.ones(arr.size, dtype=bool)
    for g in gaps:
        keep[idx[g] + 1 + limit:idx[g + 1]] = False
    return arr[keep]


# Pauses that make Kokoro sound like a person talking, not a list being read.
# Kokoro's own pauses swing from none to 1-2 s; these even them out. Values
# were tuned by ear on am_michael at speed 1.05.
KOKORO_MAX_INNER_PAUSE_MS = 380   # longest silence kept inside a chunk
KOKORO_LEAD_MS = 25               # silence kept before the first word
_KOKORO_TAIL_MS = {               # breath after a chunk, by how it ends
    ".": 300, "!": 300, "?": 340,  # end of a sentence: a relaxed beat
    ",": 150, ";": 200, ":": 200,  # a clause: a short breath
    "\u2014": 180, "-": 120,
}
KOKORO_TAIL_MS_DEFAULT = 40       # mid-sentence split (the quick opening phrase)


def kokoro_tail_ms(text: str) -> int:
    """How long a pause should follow this chunk of speech."""
    t = (text or "").rstrip().rstrip("\"')\u201d\u2019]")
    return _KOKORO_TAIL_MS.get(t[-1:], KOKORO_TAIL_MS_DEFAULT) if t else KOKORO_TAIL_MS_DEFAULT


def _shape_pauses(arr: np.ndarray, sample_rate: int = 24_000, text: str = "",
                  threshold: float = 0.003) -> np.ndarray:
    """Give one chunk of Kokoro speech natural, even pauses.

    Long silences inside the chunk are capped, leading silence is trimmed so
    speech starts promptly, and the trailing silence is set to a breath that
    fits the punctuation (longer after a sentence, short after a comma).
    """
    arr = _compress_silence(np.asarray(arr, dtype=np.float32), sample_rate=sample_rate,
                            max_silence_ms=KOKORO_MAX_INNER_PAUSE_MS, threshold=threshold)
    if arr.size == 0:
        return arr
    frame = max(1, sample_rate // 100)                       # 10 ms frames
    mono = arr if arr.ndim == 1 else arr.mean(axis=1)
    n = len(mono) // frame
    if n == 0:
        return arr
    rms = np.sqrt(np.mean(mono[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    voiced = np.nonzero(rms >= threshold)[0]
    if voiced.size == 0:
        return arr[:0]
    lead = int(sample_rate * KOKORO_LEAD_MS / 1000)
    start = max(0, voiced[0] * frame - lead)
    end = min(len(arr), (voiced[-1] + 1) * frame)
    tail = np.zeros((int(sample_rate * kokoro_tail_ms(text) / 1000),) + arr.shape[1:],
                    dtype=np.float32)
    return np.concatenate([_soften_edges(arr[start:end], sample_rate), tail])


def _soften_edges(arr: np.ndarray, sample_rate: int = 24_000, fade_ms: float = 8.0) -> np.ndarray:
    """Fade the first and last few ms of a sentence so joins between sentences
    don't click. Kokoro sentences can start or stop mid-waveform."""
    n = min(int(sample_rate * fade_ms / 1000), len(arr) // 4)
    if n < 2:
        return arr
    out = np.array(arr, dtype=np.float32, copy=True)
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    if out.ndim > 1:
        ramp = ramp[:, None]
    out[:n] *= ramp
    out[-n:] *= ramp[::-1]
    return out


# ---------------------------------------------------------------------------
# Output device
# ---------------------------------------------------------------------------

class _Output:
    """One reusable PortAudio stream. Opening a stream on Windows takes ~0.5 s,
    so it stays open between sentences and closes after a few idle seconds
    (which also picks up a newly plugged-in headset)."""

    IDLE_SECONDS = 8.0

    def __init__(self) -> None:
        self.stream = None
        self.key = None
        self.timer: Optional[threading.Timer] = None

    def open(self, rate: int, channels: int, device):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        key = (int(rate), int(channels), device)
        if self.stream is None or self.key != key or getattr(self.stream, "closed", False):
            self.close()
            self.stream = sd.OutputStream(samplerate=rate, channels=channels,
                                          dtype="float32", device=device)
            self.key = key
        return self.stream

    def close(self) -> None:
        stream, self.stream, self.key = self.stream, None, None
        if stream is not None:
            for step in ("abort", "close"):
                try:
                    getattr(stream, step)(ignore_errors=True)
                except Exception:
                    pass

    def close_later(self) -> None:
        if self.stream is None:
            return
        self.timer = threading.Timer(self.IDLE_SECONDS, self._idle)
        self.timer.daemon = True
        self.timer.start()

    def _idle(self) -> None:
        if _device_lock.acquire(blocking=False):
            try:
                self.close()
            finally:
                _device_lock.release()


_out = _Output()
_WRITE_SECONDS = 0.04          # block size, and the longest a stop can take


def with_output_closed(action: Callable[[], None]) -> bool:
    """Run action while no output stream exists. False if AURON is speaking."""
    if not _device_lock.acquire(blocking=False):
        return False
    try:
        _out.close()
        action()
        return True
    finally:
        _device_lock.release()


def _report_first_sound() -> None:
    from core import telemetry          # here, because telemetry needs the assistant package
    telemetry.pause_ends()


def play(samples, sample_rate: int, device=None,
         stop_event: Optional[threading.Event] = None,
         token: Optional[int] = None) -> bool:
    """Play a sound to the end (blocking). False if it was stopped first.

    Honours stop_playback() through the stop token, an optional engine
    `stop_event`, pause_playback() for barge-in, and shutdown().
    """
    if token is None:
        token = thread_token()
    if token is None:
        token = current_token()

    def cancelled() -> bool:
        return is_stopped(token) or bool(stop_event is not None and stop_event.is_set())

    if cancelled():
        return False
    frames = _float_frames(samples)
    if not len(frames):
        return True
    step = max(256, int(sample_rate * _WRITE_SECONDS))
    scale = float(np.percentile(np.abs(frames), 99)) or 1.0

    with _device_lock:
        if cancelled():
            return False
        try:
            stream = _out.open(sample_rate, frames.shape[1], device)
            stream.start()
            _ctl.running.set()
            pos = 0
            while pos < len(frames):
                if cancelled():
                    stream.abort()
                    return False
                if not _ctl.go.is_set():
                    # Paused: go quiet now, rewind past what was still buffered,
                    # and wait for resume (or a stop).
                    stream.abort()
                    _ctl.running.clear()
                    _level(0.0)
                    buffered = int(getattr(stream, "latency", 0.0) * sample_rate)
                    pos = max(0, pos - buffered - step)
                    while not _ctl.go.wait(0.05):
                        if cancelled():
                            return False
                    if cancelled():
                        return False
                    stream.start()
                    _ctl.running.set()
                block = frames[pos:pos + step]
                if pos == 0:
                    _report_first_sound()
                stream.write(block)
                rms = float(np.sqrt(np.mean(np.square(block))))
                _ctl.loudness.append((time.monotonic(), rms * 32768.0))
                _level(min(1.0, rms / (scale * 0.5)))
                pos += step
            stream.stop()                      # drain the last block
            return True
        except Exception:
            _out.close()                       # e.g. headset unplugged mid-sentence
            raise
        finally:
            _ctl.running.clear()
            _level(0.0)
            if _ctl.closed:
                _out.close()
            else:
                _out.close_later()


def play_until_stopped(samples, sample_rate: int, device=None) -> bool:
    return play(samples, sample_rate, device=device)


def _decode(audio_bytes: bytes) -> tuple[np.ndarray, int]:
    """MP3/WAV/OGG bytes -> (mono float32 samples, sample rate)."""
    import miniaudio
    sound = miniaudio.decode(audio_bytes, output_format=miniaudio.SampleFormat.FLOAT32,
                             nchannels=1)
    return np.asarray(sound.samples, dtype=np.float32), int(sound.sample_rate)


def _play_audio_bytes(audio_bytes: bytes, stop_event: Optional[threading.Event] = None) -> bool:
    if is_stopped() or (stop_event is not None and stop_event.is_set()):
        return False
    samples, rate = _decode(audio_bytes)
    return play(samples, rate, stop_event=stop_event)


def _play_queue(audio_q: "_queue.Queue", play_item: Callable, cancelled: Callable[[], bool]) -> None:
    """Play queued audio until the None sentinel. After a stop, keep draining so
    the synthesis thread (blocked on a full queue) can see the stop and exit.

    Parts already waiting are joined into one sound: every separate play()
    drains and restarts the audio stream, which left a small gap between
    sentences that made speech sound broken.
    """
    finished = False
    while not finished:
        item = audio_q.get()
        if item is None:
            return
        batch = [item]
        while True:
            try:
                more = audio_q.get_nowait()
            except _queue.Empty:
                break
            if more is None:
                finished = True
                break
            batch.append(more)
        for sound in _join_audio(batch):
            if cancelled():
                break
            play_item(sound)


def _join_audio(batch: list):
    """Join audio parts into as few sounds as possible: arrays, or (array, rate) pairs."""
    if len(batch) == 1:
        return batch
    if isinstance(batch[0], tuple):
        rate = batch[0][1]
        if all(item[1] == rate for item in batch):
            return [(np.concatenate([np.asarray(item[0]).reshape(-1) for item in batch]), rate)]
        return batch       # mixed rates: play them one by one
    return [np.concatenate([np.asarray(item).reshape(-1) for item in batch])]


# ---------------------------------------------------------------------------
# Voices
# ---------------------------------------------------------------------------

def _speak_streamed(parts: Iterable[str], render: Callable[[str], list],
                    stop_event: Optional[threading.Event] = None,
                    name: str = "AURON-TTS") -> None:
    """Render parts on a worker thread and play them in order on this one.

    `render(part)` returns a list of (samples, rate) pairs. Part N+1 renders
    while part N plays, so there is no gap between sentences, and the first
    part plays while the rest of the reply is still being written.
    """
    token = thread_token()
    if token is None:
        token = use_token()

    def cancelled() -> bool:
        return is_stopped(token) or bool(stop_event is not None and stop_event.is_set())

    pending: "_queue.Queue" = _queue.Queue(maxsize=4)
    failure: list[BaseException] = []

    def worker() -> None:
        try:
            for part in parts:
                if cancelled():
                    break
                for sound in render(part):
                    if cancelled():
                        break
                    pending.put(sound)
        except BaseException as exc:          # surfaced to the caller below
            failure.append(exc)
        finally:
            pending.put(None)

    thread = threading.Thread(target=worker, daemon=True, name=name)
    thread.start()
    _play_queue(pending,
                lambda sound: play(sound[0], sound[1], stop_event=stop_event, token=token),
                cancelled)
    thread.join(timeout=2.0)
    if failure:
        raise failure[0]


class EdgeTTSEngine:
    """Microsoft Edge neural voices: free, needs internet."""

    def __init__(self, voice: str = "en-GB-RyanNeural", speed: float = DEFAULT_SPEECH_SPEED):
        self.voice = voice
        self.speed = speed

    async def _fetch(self, text: str) -> bytes:
        import edge_tts
        audio = bytearray()
        async for item in edge_tts.Communicate(text, self.voice, rate=edge_rate(self.speed)).stream():
            if item.get("type") == "audio":
                audio += item["data"]
        return bytes(audio)

    def _render(self, loop: asyncio.AbstractEventLoop, text: str) -> list:
        data = loop.run_until_complete(self._fetch(text))
        if not data:
            raise RuntimeError("Edge TTS returned no audio")   # caller falls back
        return [_decode(data)]

    def speak(self, text: str) -> None:
        if thread_token() is None:
            use_token()
        loop = asyncio.new_event_loop()
        try:
            samples, rate = self._render(loop, text)[0]
        finally:
            loop.close()
        play(samples, rate)

    def speak_stream(self, parts) -> None:
        loop = asyncio.new_event_loop()
        try:
            _speak_streamed(parts, lambda part: self._render(loop, part), name="AURON-Edge")
        finally:
            loop.close()


KOKORO_SPEED_PROBE = "Sure, here is what I found."
_KOKORO_LANGS = set("abjzsfhipre")      # first letter of a Kokoro voice name


class KokoroTTSEngine:
    """Offline Kokoro voice on PyTorch (the `kokoro` package).

    The model is fetched from Hugging Face on first use and cached. Loading
    is blocking, so create the engine on a background thread.
    """

    def __init__(self, voice: str = KOKORO_VOICE, speed: float = 1.0):
        self.voice = voice
        self.speed = speed
        self.first_audio_seconds: Optional[float] = None
        self._pipeline = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._load()

    def _load(self) -> None:
        if self._pipeline is not None:
            return
        try:
            from kokoro import KPipeline
        except Exception as exc:
            raise RuntimeError(f"Kokoro voice is not available: {exc}") from exc
        lang = (self.voice or "a")[0].lower()
        lang = lang if lang in _KOKORO_LANGS else "a"
        device = "cpu"
        try:
            import torch
            if torch.cuda.is_available():
                device = "cuda"
            else:
                try:
                    torch.set_num_threads(max(1, min(8, (os.cpu_count() or 4) - 2)))
                except RuntimeError:
                    pass
        except Exception:
            pass
        try:
            self._pipeline = KPipeline(lang_code=lang, device=device)
        except TypeError:
            self._pipeline = KPipeline(lang_code=lang)
        # Warm up so the first real reply doesn't pay for graph setup, and
        # time a short phrase so AURON knows how quick this voice is here.
        try:
            for _ in self._pipeline("hello", voice=self.voice, speed=self.speed):
                pass
            began = time.monotonic()
            for _ in self._pipeline(KOKORO_SPEED_PROBE, voice=self.voice, speed=self.speed):
                pass
            self.first_audio_seconds = time.monotonic() - began
        except Exception as exc:
            print(f"[TTS] Kokoro warm-up: {exc}")

    def _render(self, part: str) -> list:
        sounds = []
        for words, _, audio in self._pipeline(part, voice=self.voice, speed=self.speed):
            if audio is None:
                continue
            arr = _shape_pauses(_to_numpy(audio), 24000, words or part)
            if arr.size:
                sounds.append((arr, 24000))
        return sounds

    def speak(self, text: str) -> None:
        self.speak_stream(speech_chunks(text))

    def speak_stream(self, parts) -> None:
        self._stop_event.clear()
        with self._lock:
            if self._pipeline is None:
                self._load()
        _speak_streamed(parts, self._render, self._stop_event, name="AURON-Kokoro")

    def stop(self) -> None:
        self._stop_event.set()


class KokoroOnnxEngine:
    """Kokoro voices on ONNX Runtime: same voices, roughly twice as fast on a CPU.

    Uses the model files located by core.kokoro_setup.onnx_paths().
    """

    _LANGS = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi",
              "i": "it", "j": "ja", "p": "pt-br", "z": "cmn"}

    @staticmethod
    def paths() -> tuple[str, str]:
        from core.kokoro_setup import onnx_paths
        model, voices = onnx_paths()
        return str(model), str(voices)

    @staticmethod
    def configured() -> bool:
        try:
            from core.kokoro_setup import onnx_ready
            return bool(onnx_ready())
        except Exception:
            return False

    def __init__(self, voice: str = KOKORO_VOICE, speed: float = 1.0):
        from kokoro_onnx import Kokoro
        self.voice = voice
        self.speed = speed
        self.lang = self._LANGS.get((voice or "a")[0].lower(), "en-us")
        self._stop_event = threading.Event()
        self._model = Kokoro(*self.paths())
        self._model.create("ready", voice=voice, speed=speed, lang=self.lang)
        began = time.monotonic()
        self._model.create(KOKORO_SPEED_PROBE, voice=voice, speed=speed, lang=self.lang)
        self.first_audio_seconds = time.monotonic() - began

    def _render(self, part: str) -> list:
        samples, rate = self._model.create(part, voice=self.voice, speed=self.speed, lang=self.lang)
        arr = _shape_pauses(_to_numpy(samples), int(rate), part)
        return [(arr, int(rate))] if arr.size else []

    def speak(self, text: str) -> None:
        self.speak_stream(speech_chunks(text))

    def speak_stream(self, parts) -> None:
        self._stop_event.clear()
        _speak_streamed(parts, self._render, self._stop_event, name="AURON-Kokoro-ONNX")

    def stop(self) -> None:
        self._stop_event.set()


class _CloudVoice:
    """A voice behind an HTTP API that returns one audio file per request."""

    def __init__(self, speed: float = DEFAULT_SPEECH_SPEED):
        self.speed = speed

    def _request(self, text: str) -> bytes:
        raise NotImplementedError

    def speak(self, text: str) -> None:
        _play_audio_bytes(self._request(text))


class ElevenLabsTTSEngine(_CloudVoice):
    def __init__(self, api_key: str, voice_id: str = "pNInz6obpgDQGcFmaJgB",
                 speed: float = DEFAULT_SPEECH_SPEED):
        super().__init__(speed)
        self.api_key = api_key
        self.voice_id = voice_id

    def _request(self, text: str) -> bytes:
        import requests
        reply = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}",
            headers={"xi-api-key": self.api_key, "Content-Type": "application/json"},
            json={"text": text, "model_id": "eleven_multilingual_v2",
                  "voice_settings": {"stability": 0.5, "similarity_boost": 0.75,
                                     "speed": min(1.2, max(0.7, self.speed))}},
            timeout=30)
        reply.raise_for_status()
        return reply.content


class FishAudioTTSEngine(_CloudVoice):
    def __init__(self, api_key: str, model_id: str, speed: float = DEFAULT_SPEECH_SPEED):
        super().__init__(speed)
        self.api_key = api_key
        self.model_id = model_id

    def _request(self, text: str) -> bytes:
        import requests
        reply = requests.post(
            "https://api.fish.audio/v1/tts",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={"text": text, "reference_id": self.model_id, "format": "mp3",
                  "normalize": True, "prosody": {"speed": round(self.speed, 2)}},
            timeout=30)
        reply.raise_for_status()
        return reply.content


class TTSPlayer:
    """Blocking speak() around any voice engine; call it from a worker thread."""

    def __init__(self, engine):
        self._engine = engine
        self._busy = threading.Event()

    @property
    def is_playing(self) -> bool:
        return self._busy.is_set()

    def speak(self, text: str, on_start: Optional[Callable] = None,
              on_done: Optional[Callable] = None) -> None:
        use_token()
        self._busy.set()
        try:
            if on_start:
                on_start()
            self._engine.speak(text)
        except Exception as exc:
            print(f"[TTS] Error: {exc}")
        finally:
            self._busy.clear()
            if on_done:
                on_done()

    def stop(self) -> None:
        stop = getattr(self._engine, "stop", None)
        if callable(stop):
            stop()
        stop_playback()
        self._busy.clear()


def torch_problem() -> str:
    """Why PyTorch cannot be imported here, or "" when it imports fine.

    Imports torch for real (find_spec alone misses broken DLLs on Windows).
    Only called on the fallback path, so the normal ONNX voice never pays for it.
    """
    try:
        import torch  # noqa: F401
        return ""
    except BaseException as exc:  # OSError (WinError 126/1114), ImportError, ...
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        text = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        low = text.lower()
        if "dll" in low or "winerror" in low or "c10" in low:
            text += (" - install the Microsoft Visual C++ Redistributable (x64) "
                     "from https://aka.ms/vs/17/release/vc_redist.x64.exe")
        return text


def create_tts_player(config: dict) -> TTSPlayer:
    """The voice chosen in Settings, wrapped in a TTSPlayer."""
    choice = str(config.get("tts_engine", "edgetts")).lower()
    speed = speech_speed(config)
    if choice == "kokoro":
        voice = kokoro_voice(config.get("tts_voice"))
        problem = "the ONNX voice files are not downloaded yet"
        if KokoroOnnxEngine.configured():
            try:
                return TTSPlayer(KokoroOnnxEngine(voice=voice, speed=speed))
            except Exception as exc:
                problem = (str(exc).splitlines() or [type(exc).__name__])[0][:160]
        # PyTorch is the second choice, and is often broken on Windows (no Visual C++
        # runtime, a half-finished install). Say so here, not deep inside Kokoro.
        torch_error = torch_problem()
        if torch_error:
            raise RuntimeError(f"Local Kokoro voice unavailable: {problem}, and PyTorch cannot load ({torch_error}). "
                               "Run 'Setup AURON.bat' to fetch the ONNX voice, which does not need PyTorch.")
        print(f"[TTS] Using PyTorch Kokoro ({problem}).")
        return TTSPlayer(KokoroTTSEngine(voice=voice, speed=speed))
    if choice == "elevenlabs":
        return TTSPlayer(ElevenLabsTTSEngine(config.get("elevenlabs_api_key", ""),
                                             config.get("tts_voice", "pNInz6obpgDQGcFmaJgB"),
                                             speed=speed))
    if choice == "fishaudio":
        return TTSPlayer(FishAudioTTSEngine(config.get("fish_audio_api_key", ""),
                                            config.get("fish_audio_model_id", ""), speed=speed))
    return TTSPlayer(EdgeTTSEngine(voice=config.get("tts_voice", "en-GB-RyanNeural"), speed=speed))


def speak_parts(engine, parts) -> None:
    """Speak an iterable of parts (or a SpeechFeed) with any engine, in order."""
    stream = getattr(engine, "speak_stream", None)
    if callable(stream):
        stream(parts)
        return
    for part in parts:
        if is_stopped():
            return
        engine.speak(part)
