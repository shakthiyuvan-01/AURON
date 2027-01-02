"""Browser control.

Two ways of using a browser:

* Opening a page or a search uses the person's own browser, the same way
  clicking a link does: their profile, sign-ins and extensions, nothing
  attached to it.
* Reading or acting on a page (click, type, get text, ...) needs a browser
  AURON can drive. AURON starts Chrome or Edge with Playwright on its own
  profile in ``%LOCALAPPDATA%\\AURON\\browser``, so sign-ins made there are
  kept between sessions and the person's main profile is never locked.
  The driven window picks up from the last page AURON opened natively.

Playwright's sync API must stay on the thread that started it, so each
driven browser owns one worker thread and every call is queued to it.
"""
from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

SEARCH_URLS = {
    "google": "https://www.google.com/search?q=",
    "bing": "https://www.bing.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
}

BROWSER_NAMES = {
    "chrome": "chrome", "google chrome": "chrome",
    "edge": "edge", "microsoft edge": "edge", "msedge": "edge",
    "firefox": "firefox", "mozilla firefox": "firefox",
    "brave": "brave", "opera": "opera", "opera gx": "opera", "operagx": "opera", "vivaldi": "vivaldi",
}
_EXE_NAMES = {"chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe",
              "brave": "brave.exe", "opera": "opera.exe", "vivaldi": "vivaldi.exe"}
_MAC_APPS = {"chrome": ("Google Chrome", "com.google.chrome"), "edge": ("Microsoft Edge", "com.microsoft.edgemac"),
             "firefox": ("Firefox", "org.mozilla.firefox"), "brave": ("Brave Browser", "com.brave.browser"),
             "opera": ("Opera", "com.operasoftware.opera"), "vivaldi": ("Vivaldi", "com.vivaldi.vivaldi"),
             "safari": ("Safari", "com.apple.safari")}
_PLAYWRIGHT_CHANNELS = {"chrome": "chrome", "edge": "msedge"}
_CALL_TIMEOUT = 60
_BUSY_WAIT = 10          # how long a step waits for one that already ran out of time

_NET_ERRORS = {
    "ERR_NAME_NOT_RESOLVED": "that address doesn't exist, or the internet connection is down",
    "ERR_INTERNET_DISCONNECTED": "there's no internet connection",
    "ERR_CONNECTION_REFUSED": "the site refused the connection",
    "ERR_CONNECTION_TIMED_OUT": "the site didn't answer",
    "ERR_CONNECTION_RESET": "the connection was cut off",
    "ERR_NETWORK_CHANGED": "the network changed while loading",
    "ERR_CERT_": "the site's security certificate isn't valid",
}


class PageGone(RuntimeError):
    """The person closed the tab or window AURON was working in."""


class BrowserBusy(RuntimeError):
    """An earlier step ran out of time and is still going."""


def _reason(error: BaseException) -> str:
    """One plain line for a failed step."""
    text = str(error).strip()
    for code, meaning in _NET_ERRORS.items():
        if code in text:
            return f"{meaning} ({code.rstrip('_')})"
    if isinstance(error, ModuleNotFoundError) and "playwright" in text:
        return "the Playwright package is missing. Run Setup AURON again to install it."
    return (text.splitlines()[0] if text else type(error).__name__)[:200]


def _is_closed_error(error: BaseException) -> bool:
    return "has been closed" in str(error) or type(error).__name__ == "TargetClosedError"


def normalize_url(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    if "://" in text or text.startswith(("about:", "file:")):
        return text
    if " " in text or "." not in text:
        if "." not in text and " " not in text:
            return f"https://{text}.com"             # "youtube" -> youtube.com
        return SEARCH_URLS["google"] + quote_plus(text)
    return "https://" + text


def browser_key(name: str | None) -> str | None:
    if not name:
        return None
    return BROWSER_NAMES.get(name.strip().lower(), name.strip().lower())


def find_browser(key: str) -> str | None:
    """Path of an installed browser, from App Paths in the registry or PATH."""
    if sys.platform == "darwin":
        from core import mac_support
        app = mac_support.find_app_path(_MAC_APPS[key][0]) if key in _MAC_APPS else None
        return str(Path(app) / "Contents" / "MacOS" / _MAC_APPS[key][0]) if app else None
    exe = _EXE_NAMES.get(key)
    if not exe:
        return None
    if sys.platform == "win32":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    path = winreg.QueryValue(k, None).strip('"')
                if Path(path).is_file():
                    return path
            except OSError:
                continue
        if key == "opera":
            for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Opera" / "opera.exe",
                      Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Opera GX" / "opera.exe"):
                if p.is_file():
                    return str(p)
    return shutil.which(exe)


def default_browser() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
                prog = winreg.QueryValueEx(k, "ProgId")[0].lower()
            for key in ("edge", "firefox", "brave", "opera", "vivaldi", "chrome"):
                if key in prog or (key == "edge" and prog.startswith("msedgehtm")):
                    return key
        except OSError:
            pass
    elif sys.platform == "darwin":
        from core import mac_support
        chosen = mac_support.default_browser_id()
        # A Mac whose owner never picked a browser uses Safari.
        return next((key for key, (_name, bundle) in _MAC_APPS.items() if bundle == chosen), "safari")
    return "chrome"


def _start_browser(key: str, exe: str, url: str = "") -> None:
    command = ["open", "-a", _MAC_APPS[key][0]] if sys.platform == "darwin" else [exe]
    subprocess.Popen(command + ([url] if url else []), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_in_browser(url: str, browser: str | None = None) -> str:
    """Open a page the way a person would: their own browser and profile."""
    url = normalize_url(url)
    key = browser_key(browser)
    if key:
        exe = find_browser(key)
        if exe:
            _start_browser(key, exe, url)
            return f"Opened {url} in {key.title()}." if url else f"Opened {key.title()}."
        if not url:
            return f"{key.title()} isn't installed."
    if not url:
        key = default_browser()
        exe = find_browser(key)
        if exe:
            _start_browser(key, exe)
            return "Opened your browser."
        return "I couldn't find a browser to open."
    if sys.platform == "win32":
        os.startfile(url)
    else:
        webbrowser.open(url, new=2)
    suffix = f" ({key.title()} isn't installed, so I used your default browser)" if key else ""
    return f"Opened {url}{suffix}."


# Kept for older callers.
_open_native = open_in_browser


# ── Driven browser ───────────────────────────────────────────────────────────

class DrivenBrowser:
    """One Playwright-controlled browser window on AURON's own profile."""

    def __init__(self, key: str):
        self.key = key
        self._jobs: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._serve, name=f"auron-browser-{key}", daemon=True)
        self._pw = self._context = self._page = None
        self._overdue = threading.Event()     # a step nobody waits for any more is running
        self._thread.start()

    # Every Playwright call happens on self._thread.
    def call(self, fn, timeout: float | None = None):
        """Run fn on the browser's thread. Raises queue.Empty when it takes too
        long; a step that had not started by then never runs, so a click the
        person was told had failed can't happen a minute later."""
        overdue = self._overdue.is_set()
        limit = timeout or (_BUSY_WAIT if overdue else _CALL_TIMEOUT)
        box: queue.Queue = queue.Queue(maxsize=1)
        state = {"started": False, "dropped": False}
        lock = threading.Lock()

        def job(s):
            with lock:
                if state["dropped"]:
                    return None
                state["started"] = True
            return fn(s)

        self._jobs.put((job, box))
        try:
            ok, value = box.get(timeout=limit)
        except queue.Empty:
            with lock:
                state["dropped"] = True
                started = state["started"]
            if started:
                self._overdue.set()
                raise
            raise BrowserBusy("The browser is still busy with the previous step. Try again in a "
                              "moment, or ask me to close the browser to start over.") from None
        if not ok:
            raise value
        return value

    def _serve(self):
        while True:
            fn, box = self._jobs.get()
            if fn is None:
                break
            try:
                box.put((True, fn(self)))
            except Exception as e:      # handed back to the caller
                box.put((False, e))
            self._overdue.clear()

    def stop(self, timeout: float = 15):
        """Close the browser; one that no longer answers is ended by force."""
        try:
            self.call(lambda s: s._shutdown(), timeout=3 if self._overdue.is_set() else timeout)
        except (queue.Empty, BrowserBusy):
            self._kill()
        finally:
            self._jobs.put((None, None))

    def _kill(self) -> None:
        """End only the browser running on AURON's own profile folder."""
        try:
            import psutil
        except ImportError:
            return
        marker = f"--user-data-dir={self.profile_dir(self.key)}"
        for proc in psutil.process_iter(["cmdline"]):
            try:
                if marker in (proc.info["cmdline"] or []):
                    proc.kill()
            except psutil.Error:
                continue

    def _shutdown(self):
        for closer in (self._context, self._pw):
            try:
                if closer is not None:
                    (closer.close if closer is self._context else closer.stop)()
            except Exception:
                pass
        self._pw = self._context = self._page = None

    @staticmethod
    def profile_dir(key: str) -> Path:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AURON"
        try:
            from core.legacy_name import adopt_legacy_dir
            base = adopt_legacy_dir(base)   # sign-ins made when AURON was called IRA
        except ImportError:
            pass
        base = base / "browser" / key
        base.mkdir(parents=True, exist_ok=True)
        return base

    def _launch(self) -> None:
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            options = dict(headless=False, no_viewport=True,
                           args=["--start-maximized", "--no-first-run", "--no-default-browser-check"])
            if self.key in _PLAYWRIGHT_CHANNELS:
                options["channel"] = _PLAYWRIGHT_CHANNELS[self.key]
            elif self.key in ("brave", "opera", "vivaldi"):
                exe = find_browser(self.key)
                if not exe:
                    raise RuntimeError(f"{self.key.title()} isn't installed.")
                options["executable_path"] = exe
            else:
                raise RuntimeError(f"I can open pages in {self.key.title()}, but I can only click and type "
                                   "in Chrome, Edge, Brave, Opera or Vivaldi.")
            self._context = self._pw.chromium.launch_persistent_context(str(self.profile_dir(self.key)), **options)
            self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        except Exception:
            # Leaving Playwright running makes every later try on this thread
            # fail with "using Playwright Sync API inside the asyncio loop".
            self._shutdown()
            raise

    def _alive(self, page) -> bool:
        """Playwright learns about a closed window only while it is being used."""
        try:
            page.wait_for_timeout(1)
            return not page.is_closed()
        except Exception as e:
            if _is_closed_error(e):
                return False
            raise

    def page(self, opening: bool = False):
        """The current tab, launching the browser the first time.

        If the person closed the page, work continues in the last tab left. With
        none left, ``opening`` something makes a new one; anything else raises
        PageGone rather than act on an empty page.
        """
        if self._context is None:
            self._launch()
            return self._page
        if self._page is not None and self._alive(self._page):
            return self._page
        self._page = None
        try:
            live = [p for p in self._context.pages if not p.is_closed()]
            if live:
                self._page = live[-1]
            elif opening:
                self._page = self._context.new_page()
        except Exception as e:
            if not _is_closed_error(e):
                raise
            self._shutdown()              # the whole window is gone
            if opening:
                self._launch()
        if self._page is None:
            raise PageGone("The page I was using has been closed. Tell me which page to open.")
        return self._page

    def goto(self, url: str) -> str:
        """Open url; returns the address, with a note when it did not load properly."""
        page = self.page(opening=True)
        for attempt in range(4):
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                break
            except Exception as e:
                if "Timeout" in type(e).__name__:
                    return f"{url}, but it hasn't finished loading after 30 seconds"
                # The error page of the last failed address can still be on its way in.
                if attempt == 3 or "interrupted by another navigation" not in str(e):
                    raise
                page.wait_for_timeout(250)
        if response is not None and response.status >= 400:
            return f"{page.url}, but the site answered with error {response.status}"
        return page.url


class Browsers:
    """The driven browsers AURON has open, and which one is in use."""

    def __init__(self):
        self._open: dict[str, DrivenBrowser] = {}
        self._active = ""
        self._lock = threading.Lock()
        self.last_opened_url = ""

    def has(self, key: str | None = None) -> bool:
        return bool(self._open) if not key else key in self._open

    def get(self, key: str | None = None) -> DrivenBrowser:
        key = key or self._active or default_browser()
        if key == "safari":             # it opens pages, but only these can be driven
            key = next((k for k in ("chrome", "edge", "brave", "vivaldi", "opera") if find_browser(k)), "chrome")
        with self._lock:
            if key not in self._open:
                self._open[key] = DrivenBrowser(key)
            self._active = key
            return self._open[key]

    def close(self, key: str | None = None, timeout: float = 15) -> str:
        key = key or self._active
        with self._lock:
            driven = self._open.pop(key, None) if key else None
            if key == self._active:
                self._active = next(iter(self._open), "")
        if not driven:
            return "There's no browser of mine to close."
        driven.stop(timeout)
        return f"Closed {key.title()}."

    def close_all(self, timeout: float = 15) -> str:
        names = list(self._open)
        for name in names:
            self.close(name, timeout)
        return f"Closed {', '.join(n.title() for n in names)}." if names else "No browser of mine was open."

    def describe(self) -> str:
        if not self._open:
            return "I'm not controlling any browser right now."
        return "Browsers I'm controlling: " + ", ".join(
            f"{k.title()}{' (in use)' if k == self._active else ''}" for k in self._open)


browsers = Browsers()


# ── Page actions (run on the browser's own thread) ───────────────────────────

def _click(s: DrivenBrowser, a: dict) -> str:
    page = s.page()
    if a.get("selector"):
        page.click(a["selector"], timeout=8000)
        return f"Clicked {a['selector']}."
    target = str(a.get("text") or a.get("description") or "").strip()
    if not target:
        return "What should I click?"
    candidates = [page.get_by_role(role, name=target) for role in ("button", "link", "tab", "menuitem", "checkbox")]
    candidates += [page.get_by_text(target, exact=False), page.get_by_placeholder(target),
                   page.locator(f'[aria-label*="{target}" i], [title*="{target}" i], [alt*="{target}" i]')]
    blocked = False
    deadline = time.monotonic() + 15
    for loc in candidates:
        if time.monotonic() > deadline:
            break
        try:
            if loc.count():
                loc.first.click(timeout=5000)
                return f"Clicked \"{target}\"."
        except Exception as e:
            if _is_closed_error(e):
                raise
            blocked = blocked or "Timeout" in type(e).__name__
    if blocked:
        return f"I found \"{target}\" but couldn't click it. It may be greyed out or covered by something."
    return f"I couldn't find \"{target}\" on the page."


def _type(s: DrivenBrowser, a: dict) -> str:
    page = s.page()
    text = str(a.get("text") or "")
    if a.get("selector"):
        field = page.locator(a["selector"]).first
    elif a.get("description"):
        d = a["description"]
        field = None
        for loc in (page.get_by_label(d), page.get_by_placeholder(d), page.get_by_role("textbox", name=d),
                    page.get_by_role("searchbox"), page.get_by_role("combobox", name=d)):
            if loc.count():
                field = loc.first
                break
        if field is None:
            return f"I couldn't find a box for \"{d}\"."
    else:
        field = page.locator(":focus")
        if not field.count():
            return "No box is selected on the page. Tell me which one to type in."
    if a.get("clear_first", True):
        field.fill(text, timeout=8000)
    else:
        field.press_sequentially(text, delay=30)
    if a.get("submit"):
        field.press("Enter")
    return "Typed it."


def _fill_form(s: DrivenBrowser, a: dict) -> str:
    page = s.page()
    done, missed = [], []
    for target, value in dict(a.get("fields") or {}).items():
        try:
            loc = page.locator(target) if target[:1] in "#.[" else page.get_by_label(target)
            if not loc.count():
                loc = page.get_by_placeholder(target)
            loc.first.fill(str(value), timeout=5000)
            done.append(target)
        except Exception as e:
            if _is_closed_error(e):
                raise
            missed.append(target)
    return f"Filled {len(done)} field(s)." + (f" Couldn't find: {', '.join(missed)}." if missed else "")


def _text(s: DrivenBrowser, a: dict) -> str:
    page = s.page()
    body = page.inner_text("body", timeout=10000)
    title = page.title()
    return f"{title}\n{page.url}\n\n{body[:6000]}"


def _scroll(s: DrivenBrowser, a: dict) -> str:
    amount = int(a.get("amount") or 600)
    s.page().mouse.wheel(0, -amount if str(a.get("direction")).lower() == "up" else amount)
    return "Scrolled."


def _screenshot(s: DrivenBrowser, a: dict) -> str:
    from actions.file_controller import folder
    path = Path(a.get("path") or folder("pictures") / "AURON browser screenshot.png")
    s.page().screenshot(path=str(path))
    return f"Saved a screenshot to {path}."


def _new_tab(s: DrivenBrowser, a: dict) -> str:
    s.page(opening=True)
    s._page = s._context.new_page()
    return f"Opened {s.goto(normalize_url(a['url']))}." if a.get("url") else "Opened a new tab."


def _close_tab(s: DrivenBrowser, a: dict) -> str:
    s.page().close()
    s._page = None       # the next step continues in the tab that is left
    return "Closed the tab."


def _history(step: str):
    def run(s: DrivenBrowser, a: dict) -> str:
        page = s.page()
        {"back": page.go_back, "forward": page.go_forward, "reload": page.reload}[step](timeout=15000)
        return f"Now on {page.url}."
    return run


PAGE_ACTIONS = {
    "click": _click, "smart_click": _click,
    "type": _type, "smart_type": _type,
    "fill_form": _fill_form,
    "get_text": _text,
    "get_url": lambda s, a: s.page().url,
    "scroll": _scroll,
    "press": lambda s, a: (s.page().keyboard.press(str(a.get("key") or "Enter")), f"Pressed {a.get('key') or 'Enter'}.")[1],
    "screenshot": _screenshot,
    "new_tab": _new_tab,
    "close_tab": _close_tab,
    "back": _history("back"), "forward": _history("forward"), "reload": _history("reload"),
    "go_to": lambda s, a: f"Opened {s.goto(normalize_url(a.get('url', '')))}.",
}


def _search_url(a: dict) -> str:
    engine = str(a.get("engine") or "google").lower()
    return SEARCH_URLS.get(engine, SEARCH_URLS["google"]) + quote_plus(str(a.get("query") or ""))


def browser_control(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    a = dict(parameters or {})
    action = str(a.get("action") or "").strip().lower()
    key = browser_key(a.get("browser"))

    try:
        if action == "list_browsers":
            result = browsers.describe()
        elif action == "close":
            result = browsers.close(key)
        elif action == "close_all":
            result = browsers.close_all()
        elif action == "switch":
            browsers.get(key or browser_key(a.get("target")))
            result = f"Using {(key or a.get('target') or '').title()} now."
        elif action in ("go_to", "search", "new_tab") and not browsers.has(key):
            url = _search_url(a) if action == "search" else str(a.get("url") or "")
            result = open_in_browser(url, key)
            if url:
                browsers.last_opened_url = normalize_url(url)
        elif action == "search":
            driven = browsers.get(key)
            result = driven.call(lambda s: f"Searched: {s.goto(_search_url(a))}")
        elif action in PAGE_ACTIONS:
            driven = browsers.get(key)
            resume, browsers.last_opened_url = browsers.last_opened_url, ""
            if resume and action not in ("go_to", "new_tab"):
                driven.call(lambda s: s.goto(resume))
            result = driven.call(lambda s: PAGE_ACTIONS[action](s, a))
        else:
            result = (f"I don't know the browser action '{action}'. I can: go_to, search, "
                      + ", ".join(sorted(set(PAGE_ACTIONS) - {"go_to"})) + ", switch, list_browsers, close, close_all.")
    except queue.Empty:
        result = "The browser didn't respond in time."
    except (PageGone, BrowserBusy) as e:
        result = str(e)
    except Exception as e:
        result = ("The page was closed before I could finish." if _is_closed_error(e)
                  else f"The browser step failed: {_reason(e)}")

    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[browser] {str(result)[:80]}")
        except Exception:
            pass
    return str(result)


TOOL = {
    "name": "browser_control",
    "description": "Controls any web browser. Use for: opening websites, searching the web, clicking elements, filling forms, scrolling, screenshots, navigation, any web-based task. Simple open/search requests launch the user's own browser normally (their real profile and logged-in accounts); interactive actions (click, type, fill_form...) use a browser AURON controls. Always pass the 'browser' parameter when the user specifies a browser (e.g. 'open in Edge', 'use Firefox', 'open Chrome').",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "go_to | search | click | type | scroll | fill_form | smart_click | smart_type | get_text | get_url | press | new_tab | close_tab | screenshot | back | forward | reload | switch | list_browsers | close | close_all"},
            "browser": {"type": "STRING", "description": "Target browser: chrome | edge | firefox | opera | brave | vivaldi. Omit to use the current one."},
            "url": {"type": "STRING", "description": "URL for go_to / new_tab action"},
            "query": {"type": "STRING", "description": "Search query for search action"},
            "engine": {"type": "STRING", "description": "Search engine: google | bing | duckduckgo | youtube (default: google)"},
            "selector": {"type": "STRING", "description": "CSS selector for click/type"},
            "text": {"type": "STRING", "description": "Text to click or type"},
            "description": {"type": "STRING", "description": "Element description for smart_click/smart_type, e.g. 'Sign in' or 'search box'"},
            "direction": {"type": "STRING", "description": "up | down for scroll"},
            "amount": {"type": "INTEGER", "description": "Scroll amount in pixels (default: 600)"},
            "key": {"type": "STRING", "description": "Key name for press action (e.g. Enter, Escape, F5)"},
            "path": {"type": "STRING", "description": "Save path for screenshot"},
            "clear_first": {"type": "BOOLEAN", "description": "Replace what's in the field (default: true)"},
            "submit": {"type": "BOOLEAN", "description": "Press Enter after typing"},
        },
        "required": ["action"],
    },
    "handler": browser_control,
}
