"""The processor, graphics, battery and disk figures under the HUD, read on a worker thread."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import psutil

UNKNOWN = -1.0            # what the status card draws as "--"
_SECONDS_BETWEEN = 1.5


@dataclass(frozen=True)
class Readings:
    """One set of figures, each in percent."""
    cpu: float = 0.0
    gpu: float = UNKNOWN
    battery: float = UNKNOWN
    disk: float = 0.0


def _or(fallback: float, read) -> float:
    """What ``read`` returns, or ``fallback`` when this computer cannot say."""
    try:
        value = read()
    except Exception:
        return fallback
    return fallback if value is None else float(value)


def _battery() -> float | None:
    battery = psutil.sensors_battery()
    return battery.percent if battery else None


def measure() -> Readings:
    """Read everything once. A graphics driver can be slow, so keep this off the Qt thread."""
    from actions.system_monitor import gpu_percent
    return Readings(
        cpu=_or(0.0, psutil.cpu_percent),
        gpu=_or(UNKNOWN, gpu_percent),
        battery=_or(UNKNOWN, _battery),
        disk=_or(0.0, lambda: psutil.disk_usage(Path.home().anchor).percent),
    )


class Sampler:
    """Measures again and again from the first time someone asks for the figures."""

    def __init__(self, seconds_between: float = _SECONDS_BETWEEN):
        self._seconds_between = seconds_between
        self._latest = Readings()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def latest(self) -> Readings:
        """The newest figures, without waiting for a measurement."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="system-figures", daemon=True)
            self._thread.start()
        return self._latest

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._latest = measure()       # replaced whole, so readers need no lock
            self._stop.wait(self._seconds_between)


sampler = Sampler()
