"""What AURON says about the computer and the weather when it starts."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

GIGABYTE = 1024 ** 3


@dataclass
class Fact:
    shown: str              # a line for the screen
    said: str = ""          # a sentence, or nothing when it is only shown


def greeting(hour: int, name: str = "") -> str:
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    return f"Good {part}, {name}." if name else f"Good {part}."


def _processor() -> Fact:
    import psutil
    load = psutil.cpu_percent(interval=0.5)
    return Fact(f"CPU: {load:.0f}%", f"CPU at {load:.0f} percent.")


def _graphics() -> Fact | None:
    from actions.system_monitor import gpu_percent
    load = gpu_percent()
    return None if load is None else Fact(f"GPU: {load:.0f}%", f"GPU at {load:.0f} percent.")


def _battery() -> Fact | None:
    import psutil
    battery = psutil.sensors_battery()
    if battery is None:
        return None
    state = "charging" if battery.power_plugged else "on battery"
    return Fact(f"Battery: {battery.percent:.0f}%, {state}", f"Battery at {battery.percent:.0f} percent, {state}.")


def _storage() -> Fact:
    disk = shutil.disk_usage(Path.home().anchor)
    used = disk.total - disk.free
    return Fact(f"Storage: {used / GIGABYTE:.0f} of {disk.total / GIGABYTE:.0f} GB used")


def _weather() -> Fact | None:
    from actions.weather_report import current_summary
    from core.device_location import get_device_city
    city = get_device_city(default="Kothagudem")
    weather = current_summary(city)
    return Fact(f"{city}: {weather}", f"{city} is {weather}.") if weather else None


_CHECKS = (_processor, _graphics, _battery, _storage, _weather)


def facts() -> list[Fact]:
    """Everything that could be measured. This can take a few seconds."""
    found = []
    for check in _CHECKS:
        try:
            fact = check()
        except Exception as error:
            print(f"[Briefing] {check.__name__.strip('_')}: {error}")
            continue
        if fact:
            found.append(fact)
    return found
