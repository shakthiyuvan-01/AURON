"""Finds the conversation, its buttons and the search box among the controls of a WhatsApp window.

Every system reports the same things about a control: its role, name and rectangle.
Rectangles are only compared with each other, never clicked, so the size of the
screen and where the window is do not matter.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from core.whatsapp import labels
from core.whatsapp.names import DIFFERENT, compare, words

BUTTON, EDIT, TEXT, ROW, MENU_ITEM, TITLE = "button", "edit", "text", "listitem", "menuitem", "title"
_HEADER_SHARE = 0.25                        # the header is in the top quarter of the window


@dataclass(frozen=True)
class Control:
    role: str
    name: str
    left: float
    top: float
    width: float
    height: float
    icon: str = ""
    enabled: bool = True
    window: int = 0
    handle: Any = field(default=None, compare=False, repr=False)

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def middle(self) -> float:
        return self.top + self.height / 2

    @property
    def center(self) -> float:
        return self.left + self.width / 2


@dataclass(frozen=True)
class Chat:
    """The open conversation: its name, and the header's buttons in reading order."""

    title: str
    buttons: tuple[Control, ...] = ()


@dataclass(frozen=True)
class CallButton:
    control: Control
    kind: str                               # VOICE, VIDEO, or CALL when it opens a choice of both
    by_layout: bool = False                 # its name is unknown; its place gave it away


def _bounds(controls: list[Control]) -> tuple[float, float, float, float]:
    return (min(c.left for c in controls), min(c.top for c in controls),
            max(c.right for c in controls), max(c.top + c.height for c in controls))


def _upper(controls: list[Control]) -> float:
    """Where the top part of the window ends."""
    _left, top, _right, bottom = _bounds(controls)
    return top + (bottom - top) * _HEADER_SHARE


def _raw_search(controls: list[Control]) -> Control | None:
    limit = _upper(controls)
    return min((c for c in controls if c.role == EDIT and c.middle <= limit),
               key=lambda c: (c.top, c.left), default=None)


def _reading_order(controls: list[Control]) -> list[Control]:
    """The controls with the chat list on the left. Arabic, Hebrew, Persian and Urdu have it on the right."""
    search = _raw_search(controls)
    left, _top, right, _bottom = _bounds(controls)
    if search is None or search.center <= (left + right) / 2:
        return controls
    return [replace(c, left=left + right - c.right) for c in controls]


def _main_window(controls: list[Control]) -> list[Control]:
    """The controls of the window with the chats. A call has a window of its own."""
    windows: dict[int, list[Control]] = {}
    for control in controls:
        if control.width > 0 and control.height > 0:
            windows.setdefault(control.window, []).append(control)
    if not windows:
        return []
    return max(windows.values(), key=lambda own: (_raw_search(own) is not None, len(own)))


def search_box(controls: list[Control]) -> Control | None:
    """The box that searches the chats: the highest text box. The message box is at the bottom."""
    own = _main_window(controls)
    return _raw_search(own) if own else None


def conversation(controls: list[Control]) -> Chat | None:
    """The open conversation, or None when no conversation header can be made out."""
    own = _main_window(controls)
    if not own:
        return None
    own = _reading_order(own)
    title = next((c for c in own if c.role == TITLE and c.name.strip()), None)
    if title is None:
        title = _title_by_layout(own)
    if title is None:
        return None
    buttons = sorted((c for c in own if c.role == BUTTON and c.left >= title.left + 1 and c.enabled
                      and _same_band(c, title) and c.center > title.center), key=lambda c: c.left)
    return Chat(title.name.strip(), tuple(buttons))


def _same_band(control: Control, title: Control) -> bool:
    """On the header's line: the title may sit a little above its middle, over "online"."""
    return abs(control.middle - title.middle) <= max(control.height, title.height) * 0.75


def _title_by_layout(own: list[Control]) -> Control | None:
    """The top line of text to the right of the chat list, beside at least one button."""
    limit = _upper(own)
    search = _raw_search(own)
    edge = search.right if search else _bounds(own)[0]
    top = [c for c in own if c.middle <= limit and c.left >= edge]
    known = [c for c in top if c.role == BUTTON and labels.header_button(c.name, c.icon)
             and not labels.of_the_window(c.name)]
    texts = [c for c in top if c.role == TEXT and words(c.name)]
    if not known:
        texts = [c for c in texts if any(b.role == BUTTON and b.left >= c.center and _same_band(b, c) for b in top)]
        return min(texts, key=lambda c: (round(c.top), c.left), default=None)
    # From the top down: a missed call among the messages has a "Voice call" button too.
    for anchor in sorted(known, key=lambda c: (round(c.top), c.left)):
        beside = [c for c in texts if _same_band(anchor, c) and c.center < anchor.left]
        if beside:
            return min(beside, key=lambda c: (round(c.top), c.left))
        # Some versions put the name on one wide button instead.
        wide = [c for c in top if c.role == BUTTON and c not in known and c.center < anchor.left
                and _same_band(anchor, c) and words(c.name) and not labels.of_the_window(c.name)]
        if wide:
            return max(wide, key=lambda c: c.width)
    return None


def call_button(chat: Chat, kind: str) -> CallButton | None:
    """The button that starts a voice or video call here."""
    named = [(labels.header_button(b.name, b.icon), b) for b in chat.buttons]
    for wanted in (kind, labels.CALL):
        for said, button in named:
            if said == wanted:
                return CallButton(button, wanted)
    if any(said in (labels.VOICE, labels.VIDEO) for said, _button in named):
        return None                         # the other kind is there, so this one is not offered
    # No name AURON knows. WhatsApp's order is fixed: video, voice, search, menu; or one
    # call button, search, menu. Fewer buttons than that means calls are not offered.
    unknown = [button for said, button in named if not said]
    if len(chat.buttons) == 4 and len(unknown) >= 2 and unknown[:2] == list(chat.buttons[:2]):
        return CallButton(chat.buttons[0 if kind == labels.VIDEO else 1], kind, by_layout=True)
    if len(chat.buttons) == 3 and unknown[:1] == list(chat.buttons[:1]):
        return CallButton(chat.buttons[0], labels.CALL, by_layout=True)
    return None


def results(controls: list[Control], asked: str) -> list[Control]:
    """The search results that fit ``asked``, best first."""
    own = _main_window(controls)
    if not own:
        return []
    own = _reading_order(own)
    search = _raw_search(own)
    if search is None:
        return []
    fitting = []
    for control in own:
        if control.top < search.top + search.height or not search.left - search.width <= control.center <= search.right:
            continue
        if control.role not in (ROW, TEXT, BUTTON) or not control.enabled:
            continue
        fit = compare(asked, control.name)
        if fit != DIFFERENT:
            fitting.append((fit, control.role != TEXT, control.top, control.left, control))
    return [item[-1] for item in sorted(fitting, key=lambda item: item[:-1])]


def names_found(controls: list[Control], asked: str) -> list[str]:
    """Different names in the results that fit ``asked``: more than one means it is not clear who is meant."""
    seen: dict[tuple[str, ...], str] = {}
    for control in results(controls, asked):
        if control.role == TEXT:
            seen.setdefault(words(control.name), control.name.strip())
    return list(seen.values())


def end_button(controls: list[Control]) -> Control | None:
    return next((c for c in controls if c.role == BUTTON and c.enabled and labels.ends_call(c.name, c.icon)), None)

