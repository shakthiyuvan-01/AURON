"""Turns a spoken sentence into changes, and works out which devices it means.

Works on whole words, never on substrings, so "deactivate" is not "activate" and
the "switch" in "switch on the light" is not a plug. Pure functions: no devices,
network or database here.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, NamedTuple

from .changes import Change

MAX_REPEATS = 20

_SWITCH_VERBS = {"turn", "switch", "power"}
_DIRECTION = {"on": True, "off": False}
_POWER_WORDS = {"open": True, "start": True, "activate": True, "enable": True,
                "close": False, "stop": False, "deactivate": False, "disable": False}
_FILLERS = _SWITCH_VERBS | {"it", "them", "back", "again", "then"}

_LEVELS = {
    "speed": "speed", "brightness": "brightness", "brighten": "brightness", "brighter": "brightness",
    "dim": "brightness", "dimmer": "brightness", "level": "brightness",
    "temperature": "temperature", "temp": "temperature", "warmth": "temperature",
    "mode": "mode", "effect": "mode",
}
_LIMITS = {"speed": (1, 6), "brightness": (1, 100)}
_NUDGE = {"dim": -20, "dimmer": -20, "brighten": 20, "brighter": 20}
_MODES = ("cool", "warm", "daylight", "eco")

_KIND_WORDS = {
    "fan": {"fan"},
    "light": {"light"}, "bulb": {"light"}, "lamp": {"light"},
    "plug": {"plug", "switch"}, "socket": {"plug", "switch"}, "outlet": {"plug", "switch"},
    "switch": {"plug", "switch"},
    "ac": {"ac"}, "aircon": {"ac"}, "conditioner": {"ac"}, "thermostat": {"ac"},
    "tv": {"tv"}, "television": {"tv"},
}
_EVERYTHING = re.compile(r"\b(everything|all (the |my )?(devices|home)|(whole|entire) (house|home))\b")


def words(text: Any) -> list[str]:
    return re.findall(r"[^\W_]+", str(text or "").lower())


# -- what to do ------------------------------------------------------------

class _Power(NamedTuple):
    on: bool
    at: int            # position of the on/off word
    explicit: bool     # "turn off", "close"... rather than a bare "off"


def _power_mentions(said: list[str]) -> list[_Power]:
    found = []
    for i, word in enumerate(said):
        if word in _POWER_WORDS:
            found.append(_Power(_POWER_WORDS[word], i, True))
        elif word in _DIRECTION:
            found.append(_Power(_DIRECTION[word], i, i > 0 and said[i - 1] in _SWITCH_VERBS))
    return found


def _cycle(said: list[str], mentions: list[_Power]) -> list[bool]:
    """[False, True] for "off and [turn it back] on"; empty when it isn't a cycle."""
    for i, joiner in enumerate(said):
        if joiner not in ("and", "then"):
            continue
        before = [m for m in mentions if m.at < i]
        after = next((m for m in mentions if m.at > i), None)
        if before and after and before[-1].on != after.on \
                and all(w in _FILLERS for w in said[i + 1:after.at]):
            return [before[-1].on, after.on]
    return []


def _pick_power(said: list[str], mentions: list[_Power]) -> _Power | None:
    """"on" is also a preposition ("the lamp on the desk"), so prefer the clearest mention."""
    explicit = [m for m in mentions if m.explicit]
    if explicit:
        return explicit[0]
    at_end = [m for m in mentions if m.at == len(said) - 1]
    return (at_end or mentions or [None])[0]


def _repeats(said: list[str]) -> int:
    if "twice" in said:
        return 2
    for number, unit in zip(said, said[1:]):
        if unit == "times" and number.isdecimal():
            return min(MAX_REPEATS, max(1, int(number)))
    return 1


def _amount(text: str) -> int | None:
    """The number that is a setting: "to 40", "at 3" or "40%" before any other number."""
    for pattern in (r"\b(?:to|at)\s+(\d{1,4})\b", r"\b(\d{1,3})\s*(?:%|percent\b)", r"\b(\d{1,4})\b"):
        match = re.search(pattern, text)
        if match:
            return int(match.group(1))
    return None


def understand(command: str) -> list[Change]:
    """The changes to make to each device, in order. Empty when nothing was understood."""
    said, text = words(command), str(command or "").lower()
    if {"restart", "reboot"} & set(said):
        return [Change("restart")]
    repeats = _repeats(said)
    if "toggle" in said:
        return [Change("toggle")] * repeats

    mentions = _power_mentions(said)
    cycle = _cycle(said, mentions)
    if cycle:
        return [Change("power", on) for on in cycle] * repeats

    power = _pick_power(said, mentions)
    level_word = next((w for w in said if w in _LEVELS), None)
    if power and (power.explicit or not level_word):
        return [Change("power", power.on)]
    if not level_word:
        return []

    kind = _LEVELS[level_word]
    if kind == "mode":
        return [Change("mode", next((m for m in _MODES if m in said), "auto"))]
    value: Any = _amount(text)
    if value is None and kind in _LIMITS:
        low, high = _LIMITS[kind]
        if {"max", "maximum", "highest", "full"} & set(said):
            value = high
        elif {"min", "minimum", "lowest"} & set(said):
            value = low
        elif level_word in _NUDGE:
            return [Change("nudge_brightness", _NUDGE[level_word])]
        else:
            return []      # "set the fan speed" with no speed: ask, don't guess
    return [Change(kind, value)]


# -- which devices ---------------------------------------------------------

def _spans(needle: list[str], hay: list[str]) -> list[range]:
    n = len(needle)
    return [range(i, i + n) for i in range(len(hay) - n + 1) if n and hay[i:i + n] == needle]


def _named(said: list[str], devices: list[dict]) -> tuple[list[dict], set[int]]:
    """Devices called by name, and the word positions their names take up.

    "Desk Lamp" wins over a device called just "Lamp" when both would fit.
    """
    taken: set[int] = set()
    hits: list[dict] = []
    by_name: dict[tuple[str, ...], list[dict]] = {}
    for device in devices:
        by_name.setdefault(tuple(words(device.get("name"))), []).append(device)
    for name in sorted(by_name, key=len, reverse=True):
        free = [s for s in _spans(list(name), said) if not taken & set(s)]
        if free:
            hits += by_name[name]
            taken.update(*free)
    return hits, taken


def _kinds(said: list[str]) -> set[str]:
    kinds: set[str] = set()
    for i, word in enumerate(said):
        if word == "switch" and (i == 0 or said[i + 1:i + 2] in (["on"], ["off"], ["the"], ["it"], ["my"])):
            continue       # the verb, not a wall switch
        singular = word[:-1] if word.endswith("s") else word
        kinds |= _KIND_WORDS.get(word) or _KIND_WORDS.get(singular) or set()
    return kinds


def _in(devices: Iterable[dict], field: str, wanted: set[str]) -> list[dict]:
    return [d for d in devices if str(d.get(field) or "").strip().lower() in wanted]


def find_targets(command: str, devices: list[dict]) -> list[dict]:
    """The devices a command means. Empty when it names something AURON doesn't have."""
    said = words(command)
    if _EVERYTHING.search(" ".join(said)):
        return list(devices)

    named, taken = _named(said, devices)
    left = [w if i not in taken else "" for i, w in enumerate(said)]
    rooms = {str(d.get("room") or "").strip().lower() for d in devices}
    rooms = {r for r in rooms if _spans(words(r), left)}

    if named:
        fits = _in(named, "room", rooms) if rooms else named
        if fits:
            return fits
    kinds = _kinds(said)
    if rooms or kinds:
        pool = _in(devices, "room", rooms) if rooms else devices
        return _in(pool, "device_type", kinds) if kinds else pool

    for field in ("manufacturer", "external_id"):
        matches = [d for d in devices if _spans(words(d.get(field)), said)]
        if matches:
            return matches
    return list(devices) if len(devices) == 1 else []
