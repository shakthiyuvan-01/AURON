"""The computer's master volume and mute, on Windows, macOS and Linux.

    sound.read()               -> Sound(level=40, muted=False)
    sound.write(level=55)
    sound.write(muted=True)

`read` gives None for whatever the system won't tell. `write` raises when the
sound can't be controlled this way; `core.sound` never presses keys.
"""
from __future__ import annotations

import re
import subprocess
import sys
from typing import NamedTuple

from core import mac_support


class Sound(NamedTuple):
    level: int | None = None      # 0-100
    muted: bool | None = None


# -- Windows ---------------------------------------------------------------

def _speakers():
    """The default speakers' volume control (IAudioEndpointVolume)."""
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    comtypes.CoInitialize()       # tools run on worker threads, which start without COM
    device = AudioUtilities.GetSpeakers()
    if hasattr(device, "EndpointVolume"):
        return device.EndpointVolume                    # pycaw from 2025 on
    interface = device.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
    return interface.QueryInterface(IAudioEndpointVolume)


def _windows_read() -> Sound:
    speakers = _speakers()
    return Sound(round(speakers.GetMasterVolumeLevelScalar() * 100), bool(speakers.GetMute()))


def _windows_write(level, muted):
    speakers = _speakers()
    if level is not None:
        speakers.SetMasterVolumeLevelScalar(level / 100, None)
    if muted is not None:
        speakers.SetMute(int(muted), None)


# -- macOS -----------------------------------------------------------------

def _mac_read() -> Sound:
    answer = mac_support.osascript(
        "set s to get volume settings\nreturn (output volume of s as text) & \" \" & (output muted of s as text)") or ""
    level, _, muted = answer.partition(" ")            # "missing value" for some HDMI screens
    return Sound(int(level) if level.isdigit() else None, {"true": True, "false": False}.get(muted.strip()))


def _mac_write(level, muted):
    wanted = []
    if level is not None:
        wanted.append(f"output volume {level}")
    if muted is not None:
        wanted.append(f"output muted {str(muted).lower()}")
    if mac_support.osascript("set volume " + " ".join(wanted)) is None:
        raise OSError("macOS didn't change the volume")


# -- Linux -----------------------------------------------------------------

def _pactl(*args: str) -> str:
    return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5, check=True).stdout


def _linux_read() -> Sound:
    percent = re.search(r"(\d+)%", _pactl("get-sink-volume", "@DEFAULT_SINK@"))
    return Sound(min(100, int(percent[1])) if percent else None,
                 "yes" in _pactl("get-sink-mute", "@DEFAULT_SINK@").lower())


def _linux_write(level, muted):
    if level is not None:
        _pactl("set-sink-volume", "@DEFAULT_SINK@", f"{level}%")
    if muted is not None:
        _pactl("set-sink-mute", "@DEFAULT_SINK@", str(int(muted)))


_SYSTEMS = {"win32": (_windows_read, _windows_write), "darwin": (_mac_read, _mac_write)}
_LINUX = (_linux_read, _linux_write)


def read() -> Sound:
    try:
        return _SYSTEMS.get(sys.platform, _LINUX)[0]()
    except Exception as e:
        print(f"[Sound] Couldn't read the volume: {e}")
        return Sound()


def write(level: int | None = None, muted: bool | None = None) -> None:
    if level is not None:
        level = max(0, min(100, int(level)))
    if level is not None or muted is not None:
        _SYSTEMS.get(sys.platform, _LINUX)[1](level, muted)
