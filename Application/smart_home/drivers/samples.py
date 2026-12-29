"""Brands AURON lists but does not talk to yet.

Each one offers a single made-up device, so the Smart Home page can be tried
without hardware. Changes are only remembered by AURON: NOTHING REAL IS
SWITCHED. Replace an entry with a real driver when that brand is supported.
"""
from __future__ import annotations

from ..changes import Applied, Change
from .contract import Driver, LoginField


class SampleBrand(Driver):
    simulated = True

    def __init__(self, key, name, login, device_name, room, kind, is_on, **traits):
        self.key, self.name, self.login = key, name, login
        self._device = {
            "external_id": f"{key}_sample", "name": device_name, "manufacturer": name,
            "room": room, "device_type": kind, "image_key": kind, "is_on": is_on, "traits": traits,
        }

    def scan(self, login):
        return [{**self._device, "traits": dict(self._device["traits"])}]

    def apply(self, device, login, change):
        if change.kind == "power":
            return Applied(f"{device['name']} turned {'on' if change.value else 'off'} (sample device).",
                           bool(change.value))
        known = {} if change.value is None else {change.kind: change.value}
        return Applied(f"{device['name']} updated (sample device).", traits=known)


_PASSWORD = LoginField("password", "Password", secret=True)

SAMPLE_BRANDS = (
    SampleBrand("hue", "Philips Hue",
                (LoginField("bridge_ip", "Bridge IP Address"), LoginField("api_key", "API Key / Token", secret=True)),
                "Bedroom Light", "Bedroom", "light", False, brightness=70, color_temp=3000),
    SampleBrand("lg", "LG ThinQ", (LoginField("username", "Email / Username"), _PASSWORD),
                "Living Room TV", "Living Room", "tv", True, volume=18),
    SampleBrand("daikin", "Daikin Smart AC",
                (LoginField("ip", "AC IP Address"), LoginField("username", "Daikin Username"), _PASSWORD),
                "Bedroom AC", "Bedroom", "ac", True, temperature=24, mode="Cool"),
    SampleBrand("tuya", "Tuya / Smart Life",
                (LoginField("access_id", "Access ID / Client ID"),
                 LoginField("secret", "Access Secret / Client Secret", secret=True)),
                "Study Room Plug", "Study Room", "plug", False),
    SampleBrand("nest", "Nest / Google Home",
                (LoginField("project_id", "Project ID"), LoginField("client_secret", "Client Secret", secret=True)),
                "Hall Thermostat", "Hall", "ac", True, temperature=22, mode="Eco"),
    SampleBrand("smartthings", "Samsung SmartThings", (LoginField("token", "Access Token", secret=True),),
                "Balcony Sensor", "Balcony", "sensor", True, battery=88),
)
