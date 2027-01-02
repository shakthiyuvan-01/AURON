"""chat_takeover tool: lets the AI end or describe a chat takeover, and ask to begin one.

"Take over this chat" and "I'll take it from here" are recognised by core/chat_takeover.py
before the AI runs; this covers other ways to say it. In the app, a start that comes from
the AI waits for the user's CONFIRM (core/assistant/live_tools.py).
"""
from __future__ import annotations

from core import chat_takeover as takeover


def chat_takeover(parameters: dict | None = None, player=None, **_) -> str:
    args = parameters or {}
    action = args.get("action") or "status"
    if action == "stop":
        return takeover.stop()
    if action != "start":
        return takeover.status()
    if takeover.is_running():
        return takeover.status()
    return takeover.problem() or "Only the user can begin a chat takeover, by saying \"take over this chat\" to AURON."


TOOL = {
    "name": "chat_takeover",
    "description": (
        "Answers the chat that is open on the user's screen for them, in their own texting style, until they take it "
        "back. Works with any messaging app. Use it when the user wants AURON to carry on a conversation in their "
        "place. For one message with a known text use send_message. After a start, tell the user to confirm on "
        "screen and then click into the chat's message box."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start, stop or status"},
            "instructions": {"type": "STRING", "description": "What the user wants said or avoided, in their words"},
            "minutes": {"type": "NUMBER", "description": "How long, if the user said so"},
        },
        "required": ["action"],
    },
    "handler": chat_takeover,
}
