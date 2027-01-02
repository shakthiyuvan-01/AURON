"""core/mic_recovery.py — what AURON does when it stops hearing the user.

core/main.py streams the microphone to Gemini and reads the words back. That
can fail in ways that need different answers: an unplugged headset, no
internet, a rejected key, a used-up quota. This module names the problem in
words the user can act on, decides how long to wait before trying again, and
keeps the log to one line per problem instead of one every few seconds.

No audio or Gemini imports here, so all of it can be tested anywhere.
"""
from __future__ import annotations

import sys

_MAC = sys.platform == "darwin"
_SOUND_SETTINGS = "System Settings > Sound > Input" if _MAC else "Windows sound settings"
_MIC_PRIVACY = ("System Settings > Privacy & Security > Microphone" if _MAC
                else "Windows Settings > Privacy > Microphone")

SETTLED_S = 60.0          # a connection that lasted this long was a good one

# kind -> (message for the log, longest wait between tries in seconds)
_PROBLEMS = {
    "key": ("Voice input is off: Gemini did not accept the API key. Check it in Settings. "
            "You can still type.", 60),
    "offline": ("Voice input is off: I can't reach Google. It comes back by itself when the "
                "internet does. You can still type.", 30),
    "quota": ("Voice input is paused: this Gemini key has reached its limit. I'll keep trying. "
              "You can still type.", 60),
    "model": ("Voice input is off: you chose to have speech recognised only on this computer, and "
              "that is not downloaded yet. Open Settings > Audio to download it. You can still type.", 5),
    "mic": ("I can't hear the microphone. Check that it is plugged in, and that it is the default "
            f"input in {_SOUND_SETTINGS}. It comes back by itself.", 15),
    "other": ("Voice input stopped and is reconnecting", 60),
}

SILENT_HINT = ("The microphone is only sending silence. If you are talking, check its mute switch and "
               f"{_MIC_PRIVACY}.")


class MicrophoneLost(RuntimeError):
    """The microphone could not be opened, or stopped delivering sound."""


class MicrophoneChanged(MicrophoneLost):
    """The user switched to another microphone: reopen at once, nothing is wrong."""


class ListenElsewhere(Exception):
    """Nothing is wrong: Gemini takes over from this computer, or the other way round."""


class ConnectionEnded(ConnectionError):
    """Gemini ended the session without an error."""


class HearingNotDownloaded(RuntimeError):
    """Speech should be recognised on this computer, but the model is not here."""


def classify(error: BaseException) -> str:
    """Which entry of _PROBLEMS an error belongs to."""
    if isinstance(error, MicrophoneLost):
        return "mic"
    if isinstance(error, HearingNotDownloaded):
        return "model"
    text = f"{type(error).__name__} {error}".lower()
    if isinstance(error, (KeyError, FileNotFoundError)) or any(s in text for s in (
            "api key", "api_key", "missing key", "permission_denied", "unauthenticated", "401", "403")):
        return "key"
    if any(s in text for s in ("429", "resource_exhausted", "quota")):
        return "quota"
    if isinstance(error, ConnectionEnded):
        return "other"
    if isinstance(error, (OSError, TimeoutError)) or any(s in text for s in (
            "1006", "abnormal closure", "getaddrinfo", "timed out", "keepalive")):
        return "offline"
    return "other"


class Recovery:
    """Remembers how the last tries went."""

    def __init__(self) -> None:
        self._failures = 0
        self._told: str | None = "start"     # the problem the user was last told about

    @property
    def keeps_failing(self) -> bool:
        return self._failures >= 2

    def heard(self) -> bool:
        """Sound is flowing. True when the user should be told so."""
        tell, self._told = self._told is not None, None
        return tell

    def failed(self, error: BaseException, lasted: float) -> tuple[str, float, str]:
        """Returns (kind, seconds to wait, message for the user or "")."""
        kind = classify(error)
        if isinstance(error, MicrophoneChanged):
            self._told = "changed"            # so that heard() says it is connected
            return kind, 0.2, ""
        settled = lasted >= SETTLED_S
        self._failures = 1 if settled else self._failures + 1
        message, longest = _PROBLEMS[kind]
        if settled and kind in ("other", "offline"):
            # Gemini closes every session after a while, and a dropped line often
            # reconnects at once: only worth a message if the next try fails too.
            return kind, 0.5, ""
        wait = float(longest if kind in ("key", "quota") else min(longest, 2 ** self._failures))
        if self._told == kind:
            return kind, wait, ""
        self._told = kind
        return kind, wait, message + (f": {str(error)[:160]}" if kind == "other" else "")
