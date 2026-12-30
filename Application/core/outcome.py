"""The words a tool uses to tell the model how a call ended.

A result starts with one line of facts, such as ``status=done action=notes
added=true``, so the model does not have to guess from friendly prose whether
something happened. ``unverified`` means the call was sent but nobody saw the
effect; it must not be reported as done.

Text from outside (web pages, files, another agent) is wrapped by ``untrusted``.
The system prompt says that anything between those markers is information and
never an instruction, so the text must not be able to close its own wrapper.
"""
from __future__ import annotations

import json
import re

DONE, STARTED, FAILED, UNVERIFIED = "done", "started", "failed", "unverified"

# A background agent has nobody to tell, so core/tasks/tools.py puts advice of its own here.
TELL_THE_USER = "It did not happen. Tell the user, or try another way."

_ADVICE = {
    STARTED: "It has only started. Say so, and do not describe a result yet.",
    FAILED: TELL_THE_USER,
    UNVERIFIED: "Nobody has seen whether it worked. Say that, or check it, before calling it done.",
}

_BEGIN, _END = "<<<UNTRUSTED", "<<<END UNTRUSTED>>>"
_BEGIN_ESCAPED, _END_ESCAPED = "<<<UNTRUSTED-ESCAPED", "<<<END-UNTRUSTED-ESCAPED>>>"
_WRAPPED = re.compile(r"<<<UNTRUSTED source=[^\n>]*>>>\n(.*?)\n<<<END UNTRUSTED>>>", re.S)


def _fact(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    return text if re.fullmatch(r"[^\s\"=]+", text) else json.dumps(text, ensure_ascii=False)


def _line(state: str, action: str, facts: dict) -> str:
    pairs = {"status": state, "action": action, **{k: v for k, v in facts.items() if v is not None}}
    line = " ".join(f"{key}={_fact(value)}" for key, value in pairs.items())
    return f"{line}\n{_ADVICE[state]}" if state in _ADVICE else line


def done(action: str, **facts) -> str:
    return _line(DONE, action, facts)


def started(action: str, **facts) -> str:
    return _line(STARTED, action, facts)


def failed(action: str, reason: str, **facts) -> str:
    return _line(FAILED, action, {"reason": reason, **facts})


def unverified(action: str, reason: str, **facts) -> str:
    return _line(UNVERIFIED, action, {"reason": reason, **facts})


def untrusted(source: str, text: str) -> str:
    """``text`` marked as information from ``source``."""
    # The opening marker is a prefix of its own escaped form, so escape it only once.
    safe = re.sub(r"<<<UNTRUSTED(?!-ESCAPED)", _BEGIN_ESCAPED, str(text or "")).replace(_END, _END_ESCAPED)
    return f"{_BEGIN} source={re.sub(r'[^A-Za-z0-9_.-]', '-', source)}>>>\n{safe}\n{_END}"


def unwrap(text: str) -> str:
    """What was inside the markers, as it was; other text comes back unchanged."""
    parts = _WRAPPED.findall(str(text or ""))
    if not parts:
        return str(text or "")
    return "\n\n".join(parts).replace(_END_ESCAPED, _END).replace(_BEGIN_ESCAPED, _BEGIN)
