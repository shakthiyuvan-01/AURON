"""
core/user_paths.py — Resolve where AURON saves user-facing files (Desktop, etc.).

Priority for the Desktop folder:
  1. "desktop_path" in config/api_keys.json  (explicit override — highest priority)
  2. A OneDrive-redirected Desktop if one exists
  3. The classic ~/Desktop
"""
import os
import sys
from pathlib import Path


def get_user_data_dir() -> Path:
    """Returns AURON's per-user data directory.

    %LOCALAPPDATA%\\AURON on Windows, ~/Library/Application Support/AURON on macOS.
    """
    if sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "AURON"
    else:
        app_data = os.getenv('LOCALAPPDATA', os.path.expanduser('~'))
        d = Path(app_data) / 'AURON'
    from core.legacy_name import adopt_legacy_dir
    d = adopt_legacy_dir(d)
    d.mkdir(parents=True, exist_ok=True)
    return d


def app_dir() -> Path:
    """The Application folder, or the folder of the installed app."""
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    return Path(__file__).resolve().parent.parent


def _cfg() -> dict:
    from core.safe_store import read_json
    return read_json(app_dir() / "core" / "config" / "api_keys.json")


def desktop_dir() -> Path:
    # 1) Explicit override from config.
    p = str(_cfg().get("desktop_path", "") or "").strip()
    if p and "REPLACE_WITH" not in p:
        return Path(p)

    # 2) OneDrive-redirected Desktop, if present.
    home = Path.home()
    for cand in (home / "OneDrive" / "Desktop",
                 home / "OneDrive" / "Links" / "Desktop"):
        if cand.exists():
            return cand

    # 3) Classic Desktop.
    return home / "Desktop"
