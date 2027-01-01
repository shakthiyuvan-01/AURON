"""Calling someone on WhatsApp, hanging up, and the check in Settings.

Opening the chat and pressing the button takes seconds, so ``start`` answers at once
and a thread does the work. It rings only after AURON has finished saying whom it calls.

Nobody is called by guess: when the chat that opened is not clearly the person who was
asked for, the user has to press CONFIRM on screen first (core/confirm.py). The AI
cannot press it.
"""
from __future__ import annotations

import sys
import threading
from typing import Callable

from core.whatsapp import labels
from core.whatsapp.driver import Driver, Opened, WhatsAppError
from core.whatsapp.names import PARTIAL, digits, words

VOICE, VIDEO = labels.VOICE, labels.VIDEO
SPOKEN = {VOICE: "voice call", VIDEO: "video call"}
_SAY_WAIT = 12.0                            # rings anyway when the voice is stuck

_busy = threading.Lock()
_last_used = ""                             # Driver.key of the last call, for hanging up


def drivers() -> list[type[Driver]]:
    """The ways to reach WhatsApp on this system, best first."""
    from core.whatsapp.mac import MacDriver
    from core.whatsapp.web import WebDriver
    from core.whatsapp.windows import WindowsDriver
    app = {"win32": [WindowsDriver], "darwin": [MacDriver]}.get(sys.platform, [])
    return [*app, WebDriver]


def choose(settings: dict) -> type[Driver]:
    """The way to use, following Settings. Raises WhatsAppError when there is none."""
    wanted = settings["transport"]
    problems = []
    for driver in drivers():
        if wanted not in ("auto", driver.key):
            continue
        problem = driver.problem(settings)
        if not problem:
            return driver
        problems.append(f"{driver.label}: {problem}")
    raise WhatsAppError(". ".join(problems) or "there is no WhatsApp app for this system, so choose "
                        "WhatsApp Web or Automatic in Settings > WhatsApp")


def _settings() -> dict:
    from core.settings_store import load_whatsapp
    return load_whatsapp()


def _number_for(contact: str) -> tuple[str, bool]:
    """(number with its country code or "", is it surely theirs) from AURON's own contacts."""
    from core import call_intents
    name, number = call_intents.resolve(contact)
    number = digits(number)
    if len(number) == 10:                   # an Indian mobile number without the code, as in send_message
        number = "91" + number
    return number, bool(digits(contact)) or words(name) == words(contact)


def start(contact: str, kind: str = VOICE, *, say: Callable[[str], None], log: Callable[[str], None],
          wait_until_said: Callable[[], None] = lambda: None) -> str:
    """Call ``contact`` in the background. Returns what AURON should say now.

    ``say`` gets a sentence later, only when there is something the user has to know.
    """
    contact = " ".join(str(contact or "").split())[:80]
    kind = VIDEO if kind == VIDEO else VOICE
    if not contact:
        return "Who should I call on WhatsApp?"
    settings = _settings()
    try:
        driver = choose(settings)
        reason = driver(settings).allowed()
    except WhatsAppError as error:
        return f"I can't call on WhatsApp: {error}."
    if reason:
        return reason
    if not _busy.acquire(blocking=False):
        return "I'm still placing the last WhatsApp call. One moment."
    said = threading.Event()

    def listen() -> None:
        try:
            wait_until_said()
        finally:
            said.set()

    def work() -> None:
        try:
            message = _place(driver, settings, contact, kind, log, say, said)
        except WhatsAppError as error:
            message = f"I didn't call {contact}: {error}."
        except Exception as error:
            from core import telemetry
            telemetry.log_failure("whatsapp_call", error)
            message = f"I didn't call {contact}: WhatsApp could not be used ({type(error).__name__})."
        finally:
            _busy.release()
        if message:
            say(message)

    threading.Thread(target=listen, daemon=True, name="AURON-WhatsApp-voice").start()
    threading.Thread(target=work, daemon=True, name="AURON-WhatsApp-call").start()
    return f"Opening WhatsApp for a {SPOKEN[kind]} with {contact}."


def _place(driver: type[Driver], settings: dict, contact: str, kind: str, log, say, said) -> str:
    number, sure = _number_for(contact)
    with driver(settings, log) as whatsapp:
        opened = whatsapp.open(contact, number, sure=sure)
        if settings["verify_contact"] and not opened.certain:
            return _ask(driver, settings, contact, opened, kind, log, say)
        said.wait(_SAY_WAIT)
        return _ring(whatsapp, opened.title, kind, log)


def _ring(whatsapp: Driver, title: str, kind: str, log) -> str:
    """Presses the button. Returns "" when the call is on: a phone that rings needs no comment."""
    global _last_used
    _last_used = whatsapp.key
    if whatsapp.call(title, kind):
        log(f"SYS: WhatsApp {SPOKEN[kind]} with {title}.")
        return ""
    return (f"I pressed WhatsApp's {SPOKEN[kind]} button for {title}, but I can't see the call. "
            "Please check WhatsApp.")


def _ask(driver: type[Driver], settings: dict, contact: str, opened: Opened, kind: str, log, say) -> str:
    """Nothing is dialled until the user has agreed to this very conversation."""
    from core import confirm

    def run() -> str:
        with _busy:
            try:
                with driver(settings, log) as whatsapp:
                    whatsapp.show()
                    message = _ring(whatsapp, opened.title, kind, log)
            except WhatsAppError as error:
                message = f"I didn't call {opened.title}: {error}."
        if message:
            say(message)
        return message or f"Calling {opened.title}."

    if opened.others:
        why = f"More than one contact fits \"{contact}\": {', '.join((opened.title, *opened.others[:4]))}."
    elif opened.fit == PARTIAL:
        why = f"You asked for \"{contact}\". The closest chat is \"{opened.title}\"."
    else:
        why = f"You asked for \"{contact}\", but WhatsApp opened the chat with \"{opened.title}\"."
    answer = confirm.request("whatsapp_call", f"{SPOKEN[kind].capitalize()} {opened.title}?",
                             f"{why}\nNobody has been called yet.", run)
    if answer.startswith("[CONFIRMATION_PENDING]"):
        return (f"I found {opened.title}, and you asked for {contact}. I haven't called. "
                "Press Confirm on screen if that's right.")
    return f"I found {opened.title} instead of {contact}, so I haven't called anyone."


def hang_up() -> str:
    """End the WhatsApp call that is going on. Returns what AURON should say."""
    settings = _settings()
    ways = sorted((d for d in drivers() if not d.problem(settings)), key=lambda d: d.key != _last_used)
    problem = ""
    for driver in ways:
        try:
            with driver(settings) as whatsapp:
                if whatsapp.hang_up():
                    return "I ended the WhatsApp call."
        except WhatsAppError as error:
            problem = problem or str(error)
    return problem or "I can't see a WhatsApp call to end. If one is on, end it in its own window."


def check(settings: dict) -> tuple[bool, str]:
    """Tries every way to reach WhatsApp on this computer, and calls nobody."""
    report, usable = [], {}
    for driver in drivers():
        problem = driver.problem(settings)
        lines = [(False, problem[:1].upper() + problem[1:])] if problem else []
        if not problem:
            try:
                with driver(settings) as whatsapp:
                    reason = whatsapp.allowed()
                    lines = whatsapp.check()
                    if reason:
                        lines.append((False, reason))
            except WhatsAppError as error:
                lines = [(False, str(error))]
            except Exception as error:
                lines = [(False, f"The check failed: {error}")]
        usable[driver.key] = all(ok for ok, _text in lines)
        report += [driver.label, *(f"  {'✓' if ok else '✕'} {text}" for ok, text in lines), ""]
    try:
        chosen = choose(settings)
        report.append(f"Calls go through {chosen.label}.")
        return usable[chosen.key], "\n".join(report)
    except WhatsAppError as error:
        report.append(f"AURON can't call: {error}.")
        return False, "\n".join(report)
