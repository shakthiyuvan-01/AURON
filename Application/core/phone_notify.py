"""core/phone_notify.py: a notification on the user's phone when something they asked for is finished.

It uses the free ntfy app. The phone listens to a private name (ntfy calls it a
topic), and whatever is posted to that name on ntfy.sh appears on the phone.
There is no account, so the name works like a password: it is long, random and
kept with the API keys.

Nothing is sent unless the user asks for it ("... and notify me when it's done").
``split`` takes those words out of the request, and a ``Notice`` follows the
request until its result is known:

  * an ordinary request: core/assistant/chat.py sends the reply;
  * work that goes on after the reply (background tasks, screen tasks, anything
    waiting for CONFIRM) takes the notice over with ``hand_over`` and reports itself.
"""
from __future__ import annotations

import contextvars
import re
import secrets
import threading
import time
from contextlib import contextmanager
from typing import Callable

SERVER = "https://ntfy.sh"
# Behind the QR code: installs ntfy or opens it. The name goes after "#", which is never sent to that site.
PHONE_PAGE = "https://auron.shakthiyuvan01.workers.dev/phone"
ANDROID_APP = "https://play.google.com/store/apps/details?id=io.heckel.ntfy"
IPHONE_APP = "https://apps.apple.com/us/app/ntfy/id1625396347"

NOT_SET_UP = "Phone notifications aren't set up yet. Open Settings, then Notifications, and scan the code."
FOR_THE_MODEL = (
    "The user also asked for a notification on their phone when this is finished. AURON sends it by itself, with "
    "your final reply as its text, so use no tool for it and don't offer it. Do the work now, and begin your "
    "final reply with the result.")

_MIN_NAME = 8
_NAME = re.compile(r"[-_A-Za-z0-9]{1,64}")
_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"      # none that look alike
_TITLE_LIMIT, _TEXT_LIMIT = 80, 400               # ntfy turns anything over 4096 bytes into an attachment
_RETRY_AFTER = (3, 15)


# ── The private name ─────────────────────────────────────────────────────────

def new_topic() -> str:
    return "auron-" + "-".join("".join(secrets.choice(_LETTERS) for _ in range(4)) for _ in range(3))


def clean_topic(text: str) -> str:
    """The name in what the user typed or pasted, which may be its ntfy.sh address. Raises ValueError."""
    name = re.sub(r"^(?:https?|ntfy)://ntfy\.sh/", "", str(text or "").strip()).rstrip("/")
    if not _NAME.fullmatch(name):
        raise ValueError("Use only letters, digits, - and _ in the name, up to 64 of them.")
    if len(name) < _MIN_NAME:
        raise ValueError(f"Use {_MIN_NAME} characters or more, because anyone who guesses the name can read along.")
    return name


def phone_link(topic: str) -> str:
    return f"{PHONE_PAGE}#{topic}"


def topic() -> str:
    from core.settings_store import load_phone_topic
    return load_phone_topic()


# ── Sending ──────────────────────────────────────────────────────────────────

def summary(text: str, limit: int = _TEXT_LIMIT) -> str:
    """The beginning of a reply or report as plain text, cut after a sentence where possible."""
    text = re.sub(r"```.*?(?:```|\Z)", " ", str(text or ""), flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)\s]*\)", r"\1", text)
    text = re.sub(r"^\s*(?:#{1,6}\s+|>\s+|[-*+]\s+)", "", text, flags=re.M)
    text = " ".join(re.sub(r"\*\*|__|`", "", text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    end = max(cut.rfind(mark) for mark in (". ", "! ", "? "))
    return cut[:end + 1] if end > limit // 2 else cut.rsplit(" ", 1)[0] + "…"


def push(title: str, text: str, name: str = "", wait: Callable[[float], None] = time.sleep) -> str:
    """Posts one notification. Returns "" when ntfy accepted it, else what went wrong."""
    import requests
    name = name or topic()
    if not name:
        return NOT_SET_UP
    note = {"topic": name, "title": summary(title, _TITLE_LIMIT) or "AURON", "message": summary(text) or "Finished."}
    problem = ""
    for pause in (*_RETRY_AFTER, None):
        try:
            answer = requests.post(SERVER, json=note, timeout=10)
        except requests.RequestException as error:
            # The error's own text would show the address and settings of the connection.
            problem = f"ntfy.sh could not be reached ({type(error).__name__})."
        else:
            if answer.ok:
                return ""
            if answer.status_code == 429:
                return "ntfy.sh takes no more notifications from this network for now. Try again later."
            problem = f"ntfy.sh refused the notification (HTTP {answer.status_code})."
            if answer.status_code < 500:
                return problem
        if pause is not None:
            wait(pause)
    return problem


def send(title: str, text: str, log: Callable[[str], None] = print) -> None:
    """Posts in the background and says in the activity log how that went."""
    def work() -> None:
        problem = push(title, text)
        log(f"ERR: No notification on your phone. {problem}" if problem else "SYS: Notification sent to your phone.")
    threading.Thread(target=work, daemon=True, name="AURON-PhoneNotice").start()


# ── Following one request ────────────────────────────────────────────────────

class Notice:
    """The user wants to hear on their phone how ``task`` ended."""

    _TITLES = {"replied": "{}", "done": "Done: {}", "failed": "Not finished: {}", "waiting": "AURON needs you: {}"}

    def __init__(self, task: str, log: Callable[[str], None] = print):
        self.task, self._log = task, log
        self.handed_over = False         # something else reports the end

    def tell(self, state: str, text: str) -> None:
        send(self._TITLES[state].format(self.task), text, self._log)


_current: "contextvars.ContextVar[Notice | None]" = contextvars.ContextVar("auron_phone_notice", default=None)


def current() -> Notice | None:
    return _current.get()


@contextmanager
def following(notice: Notice):
    token = _current.set(notice)
    try:
        yield notice
    finally:
        _current.reset(token)


def hand_over() -> Notice | None:
    """For work that outlives the reply: the notice it must report to, or None when nobody asked."""
    notice = _current.get()
    if notice is not None:
        notice.handed_over = True
    return notice


# ── "... and notify me when it's done" ───────────────────────────────────────

_PHONE = r"(?:\s+(?:on|to|in|at|via|through)\s+(?:my\s+|the\s+)?(?:smart\s?phone|phone|mobile|cell\s?phone)(?:\s+phone)?)"
_DONE = (r"(?:when|once|after|as\s+soon\s+as)\s+"
         r"(?:(?:it|that|this|everything|all|you|(?:the|your|this|that)\s+(?:task|work|job))"
         r"(?:'s|'re|'ve|\s+is|\s+are|\s+has|\s+have|\s+gets?|\s+been)*\s+|its\s+|you?re\s+)?"
         r"(?:all\s+|fully\s+)?(?:done|finish(?:ed|es)?|complet(?:ed?|es|ion)|ready|over)"
         r"(?:\s+with\s+(?:it|that|this))?")
_THING = r"(?:an?\s+|the\s+)?(?:push\s+|phone\s+)?notification"
_NOTIFY = rf"(?:notify\s+(?:me|my\s+phone)|(?:send|give|push)\s+(?:me\s+{_THING}|{_THING}\s+to\s+me))"
_SEND = rf"(?:send|give|push)\s+{_THING}"       # only with "to my phone" or "when it's done"
_TELL = r"(?:(?:ping|alert|text|message|tell|inform)\s+me|let\s+me\s+know)"      # only with "on my phone"
_REQUEST = re.compile(
    r"(?P<lead>(?:[\s,;.]*\b(?:and|then|also|please|just)\b)*[\s,;.]*)"
    rf"\b(?:{_NOTIFY}{_PHONE}?(?:\s*,?\s*{_DONE})?{_PHONE}?"
    rf"|{_SEND}(?:{_PHONE}(?:\s*,?\s*{_DONE})?|\s*,?\s*{_DONE}{_PHONE}?)"
    rf"|{_TELL}{_PHONE}(?:\s*,?\s*{_DONE})?"
    rf"|{_TELL}\s+{_DONE}{_PHONE}"
    rf"|{_DONE}\s*,?\s*(?:please\s+)?(?:{_NOTIFY}{_PHONE}?|{_SEND}{_PHONE}?|{_TELL}{_PHONE}))"
    r"(?:\s+please)?(?=\s*(?:[.,;:!?]|$|\band\b|\bthen\b))", re.I)
_REFUSED = re.compile(r"(?:\b(?:don'?t|do\s+not|never|without|no\s+need\s+to|stop|not)\s*)$", re.I)
_FILLER = re.compile(r"\b(?:hey|hi|ok|okay|auron|and|then|also|please|just|can|could|will|would|you|yes|so)\b|[\W_]", re.I)


def split(text: str) -> tuple[bool, str]:
    """(whether a phone notification was asked for, the request without those words).

    "Notify me when Ravi writes" is a different wish and stays as it is.
    """
    text = str(text or "").replace("\u2019", "'")
    found = _REQUEST.search(text)
    if not found or _REFUSED.search(text[:found.start()] + found["lead"]):
        return False, text
    before, after = text[:found.start()].rstrip(), text[found.end():]
    after = re.sub(r"^[\s,;:]*(?:(?:and|then)\b\s*)*", "", after) if not before else after
    rest = (before + after).strip()
    return True, rest if _FILLER.sub("", rest) else ""
