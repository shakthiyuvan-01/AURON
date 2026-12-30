"""Where AURON's files are, and which system it runs on."""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    return Path(__file__).resolve().parents[2]


BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "core" / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"
_OS = platform.system()  # "Windows" | "Darwin" | "Linux"
_OS_LABEL = {"Darwin": "macOS"}.get(_OS, _OS)
# Stylesheet assets (QSS needs a file URL; forward slashes work on Windows too)
_CHEVRON_DOWN = (BASE_DIR / "assets" / "ui" / "chevron-down.svg").as_posix()
