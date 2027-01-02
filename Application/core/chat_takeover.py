"""Chat takeover: AURON answers the chat on screen for the user, until they take it back.

"Take over this chat" starts it, and "I'll take it from here" ends it. In between AURON
looks at the window in front every few seconds. When the other person has written
something new, it writes an answer the way the user texts, pastes it into the message
box and presses Enter. core/chat_reader.py does the reading and the writing.

What keeps an answer out of the wrong place:

  * AURON never clicks. The user puts the cursor in the message box.
  * Only the window in front is looked at, and an answer goes only into the window it
    was written for. The first answer ties the takeover to that window and that person.
    While something else is in front, AURON waits and looks at nothing.
  * Every message is checked against those already answered, because some apps don't
    always show what was sent.

It ends when the user says so, pushes the mouse into a screen corner, switches Computer
control off, when the time is up, or when the chat has gone from the window.
"""
from __future__ import annotations

import difflib
import re
import threading
import time
from typing import Callable

from core import chat_reader, confirm, mouse_control, permissions, telemetry

MAX_MINUTES = 120
_BURST_GAP_S = 2.0               # between two messages of one answer
_GONE_AFTER = 4                  # looks in a row without a chat
_LIVE_FAILURES, _REST_FAILURES = 2, 5
_SECOND_LOOKS = 2                # when the chat moved on while the answer was being written
_LONG_ENOUGH = 15                # letters that make a message one of a kind; "ok" can come twice
_PICTURE_SIDE = 1600
_CHANGED_SHADE, _CHANGED_SHARE = 15, 0.002      # a bubble is over 1% of a window, a blinking cursor far less

_CLICK_IN = "Click into the chat's message box and I'll take it from there."


# ── The computer ─────────────────────────────────────────────────────────────

class Desk:
    """What a takeover needs of the computer; replaceable for tests."""

    def front(self) -> dict:
        """The window with the keyboard, with an "id", or {} when that is AURON itself or unknown."""
        from core import screenview
        window = screenview.front_window()
        if not window or screenview.is_own_pid(window["pid"]):
            return {}
        return {**window, "id": window["handle"] or window["pid"]}

    def picture(self, window: dict):
        from core import screenview
        left, top, width, height = window["rect"]
        screen = screenview.virtual_rect()
        right = min(left + width, screen["left"] + screen["width"])
        bottom = min(top + height, screen["top"] + screen["height"])
        left, top = max(left, screen["left"]), max(top, screen["top"])
        if right - left < 50 or bottom - top < 50:
            raise RuntimeError("the chat's window is not on the screen")
        image, _, _ = screenview.capture({"left": left, "top": top, "width": right - left, "height": bottom - top})
        image.thumbnail((_PICTURE_SIDE, _PICTURE_SIDE))
        return image

    def paste(self, text: str):
        from core import screenact
        return screenact.type_text(text, paste=True)

    def enter(self):
        from core import screenact
        return screenact.press("enter")

    def in_corner(self) -> bool:
        return mouse_control.in_failsafe_corner()


def _jpeg(image) -> bytes:
    import io
    out = io.BytesIO()
    image.convert("RGB").save(out, format="JPEG", quality=85)
    return out.getvalue()


def changed(before, now) -> bool:
    """Whether more than a clock or a blinking cursor differs between two pictures."""
    import numpy
    if before is None or before.size != now.size:
        return True
    first, second = (numpy.asarray(image.convert("L"), dtype=numpy.int16) for image in (before, now))
    return float(numpy.mean(numpy.abs(first - second) > _CHANGED_SHADE)) > _CHANGED_SHARE


# ── What was answered ────────────────────────────────────────────────────────

def _plain(text: str) -> str:
    """Letters and digits only; a message without any, such as an emoji, stays as it is."""
    text = " ".join(text.casefold().split())
    return re.sub(r"[\W_]+", "", text) or text


class Answered:
    """The messages that have had their answer."""

    def __init__(self):
        self.pairs: list[tuple[str, str]] = []

    def add(self, incoming: str, sent: list[str]) -> None:
        self.pairs.append((incoming, " / ".join(sent)))

    def has(self, incoming: str) -> bool:
        """The last one again, or an earlier one too long to have been written twice."""
        new, known = _plain(incoming), [_plain(theirs) for theirs, _ in self.pairs]
        return bool(known) and (new == known[-1] or (len(new) >= _LONG_ENOUGH and new in known))


def same_person(first: str, second: str) -> bool:
    """Whether two readings of a chat's name mean the same chat. An unread name settles nothing."""
    first, second = _plain(first), _plain(second)
    return (not first or not second or first in second or second in first
            or difflib.SequenceMatcher(None, first, second).ratio() >= 0.6)


# ── One takeover ─────────────────────────────────────────────────────────────

class Takeover:
    """Watches one chat on a thread of its own and answers it.

    ``log`` writes to the activity log, ``tell`` says something the user must hear, and
    ``show`` puts the finished conversation on AURON's screen.
    """

    def __init__(self, wish: str, minutes: float, engine: str, poll_seconds: float, *,
                 log: Callable[[str], None], tell: Callable[[str], None],
                 show: Callable[[str, str], None] = lambda title, text: None,
                 desk: Desk | None = None, readers: dict | None = None):
        self.minutes, self.poll_seconds = minutes, poll_seconds
        self.answered, self.sent = Answered(), 0
        self._wish, self._log, self._tell, self._show = wish, log, tell, show
        self._desk, self._readers = desk or Desk(), readers or chat_reader.READERS
        self._reader = self._readers[engine](wish)
        self._stop, self._sending = threading.Event(), threading.Lock()
        self._until = time.monotonic() + minutes * 60
        self._reason = ""                # why it ended by itself
        self._window = None              # the id of the chat's window, once something was sent there
        self._chat = ""                  # whom it is with
        self._seen = None                # the last picture that needs nothing more
        self._sighted = None             # the id of the window a chat was last visible in
        self._waiting = ""               # what the user was last told AURON waits for
        self._misses = self._failures = self._second_looks = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="AURON-ChatTakeover")

    def start(self) -> None:
        self._thread.start()

    @property
    def running(self) -> bool:
        return self._thread.is_alive() and not self._stop.is_set()

    def stop(self) -> None:
        """Nothing is sent any more once this returns."""
        self._stop.set()
        with self._sending:
            pass

    # ── ending ───────────────────────────────────────────────────────────────

    def _over(self) -> bool:
        if self._stop.is_set() or self._reason:
            return True
        if self._desk.in_corner():
            mouse_control.set_enabled(False)
            self._reason = "the mouse was pushed into a screen corner"
        elif not mouse_control.is_enabled():
            self._reason = "Computer control was switched off"
        elif permissions.off_message(permissions.SCREEN, permissions.MESSAGES):
            self._reason = "access to the screen or your messages was switched off"
        elif time.monotonic() >= self._until:
            self._reason = f"the {self.minutes:g} minutes are up"
        return bool(self._reason)

    def _pause(self, seconds: float) -> None:
        """Waits, but notices within a moment that it is over."""
        end = time.monotonic() + seconds
        while not self._over() and (left := end - time.monotonic()) > 0:
            self._stop.wait(min(left, 0.2))

    def _run(self) -> None:
        try:
            while not self._over():
                if not self._look():
                    self._pause(self.poll_seconds)
        except Exception as error:
            telemetry.log_failure("chat_takeover", error)
            self._reason = "something went wrong on my side"
        finally:
            self._reader.close()
            _status()
        if self.sent:
            lines = [f"Them: {theirs}\nYou: {ours}" for theirs, ours in self.answered.pairs]
            self._show("Chat takeover", "\n\n".join(lines))
        if not self._stop.is_set():
            self._tell(f"The chat is yours again, because {self._reason}. {sent_summary(self.sent)}")

    # ── looking ──────────────────────────────────────────────────────────────

    def _wait_for_user(self, why: str, aloud: bool = False) -> None:
        if why != self._waiting:
            self._waiting = why
            (self._tell if aloud else lambda text: self._log(f"SYS: Chat takeover: {text}"))(why)

    def _look(self) -> bool:
        """Looks once and answers what is new. True: look again right away."""
        window = self._desk.front()
        if not window:
            self._wait_for_user(_CLICK_IN)
            return False
        if self._window not in (None, window["id"]):
            self._wait_for_user("Another window is in front, so I'm holding my answers. " + _CLICK_IN)
            return False
        if confirm.pending_title():
            return False
        try:
            picture = self._desk.picture(window)
            if not changed(self._seen, picture):
                return False
            reading = self._reader.read(_jpeg(picture), self.answered.pairs[-5:])
        except Exception as error:
            self._failed(error)
            return False
        self._failures = 0
        if self._over():
            return False
        if reading.state == chat_reader.NO_CHAT:
            self._no_chat(window, picture)
            return False
        self._sighted, self._misses = window["id"], 0
        if reading.state == chat_reader.REPLY:
            return self._answer(window, picture, reading)
        self._seen = picture
        if reading.state == chat_reader.ASK_USER:
            self._wait_for_user("They're asking for something only you should answer, so I left that message to you.",
                                aloud=True)
        else:
            self._waiting = ""
        return False

    def _no_chat(self, window: dict, picture) -> None:
        if self._sighted != window["id"]:            # nothing has gone: the user has yet to open the chat
            self._seen = picture
            self._wait_for_user("I can't see a chat in the window in front. Open the conversation and click into its "
                                "message box.")
            return
        self._misses += 1
        if self._misses >= _GONE_AFTER:
            self._reason = "I can't see the conversation any more"

    def _failed(self, error: Exception) -> None:
        telemetry.log_failure("chat_takeover", error, engine=self._reader.name)
        self._failures += 1
        if self._reader.name == "live" and self._failures >= _LIVE_FAILURES:
            self._reader.close()
            self._reader, self._failures = self._readers["rest"](self._wish), 0
            self._log("SYS: Chat takeover: Gemini Live isn't working, so I'm reading the chat the slower way.")
        elif self._failures >= _REST_FAILURES:
            self._reason = "I couldn't read the chat several times in a row"

    # ── answering ────────────────────────────────────────────────────────────

    def _answer(self, window: dict, picture, reading: chat_reader.Reading) -> bool:
        if self.answered.has(reading.incoming):
            self._seen = picture
            return False
        if self._window is not None and not same_person(self._chat, reading.chat):
            self._seen = picture
            self._wait_for_user(f"This is a different chat, so I'm holding my answers. Go back to {self._chat} and "
                                "I'll carry on, or tell me to stop.")
            return False
        if self._second_looks < _SECOND_LOOKS and self._moved_on(window, picture):
            self._second_looks += 1
            return True
        self._second_looks, self._waiting = 0, ""
        sent = []
        for text in reading.messages:
            if sent:
                self._pause(_BURST_GAP_S)
            outcome = self._send(window, text)
            if outcome != "refused":
                sent.append(text)
            if outcome != "sent":
                break
        if sent:
            self._window, self._chat = window["id"], self._chat or reading.chat
            self.answered.add(reading.incoming, sent)
            self._log(f"SYS: Chat takeover: my answer was \"{' / '.join(sent)}\"")
        return False

    def _moved_on(self, window: dict, picture) -> bool:
        """Whether the chat looks different now from when it was read."""
        if self._desk.front().get("id") != window["id"]:
            return False                 # _send finds that too, and holds the answer
        try:
            return changed(picture, self._desk.picture(window))
        except Exception:
            return True

    def _send(self, window: dict, text: str) -> str:
        """Pastes one message and presses Enter, if the chat still has the keyboard.

        "sent", "refused" when nothing was typed, or "typed" when only Enter is missing.
        """
        with self._sending:
            if self._over():
                return "refused"
            if self._desk.front().get("id") != window["id"]:
                self._wait_for_user("Another window came to the front, so I'm holding my answer. " + _CLICK_IN)
                return "refused"
            done = self._desk.paste(text)
            if not done:
                self._log(f"SYS: Chat takeover: I couldn't paste my answer: {done.error}.")
                return "refused"
            if self._desk.front().get("id") == window["id"] and self._desk.enter():
                self.sent += 1
                return "sent"
            # It is in the message box now. Counting it as answered keeps it from being pasted twice.
            self._log("SYS: Chat takeover: my answer is in the message box, but I couldn't send it. Please check it.")
            return "typed"


def sent_summary(count: int) -> str:
    return {0: "I sent nothing.", 1: "I sent one message."}.get(count, f"I sent {count} messages.")


# ── Start, stop, status ──────────────────────────────────────────────────────

_lock = threading.Lock()
_current: Takeover | None = None
_listeners: list[Callable[[bool], None]] = []


def add_listener(callback: Callable[[bool], None]) -> None:
    """callback(running) is called when a takeover starts or ends, on any thread."""
    if callback not in _listeners:
        _listeners.append(callback)


def _status() -> None:
    running = _current is not None and _current.running and not _current._reason
    for callback in list(_listeners):
        try:
            callback(running)
        except Exception as error:
            print(f"[Chat takeover] listener failed: {error}")


def is_running() -> bool:
    return _current is not None and _current.running


def problem() -> str:
    """Why a takeover cannot start now, or ""."""
    from core.platform_support import input_problem
    from core.settings_store import load_providers
    if not mouse_control.is_enabled():
        return mouse_control.OFF_MESSAGE + " Then tell me again to take over the chat."
    off = permissions.off_message(permissions.SCREEN, permissions.MESSAGES)
    if off:
        return off
    if input_problem():
        return f"I can't take over a chat here. {input_problem()}"
    if not load_providers()["gemini_api_key"]:
        return "I need a Gemini key to read the chat. Add one in Settings, under Gemini."
    return ""


def start(wish: str = "", minutes: float | None = None, *, log=print, tell=print, show=lambda title, text: None) -> str:
    """Begins to answer the chat in front. Returns what AURON should say."""
    global _current
    from core.settings_store import load_chat_takeover
    why_not = problem()
    if why_not:
        return why_not
    settings = load_chat_takeover()
    minutes = max(1.0, min(float(minutes or settings["minutes"]), MAX_MINUTES))
    with _lock:
        if is_running():
            return "I'm already answering that chat. Say \"I'll take it from here\" when you want it back."
        _current = Takeover(wish, minutes, settings["engine"], settings["poll_seconds"], log=log, tell=tell, show=show)
        _current.start()
    _status()
    return (f"I've got the chat for {minutes:g} minute{'s' if minutes != 1 else ''}. Leave the cursor in its message box, "
            "and say \"I'll take it from here\" when you want it back.")


def stop() -> str:
    with _lock:
        if not is_running():
            return "I'm not answering any chat at the moment."
        _current.stop()
    _status()
    return f"The chat is yours again. {sent_summary(_current.sent)}"


def status() -> str:
    if not is_running():
        return "I'm not answering any chat at the moment."
    left = max(1, round((_current._until - time.monotonic()) / 60))
    waiting = f" {_current._waiting}" if _current._waiting else ""
    return (f"I'm answering your chat for about {left} more minute{'s' if left != 1 else ''}. "
            f"{sent_summary(_current.sent)}{waiting}")


# ── "Take over this chat" ────────────────────────────────────────────────────

_CHAT = r"(?:(?:this|the|my|that)\s+)?(?:(?:whats\s?app|telegram|instagram|insta|discord|slack|signal|messenger)\s+)?" \
        r"(?:chat|conversation|convo|texts|messages|dms?)"
_WHO = r"(?:him|her|them|(?:this|that)\s+(?:person|guy|girl))"
_ME = r"(?:\s+for\s+me|\s+on\s+my\s+behalf)"
_START = re.compile(
    rf"^(?:please\s+|can\s+you\s+|could\s+you\s+)*(?:take\s+(?:over\s+{_CHAT}|{_CHAT}\s+over){_ME}?"
    rf"|take\s+over\s+(?:replying|answering|texting)(?:\s+(?:to\s+)?{_WHO})?{_ME}?"
    rf"|(?:keep\s+(?:answering|replying(?:\s+to)?|texting)|answer|reply(?:\s+to)?)\s+{_WHO}(?:\s+back)?{_ME}"
    rf"|(?:handle|answer|reply\s+to)\s+(?:this|the|my)\s+(?:chat|conversation|convo){_ME}?"
    r"|start\s+(?:the\s+)?chat\s+takeover)"
    r"(?:\s+for\s+(?:the\s+next\s+)?(?P<n>\d{1,3}|an?|half\s+an)\s+(?P<unit>minutes?|mins?|hours?))?"
    r"(?:(?:\s*,\s*(?:(?:and|but|then)\s+)?|\s+(?:and|but|then)\s+)(?P<wish>(?!please\b).+?))?(?:\s*,?\s*please)?\s*[.!?]*$", re.I | re.S)
_STOP = re.compile(
    rf"^(?:please\s+|you\s+can\s+|ok(?:ay)?\s+)*(?:stop\s+(?:replying|answering|texting)(?:\s+(?:to\s+)?(?:{_WHO}|{_CHAT}))?"
    rf"{_ME}?|(?:stop|end|cancel)\s+(?:the\s+)?(?:chat\s+)?take\s?over"
    rf"|(?:give|hand)\s+(?:me\s+)?(?:back\s+{_CHAT}|{_CHAT}\s+back)|take\s+(?:back\s+{_CHAT}|{_CHAT}\s+back))"
    r"(?:\s+(?:now|please))*\s*[.!]*$", re.I)
# These mean the chat only while AURON has one.
_STOP_WHILE_RUNNING = re.compile(
    r"^(?:ok(?:ay)?\s+|thanks?\s+)*(?:(?:i'?ll|i\s+will|let\s+me)\s+(?:take\s+(?:it|this|over)(?:\s+back)?"
    r"(?:\s+from\s+here|\s+now)*|(?:reply|answer)\s+(?:myself|now))"
    rf"|i(?:'ve|\s+have)?\s+got\s+(?:it|this)\s+from\s+here|take\s+(?:it\s+)?back"
    rf"|(?:give|hand)\s+it\s+back(?:\s+to\s+me)?|stop\s+(?:the\s+)?{_CHAT})\s*[.!]*$", re.I)


def match(text: str, running: bool | None = None) -> dict | None:
    """{"action": "start", "wish", "minutes"} or {"action": "stop"} when the sentence asks for that, else None."""
    text = " ".join(str(text or "").replace("\u2019", "'").split())
    running = is_running() if running is None else running
    if _STOP.match(text) or (running and _STOP_WHILE_RUNNING.match(text)):
        return {"action": "stop"}
    found = _START.match(text)
    if not found:
        return None
    minutes = None
    if found["n"]:
        amount = found["n"].lower()
        amount = 0.5 if amount.startswith("half") else 1 if amount in ("a", "an") else int(amount)
        minutes = amount * (60 if found["unit"].lower().startswith("hour") else 1)
    return {"action": "start", "wish": (found["wish"] or "").strip(), "minutes": minutes}
