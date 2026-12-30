"""
core/confirm.py: on-screen confirmation for actions AURON must not take alone.

A tool that would post, send, delete or change something calls request()
with a `run` callback. The model gets a "waiting for you" note back at once,
and the HUD shows a Yes/No dialog. Only a click on CONFIRM runs the action;
CANCEL, closing the dialog, or TIMEOUT_SECONDS passing drops it. The model
cannot answer the dialog itself.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from core import phone_notify

TIMEOUT_SECONDS = 90.0


@dataclass
class _Request:
    key: str
    title: str
    detail: str
    run: Callable[[], str]
    at: float = field(default_factory=time.monotonic)
    notice: Optional[phone_notify.Notice] = None      # the user wants the result on their phone

    def expired(self) -> bool:
        return time.monotonic() - self.at > TIMEOUT_SECONDS


_lock = threading.Lock()
_pending: Optional[_Request] = None
_show_cb: Optional[Callable[[str, str], None]] = None
_hide_cb: Optional[Callable[[], None]] = None
_log_cb: Optional[Callable[[str], None]] = None


def bind(show: Optional[Callable[[str, str], None]], hide: Optional[Callable[[], None]],
         log: Optional[Callable[[str], None]] = None) -> None:
    """Connect the HUD: show(title, detail) opens the dialog, log() writes to the activity log."""
    global _show_cb, _hide_cb, _log_cb
    _show_cb, _hide_cb, _log_cb = show, hide, log


def _log(message: str) -> None:
    if _log_cb is not None:
        try:
            _log_cb(message)
            return
        except Exception:
            pass
    print(message)


def pending_title() -> str:
    """Title of the confirmation still on screen, or "" when none is waiting."""
    with _lock:
        if _pending is None or _pending.expired():
            return ""
        return _pending.title


def request(key: str, title: str, detail: str, run: Callable[[], str]) -> str:
    """Ask the user to confirm on screen; `run()` happens only if they click CONFIRM."""
    global _pending
    if _show_cb is None:
        return f"'{title}' needs the user's press on the screen, which is not available now, so I have not done it."
    with _lock:
        if _pending is not None and not _pending.expired():
            return (f"'{_pending.title}' is already waiting for the user's answer on screen. "
                    "Nothing else was done.")
        item = _pending = _Request(key, title, detail, run)
    try:
        _show_cb(title, detail)
    except Exception as exc:
        with _lock:
            _pending = None
        return f"Could not show the confirmation dialog: {exc}"
    item.notice = phone_notify.hand_over()
    if item.notice:
        item.notice.tell("waiting", f"'{title}' waits {TIMEOUT_SECONDS:.0f} seconds for your OK on the computer. "
                                    "After that nothing is done, and you can ask again.")
    return (f"[CONFIRMATION_PENDING] Waiting for the user to confirm '{title}' on screen. Nothing has happened yet; "
            "tell the user to click CONFIRM or CANCEL.")


def resolve(accepted: bool) -> None:
    """Called by the HUD dialog with the user's answer."""
    global _pending
    with _lock:
        item, _pending = _pending, None
    if _hide_cb is not None:
        try:
            _hide_cb()
        except Exception as exc:
            print(f"[Confirm] The dialog could not be closed: {exc}")
    if item is None:
        return
    if item.expired():
        _log(f"SYS: '{item.title}' timed out; nothing was done.")
        return
    if not accepted:
        _log(f"SYS: Cancelled: {item.title}.")
        return

    def work() -> None:
        try:
            result = item.run()
            _log(f"SYS: {item.title}: {result or 'done.'}")
            if item.notice:
                item.notice.tell("replied", result or f"{item.title} Done.")
        except Exception as exc:
            _log(f"SYS: {item.title} failed: {exc}")
            if item.notice:
                item.notice.tell("failed", f"{item.title} {exc}")

    threading.Thread(target=work, daemon=True, name=f"AURON-Confirm-{item.key}").start()
