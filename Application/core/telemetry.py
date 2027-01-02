"""core/telemetry.py — how fast AURON is, what goes wrong, and a log to look it up in.

Two calls for the rest of the code:

    telemetry.log_failure("weather", error, step="fetch")
    with telemetry.timed("ai.gemini"): ...

Events go to Runtime/auron_events.jsonl, one JSON object per line. The file is
rotated, so it never takes more than about 3 MB. Timings stay in memory and are
summarised by ``report``. Nothing leaves this computer.

Everything here is safe to call from any thread and never raises: a full disk
must not stop AURON from answering. Keys are removed from every line. Callers
must not pass what the user said, file contents or tool arguments.
"""
from __future__ import annotations

import functools
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
from collections import deque
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from core.assistant.context import BASE_DIR

LOG_PATH = BASE_DIR.parent / "Runtime" / "auron_events.jsonl"
MAX_BYTES, KEEP_FILES = 1_000_000, 2       # plus the file being written
SAMPLES = 200                              # recent timings kept per name
WATCH_EVERY_S, HEALTH_EVERY_S = 1.0, 900.0
FROZEN_S = 5.0                             # the assistant loop did not turn for this long

_write_lock = threading.Lock()
_stats_lock = threading.Lock()
_timings: dict[str, "_Timing"] = {}
_startup: dict[str, float] = {}
_memory = {"start": 0.0, "peak": 0.0}


# ── The log ──────────────────────────────────────────────────────────────────

_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSW", re.IGNORECASE)
_SECRET_TEXT = re.compile(
    r"AIza[\w-]{20,}|AQ\.[\w-]{20,}|\bsk-[\w-]{16,}|\bBearer\s+[\w.~+/-]{8,}=*"
    r"|/bot\d+:[\w-]{20,}"
    r"|(?<=[?&]key=)[^&\s\"']+|(?<=[?&]token=)[^&\s\"']+", re.IGNORECASE)


def redact(text: str) -> str:
    """``text`` without API keys, whether they are AURON's own or only look like one."""
    for name, value in list(os.environ.items()):
        if len(value) >= 8 and _SECRET_NAME.search(name):
            text = text.replace(value, "[removed]")
    return _SECRET_TEXT.sub("[removed]", text)


def _rotate() -> None:
    if not LOG_PATH.exists() or LOG_PATH.stat().st_size < MAX_BYTES:
        return
    for n in range(KEEP_FILES, 0, -1):
        older = LOG_PATH.with_name(f"{LOG_PATH.name}.{n}")
        newer = LOG_PATH.with_name(f"{LOG_PATH.name}.{n - 1}") if n > 1 else LOG_PATH
        if newer.exists():
            os.replace(newer, older)


def log_event(area: str, message: str, level: str = "info", **fields) -> None:
    """Add one line to the event log. ``fields`` are short facts, never user content."""
    try:
        clean = {k: v if isinstance(v, (int, float, bool, type(None))) else redact(str(v))[:2000]
                 for k, v in fields.items()}
        line = json.dumps({"time": datetime.now().isoformat(timespec="milliseconds"),
                           "level": level, "area": area, "message": redact(str(message))[:500],
                           **clean}, ensure_ascii=False)
        with _write_lock:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            _rotate()
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def log_failure(area: str, error: BaseException, **fields) -> None:
    """Log an exception with the last places it passed through."""
    try:
        frames = traceback.extract_tb(error.__traceback__)[-4:]
        where = " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(frames))
    except Exception:
        where = ""
    log_event(area, f"{type(error).__name__}: {error}", "error", **{"where": where, **fields})


class _FromLogging(logging.Handler):
    """Warnings from modules that use the standard ``logging`` module."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            log_event(record.name, record.getMessage(), record.levelname.lower())
        except Exception:
            pass


# ── Timings ──────────────────────────────────────────────────────────────────

class _Timing:
    __slots__ = ("count", "failures", "recent")

    def __init__(self) -> None:
        self.count = self.failures = 0
        self.recent: deque[float] = deque(maxlen=SAMPLES)


def record(name: str, seconds: float, ok: bool = True) -> None:
    with _stats_lock:
        timing = _timings.setdefault(name, _Timing())
        timing.count += 1
        timing.failures += not ok
        timing.recent.append(seconds)


@contextmanager
def timed(name: str, ignore: type[Exception] | tuple = ()):
    """Time a block. An exception counts as a failure and is passed on. Not
    counted at all: ``ignore`` errors, and a block cancelled by STOP."""
    started = time.perf_counter()
    try:
        yield
    except ignore:
        raise
    except Exception:
        record(name, time.perf_counter() - started, ok=False)
        raise
    record(name, time.perf_counter() - started)


def timed_tool(run):
    """Decorator for ``JarvisLive._execute_tool``, which reports a failure as text."""
    @functools.wraps(run)
    async def wrapper(self, call):
        started = time.perf_counter()
        response = await run(self, call)
        seconds = time.perf_counter() - started
        result = str((getattr(response, "response", None) or {}).get("result", ""))
        ok = not result.startswith((f"Tool '{call.name}' failed", "Unknown tool"))
        record(f"tool.{call.name}", seconds, ok)
        if not ok:
            log_event("tool", "failed", "error", tool=call.name, seconds=round(seconds, 2))
        return response
    return wrapper


def last_reply() -> float | None:
    """Seconds the latest reply took, or None before the first one."""
    with _stats_lock:
        timing = _timings.get("reply")
        return timing.recent[-1] if timing else None


def timings() -> dict[str, dict]:
    """name -> count, failures, and the median, 95th percentile and slowest recent time."""
    out = {}
    with _stats_lock:
        for name, timing in _timings.items():
            recent = sorted(timing.recent)
            out[name] = {"count": timing.count, "failures": timing.failures,
                         "median": recent[len(recent) // 2],
                         "p95": recent[min(len(recent) - 1, int(len(recent) * 0.95))],
                         "slowest": recent[-1]}
    return out


# ── The pause before AURON speaks ────────────────────────────────────────────

# When each part of the current request ended: "spoke" (the user's last word), "heard" (the
# request arrived as text), "words" (the first words of the answer). The first sound ends it.
_pause: dict[str, float] = {}
_LONGEST_PAUSE_S = 180.0                   # anything later is not the answer to that request


def pause_begins(spoke_until: float | None = None) -> None:
    """A request arrived. ``spoke_until`` is when the user stopped talking, None for a typed one."""
    now = time.monotonic()
    with _stats_lock:
        _pause.clear()
        _pause["heard"] = now
        if spoke_until is not None and 0 <= now - spoke_until < 30:
            _pause["spoke"] = spoke_until


def pause_words() -> None:
    """AURON has the first words to say."""
    with _stats_lock:
        if "heard" in _pause:
            _pause.setdefault("words", time.monotonic())


def pause_ends() -> None:
    """The first sound of the answer is on its way to the speakers."""
    now = time.monotonic()
    with _stats_lock:
        if "words" not in _pause:
            return                         # a sound that belongs to something else
        marks = dict(_pause)
        _pause.clear()
    begin = marks.get("spoke", marks["heard"])
    if now - begin > _LONGEST_PAUSE_S:
        return
    if "spoke" in marks:
        record("pause.hearing", marks["heard"] - marks["spoke"])
    record("pause.thinking", marks["words"] - marks["heard"])
    record("pause.voice", now - marks["words"])
    record("pause", now - begin)
    log_event("pause", "before the first word", seconds=round(now - begin, 2), spoken="spoke" in marks,
              **{part: round(marks[b] - marks[a], 2) for part, a, b in
                 (("hearing", "spoke", "heard"), ("thinking", "heard", "words")) if a in marks},
              voice=round(now - marks["words"], 2))


# ── Start-up time and memory ─────────────────────────────────────────────────

def mark_startup(step: str) -> None:
    """Remember how long after AURON was launched ``step`` was reached."""
    try:
        import psutil
        seconds = max(0.0, time.time() - psutil.Process().create_time())
    except Exception:
        return
    if step not in _startup:
        _startup[step] = seconds
        log_event("startup", step, seconds=round(seconds, 2))


def memory_mb() -> float:
    """Memory AURON uses now, in MB; 0 when the system does not say."""
    try:
        import psutil
        used = psutil.Process().memory_info().rss / 1_048_576
    except Exception:
        return 0.0
    _memory["start"] = _memory["start"] or used
    _memory["peak"] = max(_memory["peak"], used)
    return used


# ── Watching the running app ─────────────────────────────────────────────────

class LoopWatch:
    """Notices when the assistant's event loop is stuck, and on which line.

    While it is stuck AURON neither hears nor answers. ``beat`` is called from
    the loop; ``check`` from another thread.
    """

    def __init__(self, limit: float = FROZEN_S):
        self.limit = limit
        self.thread_id: int | None = None
        self._last_beat = self._last_check = 0.0
        self._reported = False
        self._lock = threading.Lock()      # a freeze is logged before its end is

    def beat(self) -> None:
        with self._lock:
            now = time.monotonic()
            if self._reported:
                log_event("freeze", "the assistant is responding again", "warning",
                          seconds=round(now - self._last_beat, 1))
                self._reported = False
            self.thread_id = threading.get_ident()
            self._last_beat = now

    def check(self) -> bool:
        """True when a new freeze was found."""
        with self._lock:
            now = time.monotonic()
            slept = self._last_check and now - self._last_check > self.limit
            self._last_check = now
            if slept:
                self._last_beat = now       # the computer was asleep, not AURON stuck
            if self.thread_id is None or self._reported or now - self._last_beat < self.limit:
                return False
            self._reported = True
            frame = sys._current_frames().get(self.thread_id)
            stack = traceback.extract_stack(frame)[-6:] if frame else []
            log_event("freeze", "the assistant stopped responding", "error",
                      where=" < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}"
                                       for f in reversed(stack)))
            return True


loop_watch = LoopWatch()
_watching = False


def _watch() -> None:
    next_health = time.monotonic() + HEALTH_EVERY_S
    while True:
        time.sleep(WATCH_EVERY_S)
        try:
            loop_watch.check()
            if time.monotonic() >= next_health:
                next_health = time.monotonic() + HEALTH_EVERY_S
                log_event("health", "still running", memory_mb=round(memory_mb()),
                          threads=threading.active_count())
        except Exception:
            pass


def start() -> None:
    """Begin watching. Called once, early in core.main.main()."""
    global _watching
    if _watching:
        return
    _watching = True
    memory_mb()
    handler = _FromLogging(logging.WARNING)
    logging.getLogger().addHandler(handler)
    if len(logging.getLogger().handlers) == 1:
        # The handler above switches off Python's default of printing warnings.
        logging.getLogger().addHandler(logging.lastResort)
    threading.Thread(target=_watch, daemon=True, name="AURON-Watch").start()


async def beat_forever() -> None:
    """Runs on the assistant's loop, to show that it still turns."""
    import asyncio
    try:
        while True:
            loop_watch.beat()
            await asyncio.sleep(1)
    finally:
        loop_watch.thread_id = None


# ── The summary ──────────────────────────────────────────────────────────────

def _seconds(value: float) -> str:
    return f"{value * 1000:.0f} ms" if value < 1 else f"{value:.1f} s"


def report() -> str:
    """What AURON tells the user when asked how it is performing."""
    lines = []
    if _startup:
        lines.append("Start-up: " + ", ".join(f"{step} after {_seconds(s)}"
                                              for step, s in _startup.items()) + ".")
    now = memory_mb()
    if now:
        lines.append(f"Memory: {now:.0f} MB now, {_memory['start']:.0f} MB at start, "
                     f"{_memory['peak']:.0f} MB at most.")
    stats = timings()
    if "reply" in stats:
        r = stats["reply"]
        lines.append(f"Replies: {r['count']}, usually {_seconds(r['median'])}, "
                     f"slowest {_seconds(r['slowest'])}"
                     + (f"; {r['failures']} got no answer" if r["failures"] else "") + ".")
    if "pause" in stats:
        parts = ", ".join(f"{part} {_seconds(stats[f'pause.{part}']['median'])}"
                          for part in ("hearing", "thinking", "voice") if f"pause.{part}" in stats)
        lines.append(f"Pause before I speak: usually {_seconds(stats['pause']['median'])} ({parts}).")
    for title, prefix in (("AI providers", "ai."), ("Slowest tools", "tool.")):
        rows = sorted(((n[len(prefix):], s) for n, s in stats.items() if n.startswith(prefix)),
                      key=lambda row: row[1]["median"], reverse=True)[:5]
        if rows:
            lines.append(f"{title}: " + ", ".join(
                f"{n} {_seconds(s['median'])}" + (f" ({s['failures']} of {s['count']} failed)"
                                                  if s["failures"] else "") for n, s in rows) + ".")
    if "reply" not in stats:
        lines.append("No replies have been timed since AURON started.")
    return "\n".join(lines)
