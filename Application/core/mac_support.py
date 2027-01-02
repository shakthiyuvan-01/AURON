"""
core/mac_support.py — macOS versions of the few things AURON otherwise does
through Windows-only APIs.

Everything here uses what every Mac already has (``open``, ``osascript``,
``say``, launchd, and system frameworks through ctypes), plus AppKit from the
pyobjc packages in requirements.txt. Every function is safe to call on any system: off macOS it does
nothing and returns a falsy value, so callers can try the Mac route first and
carry on with their own fallback.

Some of these need a permission the user grants once in System Settings
→ Privacy & Security:
    * Accessibility      — reading another app's window title, typing, clicking
    * Automation         — telling Music / Spotify / System Events what to do
    * Input Monitoring   — push-to-talk on a key other than a modifier
    * Screen Recording   — screenshots and screen vision
macOS asks for them itself the first time AURON uses each one.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

IS_MAC = sys.platform == "darwin"

APP_NAME = "AURON"
BUNDLE_ID = "com.auron.assistant"


# ── Folders ─────────────────────────────────────────────────────────────────

def data_dir() -> Path:
    """~/Library/Application Support/AURON — where a Mac app keeps its own data."""
    from core.legacy_name import adopt_legacy_dir
    return adopt_legacy_dir(Path.home() / "Library" / "Application Support" / APP_NAME)


# ── Small wrappers ──────────────────────────────────────────────────────────

def osascript(script: str, timeout: float = 8.0) -> str | None:
    """Run AppleScript; return its output, or None when it failed."""
    if not IS_MAC:
        return None
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True,
                           text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _as_string(text: str) -> str:
    """Quote text for an AppleScript string literal."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def startfile(path, operation: str | None = None, *args, **kwargs) -> None:
    """os.startfile for macOS: open a file, folder, app or URL with ``open``."""
    target = os.fspath(path)
    cmd = ["open"]
    if operation in ("edit",):
        cmd.append("-t")
    subprocess.Popen(cmd + [target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install_shims() -> None:
    """Make ``os.startfile`` work on macOS.

    About a dozen of AURON's actions open a finished file (a PDF, a document, a
    website) with ``os.startfile``, which exists only on Windows. On a Mac it
    is filled in with ``open``, which does the same thing.
    """
    if IS_MAC and not hasattr(os, "startfile"):
        os.startfile = startfile  # type: ignore[attr-defined]


# ── Dialogs and notifications ───────────────────────────────────────────────

def message_box(text: str, title: str = APP_NAME) -> bool:
    return osascript(
        f"display alert {_as_string(title)} message {_as_string(text)} as critical",
        timeout=600) is not None


def notify(title: str, message: str) -> bool:
    return osascript(
        f"display notification {_as_string(message)} with title {_as_string(title)}"
    ) is not None


# ── Media keys / music ──────────────────────────────────────────────────────

_PLAYERS = ("Spotify", "Music")


def _running_player() -> str | None:
    for app in _PLAYERS:
        if osascript(f'application {_as_string(app)} is running') == "true":
            return app
    return None


def media_key(key: str, times: int = 1) -> bool:
    """The Mac version of pressing a media key.

    Play/pause, next and previous go to Spotify or Apple Music, whichever is
    running (Music is started when neither is). Volume and mute change the
    system output volume.
    """
    if not IS_MAC:
        return False
    if key in ("volume_up", "volume_down"):
        step = 2 * max(1, times) * (1 if key == "volume_up" else -1)
        return osascript(
            "set v to output volume of (get volume settings)\n"
            f"set volume output volume (v + ({step}))") is not None
    if key == "mute":
        return osascript(
            "set volume output muted (not (output muted of (get volume settings)))"
        ) is not None
    verb = {"play_pause": "playpause", "next": "next track",
            "previous": "previous track", "stop": "pause"}.get(key)
    if not verb:
        return False
    app = _running_player() or "Music"
    ok = True
    for _ in range(max(1, times)):
        ok = osascript(f"tell application {_as_string(app)} to {verb}") is not None and ok
    return ok


def spotify_installed() -> bool:
    return IS_MAC and any(p.exists() for p in (
        Path("/Applications/Spotify.app"), Path.home() / "Applications" / "Spotify.app"))


# ── Wallpaper ───────────────────────────────────────────────────────────────

def set_wallpaper(path) -> bool:
    if not IS_MAC:
        return False
    p = Path(path).resolve()
    return osascript(
        'tell application "System Events" to tell every desktop to set picture to '
        f'POSIX file {_as_string(str(p))}') is not None


# ── Front window ────────────────────────────────────────────────────────────

def frontmost_window() -> tuple[str, str]:
    """(app name, window title) of the window in front, or ("", "").

    The title needs Accessibility permission; without it only the app name
    comes back.
    """
    if not IS_MAC:
        return "", ""
    out = osascript(
        'tell application "System Events"\n'
        '  set p to first application process whose frontmost is true\n'
        '  set n to name of p\n'
        '  set t to ""\n'
        '  try\n'
        '    set t to name of front window of p\n'
        '  end try\n'
        'end tell\n'
        'return n & linefeed & t', timeout=3)
    if not out:
        return "", ""
    app, _, title = out.partition("\n")
    return app.strip(), title.strip()


# ── Key state (push-to-talk, Esc to stop) ───────────────────────────────────

# Windows virtual-key codes AURON uses → macOS key codes (one or more: left/right).
_VK_TO_MAC: dict[int, tuple[int, ...]] = {
    0x11: (59, 62),     # Ctrl (left, right)
    0xA3: (62,),        # Right Ctrl
    0x12: (58, 61),     # Alt / Option
    0x20: (49,),        # Space
    0x14: (57,),        # Caps Lock
    0x1B: (53,),        # Esc
    0x77: (100,),       # F8
    0x78: (101,),       # F9
}

_cg = None


def _coregraphics():
    global _cg
    if _cg is None:
        _cg = False
        try:
            lib = ctypes.cdll.LoadLibrary(
                ctypes.util.find_library("ApplicationServices")
                or "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            lib.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
            lib.CGEventSourceKeyState.restype = ctypes.c_bool
            _cg = lib
        except Exception:
            _cg = False
    return _cg or None


def key_state_reader():
    """A function vk -> bool that says whether that key is held, or None.

    Takes Windows virtual-key codes so callers can keep one key table.
    """
    if not IS_MAC:
        return None
    lib = _coregraphics()
    if lib is None:
        return None

    def is_down(vk: int) -> bool:
        codes = _VK_TO_MAC.get(int(vk), ())
        # 1 = kCGEventSourceStateHIDSystemState: the keyboard, whatever app has focus.
        return any(lib.CGEventSourceKeyState(1, c) for c in codes)

    return is_down


# ── Start at login (LaunchAgent) ────────────────────────────────────────────

def _launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.plist"


def autostart_enabled() -> bool:
    return IS_MAC and _launch_agent_path().exists()


def _launch_command() -> list[str]:
    """How to start AURON again: the .app when packaged, else the venv's python."""
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        for parent in exe.parents:
            if parent.suffix == ".app":
                return ["/usr/bin/open", "-a", str(parent)]
        return [str(exe)]
    launcher = Path(__file__).resolve().parent.parent / "launch_auron.pyw"
    return [str(exe), str(launcher)]


def set_autostart(enabled: bool) -> bool:
    """Turn start-at-login on or off. Returns the new state."""
    if not IS_MAC:
        return False
    path = _launch_agent_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            plistlib.dump({
                "Label": BUNDLE_ID,
                "ProgramArguments": _launch_command(),
                "RunAtLoad": True,
                "ProcessType": "Interactive",
            }, f)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return autostart_enabled()


# ── Speech (last-resort voice) ──────────────────────────────────────────────

def say_command(text: str, speed: float = 1.0) -> list[str] | None:
    """Command line for macOS's built-in ``say`` voice at ``speed`` (1.0 = normal)."""
    if not IS_MAC:
        return None
    wpm = int(max(90, min(500, 185 * float(speed or 1.0))))
    return ["say", "-r", str(wpm), text]


# ── Reminders (one-shot LaunchAgent) ────────────────────────────────────────

def schedule_reminder(when, message: str) -> tuple[bool, str]:
    """Show a notification with a chime at ``when``, even if AURON is closed.

    launchd has no "run once at this date" trigger, so the job fires on the
    month/day/hour/minute and then removes itself. A reminder whose time
    passed while the Mac was asleep fires when it wakes up.
    """
    if not IS_MAC:
        return False, "not macOS"
    import shlex
    label = f"{BUNDLE_ID}.reminder.{when:%Y%m%d%H%M%S}"
    plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    note = (f"display notification {_as_string(message)} with title "
            f"{_as_string('AURON reminder')} sound name \"Glass\"")
    script = (f"/usr/bin/osascript -e {shlex.quote(note)}; "
              f"/bin/rm -f {shlex.quote(str(plist))}; "
              f"/bin/launchctl remove {shlex.quote(label)}")
    plist.parent.mkdir(parents=True, exist_ok=True)
    with open(plist, "wb") as f:
        plistlib.dump({
            "Label": label,
            "ProgramArguments": ["/bin/sh", "-c", script],
            "StartCalendarInterval": {"Month": when.month, "Day": when.day,
                                      "Hour": when.hour, "Minute": when.minute},
        }, f)
    r = subprocess.run(["launchctl", "load", "-w", str(plist)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        plist.unlink(missing_ok=True)
        return False, (r.stderr or r.stdout or "launchctl failed").strip()
    return True, label


# ── Apps: installed, open, quit ─────────────────────────────────────────────

_APP_FOLDERS = ("/Applications", "/System/Applications", "/System/Applications/Utilities",
                "/System/Cryptexes/App/System/Applications")


def open_with(*args: str, timeout: float = 20.0) -> bool:
    """Run ``open`` and say whether it worked (it fails for an unknown app)."""
    if not IS_MAC:
        return False
    try:
        return subprocess.run(["open", *args], capture_output=True, timeout=timeout).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def installed_apps(folders=None) -> list[tuple[str, str]]:
    """[(name, path of the .app)] from the Applications folders, one level deep."""
    if folders is None:
        if not IS_MAC:
            return []
        folders = [*_APP_FOLDERS, Path.home() / "Applications"]
    found: dict[str, tuple[str, str]] = {}
    for folder in map(Path, folders):
        for pattern in ("*.app", "*/*.app"):
            try:
                for app in sorted(folder.glob(pattern)):
                    if ".app/" not in str(app):          # helpers inside another app
                        found.setdefault(app.stem.lower(), (app.stem, str(app)))
            except OSError:
                continue
    finder = Path("/System/Library/CoreServices/Finder.app")
    if finder.exists():
        found.setdefault("finder", ("Finder", str(finder)))
    return list(found.values())


def find_app_path(name: str) -> str | None:
    """Path of an installed app by its exact name, e.g. "Google Chrome"."""
    return next((path for n, path in installed_apps() if n.lower() == name.lower()), None)


def open_apps() -> list[dict]:
    """The apps with a Dock icon: [{"name", "title", "exe_path", "bundle_id", "pid"}].

    ``exe_path`` is the .app itself. Asks NSWorkspace, which needs no permission.
    """
    if not IS_MAC:
        return []
    try:
        from AppKit import NSWorkspace
    except ImportError:
        return []
    apps = []
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        url = app.bundleURL()
        if app.activationPolicy() != 0 or url is None:   # 0: a regular app, shown in the Dock
            continue
        path = str(url.path())
        title = str(app.localizedName() or Path(path).stem)
        apps.append({"name": title.lower(), "title": title, "exe_path": path,
                     "bundle_id": str(app.bundleIdentifier() or ""),
                     "pid": int(app.processIdentifier())})
    return apps


def quit_app(pid: int) -> bool | None:
    """Ask an app to quit, as Command+Q does, so it can offer to save.

    True when it was asked, None when ``pid`` is not an app (a plain program).
    """
    if not IS_MAC:
        return None
    try:
        from AppKit import NSRunningApplication
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
    except ImportError:
        return None
    if app is None or app.bundleURL() is None:
        return None
    return bool(app.terminate())


def safari_tabs() -> list[str]:
    """Addresses of the open Safari tabs. Call only while Safari is running,
    because asking it starts it. macOS asks the user to allow this once."""
    out = osascript('tell application "Safari"\n'
                    '  set found to ""\n'
                    '  repeat with w in windows\n'
                    '    repeat with t in tabs of w\n'
                    '      try\n'
                    '        set found to found & (URL of t) & linefeed\n'
                    '      end try\n'
                    '    end repeat\n'
                    '  end repeat\n'
                    '  return found\n'
                    'end tell', timeout=60)
    return [u for u in (out or "").splitlines() if u.startswith(("http://", "https://"))]


def vscode_cli() -> str | None:
    """VS Code's ``code`` command, which is not on PATH unless the user put it there."""
    app = find_app_path("Visual Studio Code") if IS_MAC else None
    cli = Path(app or "/nowhere") / "Contents" / "Resources" / "app" / "bin" / "code"
    return str(cli) if cli.is_file() else None


def default_browser_id() -> str:
    """Bundle id of the default browser, or "" while the user never chose one."""
    path = (Path.home() / "Library" / "Preferences" / "com.apple.LaunchServices"
            / "com.apple.launchservices.secure.plist")
    try:
        with open(path, "rb") as f:
            handlers = plistlib.load(f).get("LSHandlers", [])
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""
    return next((str(h.get("LSHandlerRoleAll") or "").lower() for h in handlers
                 if h.get("LSHandlerURLScheme") == "https"), "")


# ── Windows, screen and lock ────────────────────────────────────────────────

def tile_front_window(side: str) -> bool:
    """Put the front window on the "left" or "right" half of the main screen.

    Needs Accessibility permission. False when macOS refused or no window is open.
    """
    if not IS_MAC:
        return False
    try:
        from AppKit import NSScreen
    except ImportError:
        return False
    screens = NSScreen.screens()
    if not screens:
        return False
    # visibleFrame leaves out the menu bar and the Dock; its origin is bottom-left.
    full, area = screens[0].frame(), screens[0].visibleFrame()
    half = int(area.size.width // 2)
    x = int(area.origin.x) + (half if side == "right" else 0)
    y = int(full.size.height - area.origin.y - area.size.height)
    height = int(area.size.height)
    return osascript(
        'tell application "System Events" to tell front window of '
        '(first application process whose frontmost is true)\n'
        f'  set position to {{{x}, {y}}}\n'
        f'  set size to {{{half}, {height}}}\n'
        f'  set position to {{{x}, {y}}}\n'
        'end tell') is not None


def lock_screen() -> bool:
    """Lock the Mac (Control+Command+Q)."""
    return osascript('tell application "System Events" to keystroke "q" '
                     'using {control down, command down}') is not None


_display = None


def _display_services():
    global _display
    if _display is None:
        _display = False
        try:
            lib = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
            lib.DisplayServicesGetBrightness.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_float)]
            lib.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
            _display = lib
        except (OSError, AttributeError):
            pass
    return _display or None


def _displays() -> list[int]:
    lib = _coregraphics()
    if lib is None:
        return []
    ids, count = (ctypes.c_uint32 * 16)(), ctypes.c_uint32()
    if lib.CGGetOnlineDisplayList(16, ids, ctypes.byref(count)) != 0:
        return []
    return list(ids[:count.value])


def _dimmable_display() -> tuple[int, int] | None:
    """(display id, brightness 0-100) of the first screen macOS can dim."""
    lib = _display_services() if IS_MAC else None
    if lib is None:
        return None
    for display in _displays():
        level = ctypes.c_float(-1.0)
        if lib.DisplayServicesGetBrightness(display, ctypes.byref(level)) == 0 and level.value >= 0:
            return display, max(0, min(100, round(level.value * 100)))
    return None


def brightness() -> int | None:
    """Brightness 0-100 of the built-in or Apple display, or None without one."""
    found = _dimmable_display()
    return found[1] if found else None


def set_brightness(level: int) -> bool:
    found = _dimmable_display()
    if not found:
        return False
    value = max(0, min(100, int(level))) / 100.0
    return _display_services().DisplayServicesSetBrightness(found[0], value) == 0


# ── Hardware ────────────────────────────────────────────────────────────────

def gpu_percent() -> float | None:
    """How busy the Mac's graphics chip is, from the I/O registry."""
    if not IS_MAC:
        return None
    try:
        out = subprocess.run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"],
                             capture_output=True, text=True, errors="replace", timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    loads = [int(n) for n in re.findall(r'"Device Utilization %"=(\d+)', out)]
    return float(max(loads)) if loads else None


class _AudioAddress(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


_core_audio = None


def default_input_device() -> int | None:
    """Core Audio's id of the default microphone, read fresh each time.

    PortAudio only looks once, when it starts, so it cannot tell that the user
    switched to AirPods. None off macOS or when there is no microphone.
    """
    global _core_audio
    if not IS_MAC:
        return None
    if _core_audio is None:
        try:
            _core_audio = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        except OSError:
            _core_audio = False
    if not _core_audio:
        return None
    address = _AudioAddress(*(int.from_bytes(code, "big") for code in (b"dIn ", b"glob")), 0)
    device, size = ctypes.c_uint32(0), ctypes.c_uint32(4)
    failed = _core_audio.AudioObjectGetPropertyData(
        ctypes.c_uint32(1), ctypes.byref(address), ctypes.c_uint32(0), None,
        ctypes.byref(size), ctypes.byref(device))
    return device.value or None if not failed else None


# ── Trash and reminders ─────────────────────────────────────────────────────

def put_back(original) -> bool:
    """Move a file AURON just deleted from the Trash to where it was.

    Only when a single item there can be the one: the Trash renames a second
    "notes.txt", and putting back the older one would be worse than not trying.
    """
    p = Path(original)
    if not IS_MAC or p.exists():
        return False
    return osascript(
        'tell application "Finder"\n'
        f'  set hits to (every item of trash whose name starts with {_as_string(p.stem)})\n'
        '  if (count of hits) is not 1 then error "not one match"\n'
        f'  move (item 1 of hits) to (POSIX file {_as_string(str(p.parent))} as alias)\n'
        'end tell', timeout=30) is not None and p.exists()


def reminder_times(day) -> list[str]:
    """"HH:MM" of every reminder from schedule_reminder still due on ``day``."""
    prefix = f"{BUNDLE_ID}.reminder.{day:%Y%m%d}"
    folder = Path.home() / "Library" / "LaunchAgents"
    try:
        stamps = [p.name[len(prefix):][:4] for p in folder.glob(prefix + "*.plist")]
    except OSError:
        return []
    return sorted({f"{s[:2]}:{s[2:]}" for s in stamps if len(s) == 4 and s.isdigit()})
