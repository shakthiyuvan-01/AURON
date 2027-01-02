"""The words side of AURON's voice: cutting text into speakable parts, the speaking rate,
and what was said lately. core/tts.py turns the parts into sound."""
from __future__ import annotations

import queue as _queue
import re
import threading
import time
from collections import deque
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# What AURON said recently: lets the microphone ignore her own voice
# ---------------------------------------------------------------------------

_spoken_log: "deque[tuple[float, str]]" = deque(maxlen=200)
_WORD = re.compile(r"[a-z0-9']+")


def note_spoken(text: str) -> None:
    """Remember text handed to a voice, so a transcript of it can be recognised as echo."""
    words = _WORD.findall(str(text or "").lower())
    if words:
        _spoken_log.append((time.monotonic(), " ".join(words)))


def is_own_echo(transcript: str, window: float = 60.0) -> bool:
    """True when a microphone transcript is just AURON's own recent speech.

    Laptop speakers feed AURON's voice back into the mic. Without this check
    a fragment such as "You bet." was taken as a new request: AURON cut her
    own reply short and then answered herself.
    """
    heard = _WORD.findall(str(transcript or "").lower())
    if not heard:
        return False
    cutoff = time.monotonic() - window
    recent = " ".join(text for at, text in tuple(_spoken_log) if at >= cutoff)
    if not recent:
        return False
    said = set(recent.split())
    found = sum(1 for word in heard if word in said)
    if len(heard) <= 3:
        # Short fragments: every word, in order, somewhere in what she said.
        return f" {' '.join(heard)} " in f" {recent} "
    return found / len(heard) >= 0.8


# ---------------------------------------------------------------------------
# Speaking rate
# ---------------------------------------------------------------------------

DEFAULT_SPEECH_SPEED = 1.05        # warm and relaxed, still quick; 1.0 is each voice's own pace
MIN_SPEECH_SPEED = 0.7
MAX_SPEECH_SPEED = 1.8


def speech_speed(config: Optional[dict] = None) -> float:
    """The speaking-rate multiplier from settings (1.0 = normal, 1.05 = default)."""
    config = config or {}
    raw = config.get("speech_speed", config.get("tts_speed", DEFAULT_SPEECH_SPEED))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = DEFAULT_SPEECH_SPEED
    return max(MIN_SPEECH_SPEED, min(MAX_SPEECH_SPEED, value))


def edge_rate(speed: float) -> str:
    """Edge TTS rate string, e.g. 1.2 -> '+20%'."""
    pct = int(round((speed - 1.0) * 100))
    return f"{pct:+d}%"


def sapi_rate(speed: float) -> int:
    """Windows SAPI rate (-10..10); +10 is roughly three times normal speed."""
    return max(-10, min(10, int(round((speed - 1.0) * 10))))


# ---------------------------------------------------------------------------
# Streaming text: speak while the reply is still being written
# ---------------------------------------------------------------------------

# A sentence end may be followed by closing quotes, brackets or Markdown (**bold.**).
_HARD_END = re.compile(r"[.!?;:][\"'”’)\]*_]*(?=\s)|\n")
_COMMA = re.compile(r",(?=\s)")


class SpeechFeed:
    """Reply text that arrives in pieces (LLM token stream), cut into speakable parts.

    The first part is cut as early as it can be spoken naturally: at the
    first sentence end, at a comma after a few words, or after about
    `first_words` words. Later parts are whole sentences. The voice engines
    read parts with get(); synthesis of the opening phrase starts while the
    model is still writing the rest of the answer.

    A ``` code fence stops the feed from emitting: code is never read aloud,
    and the caller speaks a short note about it instead (see has_code).
    """

    _END = object()

    def __init__(self, first_words: int = 6, clean: Optional[Callable[[str], str]] = None,
                 stop_check: Optional[Callable[[], bool]] = None):
        self.first_words = first_words
        self._clean = clean
        self.stop_check = stop_check
        self._buf = ""
        self._q: "_queue.Queue" = _queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._cancelled = False
        self._emitted = 0
        self._front: "deque[str]" = deque()
        self.has_code = False
        self.streamed_final = False           # set when the final answer came through feed()
        self.spoken_any = threading.Event()   # set once the first part was handed to a voice

    # ── producer side ────────────────────────────────────────────────────
    @classmethod
    def from_parts(cls, parts) -> "SpeechFeed":
        feed = cls()
        for part in parts:
            if str(part).strip():
                feed._put(str(part).strip())
        feed.close()
        return feed

    @property
    def emitted(self) -> int:
        return self._emitted

    @property
    def begun(self) -> bool:
        """Whether any text has come in, spoken or not."""
        return self._emitted > 0 or bool(self._buf.strip())

    @property
    def closed(self) -> bool:
        return self._closed

    def feed(self, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            if self._closed or self.has_code:
                return
            self._buf += delta
            if "```" in self._buf:
                # Speak what came before the code, then hold everything else.
                self._buf = self._buf.split("```", 1)[0]
                self.has_code = True
                self._flush_locked()
                return
            self._cut_locked()

    def add(self, piece: str) -> None:
        """Queue a whole part as is (even after a code fence held the stream back)."""
        with self._lock:
            if self._closed:
                return
            self._flush_locked()
            self._put(str(piece or ""))

    def close(self) -> None:
        """No more text: speak whatever is left."""
        with self._lock:
            if self._closed:
                return
            self._flush_locked()
            self._closed = True
        self._q.put(self._END)

    def cancel(self) -> None:
        """Drop everything not yet spoken."""
        with self._lock:
            self._cancelled = True
            self._closed = True
            self._buf = ""
            self._front.clear()
        self._q.put(self._END)

    def _flush_locked(self) -> None:
        self._cut_locked()
        rest = self._buf.strip()
        self._buf = ""
        if rest:
            self._put(rest)

    def _cut_locked(self) -> None:
        while True:
            cut = self._next_cut(self._buf)
            if cut is None:
                return
            piece, self._buf = self._buf[:cut], self._buf[cut:]
            if piece.strip():
                self._put(piece.strip())

    def _next_cut(self, text: str) -> Optional[int]:
        end = _HARD_END.search(text)
        words_before = (lambda i: len(text[:i].split()))
        if self._emitted == 0:
            # Opening phrase: as short as can sound natural.
            limit = self.first_words + 6
            if end is not None and words_before(end.end()) <= limit:
                return end.end()
            comma = _COMMA.search(text)
            if comma and 3 <= words_before(comma.end()) <= limit and (
                end is None or comma.start() < end.start()
            ):
                return comma.end()
            words = list(re.finditer(r"\S+\s", text))
            # Cutting mid-sentence breaks the intonation, so only do it when
            # the sentence is long; short sentences are spoken whole.
            if len(words) >= limit:
                return words[self.first_words + 1].end()
            return None
        if end is not None:
            return end.end()
        # A very long sentence with no end yet: break at a comma so speech keeps flowing.
        if len(text.split()) >= 22:
            commas = [m for m in _COMMA.finditer(text) if words_before(m.end()) >= 10]
            if commas:
                return commas[0].end()
        return None

    def _put(self, piece: str) -> None:
        if self._clean is not None:
            try:
                piece = self._clean(piece)
            except Exception:
                pass
        piece = (piece or "").strip()
        if not piece or not re.search(r"\w", piece):
            return
        self._emitted += 1
        note_spoken(piece)
        self._q.put(piece)

    # ── consumer side ────────────────────────────────────────────────────
    def _stopped(self) -> bool:
        if self._cancelled:
            return True
        check = self.stop_check
        if check is None:
            return False
        try:
            return bool(check())
        except Exception:
            return False

    def prepend(self, parts) -> None:
        """Put parts back in front (they were taken but not spoken)."""
        with self._lock:
            for part in reversed([p for p in parts if p]):
                self._front.appendleft(part)

    def get(self, timeout: Optional[float] = None) -> Optional[str]:
        """Next part; "" if none arrived within `timeout`; None when finished or stopped."""
        with self._lock:
            if self._front:
                return self._front.popleft()
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self._stopped():
                return None
            wait = 0.05 if deadline is None else max(0.0, min(0.05, deadline - time.monotonic()))
            try:
                item = self._q.get(timeout=wait) if wait > 0 else self._q.get_nowait()
            except _queue.Empty:
                if deadline is not None and time.monotonic() >= deadline:
                    return ""
                continue
            if item is self._END:
                self._q.put(self._END)      # stay finished for later readers
                return None
            return item

    def __iter__(self):
        while True:
            piece = self.get()
            if piece is None:
                return
            yield piece

    def rest_text(self) -> str:
        """Everything not yet taken, waiting for the end of the stream."""
        return " ".join(self)


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;:])\s+")
_FIRST_COMMA = re.compile(r",\s")


def speech_chunks(text: str, first_words: int = 4) -> list[str]:
    """Cut finished text into speakable parts: a short opening, then sentences.

    Local voices render at about real time on a CPU, so the wait before the
    first sound is roughly the length of the first part. A long first
    sentence is split at an early comma, or else after `first_words` words.
    """
    parts = [p.strip() for p in _SENTENCE_SPLIT.split(str(text or "").strip()) if p.strip()]
    if not parts:
        return []
    words = parts[0].split()
    if len(words) <= first_words + 3:
        return parts
    comma = _FIRST_COMMA.search(parts[0])
    split_at = len(parts[0][:comma.start() + 1].split()) if comma else 0
    if not 1 <= split_at <= first_words + 2:
        split_at = first_words
    return [" ".join(words[:split_at]), " ".join(words[split_at:])] + parts[1:]
