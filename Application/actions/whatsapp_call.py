"""WhatsApp voice and video calls, for the AI. The work is in core/whatsapp/."""
from __future__ import annotations

from typing import Callable

from core.whatsapp import calls


def asked_for(contact: str, request: str) -> bool:
    """Did the user themselves, in what they last said, ask to call this contact?"""
    from core.whatsapp import labels
    from core.whatsapp.names import digits, words
    said = words(request)
    if not (any(labels.says(request, kind) for kind in (labels.CALL, labels.VOICE, labels.VIDEO))
            or {"dial", "phone", "ringing", "calling"} & set(said)):
        return False
    if digits(contact):
        return digits(contact) in "".join(c for c in str(request) if c.isdigit())
    want = words(contact)
    return bool(want) and any(said[i:i + len(want)] == want for i in range(len(said)))


def whatsapp_call(parameters: dict | None = None, player=None, speak: Callable[[str], None] | None = None,
                  wait_until_said: Callable[[], None] = lambda: None) -> str:
    a = parameters or {}
    if str(a.get("action") or "call").strip().lower() in ("hangup", "hang_up", "end"):
        return calls.hang_up()
    log = getattr(player, "write_log", None) or print
    return calls.start(a.get("contact") or "", str(a.get("call_type") or "").strip().lower(),
                       say=speak or log, log=log, wait_until_said=wait_until_said)


TOOL = {
    "name": "whatsapp_call",
    "description": (
        "Calls one of the user's contacts on WhatsApp, by voice or video, or ends the WhatsApp call that is on. "
        "Use it to call, ring or video call someone on WhatsApp. send_message only writes a text. "
        "The call starts a few seconds after this returns, so say that you are calling, not that they answered. "
        "If the chat that opens isn't clearly the right person, AURON asks the user on screen by itself."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "contact": {"type": "STRING", "description": "Name as saved in WhatsApp, without 'my', or a phone number "
                                                         "with its country code. Leave out for hangup"},
            "call_type": {"type": "STRING", "enum": ["voice", "video"],
                          "description": "voice (default) unless the user asked for video"},
            "action": {"type": "STRING", "enum": ["call", "hangup"], "description": "call (default) or hangup"},
        },
        "required": [],
    },
    "handler": whatsapp_call,
}
