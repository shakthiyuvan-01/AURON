"""WhatsApp Web, in the browser window AURON drives with Playwright.

The only way on Linux, and the way out when the app is missing or can't be read. The
sign-in is kept in AURON's own browser profile, so the QR code is scanned once.
"""
from __future__ import annotations

import importlib.util
import queue
import shutil
import sys
from typing import Callable

from actions import browser_control
from core.whatsapp.driver import Driver, WhatsAppError
from core.whatsapp.screen import Control

ADDRESS = "https://web.whatsapp.com"
_DRIVABLE = ("chrome", "edge", "brave", "vivaldi", "opera")
_LINUX_PROGRAMS = {"chrome": ("google-chrome", "google-chrome-stable"), "edge": ("microsoft-edge", "microsoft-edge-stable")}
_STEP_S = 20.0

# Lists the controls AURON uses, as [facts, element] pairs. The chat list gives only the
# names of the chats: the last messages in it could mention anybody.
_READ_PAGE = """() => {
  const found = [], seen = new Set();
  const add = (element, role, name) => {
    if (!element || seen.has(element)) return;
    const box = element.getBoundingClientRect();
    if (!box.width || !box.height || getComputedStyle(element).visibility === 'hidden') return;
    seen.add(element);
    const icon = element.querySelector('[data-icon]');
    found.push([{role, name: (name || '').trim(), left: box.left, top: box.top, width: box.width, height: box.height,
      icon: element.dataset.icon || (icon && icon.dataset.icon) || '',
      enabled: !element.disabled && element.getAttribute('aria-disabled') !== 'true'}, element]);
  };
  const label = e => e.getAttribute('aria-label') || e.getAttribute('title') || e.innerText || '';
  const header = document.querySelector('#main header');
  if (header) {
    const title = header.querySelector('[data-testid="conversation-info-header-chat-title"]')
      || [...header.querySelectorAll('span[dir="auto"]')].find(e => e.innerText.trim());
    if (title) add(title, 'title', title.getAttribute('title') || title.innerText);
  }
  document.querySelectorAll('#side [contenteditable="true"], #side input, #side [role="textbox"]')
    .forEach(e => add(e, 'edit', label(e)));
  document.querySelectorAll('#pane-side span[title]').forEach(e => add(e, 'text', e.title));
  document.querySelectorAll('[role="menuitem"], [role="menu"] li, [role="menu"] [role="button"]')
    .forEach(e => add(e, 'menuitem', label(e)));
  document.querySelectorAll('button, [role="button"]').forEach(e => {
    // Messages have buttons too, and one about a missed call is even named "Voice call".
    if (!e.closest('#pane-side') && !e.closest('#main [data-id], #main [role="row"]')) add(e, 'button', label(e));
  });
  return found;
}"""
_STATE = """() => document.querySelector('#side') ? 'ready'
  : document.querySelector('canvas, [data-ref]') ? 'signed out' : ''"""


def _browser_key() -> str:
    """The browser to use: the user's own choice when AURON can drive it, or "" when there is none."""
    def installed(key: str) -> bool:
        if sys.platform.startswith("linux"):
            return any(shutil.which(name) for name in _LINUX_PROGRAMS.get(key, ()))
        return bool(browser_control.find_browser(key))
    chosen = browser_control.default_browser()
    return next((key for key in (chosen, *_DRIVABLE) if key in _DRIVABLE and installed(key)), "")


class WebDriver(Driver):
    label = "WhatsApp Web"
    key = "web"

    @classmethod
    def problem(cls, settings: dict) -> str:
        if importlib.util.find_spec("playwright") is None:
            return "the Playwright package is missing. Run Setup AURON again to install it"
        return "" if _browser_key() else "it needs Chrome or Edge, and neither is installed"

    def _run(self, step: Callable, seconds: float = _STEP_S):
        """Runs ``step(page)`` on the browser's own thread."""
        def job(browser):
            return step(self._page(browser))
        try:
            return browser_control.browsers.get(_browser_key()).call(job, seconds)
        except queue.Empty:
            raise WhatsAppError("WhatsApp Web did not answer in time") from None
        except WhatsAppError:
            raise
        except Exception as error:
            raise WhatsAppError(f"WhatsApp Web did not work: {browser_control._reason(error)}") from error

    @staticmethod
    def _page(browser):
        """The WhatsApp tab, or a new one. The tab AURON was using for something else is left alone."""
        blank = browser.page(opening=True)
        context = browser._context
        page = next((p for p in context.pages if not p.is_closed() and p.url.startswith(ADDRESS)), None)
        if page is None:
            page = blank if blank.url == "about:blank" else context.new_page()
            page.goto(ADDRESS, wait_until="domcontentloaded")
        return page

    def running(self) -> bool:
        return browser_control.browsers.has(_browser_key())

    def show(self) -> None:
        def ready(page):
            page.bring_to_front()
            # A page that asks for the microphone would wait for a click nobody makes.
            page.context.grant_permissions(["microphone", "camera"], origin=ADDRESS)
            try:
                return page.wait_for_function(_STATE, timeout=wait * 1000).json_value()
            except Exception as error:
                if "Timeout" in type(error).__name__:
                    return ""
                raise
        wait = self.settings["launch_wait"]
        state = self._run(ready, wait + _STEP_S)
        if state == "signed out":
            raise WhatsAppError("WhatsApp Web isn't signed in. Scan the QR code in the browser window I opened "
                                "with your phone (WhatsApp > Linked devices), then ask me again")
        if state != "ready":
            raise WhatsAppError(f"WhatsApp Web did not load in {wait:g} seconds")

    def read(self) -> list[Control]:
        def look(page):
            controls = []
            # A call may open in a window of its own.
            for number, own in enumerate([page, *(p for p in page.context.pages if p != page and p.opener() == page)]):
                found = own.evaluate_handle(_READ_PAGE)
                facts = own.evaluate("found => found.map(pair => pair[0])", found)
                controls += [Control(handle=(found, index), window=number, **fact) for index, fact in enumerate(facts)]
            return controls
        return self._run(look)

    @staticmethod
    def _element(control: Control):
        found, index = control.handle
        return found.evaluate_handle("(found, index) => found[index][1]", index).as_element()

    def press(self, control: Control) -> bool:
        def click(_page):
            try:
                self._element(control).click(timeout=5000)
                return True
            except Exception as error:
                if browser_control._is_closed_error(error):
                    raise
                return False
        return self._run(click)

    def search(self, box: Control, text: str) -> None:
        def fill(page):
            self._element(box).click(timeout=5000)
            page.keyboard.press("ControlOrMeta+A")
            page.keyboard.press("Backspace")
            page.keyboard.insert_text(text)         # as a paste would, but the clipboard stays as it is
        self._run(fill)

    def open_first_result(self, box: Control) -> None:
        self._run(lambda page: self._element(box).press("Enter"))

    def open_number(self, number: str) -> None:
        def go(page):
            page.goto(f"{ADDRESS}/send?phone={number}", wait_until="domcontentloaded")
            page.wait_for_selector("#side", timeout=self.settings["launch_wait"] * 1000)
        self._run(go, self.settings["launch_wait"] + 2 * _STEP_S)
