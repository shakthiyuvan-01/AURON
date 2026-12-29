"""The vocabulary shared by AURON's smart home code.

A `Change` is one thing to do to one device ("speed" -> 3). Everything that asks
for a change (voice, the Smart Home page) produces one, and every driver takes one.
"""
from __future__ import annotations

from typing import Any, NamedTuple

# Changes whose value is on/off. Without a value they mean "on".
_SWITCHES = {"sleep", "led"}


class Change(NamedTuple):
    kind: str            # power, toggle, speed, brightness, temperature, mode, restart...
    value: Any = None    # None lets the driver pick a sensible value

    @classmethod
    def from_page(cls, kind: str, payload: dict[str, Any] | None) -> "Change":
        """Read the {"is_on": True} / {"volume": 30} style used by the Smart Home page."""
        payload = payload or {}
        if kind == "power":
            return cls(kind, bool(payload.get("is_on")))
        if kind in _SWITCHES:
            return cls(kind, bool(payload.get("enabled", True)))
        return cls(kind, payload.get(kind))


class Applied(NamedTuple):
    """What a device looks like after a change."""
    detail: str
    is_on: bool | None = None      # None: unchanged
    traits: dict[str, Any] = {}    # only the traits that are known now


def clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = default
    return min(high, max(low, number))
