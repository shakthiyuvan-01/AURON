"""System switches: theme, Wi-Fi, screen lock and sleep, restart and shut down.

Each function does it now and raises OSError with a plain reason if the system
refused. Asking the user first is the caller's job.
"""
from __future__ import annotations

import re
import subprocess
import sys

from core import mac_support

_THEME_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"

# NdisPhysicalMedium 9 is Wi-Fi. Switching an adapter needs administrator rights.
_WINDOWS_WIFI = """
$ErrorActionPreference = 'Stop'
$wifi = @(Get-NetAdapter -Physical | Where-Object NdisPhysicalMedium -eq 9)[0]
if (-not $wifi) { throw 'no Wi-Fi adapter' }
if ($wifi.AdminStatus -eq 'Up') { $wifi | Disable-NetAdapter -Confirm:$false; 'off' }
else { $wifi | Enable-NetAdapter -Confirm:$false; 'on' }
"""


def _run(*command: str, timeout: float = 20) -> str:
    """The command's output. Raises OSError when it is missing, stuck or fails."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise OSError(f"{command[0]} didn't answer") from None
    if done.returncode:
        reason = (done.stderr or done.stdout or "").strip().splitlines()
        raise OSError(reason[0] if reason else f"{command[0]} failed")
    return done.stdout.strip()


def _tell_mac(script: str) -> str:
    answer = mac_support.osascript(script)
    if answer is None:
        raise OSError("macOS didn't allow it. Check Privacy & Security > Automation in System Settings")
    return answer


# -- theme -----------------------------------------------------------------

def is_dark() -> bool:
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME_KEY) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    if sys.platform == "darwin":
        return _tell_mac('tell application "System Events" to get dark mode of appearance preferences') == "true"
    return "dark" in _run("gsettings", "get", "org.gnome.desktop.interface", "color-scheme")


def set_dark(dark: bool) -> None:
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME_KEY, 0, winreg.KEY_SET_VALUE) as key:
            for part in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                winreg.SetValueEx(key, part, 0, winreg.REG_DWORD, int(not dark))
    elif sys.platform == "darwin":
        _tell_mac(f'tell application "System Events" to set dark mode of appearance preferences to {str(dark).lower()}')
    else:
        _run("gsettings", "set", "org.gnome.desktop.interface", "color-scheme",
             "prefer-dark" if dark else "default")


# -- Wi-Fi -----------------------------------------------------------------

def toggle_wifi() -> str:
    """Switch Wi-Fi over. Returns "on" or "off", whichever it is now."""
    if sys.platform == "win32":
        return _run("powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_WIFI)
    if sys.platform == "darwin":
        port = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s+Device: (\S+)",
                         _run("networksetup", "-listallhardwareports"))
        if not port:
            raise OSError("this Mac has no Wi-Fi")
        now = "off" if _run("networksetup", "-getairportpower", port[1]).endswith("On") else "on"
        _run("networksetup", "-setairportpower", port[1], now)
        return now
    now = "off" if _run("nmcli", "radio", "wifi") == "enabled" else "on"
    _run("nmcli", "radio", "wifi", now)
    return now


# -- screen and power ------------------------------------------------------

def screen_off() -> None:
    if sys.platform == "win32":
        import ctypes
        # WM_SYSCOMMAND, SC_MONITORPOWER, 2 = off. Posted, so a stuck window can't hold AURON up.
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
    elif sys.platform == "darwin":
        _run("pmset", "displaysleepnow")
    else:
        _run("xset", "dpms", "force", "off")


def lock() -> None:
    if sys.platform == "win32":
        import ctypes
        if not ctypes.windll.user32.LockWorkStation():
            raise OSError("Windows didn't lock the screen")
    elif sys.platform == "darwin":
        if not mac_support.lock_screen():     # no Accessibility permission yet
            screen_off()
    else:
        _run("loginctl", "lock-session")


def shut_down(restart: bool = False) -> None:
    """On Windows this leaves 10 seconds, in which `shutdown /a` still stops it."""
    if sys.platform == "win32":
        _run("shutdown", "/r" if restart else "/s", "/t", "10")
    elif sys.platform == "darwin":
        _tell_mac(f'tell application "System Events" to {"restart" if restart else "shut down"}')
    else:
        _run("systemctl", "reboot" if restart else "poweroff")
