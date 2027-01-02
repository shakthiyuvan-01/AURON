"""
AURON audio device handling — enumeration, name-based resolution, headset
auto-detection and live hot-plug re-routing.

Why this module exists
----------------------
AURON previously persisted audio devices as PortAudio integer *indices*. That is
fragile: Bluetooth headset indices shift on every reconnect, so a saved index
points at the wrong (or a non-existent) device after the headset power-cycles.

This module is the single source of truth for audio device selection. It:

  * enumerates input (mic) and output (speaker/headphone) devices,
  * resolves a *persisted friendly name* (e.g. "Headphones (3.0 BT)") to a
    live index every time it is needed, so reconnects never break routing,
  * detects a headset being plugged in / pulled out,
  * exposes a monitor that the voice loop polls to re-route input + output
    on the fly without restarting AURON,
  * opens a microphone that refuses 16 kHz (common with Bluetooth headsets) at
    the rate it does support and converts the sound itself,
  * after that, on Windows, falls back to Windows Core Audio (WASAPI), for the
    failure documented in core/wasapi_mic.py ("Unanticipated host error"),
  * on macOS, notices when the default microphone changes (AirPods connecting),
    so that the voice loop can move to the new one.

All resolution is defensive: a missing/renamed device silently falls back to
the system default instead of raising.
"""

from __future__ import annotations

import sys
import threading
import time
from contextlib import contextmanager
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

from core import mac_support, permissions


# Device names that are OS meta-devices, never a real headset.
_META_KEYWORDS = ("sound mapper", "primary sound", "primary sound driver")


# PortAudio lists the devices once, when it starts. A headset plugged in later
# does not exist for it until it is restarted, which ends every open stream, so
# code that opens its own stream holds in_use() meanwhile.
_portaudio = threading.Lock()
_users = 0
# macOS: the default microphone when PortAudio last listed the devices. Windows'
# default device follows the user's choice by itself.
_listed_default = mac_support.default_input_device()
DEFAULT_CHANGED = "the default microphone changed"


@contextmanager
def in_use():
    """Keep rescan() away while a stream opened outside core/tts.py is running."""
    global _users
    with _portaudio:
        _users += 1
    try:
        yield
    finally:
        with _portaudio:
            _users -= 1


def rescan() -> bool:
    """Look for audio devices again. Close the microphone first. Returns False,
    changing nothing, while AURON is speaking or something else is recording."""
    from core import tts
    with _portaudio:
        if _users:
            return False
        return tts.with_output_closed(_restart_portaudio)


def _restart_portaudio() -> None:
    global _listed_default
    sd._terminate()
    sd._initialize()
    _listed_default = mac_support.default_input_device()


def _default_changed() -> bool:
    """macOS: the user picked or connected another microphone, and nothing is
    using the sound devices, so rescan() can switch to it now."""
    current = mac_support.default_input_device()
    if current is None or current == _listed_default or _users:
        return False
    from core import tts
    return not tts.is_playing()


def list_devices(kind: str = "all") -> list[dict]:
    """Return input/output/all devices as plain dicts.

    kind: "input" | "output" | "all". Each entry:
        {"index", "name", "hostapi", "samplerate", "channels"}
    channels is max_input_channels for input, max_output_channels for output.
    """
    out: list[dict] = []
    try:
        raw = sd.query_devices()
    except Exception:
        return out
    for i, d in enumerate(raw):
        max_in = int(d.get("max_input_channels", 0) or 0)
        max_out = int(d.get("max_output_channels", 0) or 0)
        if kind == "input" and max_in <= 0:
            continue
        if kind == "output" and max_out <= 0:
            continue
        # Skip OS meta-devices unless caller explicitly enumerates everything.
        name = str(d.get("name", ""))
        if kind != "all" and any(k in name.lower() for k in _META_KEYWORDS):
            continue
        out.append({
            "index": i,
            "name": name,
            "hostapi": int(d.get("hostapi", -1)),
            "samplerate": int(d.get("default_samplerate", 44100) or 44100),
            "channels": max_in if kind == "input" else (max_out if kind == "output" else max(max_in, max_out)),
        })
    return out


def _is_meta(name: str) -> bool:
    return any(k in name.lower() for k in _META_KEYWORDS)


def resolve_device(spec, kind: str) -> Optional[int]:
    """Resolve a persisted device spec to a live PortAudio index.

    spec may be:
      * None / "default" / ""  -> None (system default)
      * int                   -> returned as-is (validated against capability)
      * str (friendly name)   -> first device whose name contains the spec
                                 (case-insensitive), capability-filtered by kind
    Returns None when unresolved so callers can use the system default.
    """
    if spec is None:
        return None
    kind = kind.lower()
    if isinstance(spec, str):
        s = spec.strip().lower()
        if not s or s == "default":
            return None
        try:
            return int(s)
        except ValueError:
            pass
        for d in list_devices(kind):
            if s in d["name"].lower():
                return d["index"]
        return None
    if isinstance(spec, int):
        # Validate the index still exists and is capable.
        for d in list_devices(kind):
            if d["index"] == spec:
                return spec
        return None
    return None


def _looks_like_headset(name: str) -> bool:
    n = name.lower()
    if _is_meta(n):
        return False
    # Prefer real headset endpoints; the WDM-KS "@System32\\...bthhfenum" entries
    # are the Bluetooth Hands-Free profile which we only want as a last resort.
    is_handsfree = "bthhfenum" in n or "hands-free" in n
    if "headset" in n:
        return not is_handsfree
    if "headphone" in n:
        return not is_handsfree
    return False


def pick_headset(kind: str) -> Optional[dict]:
    """Return the best connected headset device for kind ('input'|'output').

    For input this is a headset *microphone*; for output a headset *headphone*.
    Returns None if no headset is currently connected (caller falls back to
    default / laptop mic).
    """
    cands = [d for d in list_devices(kind) if _looks_like_headset(d["name"])]
    if not cands:
        return None
    # Prefer higher sample-rate endpoints (better fidelity) among matches.
    cands.sort(key=lambda d: d["samplerate"], reverse=True)
    return cands[0]


def headset_connected(kind: str) -> bool:
    return pick_headset(kind) is not None


def _device_signature() -> tuple:
    """A stable fingerprint of the current device topology, used to detect
    plug/unplug events cheaply."""
    ins = tuple(d["name"] for d in list_devices("input"))
    outs = tuple(d["name"] for d in list_devices("output"))
    return (ins, outs)


class DeviceMonitor:
    """Background poller that watches for audio device changes.

    on_change(new_inputs, new_outputs)      – fired whenever the device set changes.
    on_headset(kind, plugged, name)         – fired when a headset is plugged in
                                               (plugged=True) or removed (False).

    Started once by the voice loop. Stop with .stop(). Uses a daemon thread so
    it never blocks shutdown.
    """

    def __init__(
        self,
        interval_s: float = 2.0,
        on_change: Optional[Callable[[list, list], None]] = None,
        on_headset: Optional[Callable[[str, bool, Optional[str]], None]] = None,
    ):
        self._interval = interval_s
        self._on_change = on_change
        self._on_headset = on_headset
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sig = _device_signature()
        self._headset_in = headset_connected("input")
        self._headset_out = headset_connected("output")

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._sig = _device_signature()
        self._headset_in = headset_connected("input")
        self._headset_out = headset_connected("output")
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            time.sleep(self._interval)
            if self._stop.is_set():
                break
            try:
                sig = _device_signature()
            except Exception:
                continue
            if sig != self._sig:
                self._sig = sig
                if self._on_change:
                    try:
                        self._on_change(
                            [d["name"] for d in list_devices("input")],
                            [d["name"] for d in list_devices("output")],
                        )
                    except Exception:
                        pass
                # Per-direction headset plug/unplug detection.
                hin = headset_connected("input")
                hout = headset_connected("output")
                if hin != self._headset_in and self._on_headset:
                    self._headset_in = hin
                    name = pick_headset("input")["name"] if hin else None
                    try:
                        self._on_headset("input", hin, name)
                    except Exception:
                        pass
                if hout != self._headset_out and self._on_headset:
                    self._headset_out = hout
                    name = pick_headset("output")["name"] if hout else None
                    try:
                        self._on_headset("output", hout, name)
                    except Exception:
                        pass


# ---------------------------------------------------------------------------
# Microphone capture, with fallbacks for microphones that refuse 16 kHz
# ---------------------------------------------------------------------------

class _RateConverter:
    """int16 frames at a microphone's own rate -> mono int16 blocks at ours.

    Always hands out blocks of exactly ``blocksize`` samples, like the normal
    path does, and keeps its place between calls so that blocks join cleanly.
    """

    _TAPS = 63

    def __init__(self, source_rate: int, target_rate: int, blocksize: int):
        self._step = source_rate / target_rate
        self._blocksize = blocksize
        self._position = 0.0                     # of the next output sample, in input samples
        self._pending = np.zeros(0, np.float32)  # filtered input not used up yet
        self._ready = np.zeros(0, np.int16)
        self._taps = None
        if self._step > 1:                       # remove what the lower rate cannot carry
            n = np.arange(self._TAPS) - (self._TAPS - 1) / 2
            taps = np.sinc(n * 0.9 / self._step) * np.hamming(self._TAPS)
            self._taps = (taps / taps.sum()).astype(np.float32)
            self._history = np.zeros(self._TAPS - 1, np.float32)

    def convert(self, frames: np.ndarray) -> list[bytes]:
        samples = frames.astype(np.float32).reshape(len(frames), -1).mean(axis=1)
        if self._taps is not None and samples.size:
            joined = np.concatenate((self._history, samples))
            self._history = joined[-(self._TAPS - 1):]
            samples = np.convolve(joined, self._taps, mode="valid")
        self._pending = np.concatenate((self._pending, samples))
        last = self._pending.size - 1
        if last > self._position:
            at = np.arange(self._position, last, self._step)
            made = np.interp(at, np.arange(self._pending.size), self._pending)
            self._ready = np.concatenate(
                (self._ready, np.clip(np.rint(made), -32768, 32767).astype(np.int16)))
            following = at[-1] + self._step
            used = min(int(following), last)
            self._pending = self._pending[used:]
            self._position = following - used
        blocks = []
        while self._ready.size >= self._blocksize:
            blocks.append(self._ready[:self._blocksize].tobytes())
            self._ready = self._ready[self._blocksize:]
        return blocks


class MicStream:
    """Streaming mic source that feeds raw int16 frames to a callback.

    Primary path is PortAudio (sd.InputStream, callback mode) — lowest latency.
    If the device refuses that format, it is opened at its own sample rate and
    converted. If PortAudio cannot open it at all (the classic Bluetooth
    Hands-Free "Unanticipated host error"), Windows falls back to Windows Core
    Audio via core.wasapi_mic, running a poller thread that calls the same
    callback with captured frames.

    The callback signature matches sd.InputStream:
        callback(indata_bytes, frames, time_info, status)
    where indata_bytes is a bytes object of int16 mono samples.
    """

    def __init__(
        self,
        callback: Callable,
        samplerate: int = 16000,
        channels: int = 1,
        dtype: str = "int16",
        blocksize: int = 1024,
        device=None,
    ):
        self._callback = callback
        self._samplerate = samplerate
        self._channels = channels
        self._dtype = dtype
        self._blocksize = blocksize
        self._device = device
        self._pa_stream = None
        self._wasapi = None
        self._wasapi_thread: Optional[threading.Thread] = None
        self._wasapi_stop = threading.Event()
        self._using_wasapi = False
        self._last_frame = time.monotonic()
        self._heard_sound = False        # any sample other than digital silence

    def problem(self, limit: float = 4.0) -> str:
        """Why no sound is arriving, or "". PortAudio reports nothing when a
        microphone is unplugged: its callback just stops being called."""
        stream = self._pa_stream
        if stream is not None and not stream.active:
            return "the microphone was disconnected"
        if time.monotonic() - self._last_frame > limit:
            return "the microphone stopped sending sound"
        if self._device is None and _default_changed():
            return DEFAULT_CHANGED
        return ""

    @property
    def only_silence(self) -> bool:
        """True while every sample so far was exactly zero (muted or blocked)."""
        return not self._heard_sound

    def _deliver(self, data: bytes, frames, time_info, status) -> None:
        self._last_frame = time.monotonic()
        if not self._heard_sound:
            self._heard_sound = data.count(0) != len(data)
        try:
            self._callback(data, frames, time_info, status)
        except Exception:
            pass

    @property
    def using_wasapi(self) -> bool:
        return self._using_wasapi

    def start(self) -> None:
        permissions.require(permissions.MICROPHONE)
        self._last_frame = time.monotonic()
        # Try PortAudio first.
        try:
            self._pa_stream = sd.InputStream(
                samplerate=self._samplerate,
                channels=self._channels,
                dtype=self._dtype,
                blocksize=self._blocksize,
                callback=self._pa_callback,
                device=self._device,
            )
            self._pa_stream.start()
            dev = self._device if self._device is not None else "default"
            print(f"[Mic] PortAudio input stream open (device={dev})")
            return
        except Exception as e:
            if self._pa_stream is not None:
                self._pa_stream.close(ignore_errors=True)
            self._pa_stream = None
            print(f"[Mic] PortAudio input failed ({e}); trying the microphone's own sample rate…")
            try:
                self._start_at_own_rate()
                return
            except Exception as e2:
                if sys.platform != "win32":
                    raise RuntimeError(f"Mic capture unavailable: {e}; at its own rate: {e2}")
                print(f"[Mic] That failed too ({e2}); trying WASAPI fallback…")
            try:
                self._start_wasapi()
                return
            except Exception as e3:
                raise RuntimeError(f"Mic capture unavailable: PortAudio={e}; WASAPI={e3}")

    def _start_at_own_rate(self) -> None:
        info = sd.query_devices(self._device, "input")
        rate = int(info["default_samplerate"])
        channels = min(2, int(info["max_input_channels"]))
        converter = _RateConverter(rate, self._samplerate, self._blocksize)

        def on_frames(indata, _frames, time_info, status):
            self._last_frame = time.monotonic()
            for block in converter.convert(indata):
                self._deliver(block, self._blocksize, time_info, status)

        stream = sd.InputStream(samplerate=rate, channels=channels, dtype="int16",
                                callback=on_frames, device=self._device)
        try:
            stream.start()
        except Exception:
            stream.close(ignore_errors=True)
            raise
        self._pa_stream = stream
        print(f"[Mic] PortAudio input stream open at {rate} Hz, converted to {self._samplerate} Hz")

    def _pa_callback(self, indata, frames, time_info, status):
        self._deliver(indata.tobytes(), frames, time_info, status)

    def _start_wasapi(self) -> None:
        from core.wasapi_mic import WasapiMicCapture, WasapiMicError
        # WASAPI always captures from the *default* input endpoint, which is
        # exactly what we want for a Bluetooth headset mic: when the headset is
        # the default recording device, WASAPI opens it where PortAudio cannot.
        try:
            cap = WasapiMicCapture(samplerate=self._samplerate, channels=self._channels)
        except WasapiMicError as e:
            raise RuntimeError(f"WASAPI init failed: {e}")
        self._wasapi = cap
        self._using_wasapi = True
        self._wasapi_stop.clear()
        self._wasapi_thread = threading.Thread(target=self._wasapi_poll, args=(cap,), daemon=True)
        self._wasapi_thread.start()
        print("[Mic] WASAPI input stream open (default endpoint)")

    def _wasapi_poll(self, cap: "object") -> None:
        while not self._wasapi_stop.is_set():
            try:
                chunk = cap.read_chunk(timeout_s=0.2)
            except Exception:
                chunk = b""
            if not chunk:
                continue
            frames = len(chunk) // (self._channels * 2)
            self._deliver(chunk, frames, None, None)

    def stop(self) -> None:
        if self._pa_stream is not None:
            try:
                self._pa_stream.stop()
                self._pa_stream.close()
            except Exception:
                pass
            self._pa_stream = None
        if self._wasapi is not None:
            self._wasapi_stop.set()
            try:
                self._wasapi.stop()
            except Exception:
                pass
            self._wasapi = None
            self._using_wasapi = False
