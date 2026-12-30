"""Opening pages, and clicking, typing and reading in the browser AURON drives (a pretend page, no real browser)."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import browser_control as bc  # noqa: E402


class TimeoutError_(Exception):
    pass


TimeoutError_.__name__ = "TimeoutError"


class Spot:
    """What a Playwright locator found: nothing, or one element."""

    def __init__(self, page, name, there):
        self.page, self.name, self.there = page, name, there

    @property
    def first(self):
        return self

    def count(self):
        return int(self.there)

    def _do(self, what, *value):
        if self.name in self.page.blocked:
            raise TimeoutError_("Timeout 5000ms exceeded")
        if not self.there:
            raise RuntimeError("no element")
        self.page.done.append((what, self.name, *value))

    def click(self, timeout=0):
        self._do("click")

    def fill(self, text, timeout=0):
        self._do("fill", text)

    def press_sequentially(self, text, delay=0):
        self._do("keys", text)

    def press(self, key):
        self._do("press", key)


class Page:
    def __init__(self):
        self.url, self.there, self.blocked, self.done, self.closed, self.replies = "about:blank", set(), set(), [], False, []
        self.mouse = NS(wheel=lambda x, y: self.done.append(("wheel", y)))
        self.keyboard = NS(press=lambda key: self.done.append(("key", key)))

    def _spot(self, name):
        return Spot(self, name, name in self.there)

    def get_by_role(self, role, name=None):
        return self._spot(f"{role}:{name}" if name else role)

    def get_by_text(self, text, exact=False):
        return self._spot(f"text:{text}")

    def get_by_label(self, text):
        return self._spot(f"label:{text}")

    def get_by_placeholder(self, text):
        return self._spot(f"placeholder:{text}")

    def locator(self, selector):
        return self._spot(selector)

    def click(self, selector, timeout=0):
        self._spot(selector)._do("click")

    def goto(self, url, **_):
        reply = self.replies.pop(0) if self.replies else 200
        if isinstance(reply, Exception):
            raise reply
        self.url = url
        return NS(status=reply)

    def inner_text(self, selector, timeout=0):
        return "Welcome to the shop"

    def title(self):
        return "Shop"

    def screenshot(self, path):
        Path(path).write_bytes(b"png")

    def is_closed(self):
        return self.closed

    def close(self):
        self.closed = True

    def wait_for_timeout(self, ms):
        if self.closed:
            raise RuntimeError("Target page, context or browser has been closed")

    def go_back(self, timeout=0):
        self.url = "https://before.com"
    go_forward = reload = go_back


@pytest.fixture()
def web(monkeypatch):
    """``web(action, ...)`` runs one browser step on ``web.page``."""
    pages = [Page()]

    def new_page():
        pages.append(Page())
        return pages[-1]
    context = NS(new_page=new_page, close=lambda: None)
    context.pages = pages

    def launch(self):
        self._context, self._pw = context, NS(stop=lambda: None)
        self._page = next(p for p in pages if not p.closed) if any(not p.closed for p in pages) else new_page()
    monkeypatch.setattr(bc.DrivenBrowser, "_launch", launch)
    monkeypatch.setattr(bc, "browsers", bc.Browsers())
    monkeypatch.setattr(bc, "default_browser", lambda: "chrome")

    def do(action, **parameters):
        return bc.browser_control({"action": action, **parameters})
    do.pages, do.page = pages, pages[0]
    yield do
    bc.browsers.close_all(timeout=2)


def test_clicking_finds_a_button_a_link_or_text(web):
    web.page.there |= {"button:Buy", "text:Terms", "#pay"}
    assert web("click", text="Buy") == 'Clicked "Buy".'
    assert web("smart_click", description="Terms") == 'Clicked "Terms".'
    assert web("click", selector="#pay") == "Clicked #pay."
    assert [name for _, name in web.page.done] == ["button:Buy", "text:Terms", "#pay"]
    assert web("click") == "What should I click?" and "couldn't find \"Ghost\"" in web("click", text="Ghost")
    web.page.blocked.add("button:Buy")
    assert "couldn't click it" in web("click", text="Buy")


def test_typing_into_the_right_box(web):
    web.page.there |= {"label:Email", ":focus", "#code"}
    web("type", description="Email", text="a@b.com", submit=True)
    web("type", selector="#code", text="42", clear_first=False)
    web("type", text="hello")
    assert web.page.done == [("fill", "label:Email", "a@b.com"), ("press", "label:Email", "Enter"),
                             ("keys", "#code", "42"), ("fill", ":focus", "hello")]
    assert "couldn't find a box for \"Phone\"" in web("type", description="Phone", text="1")
    web.page.there.clear()
    assert "No box is selected" in web("type", text="x")


def test_filling_a_form_names_what_is_missing(web):
    web.page.there |= {"label:Name", "#city", "placeholder:Phone"}
    said = web("fill_form", fields={"Name": "Yuvan", "#city": "Chennai", "Phone": 1, "Age": 9})
    assert said == "Filled 3 field(s). Couldn't find: Age."
    assert ("fill", "placeholder:Phone", "1") in web.page.done


def test_reading_scrolling_and_moving_around(web, tmp_path):
    assert web("get_text") == "Shop\nabout:blank\n\nWelcome to the shop" and web("get_url") == "about:blank"
    web("scroll", direction="up")
    web("scroll", amount=50)
    assert web("press", key="F5") == "Pressed F5." and web.page.done == [("wheel", -600), ("wheel", 50), ("key", "F5")]
    assert web("back") == "Now on https://before.com."
    assert web("screenshot", path=str(tmp_path / "s.png")).endswith("s.png.") and (tmp_path / "s.png").exists()
    assert "don't know the browser action 'dance'" in web("dance")


def test_tabs_are_opened_closed_and_the_last_one_used(web):
    web("get_url")
    assert web("new_tab", url="b.com") == "Opened https://b.com." and web("get_url") == "https://b.com"
    assert web("new_tab") == "Opened a new tab."
    assert web("close_tab") == "Closed the tab." and web("get_url") == "https://b.com"
    for page in web.pages:
        page.closed = True
    assert "has been closed. Tell me which page" in web("get_url")
    assert web("go_to", url="c.com") == "Opened https://c.com."


def test_pages_that_do_not_load(web):
    web("get_url")
    web.page.replies = [404, TimeoutError_("Timeout"), RuntimeError("net::ERR_NAME_NOT_RESOLVED at x"),
                        RuntimeError("interrupted by another navigation"), 200, RuntimeError("")]
    assert "answered with error 404" in web("go_to", url="a.com")
    assert "hasn't finished loading" in web("go_to", url="a.com")
    assert "address doesn't exist" in web("go_to", url="a.com")
    assert web("search", query="green tea", engine="bing") == "Searched: https://www.bing.com/search?q=green+tea"
    assert web("go_to", url="a.com") == "The browser step failed: RuntimeError"


def test_browsers_are_listed_switched_and_closed(web):
    assert web("list_browsers") == "I'm not controlling any browser right now." and "no browser of mine" in web("close")
    assert web("switch", browser="Microsoft Edge") == "Using Edge now."
    web("get_url", browser="chrome")
    assert web("list_browsers") == "Browsers I'm controlling: Edge, Chrome (in use)"
    assert web("close") == "Closed Chrome." and web("close_all") == "Closed Edge."
    assert web("close_all") == "No browser of mine was open."


def test_opening_a_page_uses_the_persons_own_browser(web, monkeypatch):
    opened, started, log = [], [], []
    monkeypatch.setattr(bc.sys, "platform", "linux")
    monkeypatch.setattr(bc.webbrowser, "open", lambda url, new: opened.append(url))
    monkeypatch.setattr(bc.subprocess, "Popen", lambda args, **k: started.append(args))
    monkeypatch.setattr(bc.shutil, "which", lambda exe: "/bin/firefox" if exe == "firefox.exe" else None)
    assert bc.browser_control({"action": "go_to", "url": "youtube"}, player=NS(write_log=log.append)) == "Opened https://youtube.com."
    assert opened == ["https://youtube.com"] and log == ["[browser] Opened https://youtube.com."]
    assert web("get_url") == "https://youtube.com"                 # the driven window picks up from there
    assert web("go_to", url="a.com", browser="Firefox") == "Opened https://a.com in Firefox."
    assert started == [["/bin/firefox", "https://a.com"]]
    assert "Opera isn't installed, so I used your default" in web("search", query="tea", browser="opera")
    assert bc.open_in_browser("", "opera") == "Opera isn't installed."
    assert bc.open_in_browser("", "firefox") == "Opened Firefox."
    assert bc.open_in_browser("") == "I couldn't find a browser to open."
    assert bc.find_browser("netscape") is None


@pytest.mark.parametrize("typed, url", [
    ("", ""), ("youtube", "https://youtube.com"), ("green tea", "https://www.google.com/search?q=green+tea"),
    ("a.com/x", "https://a.com/x"), ("http://a.com", "http://a.com"), ("about:blank", "about:blank")])
def test_what_was_typed_becomes_an_address(typed, url):
    assert bc.normalize_url(typed) == url


def test_browsers_on_a_mac(monkeypatch):
    from core import mac_support
    monkeypatch.setattr(bc.sys, "platform", "darwin")
    monkeypatch.setattr(mac_support, "find_app_path", lambda name: "/Applications/Firefox.app" if name == "Firefox" else None)
    assert Path(bc.find_browser("firefox")).parts[-3:] == ("Contents", "MacOS", "Firefox") and bc.find_browser("chrome") is None
    monkeypatch.setattr(mac_support, "default_browser_id", lambda: "org.mozilla.firefox")
    assert bc.default_browser() == "firefox"
    monkeypatch.setattr(mac_support, "default_browser_id", lambda: "")
    assert bc.default_browser() == "safari"


def test_only_auron_s_own_browser_is_ended(monkeypatch, tmp_path):
    import psutil
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    ended = []
    mine = f"--user-data-dir={bc.DrivenBrowser.profile_dir('chrome')}"
    monkeypatch.setattr(psutil, "process_iter", lambda fields: [
        NS(info={"cmdline": line}, kill=lambda line=line: ended.append(line)) for line in (["chrome"], ["chrome", mine], None)])
    bc.DrivenBrowser._kill(NS(profile_dir=bc.DrivenBrowser.profile_dir, key="chrome"))
    assert ended == [["chrome", mine]]


def test_a_missing_package_says_how_to_get_it():
    assert "Run Setup AURON again" in bc._reason(ModuleNotFoundError("No module named 'playwright'"))
