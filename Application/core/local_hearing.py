"""core/local_hearing.py — speech recognition on this computer, without the internet.

Gemini normally turns speech into text. This module does it here instead, with
NVIDIA's Parakeet model (English) on ONNX Runtime, either because the user wants
their voice to stay on the computer, or because Gemini cannot be reached.

connect() gives the microphone loop (core/assistant/listening.py) a session that
looks like Gemini's: audio goes in, transcripts come out. The model is about
650 MB. It is downloaded only when the user asks for it in Settings > Audio, and
uses about 1.2 GB of memory while it listens.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import os
import socket
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

import numpy as np

from core.kokoro_setup import Progress, _fetch
from core.mic_recovery import HearingNotDownloaded
from core.safe_store import load_json

CONFIG_KEY = "hearing"
GEMINI, HERE = "gemini", "here"
_CONFIG_PATH = Path(__file__).resolve().parent / "persona" / "persona_config.json"

# One fixed version of the model, so what is downloaded is what was tested.
_SOURCE = ("https://huggingface.co/istupakov/parakeet-tdt-0.6b-v2-onnx/resolve/"
           "13288b36e8b7a7e90d46f10cae60d9c5ec7b1d45/")
FILES = {       # name: (bytes, SHA-256)
    "config.json": (221, "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c"),
    "vocab.txt": (9_384, "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d"),
    "decoder_joint-model.int8.onnx": (
        9_716_793, "097d6c656ab40d266b8030c369a4d836934cb7f3aaea7b8827a37784a1b6ee19"),
    "encoder-model.int8.onnx": (
        636_386_400, "4aa078000b297e76b2620d1d07becfb1fd612971845fd3e27fcca35e9114d89d"),
}
TOTAL_MB = round(sum(size for size, _ in FILES.values()) / 1e6)
MODEL_DIR = Path(__file__).resolve().parents[2] / "Runtime" / "parakeet-tdt-0.6b-v2"

RATE = 16_000
_PAUSE_S = 0.7            # this much quiet ends what the user is saying
_LOST_S = 0.8             # no sound arriving for this long ends it too (AURON began to talk)
_LONGEST_S = 60.0


# ── The setting and the model files ─────────────────────────────────────────

_seen: tuple[float, bool] = (-1.0, False)


def only_here() -> bool:
    """True when the user wants speech recognised on this computer and nowhere else."""
    global _seen
    try:
        changed = _CONFIG_PATH.stat().st_mtime
        if changed != _seen[0]:
            _seen = (changed, load_json(_CONFIG_PATH).get(CONFIG_KEY) == HERE)
    except OSError:
        pass          # unreadable for a moment: the last answer stands, so no sound goes out by mistake
    return _seen[1]


def installed() -> bool:
    return importlib.util.find_spec("onnx_asr") is not None


def downloaded() -> bool:
    try:
        return all((MODEL_DIR / name).stat().st_size == size for name, (size, _) in FILES.items())
    except OSError:
        return False


def ready() -> bool:
    return installed() and downloaded()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


_downloading = threading.Lock()


def download(on_progress: Callable[[Progress], None] | None = None) -> bool:
    """Fetch the model. Blocking: run it on a worker thread. Continues where it stopped."""
    report = on_progress or (lambda p: None)
    if not installed():
        report(Progress("This copy of AURON cannot do that yet. Update AURON and try again."))
        return False
    if not _downloading.acquire(blocking=False):
        report(Progress("It is already being downloaded."))
        return False
    try:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        total, done = sum(size for size, _ in FILES.values()), 0
        for name, (size, checksum) in FILES.items():
            path = MODEL_DIR / name
            if not (path.is_file() and path.stat().st_size == size):
                _fetch(_SOURCE + name, path, size, lambda n, base=done: report(
                    Progress("Downloading speech recognition", min(base + n, total), total)))
                if _sha256(path) != checksum:
                    path.unlink()
                    raise OSError(f"{name} arrived damaged")
            done += size
    except Exception as e:  # noqa: BLE001 - shown to the user, who can try again
        report(Progress(f"Download failed: {str(e)[:140]}"))
        return False
    finally:
        _downloading.release()
    report(Progress("Speech recognition is ready on this computer"))
    return True


# ── Listening ───────────────────────────────────────────────────────────────

def _load():
    import onnx_asr
    import onnxruntime
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 4)     # leave room for everything else
    return onnx_asr.load_model("nemo-conformer-tdt", MODEL_DIR, quantization="int8",
                               sess_options=options, providers=["CPUExecutionProvider"])


class Session:
    """Stands in for Gemini's live session: sound goes in, what was said comes out."""

    def __init__(self, recognise: Callable[[np.ndarray], str]):
        from core.voice_activity import VoiceActivityDetector
        self._recognise = recognise
        self._vad = VoiceActivityDetector(sample_rate=RATE, onset_s=0.12, hangover_s=_PAUSE_S,
                                          min_rms=90.0)
        self._before: deque[bytes] = deque(maxlen=16)    # about 1 s, so the first word is whole
        self._speech: list[bytes] = []
        self._last_sound = 0.0
        self._said: asyncio.Queue[bytes] = asyncio.Queue()

    async def send_realtime_input(self, audio=None, audio_stream_end: bool = False) -> None:
        if audio is not None:
            self._last_sound = time.monotonic()
            event = self._vad.process(audio.data)
            if self._speech:
                self._speech.append(audio.data)
            else:
                self._before.append(audio.data)
                if event.started:
                    self._speech = list(self._before)
            if event.ended or sum(map(len, self._speech)) >= _LONGEST_S * RATE * 2:
                self._finish()
        if audio_stream_end:
            self._finish()

    def _finish(self) -> None:
        if self._speech:
            self._said.put_nowait(b"".join(self._speech))
        self._speech = []
        self._before.clear()
        self._vad.reset()

    async def receive(self):
        """One turn: waits until the user has said something, then gives it as text."""
        while True:
            try:
                sound = await asyncio.wait_for(self._said.get(), 0.2)
            except asyncio.TimeoutError:
                if self._speech and time.monotonic() - self._last_sound > _LOST_S:
                    self._finish()
                continue
            samples = np.frombuffer(sound, dtype=np.int16).astype(np.float32) / 32768.0
            text = (await asyncio.to_thread(self._recognise, samples) or "").strip()
            if text:
                yield SimpleNamespace(server_content=SimpleNamespace(
                    input_transcription=SimpleNamespace(text=text)))
                return


class connect:
    """async with connect() as session: the model is in memory only for that long."""

    async def __aenter__(self) -> Session:
        if not ready():
            raise HearingNotDownloaded("speech recognition is not downloaded")
        model = await asyncio.to_thread(_load)
        return Session(lambda samples: model.recognize(samples, sample_rate=RATE))

    async def __aexit__(self, *_exc) -> None:
        return None


# ── Standing in for Gemini ──────────────────────────────────────────────────

def _google_answers() -> bool:
    try:
        with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=3):
            return True
    except OSError:
        return False


class StandIn:
    """Decides when this computer listens in Gemini's place, and when to try Gemini again."""

    _FIRST_WAIT, _LONGEST_WAIT = 30.0, 600.0

    def __init__(self) -> None:
        self.reason = ""          # why Gemini cannot listen; "" while it can
        self._wait = self._FIRST_WAIT
        self._since = 0.0
        self._broken = False

    def take_over(self, reason: str) -> bool:
        """Gemini failed. True when this computer listens from now on."""
        if self._broken or not ready():
            return False
        self.reason, self._since = reason, time.monotonic()
        return True

    def failed(self) -> None:
        """The model does not work here: leave it to Gemini until AURON restarts."""
        self.reason, self._broken = "", True

    def gemini_worked(self) -> None:
        self._wait = self._FIRST_WAIT

    def try_gemini(self) -> None:
        """Each try that fails makes the next wait longer, because it interrupts listening."""
        self.reason = ""
        self._wait = min(self._LONGEST_WAIT, self._wait * 2)

    async def gemini_may_be_back(self) -> bool:
        if self.reason == "key":
            return False          # only a new key helps, and the caller looks for that
        wait = self._wait if self.reason == "offline" else self._LONGEST_WAIT
        if time.monotonic() - self._since < wait:
            return False
        if self.reason != "offline" or await asyncio.to_thread(_google_answers):
            return True
        self._since = time.monotonic() - wait + self._FIRST_WAIT     # still offline: look again soon
        return False
