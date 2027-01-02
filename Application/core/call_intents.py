"""Calls by voice: "call Raju", "call Raju on WhatsApp", "video call Amma", "hang up".

The call is placed on the PC, which on Windows means Phone Link (the phone is
paired over Bluetooth) or WhatsApp. It is done with no AI in the loop:

  * Phone Link       -> opens on Calls (Ctrl+1), the number or name goes into
                        its search box, the contact is picked and the Call
                        button, found by name through UI Automation, is pressed;
  * WhatsApp         -> core/whatsapp, which checks whose chat opened before it
                        presses the call button.
  (tel: links are not used: Windows has no handler for them unless the user
  sets one, so they silently do nothing.)

On macOS a phone call goes to FaceTime (a tel: link), which places it through the
user's iPhone and asks them to press Call.

Only when a step in Phone Link cannot find what it needs does it hand the job to the
task agent (core/task_agent) with precise instructions, which looks at the
screen and finishes it.

Numbers come from core/persona/contacts.json (never shipped; see
contacts.example.json) or the "contacts" key of the user profile:
    {"Raju": "+91 98765 43210", "Amma": "+91 ..."}
Names match loosely: "raju", "Raju anna" and "Rajoo" all find "Raju".

Calling needs COMPUTER CONTROL on, like every other click AURON makes.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

from core import permissions
CONTACTS_PATH = Path(__file__).resolve().parent / "persona" / "contacts.json"
PHONE_LINK_APP = r"shell:AppsFolder\Microsoft.YourPhone_8wekyb3d8bbwe!App"

# ── Recognising a call request ─────────────────────────────────────────────

_CALL = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:(?:auron|aaron|aron|arun)\s*[,:;]?\s+)?(?:please\s+|can\s+you\s+|could\s+you\s+)?"
    r"(?:(?P<video>video\s+)?call|phone|ring|dial|make\s+a\s+(?P<video2>video\s+)?call\s+to)\s+"
    r"(?P<who>.+?)"
    r"(?:\s+(?:on|using|via|through|in|with)\s+(?P<app>whats\s*app|phone\s*link|(?:my\s+)?phone|mobile))?"
    r"(?:\s+(?:now|please|for\s+me))*\s*[.!]?\s*$",
    re.IGNORECASE,
)
# "call it a day", "call me later", "what do you call ...", "call the function"
_NOT_A_PERSON = re.compile(
    r"^(?:it|this|that|me|us|him|her|them|back|off|out|up|the\s+(?:function|method|api|police\s+on)|"
    r"a\s+(?:day|function)|an?\s+api)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"^\+?[\d\s\-()]{6,}$")


_WAKE = (r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:(?:auron|aaron|aron|arun)\s*[,:;]?\s+)?"
         r"(?:please\s+|can\s+you\s+|could\s+you\s+)?")
_WHATSAPP_CALL = re.compile(        # "WhatsApp call Raju", "make a WhatsApp video call to Amma"
    _WAKE + r"(?:(?:make|start|place)\s+)?(?:an?\s+)?whats\s*app\s+(?:(?P<video>video)\s+|voice\s+|audio\s+)?call\s+"
    r"(?:to\s+|with\s+)?(?P<who>.+?)(?:\s+(?:now|please))*\s*[.!]?\s*$", re.IGNORECASE)
_START_CALL = re.compile(           # "start a video call with Raju on WhatsApp"
    _WAKE + r"(?:make|start|place)\s+an?\s+(?:(?P<video>video)\s+|voice\s+|audio\s+)?call\s+(?:to|with)\s+(?P<who>.+?)"
    r"(?:\s+(?:on|using|via|through|in)\s+(?P<app>whats\s*app))?(?:\s+(?:now|please))*\s*[.!]?\s*$", re.IGNORECASE)
_VOICE_CALL = re.compile(           # "voice call Raju on WhatsApp"
    _WAKE + r"(?:voice|audio)\s+call\s+(?P<who>.+?)(?:\s+(?:on|using|via|through|in)\s+(?P<app>whats\s*app))?"
    r"(?:\s+(?:now|please))*\s*[.!]?\s*$", re.IGNORECASE)
_HANG_UP = re.compile(
    _WAKE + r"(?:hang\s+up|(?:end|cut|disconnect|finish|hang\s+up)\s+(?:the|this|my)?\s*(?:(?:whats\s*app|phone|video|voice)\s+)?"
    r"call)(?:\s+(?:on\s+whats\s*app|now|please))*\s*[.!]?\s*$", re.IGNORECASE)


def match(text: str) -> dict | None:
    """{"who": ..., "app": "phone"|"whatsapp", "video": bool} for a call request,
    {"action": "hangup"} for "hang up", else None."""
    text = str(text or "").strip()
    if _HANG_UP.match(text):
        return {"action": "hangup"}
    by_whatsapp = _WHATSAPP_CALL.match(text)
    m = by_whatsapp or _VOICE_CALL.match(text) or _START_CALL.match(text) or _CALL.match(text)
    if not m:
        return None
    parts = m.groupdict()
    who = m.group("who").strip().strip("\"'.,")
    who = re.sub(r"^(?:my\s+|to\s+)", "", who, flags=re.IGNORECASE).strip()
    if not who or _NOT_A_PERSON.match(who) or len(who.split()) > 4:
        return None
    if "?" in text:
        return None
    app = "whatsapp" if by_whatsapp else (parts.get("app") or "").lower().replace(" ", "")
    return {
        "who": who,
        "app": "whatsapp" if app == "whatsapp" else "phone",
        "video": bool(parts.get("video") or parts.get("video2")),
    }


# ── Contacts ──────────────────────────────────────────────────────────────

def _contacts() -> dict[str, str]:
    book: dict[str, str] = {}
    try:
        from core import user_profile
        extra = user_profile.load_profile().get("contacts")
        if isinstance(extra, dict):
            book.update({str(k): str(v) for k, v in extra.items() if v})
    except Exception:
        pass
    try:
        data = json.loads(CONTACTS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            book.update({str(k): str(v) for k, v in data.items() if v and not str(k).startswith("_")})
    except Exception:
        pass
    return book


def _clean_number(number: str) -> str:
    number = str(number or "").strip()
    digits = re.sub(r"[^\d]", "", number)
    return ("+" + digits) if number.startswith("+") else digits


def resolve(who: str, book: dict[str, str] | None = None) -> tuple[str, str]:
    """(name to show/search, number or "") for a spoken name or a spoken number."""
    who = str(who or "").strip()
    if _NUMBER.match(who):
        return who, _clean_number(who)
    book = _contacts() if book is None else book
    if not book:
        return who, ""
    folded = {k.lower(): k for k in book}
    key = who.lower()
    if key in folded:
        name = folded[key]
        return name, _clean_number(book[name])
    # "Raju anna" -> "Raju"; "rajoo" -> "Raju"
    for word in key.split():
        if word in folded:
            name = folded[word]
            return name, _clean_number(book[name])
    close = difflib.get_close_matches(key, list(folded), n=1, cutoff=0.75)
    if close:
        name = folded[close[0]]
        return name, _clean_number(book[name])
    return who, ""


# ── Placing the call ──────────────────────────────────────────────────────

class _Steps:
    """The few real-machine operations a call needs; replaceable for tests."""

    def launch_phone_link(self) -> None:
        import subprocess
        from core import screenview
        screenview.forget_slow_windows()
        subprocess.Popen(["explorer.exe", PHONE_LINK_APP])

    def find(self, names: tuple[str, ...], timeout: float, roles: tuple[str, ...] = ()):
        """The first control whose name matches one of `names` (in order), or None."""
        from core import screenview
        deadline = time.monotonic() + timeout
        while True:
            # Phone Link is a WinUI app whose tree can take 2-3 s to read on this PC.
            view = screenview.look(budget_s=3.5)
            for name in names:
                hit = view.first(name, roles=roles) if roles else view.first(name)
                if hit is not None:
                    return hit
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.3)

    def click(self, element) -> bool:
        from core import screenact
        return bool(screenact.click(element))

    def type(self, text: str, element=None) -> bool:
        from core import screenact
        return bool(screenact.type_text(text, target=element, clear_first=True))

    def press(self, keys: str) -> bool:
        from core import screenact
        return bool(screenact.press(keys))

    def focus(self, app: str) -> bool:
        from core import screenact
        return bool(screenact.focus_app(app))


# Button names as Phone Link exposes them to UI Automation.
_CALL_BUTTONS = ("Call", "Dial", "Start call", "Voice call", "Audio call")
_END_BUTTONS = ("End call", "Hang up")
_IN_CALL = ("End call", "Hang up", "End Call", "Mute", "Calling", "Ringing")


def _in_call(steps: _Steps, timeout: float = 6.0) -> bool:
    return steps.find(_IN_CALL, timeout) is not None


_NOT_CONNECTED = ("Just connect your device", "Make and receive calls from your PC", "Connecting",
                  "Unable to connect", "Not connected")


def _phone_link(name: str, number: str, steps: _Steps, log: Callable[[str], None]) -> tuple[bool, str]:
    log(f"CALL: opening Phone Link to call {name}" + (f" ({number})" if number else ""))
    steps.launch_phone_link()
    if steps.find(("Calls", "Phone Link"), 10.0) is None:
        return False, "Phone Link did not open"
    # Calls tab. Its UI Automation Invoke fails on Phone Link, so use its own
    # shortcut (Ctrl+1) and fall back to clicking the tab.
    steps.press("ctrl+1")
    time.sleep(0.6)
    if steps.find(_NOT_CONNECTED, 3.0) is not None:
        raise PhoneNotConnected()
    entry_names = ("Search your contacts", "Search contacts", "Enter a name or number",
                   "Search", "Dial pad", "Phone number")
    search = steps.find(entry_names, 3.0, roles=("edit",))
    if search is None:
        tab = steps.find(("Calls",), 1.0)
        if tab is not None:
            steps.click(tab)
        search = steps.find(entry_names, 3.0, roles=("edit",))
    if search is None:
        if steps.find(_NOT_CONNECTED, 3.0) is not None:
            raise PhoneNotConnected()
        return False, "I could not find Phone Link's dialler"
    steps.type(number or name, search)
    time.sleep(1.2)
    if not number:
        contact = steps.find((name,), 4.0, roles=("listitem", "button", "text"))
        if contact is None:
            return False, f"{name} is not in your phone's contacts"
        steps.click(contact)
    button = steps.find(_CALL_BUTTONS, 4.0, roles=("button",))
    if button is None:
        steps.press("enter")
    elif not steps.click(button):
        return False, "I could not press Call"
    if _in_call(steps, 8.0):
        return True, f"Calling {name} through Phone Link."
    return False, "I pressed Call but no call screen appeared"


class PhoneNotConnected(Exception):
    pass


NOT_CONNECTED_MESSAGE = ("Phone Link is open but your phone isn't connected, so I can't call yet. "
                         "On your phone, turn on Bluetooth and open the Link to Windows app, then "
                         "check Phone Link shows Connected and say the call again.")


def _facetime(name: str, number: str, log: Callable[[str], None]) -> str:
    """macOS: hand the number to FaceTime. It always asks before it dials."""
    from core import mac_support
    if not number:
        return (f"I don't have {name}'s number, and I need one to call from a Mac. "
                "Say 'call' and the number instead.")
    log(f"CALL: asking FaceTime to call {name} ({number})")
    if not mac_support.open_with("tel:" + number):
        return "macOS couldn't open FaceTime for the call."
    return (f"FaceTime is ready to call {name}. Press Call to confirm. It needs your iPhone nearby with "
            "'Calls on Other Devices' turned on.")


def agent_task(name: str, number: str) -> str:
    """Instructions for the task agent when the direct way did not work."""
    who = f"{name} ({number})" if number else name
    return (f"Place a phone call to {who} with Phone Link.\n"
            "1. Launch 'Phone Link'.\n"
            "2. Go to the Calls tab.\n"
            + (f"3. Type {number} in the dial pad, or search contacts for {name}.\n" if number else
               f"3. Search contacts for {name} and select the contact.\n")
            + "4. Click the Call button.\n"
              "5. Done when the call screen (with an End call button) is showing. If Phone Link "
              "says the phone is not connected, ask_user to connect it.")


_last_app = ""                      # where the last call went, for "hang up"


def _hang_up(steps: _Steps | None) -> str:
    from core import mouse_control
    if _last_app == "phone" and (steps is not None or sys.platform == "win32"):
        if not mouse_control.is_enabled():
            return mouse_control.OFF_MESSAGE
        steps = steps or _Steps()
        steps.launch_phone_link()
        button = steps.find(_END_BUTTONS, 4.0, roles=("button",))
        if button is not None and steps.click(button):
            return "I ended the call."
        return "I can't see a call to end in Phone Link."
    from core.whatsapp import calls
    return calls.hang_up()


def handle(command: dict, *, log: Callable[[str], None] = print,
           say: Callable[[str], None] | None = None,
           wait_until_said: Callable[[], None] = lambda: None,
           start_task: Callable[[str], str] | None = None,
           steps: _Steps | None = None, book: dict[str, str] | None = None) -> str:
    """Place or end the call. Returns what AURON should say.

    A WhatsApp call goes on in the background: ``say`` gets what there is to add later.
    """
    global _last_app
    if command.get("action") == "hangup":
        return _hang_up(steps)
    off = permissions.off_message(permissions.MESSAGES)
    if off:
        return off
    app, video = command.get("app", "phone"), bool(command.get("video"))
    if app == "whatsapp" or video:          # Phone Link has no video calls
        from core.whatsapp import calls
        _last_app = "whatsapp"
        return calls.start(command.get("who", ""), calls.VIDEO if video else calls.VOICE,
                           say=say or log, log=log, wait_until_said=wait_until_said)
    from core import mouse_control
    if not mouse_control.is_enabled():
        return mouse_control.OFF_MESSAGE
    on_mac = sys.platform == "darwin" and steps is None
    if steps is None and not on_mac and sys.platform != "win32":
        return "Phone calls work on Windows (Phone Link) and macOS (FaceTime). Say 'on WhatsApp' to call there."
    steps = steps or _Steps()
    name, number = resolve(command.get("who", ""), book)
    _last_app = "phone"
    if on_mac:
        return _facetime(name, number, log)
    try:
        ok, message = _phone_link(name, number, steps, log)
    except PhoneNotConnected:
        return NOT_CONNECTED_MESSAGE
    except Exception as exc:
        ok, message = False, f"the direct way failed ({exc})"
    if ok:
        return message
    log(f"CALL: {message}; handing over to the task agent")
    if start_task is None:
        return f"I couldn't place the call: {message}."
    return start_task(agent_task(name, number))
