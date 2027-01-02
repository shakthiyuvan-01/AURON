"""What AURON cannot do on this computer, for the user, the model and the code."""
from __future__ import annotations

import os
import platform
from dataclasses import dataclass


def input_problem() -> str:
    """Why AURON cannot use the mouse, keyboard and screen here, or ""."""
    if platform.system() != "Linux":
        return ""
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or os.environ.get("WAYLAND_DISPLAY"):
        return "Wayland does not let one program control another. Sign in with an X11 session instead."
    return "" if os.environ.get("DISPLAY") else "There is no graphical desktop in this session."


@dataclass(frozen=True)
class MacNote:
    """One feature that is missing or behaves differently on macOS."""

    feature: str
    available: bool          # False: AURON cannot do it on a Mac at all
    note: str


# The single list of what a Mac cannot do as Windows does. Settings > On this Mac
# shows it, the model is told about it, and README.md repeats it.
MAC_NOTES = (
    MacNote("Hearing other people in a meeting", False,
            "macOS does not let an app record the sound of other apps. Meeting mode still reads the "
            "screen. It can listen too when the free BlackHole sound driver is installed and the "
            "meeting plays through it."),
    MacNote("CPU temperature", False,
            "macOS only shows it to administrators, so the temperature reading stays empty."),
    MacNote("Exact location", False,
            "AURON uses the city from Settings > Profile, or an approximate place from your internet "
            "connection."),
    MacNote("Confirming game installs in Steam", False,
            "AURON opens the install window in Steam. Press Install there yourself."),
    MacNote("Phone calls", True,
            "They go through FaceTime and your iPhone instead of Phone Link. AURON needs the number, "
            "and you press Call to confirm."),
    MacNote("Screen brightness", True,
            "Works on a built-in or Apple display. Other monitors have to be changed with their own "
            "buttons."),
    MacNote("Window titles, typing and clicking", True,
            "Turn AURON on in System Settings > Privacy & Security > Accessibility first."),
)


def mac_notes() -> tuple[MacNote, ...]:
    """The list above on a Mac, nothing on other systems."""
    return MAC_NOTES if platform.system() == "Darwin" else ()


def prompt_block() -> str:
    """The same for the system prompt, or "" when there is nothing to say."""
    notes = mac_notes()
    if not notes:
        return ""
    lines = [f"- {n.feature}: {'works differently' if n.available else 'NOT AVAILABLE'}. {n.note}"
             for n in notes]
    return ("\n\nThis computer is a Mac. Tell the user plainly when they ask for something in this "
            "list, and never claim to have done what is not available:\n" + "\n".join(lines))
