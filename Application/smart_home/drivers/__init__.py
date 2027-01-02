"""Finds the smart home drivers AURON can use.

A driver is one class per brand (see `Driver`). To add a brand without touching
AURON, put a .py file in `smart_home/drivers/plugins/` with a `register()`
function that returns a list of `Driver` classes.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from .contract import Driver, LoginField

PLUGIN_DIR = Path(__file__).resolve().parent / "plugins"

__all__ = ["Driver", "LoginField", "load_drivers"]


def _from_plugins(folder: Path):
    for file in sorted(folder.glob("*.py")):
        try:
            spec = importlib.util.spec_from_file_location(f"auron_home_driver_{file.stem}", file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            found = list(module.register())
        except Exception as e:   # a broken plugin must not take the smart home down
            print(f"[SmartHome] Skipped driver plugin {file.name}: {e}")
            continue
        yield from (d for d in found if isinstance(d, type) and issubclass(d, Driver))


def load_drivers(plugin_dir: Path = PLUGIN_DIR) -> dict[str, Driver]:
    """Every driver by key. A plugin may replace a built-in driver with the same key."""
    from .atomberg import Atomberg
    from .kasa import Kasa
    from .samples import SAMPLE_BRANDS

    drivers: dict[str, Driver] = {}
    for driver_class in (Atomberg, Kasa, *_from_plugins(plugin_dir)):
        drivers[driver_class.key] = driver_class()
    for sample in SAMPLE_BRANDS:
        drivers.setdefault(sample.key, sample)
    return drivers
