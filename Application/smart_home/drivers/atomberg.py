"""Atomberg fans, through Atomberg's developer cloud."""
from __future__ import annotations

from typing import Any, Callable, NamedTuple

import requests

from ..changes import Applied, Change, clamp
from .contract import Driver, LoginField

API = "https://api.developer.atomberg-iot.com/v1/"

# Access tokens by (api key, refresh token), so that each click doesn't sign in again.
# Kept in memory only.
_tokens: dict[tuple[str, str], str] = {}


class _Cloud:
    def __init__(self, login: dict[str, str]):
        self._who = (login.get("api_key", ""), login.get("refresh_token", ""))
        if not all(self._who):
            raise ValueError("Atomberg needs an API key and a refresh token. Add the device again.")

    def _send(self, path: str, bearer: str, body: dict | None):
        return requests.request(
            "POST" if body else "GET", API + path, json=body, timeout=20,
            headers={"X-API-Key": self._who[0], "Authorization": f"Bearer {bearer}"})

    @staticmethod
    def _unwrap(reply) -> Any:
        reply.raise_for_status()
        envelope = reply.json()
        if envelope.get("status") != "Success":
            raise RuntimeError(f"Atomberg refused: {envelope.get('message') or 'no reason given'}")
        return envelope.get("message")

    def ask(self, path: str, body: dict | None = None) -> Any:
        for fresh in (False, True):
            if fresh or self._who not in _tokens:
                grant = self._unwrap(self._send("get_access_token", self._who[1], None))
                _tokens[self._who] = grant["access_token"]
            reply = self._send(path, _tokens[self._who], body)
            if reply.status_code != 401:
                break
        return self._unwrap(reply)

    def fans(self) -> list[dict]:
        return (self.ask("get_list_of_devices") or {}).get("devices_list") or []

    def states(self) -> dict[str, dict]:
        rows = (self.ask("get_device_state?device_id=all") or {}).get("device_state") or []
        return {str(row.get("device_id")): row for row in rows}


# Our trait name -> the names the cloud may use for it, best first.
_REPORTED = {
    "speed": ("speed", "last_recorded_speed"),
    "sleep": ("sleep", "sleep_mode"),
    "led": ("led", "light"),
    "brightness": ("brightness", "last_recorded_brightness"),
    "light_mode": ("light_mode", "last_recorded_color"),
    "timer_hours": ("timer_hours",),
    "timer_time_elapsed_mins": ("timer_time_elapsed_mins",),
}


def _read_state(row: dict) -> tuple[bool | None, dict[str, Any]]:
    """(is it on, the traits the cloud reported). A trait it left out stays out."""
    def first(names):
        return next((row[n] for n in names if row.get(n) is not None), None)

    power = first(("power", "is_on"))
    traits = {ours: first(theirs) for ours, theirs in _REPORTED.items()}
    return (None if power is None else bool(power),
            {k: v for k, v in traits.items() if v is not None})


class _Order(NamedTuple):
    wire_name: str
    convert: Callable[[Any], Any]
    says: Callable[[Any], str]


def _on_off(value: Any) -> str:
    return "on" if value else "off"


_ORDERS = {
    "power": _Order("power", bool, lambda v: f"turned {_on_off(v)}"),
    "speed": _Order("speed", lambda v: clamp(v, 1, 6, 1), lambda v: f"speed set to {v}"),
    "brightness": _Order("brightness", lambda v: clamp(v, 1, 100, 50), lambda v: f"brightness set to {v}%"),
    "temperature": _Order("temperature", lambda v: clamp(v, 16, 30, 24), lambda v: f"temperature set to {v} C"),
    "mode": _Order("light_mode", lambda v: str(v or "cool").lower(), lambda v: f"mode set to {v}"),
    "sleep": _Order("sleep", bool, lambda v: f"sleep mode {_on_off(v)}"),
    "timer": _Order("timer", lambda v: clamp(v, 0, 6, 0), lambda v: f"timer set to {v} hour(s)"),
    "led": _Order("led", bool, lambda v: f"LED {_on_off(v)}"),
}


class Atomberg(Driver):
    key = "atomberg"
    name = "Atomberg Home"
    login = (
        LoginField("api_key", "API Key", "Atomberg developer API key", required=True),
        LoginField("refresh_token", "Refresh Token", "Atomberg refresh token", secret=True, required=True),
    )

    def scan(self, login):
        cloud = _Cloud(login)
        fans, states = cloud.fans(), cloud.states()
        found = []
        for fan in fans:
            fan_id = str(fan.get("device_id") or "").strip()
            if not fan_id:
                continue
            is_on, traits = _read_state(states.get(fan_id, {}))
            about = {k: fan[k] for k in ("series", "model", "color") if fan.get(k)}
            found.append({
                "external_id": fan_id,
                "name": fan.get("name") or "Atomberg Fan",
                "manufacturer": "Atomberg",
                "room": fan.get("room") or "Home",
                "device_type": "fan",
                "image_key": "fan",
                "is_on": bool(is_on),
                "traits": {"speed": 1, **about, **traits},
            })
        return found

    def apply(self, device, login, change):
        order = _ORDERS.get(change.kind)
        if order is None:
            raise ValueError(f"{device['name']} can't do '{change.kind}'.")
        cloud, fan_id = _Cloud(login), str(device["external_id"])
        value = order.convert(change.value)
        cloud.ask("send_command", {"device_id": fan_id, "command": {order.wire_name: value}})

        is_on, traits = None, {}
        try:
            is_on, traits = _read_state(cloud.states().get(fan_id, {}))
        except Exception as e:   # the fan already obeyed; only the read-back failed
            print(f"[SmartHome] Couldn't re-read {device['name']}: {e}")
        if is_on is None and change.kind == "power":
            is_on = value
        return Applied(f"{device['name']} {order.says(value)}.", is_on, traits)
