"""Smart home control for AURON: voice commands and the Smart Home page both use this."""
from __future__ import annotations

import time
from typing import Any, NamedTuple

from . import phrases
from .changes import Applied, Change, clamp
from .drivers import Driver, LoginField, load_drivers
from .storage import SmartHomeStorage

PAUSE = 0.3   # seconds between repeated changes to one device


class Platform(NamedTuple):
    key: str
    name: str
    available: bool


class SmartHomeService:
    def __init__(self, storage: SmartHomeStorage | None = None, drivers: dict[str, Driver] | None = None):
        self._store = storage or SmartHomeStorage()
        self._drivers = drivers if drivers is not None else load_drivers()
        # Plain look-ups need nothing on top of the store.
        self.list_devices = self._store.list_devices
        self.get_device = self._store.get_device
        self.device_count = self._store.count_devices
        self.recent_activity = self._store.recent_activity

    # -- adding devices ----------------------------------------------------

    def list_platforms(self) -> list[Platform]:
        ready = (Platform(d.key, d.name, not d.simulated) for d in self._drivers.values())
        return sorted(ready, key=lambda p: p.name.lower())

    def _driver(self, key: str) -> Driver:
        if key not in self._drivers:
            raise ValueError(f"AURON has no smart home driver called '{key}'.")
        return self._drivers[key]

    def login_fields(self, provider_key: str) -> tuple[LoginField, ...]:
        return self._driver(provider_key).login

    def preview_discovery(self, provider_key: str, credentials: dict[str, Any]) -> dict[str, Any]:
        """Sign in and look for devices without saving anything."""
        driver = self._driver(provider_key)
        login = driver.clean_login(credentials)
        return {"account_label": driver.account_name(login), "credentials": login, "devices": driver.scan(login)}

    def connect_devices(self, provider_key: str, account_label: str, credentials: dict[str, Any],
                        external_ids: list[str]) -> list[dict[str, Any]]:
        """Save the chosen devices; returns every saved device, or [] if none were found."""
        seen = self.preview_discovery(provider_key, credentials)
        wanted = {str(i) for i in external_ids}
        chosen = [d for d in seen["devices"] if str(d["external_id"]) in wanted]
        if not chosen:
            return []
        account = self._store.save_provider_account(
            provider_key, account_label or seen["account_label"], seen["credentials"])
        self._store.save_devices(account, provider_key, chosen)
        self._store.log_activity(self._driver(provider_key).name, f"Connected {len(chosen)} device(s).")
        return self.list_devices()

    # -- one device --------------------------------------------------------

    def _need(self, device_id: str) -> dict[str, Any]:
        device = self.get_device(device_id)
        if device is None:
            raise ValueError("That device is no longer in your smart home.")
        return device

    def _apply(self, device_id: str, change: Change) -> str:
        device = self._need(device_id)
        if change.kind == "toggle":
            change = Change("power", not device["is_on"])
        elif change.kind == "nudge_brightness":
            now = clamp(device["traits"].get("brightness"), 1, 100, 50)
            change = Change("brightness", clamp(now + change.value, 1, 100, 50))
        account = self._store.get_provider_account(device["provider_account_id"]) or {}
        done: Applied = self._driver(device["provider_key"]).apply(device, account.get("credentials") or {}, change)
        self._store.update_device(device_id, is_on=done.is_on, traits=done.traits)
        self._store.log_activity(device["name"], done.detail)
        return done.detail

    def execute_device_action(self, device_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        detail = self._apply(device_id, Change.from_page(action, payload))
        return {"device": self.get_device(device_id), "detail": detail}

    def restart_device(self, device_id: str) -> None:
        """Ask a device to restart. A device that can't is noted in the activity list."""
        name = self._need(device_id)["name"]
        try:
            self._apply(device_id, Change("restart"))
        except Exception as e:
            self._store.log_activity(name, f"Restart failed: {e}")

    def rename_device(self, device_id: str, new_name: str) -> None:
        old, new = self._need(device_id)["name"], new_name.strip()
        if new and new != old:
            self._store.update_device(device_id, name=new)
            self._store.log_activity(old, f"Renamed to {new}.")

    def forget_device(self, device_id: str) -> None:
        device = self.get_device(device_id)
        if device:
            self._store.forget_device(device_id)
            self._store.log_activity(device["name"], "Device forgotten.")

    # -- the whole home ----------------------------------------------------

    def home_status(self) -> dict[str, Any]:
        count = self.device_count()
        return {"connected": count > 0, "device_count": count}

    def execute_command(self, command: str) -> dict[str, Any]:
        """Carry out a sentence such as "turn off the bedroom fan"."""
        devices = self.list_devices()
        if not devices:
            raise ValueError("Your smart home has no connected devices. Add one on the Smart Home page.")
        changes = phrases.understand(command)
        if not changes:
            raise ValueError("I couldn't tell what to change. Try 'turn off the fan' or 'set the light to 40 percent brightness'.")
        targets = phrases.find_targets(command, devices)
        if not targets:
            raise ValueError("None of your smart home devices match that.")

        reports, failures = [], []
        for device in targets:
            try:
                for step, change in enumerate(changes):
                    if step:
                        time.sleep(PAUSE)
                    detail = self._apply(device["id"], change)
                reports.append(detail if len(changes) == 1 else f"{detail} ({len(changes)} changes made)")
            except Exception as e:   # keep going: one offline lamp must not stop the others
                failures.append(f"{device['name']} failed: {e}")
        if not reports:
            raise RuntimeError(" ".join(failures))
        return {
            "action": changes[0].kind,
            "targets": [d["name"] for d in targets],
            "detail": " ".join(reports + failures),
            "count": len(targets),
        }
