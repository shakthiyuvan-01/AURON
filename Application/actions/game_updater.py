"""Steam and Epic Games: what is installed, updating, installing, download status.

What is installed is read from the files both launchers keep. Everything else is
asked of the launcher itself through its own links, so the user sees it there.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

_WINDOWS, _MAC = sys.platform == "win32", sys.platform == "darwin"
_TASK = "AURON game updates"
_LABEL = "com.auron.game-updates"
_STEAM_DOWNLOADS = "steam://open/downloads"
_EPIC_LIBRARY = "com.epicgames.launcher://apps"
_STEAM_STORE = "https://store.steampowered.com/api/storesearch/"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_INSTALLED, _UPDATE_NEEDED = 4, 2           # bits of StateFlags in a Steam manifest
_PAIR = re.compile(r'"([^"]+)"\s+"((?:[^"\\]|\\.)*)"')
_NOT_GAMES = {"228980"}                     # Steamworks Common Redistributables

# How the watcher behind "shut down when done" decides that the downloads ended.
_START_LIMIT_S, _QUIET_S, _WATCH_LIMIT_S, _CHECK_EVERY_S = 900, 120, 12 * 3600, 20


@dataclass
class Game:
    name: str
    platform: str                           # "Steam" or "Epic"
    id: str
    size: int = 0
    needs_update: bool = False
    total: int = 0                          # bytes of the running download
    done: int = 0

    @property
    def downloading(self) -> bool:
        return self.total > self.done


# ── What is installed ────────────────────────────────────────────────────────

def _steam_folder() -> Path | None:
    if _WINDOWS:
        import winreg
        for root, key, name in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(root, key) as opened:
                    folder = Path(winreg.QueryValueEx(opened, name)[0])
            except OSError:
                continue
            if folder.is_dir():
                return folder
        return None
    places = ["Library/Application Support/Steam"] if _MAC else [".local/share/Steam", ".steam/steam"]
    return next((p for p in (Path.home() / place for place in places) if p.is_dir()), None)


def _pairs(path: Path) -> list[tuple[str, str]]:
    """The "name" "value" lines of one of Steam's text files."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [(name.lower(), value.replace("\\\\", "\\")) for name, value in _PAIR.findall(text)]


def _number(text) -> int:
    return int(text) if str(text or "").isdigit() else 0


def steam_games() -> list[Game]:
    steam = _steam_folder()
    if steam is None:
        return []
    libraries = {steam.resolve()}
    libraries |= {Path(value).resolve() for name, value in _pairs(steam / "steamapps" / "libraryfolders.vdf")
                  if name == "path"}
    games = {}
    for library in libraries:
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            facts: dict[str, str] = {}
            for name, value in _pairs(manifest):
                facts.setdefault(name, value)
            app, flags = facts.get("appid", ""), _number(facts.get("stateflags"))
            if not app or app in _NOT_GAMES:
                continue
            games[app] = Game(facts.get("name") or f"App {app}", "Steam", app, _number(facts.get("sizeondisk")),
                              bool(flags & _UPDATE_NEEDED) or not flags & _INSTALLED,
                              _number(facts.get("bytestodownload")), _number(facts.get("bytesdownloaded")))
    return sorted(games.values(), key=lambda g: g.name.lower())


def _epic_manifests() -> Path:
    if _MAC:
        return Path.home() / "Library/Application Support/Epic/EpicGamesLauncher/Data/Manifests"
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"


def epic_games() -> list[Game]:
    games = []
    for manifest in _epic_manifests().glob("*.item"):
        try:
            facts = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(facts, dict) and facts.get("DisplayName") and facts.get("AppName"):
            games.append(Game(str(facts["DisplayName"]), "Epic", str(facts["AppName"]),
                              int(facts.get("InstallSize") or 0), bool(facts.get("bIsIncompleteInstall"))))
    return sorted(games, key=lambda g: g.name.lower())


def _games(platform: str) -> list[Game]:
    return (steam_games() if platform != "epic" else []) + (epic_games() if platform != "steam" else [])


def _matching(games: list[Game], name: str) -> list[Game]:
    """Games called ``name``, or else those with it in their name."""
    wanted = re.sub(r"\W+", "", name).lower()
    plain = [(re.sub(r"\W+", "", game.name).lower(), game) for game in games]
    return [g for p, g in plain if p == wanted] or [g for p, g in plain if wanted and wanted in p]


# ── Asking the launchers ─────────────────────────────────────────────────────

def _open(link: str) -> bool:
    """Open a steam:// or com.epicgames.launcher:// link."""
    try:
        if _WINDOWS:
            os.startfile(link)  # type: ignore[attr-defined]
            return True
        if _MAC:
            from core.mac_support import open_with
            return open_with(link)
        return webbrowser.open(link)
    except OSError:
        return False


def _update(args: dict, platform: str) -> str:
    games, name = _games(platform), str(args.get("game_name") or "").strip()
    if not games:
        return "I found no installed Steam or Epic games on this computer."
    if name:
        games = _matching(games, name)
        if not games:
            return f"{name} is not among the installed games."
    said = []
    steam = [g for g in games if g.platform == "Steam"]
    waiting = steam if name else [g for g in steam if g.needs_update]
    if waiting:
        # Checking a game's files makes Steam fetch whatever is out of date.
        opened = [g.name for g in waiting[:10] if _open(f"steam://validate/{g.id}")]
        said.append(f"Steam is checking and updating {', '.join(opened)}." if opened else "Steam didn't open.")
    elif steam:
        said.append("Steam lists no waiting updates." if _open(_STEAM_DOWNLOADS) else "Steam didn't open.")
    if any(g.platform == "Epic" for g in games):
        said.append("I opened the Epic Games library. Epic updates games by itself when automatic updates are on."
                    if _open(_EPIC_LIBRARY) else "The Epic Games launcher didn't open.")
    return " ".join(said)


def _find_on_steam(name: str) -> tuple[str, str] | None:
    """(app id, name) of the store's best match."""
    import requests
    reply = requests.get(_STEAM_STORE, params={"term": name, "cc": "us", "l": "en"}, timeout=15)
    reply.raise_for_status()
    apps = [i for i in reply.json().get("items", []) if i.get("type") == "app"]
    exact = _matching([Game(i["name"], "Steam", str(i["id"])) for i in apps], name)
    if exact:
        return exact[0].id, exact[0].name
    return (str(apps[0]["id"]), apps[0]["name"]) if apps else None


def _install(args: dict, platform: str) -> str:
    app, name = str(args.get("app_id") or "").strip(), str(args.get("game_name") or "").strip()
    if platform == "epic":
        from urllib.parse import quote_plus
        webbrowser.open(f"https://store.epicgames.com/browse?q={quote_plus(name)}&sortBy=relevancy")
        return f"I opened {name or 'the store'} on Epic Games. Choose Get or Install there."
    if app and not app.isdigit():
        return "A Steam app id is a number."
    if not app:
        if not name:
            return "Which game should I install?"
        try:
            found = _find_on_steam(name)
        except Exception as error:
            return f"I couldn't search the Steam store: {error}"
        if found is None:
            return f"The Steam store has no game called {name}."
        app, name = found
    if not _open(f"steam://install/{app}"):
        return "Steam didn't open. Is it installed?"
    return f"Steam is asking where to install {name or 'the game'}. Confirm it there. You need to own the game."


def _list(args: dict, platform: str) -> str:
    games = _games(platform)
    if not games:
        return "I found no installed games."
    lines = [f"{g.name} ({g.platform}{f', {g.size / 1024 ** 3:.1f} GB' if g.size else ''}"
             f"{', update waiting' if g.needs_update else ''})" for g in games]
    return f"{len(games)} installed games:\n" + "\n".join(lines)


def _download_status(args: dict, platform: str) -> str:
    running = [g for g in _games(platform) if g.downloading]
    if running:
        return "\n".join(f"{g.name}: {100 * g.done // g.total}% of {g.total / 1024 ** 3:.1f} GB" for g in running)
    return "No Steam download is under way." + ("" if platform == "steam" else " Epic doesn't share its progress.")


# ── A daily start of the launchers ───────────────────────────────────────────
#
# Both launchers update games by themselves while they are open, so the system's
# own scheduler only has to open them. That also works while AURON is closed.

def _agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{_LABEL}.plist"


def _command(*parts: str) -> subprocess.CompletedProcess:
    return subprocess.run(list(parts), capture_output=True, text=True, errors="replace",
                          timeout=30, creationflags=_NO_WINDOW)


def _hour_minute(args: dict) -> tuple[int, int] | None:
    try:
        hour, minute = (int(default if args.get(key) in (None, "") else args[key])
                        for key, default in (("hour", 3), ("minute", 0)))
    except (TypeError, ValueError):
        return None
    return (hour, minute) if 0 <= hour <= 23 and 0 <= minute <= 59 else None


def _schedule(args: dict, platform: str) -> str:
    at = _hour_minute(args)
    if at is None:
        return "The hour must be 0 to 23 and the minute 0 to 59."
    links = [_STEAM_DOWNLOADS] * (platform != "epic") + [_EPIC_LIBRARY] * (platform != "steam")
    if _WINDOWS:
        run = "cmd /c " + " & ".join(f"start {link}" for link in links)
        done = _command("schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", _TASK, "/TR", run,
                        "/ST", f"{at[0]:02d}:{at[1]:02d}")
    elif _MAC:
        import plistlib
        path = _agent_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        _command("launchctl", "unload", str(path))
        script = "; ".join(f"/usr/bin/open '{link}'" for link in links)
        path.write_bytes(plistlib.dumps({
            "Label": _LABEL, "ProgramArguments": ["/bin/sh", "-c", script],
            "StartCalendarInterval": {"Hour": at[0], "Minute": at[1]}}))
        done = _command("launchctl", "load", "-w", str(path))
    else:
        return "Scheduling game updates works on Windows and macOS only."
    if done.returncode:
        return f"The schedule could not be saved: {(done.stderr or done.stdout).strip()}"
    return (f"Every day at {at[0]:02d}:{at[1]:02d} the game launchers open and update your games. "
            "The computer has to be on, and automatic updates must be on in the launcher.")


def _cancel_schedule(args: dict, platform: str) -> str:
    if _MAC:
        path = _agent_path()
        if not path.exists():
            return "No game updates are scheduled."
        _command("launchctl", "unload", str(path))
        path.unlink()
    elif not _WINDOWS or _command("schtasks", "/Delete", "/F", "/TN", _TASK).returncode:
        return "No game updates are scheduled."
    return "Game updates are no longer scheduled."


def _schedule_status(args: dict, platform: str) -> str:
    if _MAC and _agent_path().exists():
        import plistlib
        at = plistlib.loads(_agent_path().read_bytes())["StartCalendarInterval"]
        return f"Game updates run every day at {at['Hour']:02d}:{at['Minute']:02d}."
    if _WINDOWS:
        found = _command("schtasks", "/Query", "/TN", _TASK, "/XML")
        start = re.search(r"<StartBoundary>[^T<]*T(\d\d:\d\d)", found.stdout or "")
        if not found.returncode:
            return f"Game updates run every day{f' at {start[1]}' if start else ''}."
    return "No game updates are scheduled."


# ── Shutting down when the downloads end ─────────────────────────────────────

def _wait_for_downloads(downloading, sleep=time.sleep, clock=time.monotonic) -> bool:
    """True once a download was seen and then none ran for a while."""
    began, seen, quiet_since = clock(), False, None
    while clock() - began < _WATCH_LIMIT_S:
        now = clock()
        if downloading():
            seen, quiet_since = True, None
        elif seen:
            quiet_since = now if quiet_since is None else quiet_since
            if now - quiet_since >= _QUIET_S:
                return True
        elif now - began > _START_LIMIT_S:
            return False
        sleep(_CHECK_EVERY_S)
    return False


def _shut_down_when_done(speak) -> None:
    def watch() -> None:
        from core.power_and_radio import shut_down
        if not _wait_for_downloads(lambda: any(g.downloading for g in steam_games())):
            if speak:
                speak("I saw no finished game download, so I'm leaving the computer on.")
            return
        if speak:
            speak("The game downloads are done. I'm shutting the computer down now.")
            time.sleep(8)
        shut_down()

    threading.Thread(target=watch, name="auron-game-shutdown", daemon=True).start()


_ACTIONS = {"update": _update, "install": _install, "list": _list, "download_status": _download_status,
            "schedule": _schedule, "cancel_schedule": _cancel_schedule, "schedule_status": _schedule_status}


def game_updater(parameters: dict, player=None, speak=None) -> str:
    args = parameters or {}
    action = str(args.get("action") or "update").strip().lower()
    platform = str(args.get("platform") or "both").strip().lower()
    if action not in _ACTIONS:
        return f"I can do these for games: {', '.join(_ACTIONS)}."
    try:
        result = _ACTIONS[action](args, platform)
    except (OSError, subprocess.SubprocessError) as error:
        return f"That didn't work: {error}"
    # live_tools has asked the user about the shutdown before this runs.
    if action in ("update", "install") and str(args.get("shutdown_when_done", "")).strip().lower() == "true":
        if platform == "epic":
            result += " I can't see Epic's downloads, so I won't shut the computer down."
        else:
            _shut_down_when_done(speak)
            result += " I'll shut the computer down when the Steam downloads end."
    if player and hasattr(player, "write_log"):
        player.write_log(f"[Games] {result.splitlines()[0][:100]}")
    return result


TOOL = {
    "name": "game_updater",
    "description": "THE ONLY tool for ANY Steam or Epic Games request. Use for: installing, downloading, updating games, listing installed games, checking download status, scheduling updates. ALWAYS call directly for any Steam/Epic/game request. NEVER use browser_control or web_search for Steam/Epic.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "update | install | list | download_status | schedule | cancel_schedule | schedule_status (default: update)"},
            "platform": {"type": "STRING", "description": "steam | epic | both (default: both)"},
            "game_name": {"type": "STRING", "description": "Game name (partial match supported)"},
            "app_id": {"type": "STRING", "description": "Steam AppID for install (optional)"},
            "hour": {"type": "INTEGER", "description": "Hour for scheduled update 0-23 (default: 3)"},
            "minute": {"type": "INTEGER", "description": "Minute for scheduled update 0-59 (default: 0)"},
            "shutdown_when_done": {"type": "BOOLEAN", "description": "Shut down PC when download finishes"},
        },
        "required": [],
    },
    "handler": game_updater,
}
