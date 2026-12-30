"""Opens a conversation in WhatsApp and presses its call button.

The order of the steps is the same everywhere and lives here. How to read a window,
press a control and fill in the search box is what each system's file adds.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from core.whatsapp import labels, screen
from core.whatsapp.names import DIFFERENT, EXACT, PARTIAL, begins_with, compare
from core.whatsapp.screen import Chat, Control

_PAUSE = 0.3
RING_WAIT = 6.0                             # how long a call may take to show its window


class WhatsAppError(RuntimeError):
    """Why it did not work, as a sentence for the user."""


@dataclass(frozen=True)
class Opened:
    """The conversation on screen after asking for someone."""

    title: str
    fit: str                                # names.EXACT, PARTIAL or DIFFERENT
    others: tuple[str, ...] = ()            # more contacts that fit just as well

    @property
    def certain(self) -> bool:
        return self.fit == EXACT


class Driver:
    label = ""
    key = ""

    def __init__(self, settings: dict, log: Callable[[str], None] = lambda text: None):
        self.settings, self.log = settings, log

    # ── What each system adds ────────────────────────────────────────────

    @classmethod
    def problem(cls, settings: dict) -> str:
        """Why this way cannot be used on this computer, or ""."""
        raise NotImplementedError

    def allowed(self) -> str:
        """Why AURON may not act right now, or ""."""
        return ""

    def running(self) -> bool:
        """Is WhatsApp open this way already?"""
        raise NotImplementedError

    def show(self) -> None:
        """Bring WhatsApp to the front, starting it when needed, until its search box can be seen.
        Raises WhatsAppError."""
        raise NotImplementedError

    def read(self) -> list[Control]:
        raise NotImplementedError

    def press(self, control: Control) -> bool:
        """Press the control itself, never a place on the screen."""
        raise NotImplementedError

    def search(self, box: Control, text: str) -> None:
        """Replace what is in the search box. Raises WhatsAppError unless the box has the keyboard."""
        raise NotImplementedError

    def open_first_result(self, box: Control) -> None:
        """Press Enter in the search box. Raises WhatsAppError unless the box has the keyboard."""
        raise NotImplementedError

    def open_number(self, number: str) -> None:
        """Open the conversation with a phone number (digits with the country code)."""
        raise NotImplementedError

    def close(self) -> None:
        """Let go of what the driver holds. WhatsApp itself stays open."""

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ── The steps ────────────────────────────────────────────────────────

    def _check(self) -> None:
        reason = self.allowed()
        if reason:
            raise WhatsAppError(reason)

    def _until(self, seconds: float, look: Callable[[list[Control]], object]):
        """What ``look`` finds in the window within that time, or None."""
        deadline = time.monotonic() + seconds
        while True:
            found = look(self.read())
            if found or time.monotonic() >= deadline:
                return found or None
            time.sleep(_PAUSE)

    def current(self) -> Chat | None:
        return screen.conversation(self.read())

    def open(self, asked: str, number: str = "", *, sure: bool = True) -> Opened:
        """Bring up the conversation with ``asked``, and report whose it really is.

        ``sure``: the number is known to be theirs, so a chat that shows it is the right one.
        """
        self._check()
        self.show()
        controls = self.read()
        if screen.end_button(controls):
            raise WhatsAppError("a WhatsApp call is already going on")
        chat = screen.conversation(controls)
        if chat and compare(asked, chat.title) == EXACT:
            return Opened(chat.title, EXACT)        # already there
        before = chat.title if chat else ""
        found = self._open_number(asked, number, before, sure) if number else self._search(asked)
        if found is None:
            raise WhatsAppError("I couldn't read whose conversation is open")
        return found

    def _open_number(self, asked: str, number: str, before: str, sure: bool) -> Opened | None:
        self.log(f"CALL: opening the WhatsApp chat with {asked}")
        self.open_number(number)

        def fits(controls):
            chat = screen.conversation(controls)
            if chat and (compare(asked, chat.title) == EXACT or sure and compare(number, chat.title) == EXACT):
                return Opened(chat.title, EXACT)
            return None
        found = self._until(self.settings["search_wait"], fits)
        if found:
            return found
        chat = self.current()
        fit = compare(asked, chat.title) if chat else DIFFERENT
        if chat is None or (chat.title == before and fit == DIFFERENT):
            raise WhatsAppError(f"WhatsApp did not open a chat for {asked}'s number")
        # WhatsApp shows another name for the number, so the user decides.
        return Opened(chat.title, fit)

    def _search(self, asked: str) -> Opened | None:
        wait = self.settings["search_wait"]
        box = self._until(wait, screen.search_box)
        if box is None:
            raise WhatsAppError("I couldn't find WhatsApp's search box")
        self.log(f"CALL: searching WhatsApp for {asked}")
        self._check()
        self.search(box, asked)
        rows = self._until(wait, lambda controls: screen.results(controls, asked))
        if not rows:
            raise WhatsAppError(f"I couldn't find {asked} in your WhatsApp contacts")
        time.sleep(_PAUSE)                          # the list still grows for a moment
        controls = self.read()
        rows = screen.results(controls, asked) or rows
        names = screen.names_found(controls, asked)

        def opened(controls):
            chat = screen.conversation(controls)
            return chat if chat and compare(asked, chat.title) != DIFFERENT else None
        chat = self._until(wait, opened) if self.press(rows[0]) else None
        if chat is None:
            box = screen.search_box(self.read())
            if box is not None:
                self.log("CALL: pressing the search result did not open the chat, so I press Enter")
                self._check()
                self.open_first_result(box)
                chat = self._until(wait, opened)
        chat = chat or self.current()
        if chat is None:
            return None
        fit = compare(asked, chat.title)
        others = tuple(name for name in names if compare(name, chat.title) != EXACT)
        if fit == PARTIAL and names and not others and begins_with(chat.title, asked):
            fit = EXACT                             # "Yusuf" is Yusuf Demir when nobody else fits
        return Opened(chat.title, fit, others if fit == PARTIAL else ())

    def call(self, title: str, kind: str) -> bool:
        """Call the open conversation, if it is still ``title``.

        True: WhatsApp shows a call. False: the button was pressed, but no call can be
        seen. Raises WhatsAppError when nothing was pressed.
        """
        self._check()
        before = self.read()
        chat = screen.conversation(before)
        if chat is None or compare(title, chat.title) != EXACT:
            raise WhatsAppError(f"the chat with {title} is not open any more")
        if screen.end_button(before):
            raise WhatsAppError("a WhatsApp call is already going on")
        button = screen.call_button(chat, kind)
        spoken = "video" if kind == labels.VIDEO else "voice"
        if button is None:
            raise WhatsAppError(f"WhatsApp offers no {spoken} call in the chat with {chat.title}")
        if button.by_layout:
            self.log(f"CALL: the call button's name '{button.control.name}' is new to me; its place gave it away")
        if not self.press(button.control):
            raise WhatsAppError(f"I couldn't press WhatsApp's {spoken} call button")
        return self._follow_up(button.kind, kind, before)

    def _follow_up(self, pressed: str, kind: str, before: list[Control]) -> bool:
        """Answers what WhatsApp may ask after the button: which kind, or whether to start."""
        known = {(c.role, c.name) for c in before}
        asked_again = 0
        deadline = time.monotonic() + RING_WAIT
        while time.monotonic() < deadline:
            controls = self.read()
            if screen.end_button(controls):
                return True
            question = next((c for c in controls if asked_again < 2 and (c.role, c.name) not in known
                             and self._answers(c, pressed, kind)), None)
            if question is not None:
                self._check()
                asked_again += 1
                known.add((question.role, question.name))
                self.press(question)
            time.sleep(_PAUSE)
        return False

    @staticmethod
    def _answers(control: Control, pressed: str, kind: str) -> bool:
        if control.role not in (screen.BUTTON, screen.MENU_ITEM) or not control.enabled:
            return False
        if labels.header_button(control.name, control.icon) == kind:
            return control.role == screen.MENU_ITEM or pressed == labels.CALL
        return control.role == screen.BUTTON and labels.says(control.name, labels.START, whole=True)

    def hang_up(self) -> bool:
        """End the call that is going on. False when there is none to be seen."""
        self._check()
        button = screen.end_button(self.read()) if self.running() else None
        return button is not None and self.press(button)

    # ── The check in Settings ────────────────────────────────────────────

    def check(self) -> list[tuple[bool, str]]:
        """What works, without calling or typing anything."""
        self.show()
        controls = self.read()
        lines = [(True, "WhatsApp is open and readable"), (True, "Search box found")]
        chat = screen.conversation(controls)
        if chat is None:
            return [*lines, (True, "Open a chat and check again to test the call buttons too")]
        for kind in (labels.VOICE, labels.VIDEO):
            button = screen.call_button(chat, kind)
            guess = " (found by its place)" if button and button.by_layout else ""
            lines.append((button is not None, f"{kind.title()} call button {'found' + guess if button else 'not found'}"))
        if not all(ok for ok, _text in lines):
            seen = ", ".join(b.name or b.icon or "no name" for b in chat.buttons) or "none"
            lines.append((False, f"Buttons beside the chat's name: {seen}"))
        return lines
