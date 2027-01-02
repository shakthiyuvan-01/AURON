"""TP-Link Kasa and Tapo devices on the local network, through python-kasa."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

from ..changes import Applied, Change, clamp
from .contract import Driver, LoginField

# python-kasa's device type -> the kind AURON shows
_KINDS = {
    "bulb": "light", "lightstrip": "light", "dimmer": "light",
    "plug": "plug", "strip": "plug", "stripsocket": "plug",
    "wallswitch": "switch", "fan": "fan", "thermostat": "ac",
    "sensor": "sensor", "vacuum": "vacuum",
}


def _finish(coroutine) -> Any:
    """Run a coroutine to its end from any thread.

    Voice commands arrive on AURON's own event loop, where asyncio.run() is
    refused, so the work always gets a thread (and a loop) of its own.
    """
    with ThreadPoolExecutor(1, thread_name_prefix="kasa") as pool:
        return pool.submit(asyncio.run, coroutine).result()


def _account(login: dict[str, str]) -> dict[str, str]:
    """python-kasa wants both the username and password, or neither."""
    account = {k: login.get(k) or "" for k in ("username", "password")}
    return account if all(account.values()) else {}


def _light(device, trait: str):
    """The device's light module, if it can change `trait`."""
    from kasa import Module
    light = device.modules.get(Module.Light)
    return light if light is not None and light.has_feature(trait) else None


def _describe(device) -> dict[str, Any]:
    kind = _KINDS.get(getattr(device.device_type, "value", ""), "device")
    traits = {"host": device.host, "ip": device.host, "mac": device.mac, "model": device.model}
    try:
        traits["rssi"] = device.rssi
    except Exception:
        pass
    for trait in ("brightness", "color_temp"):
        light = _light(device, trait)
        if light is not None:
            traits[trait] = getattr(light, trait)
    return {
        "external_id": device.host,
        "name": device.alias or device.model or "Kasa device",
        "manufacturer": "TP-Link Kasa",
        "room": "Home",
        "device_type": kind,
        "image_key": kind,
        "is_on": bool(device.is_on),
        "traits": {k: v for k, v in traits.items() if v is not None},
    }


@asynccontextmanager
async def _open(host: str, login: dict[str, str]):
    from kasa import Discover
    device = await Discover.discover_single(host, **_account(login))
    if device is None:
        raise RuntimeError(f"No Kasa device answered at {host}.")
    try:
        await device.update()
        yield device
    finally:
        await device.disconnect()


# One coroutine per change. Each returns the end of "<device name> ...".

async def _power(device, value):
    await (device.turn_on() if value else device.turn_off())
    return "turned on" if value else "turned off"


async def _brightness(device, value):
    light = _light(device, "brightness")
    if light is None:
        raise ValueError("This Kasa device has no brightness control.")
    percent = clamp(value, 1, 100, 50)
    await light.set_brightness(percent)
    return f"brightness set to {percent}%"


async def _temperature(device, value):
    light = _light(device, "color_temp")
    if light is None:
        raise ValueError("This Kasa device has no colour temperature control.")
    kelvin = clamp(value, 2500, 6500, 3000)
    await light.set_color_temp(kelvin)
    return f"colour temperature set to {kelvin}K"


async def _mode(device, value):
    from kasa import Module
    effects = device.modules.get(Module.LightEffect)
    if effects is None:
        raise ValueError("This Kasa device has no light effects.")
    wanted = str(value or "").casefold()
    match = next((e for e in effects.effect_list if e.casefold() == wanted), None)
    if match is None:
        raise ValueError(f"Pick one of these effects: {', '.join(effects.effect_list)}.")
    await effects.set_effect(match)
    return f"effect set to {match}"


_CHANGES = {"power": _power, "brightness": _brightness, "temperature": _temperature, "mode": _mode}


class Kasa(Driver):
    key = "kasa"
    name = "TP-Link Kasa"
    login = (
        LoginField("host", "Device IP / Host", "Optional - leave empty to scan the network"),
        LoginField("username", "Username", "Optional cloud username"),
        LoginField("password", "Password", "Optional cloud password", secret=True),
    )

    def account_name(self, login):
        return login.get("host") or "Kasa Home"

    def scan(self, login):
        return _finish(self._scan(login))

    def apply(self, device, login, change):
        return _finish(self._apply(device, login, change))

    async def _scan(self, login):
        from kasa import Discover
        if login.get("host"):
            async with _open(login["host"], login) as device:
                return [_describe(device)]

        async def look(device):
            try:
                await device.update()
                return _describe(device)
            except Exception as e:   # one device that needs a login must not hide the rest
                print(f"[SmartHome] Skipped Kasa device at {device.host}: {e}")
                return None
            finally:
                await device.disconnect()

        nearby = await Discover.discover(**_account(login))
        return [d for d in await asyncio.gather(*map(look, nearby.values())) if d]

    async def _apply(self, device, login, change):
        host = str((device.get("traits") or {}).get("host") or device["external_id"])
        async with _open(host, login) as live:
            if change.kind == "restart":
                await live.reboot()
                return Applied(f"{device['name']} is restarting.")
            act = _CHANGES.get(change.kind)
            if act is None:
                raise ValueError(f"{device['name']} can't do '{change.kind}'.")
            outcome = await act(live, change.value)
            await live.update()
            now = _describe(live)
            return Applied(f"{device['name']} {outcome}.", now["is_on"], now["traits"])
