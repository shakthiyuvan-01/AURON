"""The WhatsApp drivers against a real browser, showing a page laid out like WhatsApp.

WhatsApp Web runs wherever there is a Chromium. On Windows the same page also stands in
for the Windows app, which is a web page in a window too, and is read through UI Automation.
"""
import http.server
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import urlencode

import pytest

from actions import browser_control
from core import settings_store
from core.whatsapp import labels, web
from core.whatsapp.driver import WhatsAppError
from core.whatsapp.names import EXACT, PARTIAL
from test_browser_recovery import CHROMIUM

PAGE = (Path(__file__).parent / "fake_whatsapp.html").read_bytes()
SETTINGS = {**settings_store.WHATSAPP_DEFAULTS, "launch_wait": 15.0, "search_wait": 4.0}


@pytest.fixture(scope="module")
def server():
    class Handler(http.server.BaseHTTPRequestHandler):
        extra = ""

        def do_GET(self):
            wanted = self.path.partition("?")[2]
            if Handler.extra and "extra=1" not in wanted:       # the page takes its settings from the address
                self.send_response(302)
                self.send_header("Location", "/?" + "&".join(p for p in (Handler.extra, "extra=1", wanted) if p))
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE)

        def log_message(self, *args):
            pass
    running = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    running.handler = Handler
    yield running
    running.shutdown()
    running.server_close()


# ── WhatsApp Web ────────────────────────────────────────────────────────────

@pytest.fixture
def whatsapp(server, monkeypatch, tmp_path):
    """Returns ``open(**page)``: a driver for WhatsApp Web, showing the page with these settings."""
    if not CHROMIUM:
        pytest.skip("no Chromium to drive")
    from playwright.sync_api import BrowserType
    real = BrowserType.launch_persistent_context
    monkeypatch.setattr(BrowserType, "launch_persistent_context", lambda this, folder, **options: real(
        this, folder, headless=True, executable_path=CHROMIUM, args=["--no-sandbox"]))
    monkeypatch.setattr(browser_control, "browsers", browser_control.Browsers())
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(web, "_browser_key", lambda: "chrome")
    monkeypatch.setattr(web, "ADDRESS", f"http://127.0.0.1:{server.server_port}")

    def start(**page):
        server.handler.extra = urlencode(page)
        return web.WebDriver(SETTINGS)
    yield start
    browser_control.browsers.close_all()


def events(driver):
    return driver._run(lambda page: page.evaluate("window.events"))


def test_web_calls_by_voice_and_video_and_hangs_up(whatsapp):
    driver = whatsapp(names="Mum|Dad|Şule Öztürk|राजू|漢字")
    assert not driver.hang_up()                             # nothing is opened only to hang up
    for asked, title, kind in (("mum", "Mum", labels.VOICE), ("Şule Öztürk", "Şule Öztürk", labels.VIDEO),
                               ("राजू", "राजू", labels.VOICE), ("漢字", "漢字", labels.VIDEO)):
        opened = driver.open(asked)
        assert (opened.title, opened.fit) == (title, EXACT)
        assert driver.call(opened.title, kind)
        assert events(driver)[-1] == f"{kind}:{title}"
        assert driver.hang_up() and events(driver)[-1] == "ended"
    assert not any("message" in event for event in events(driver))


def test_web_reports_another_chat_and_several_people(whatsapp):
    assert whatsapp(names="Yusuf Demir|Yusuf Kaya").open("Yusuf").others == ("Yusuf Kaya",)
    browser_control.browsers.close_all()
    opened = whatsapp(names="Mum", opens="Mum and Dad").open("Mum")
    assert (opened.title, opened.fit) == ("Mum and Dad", PARTIAL)


def test_web_one_button_with_a_choice(whatsapp):
    driver = whatsapp(style="menu")
    assert driver.call(driver.open("Mum").title, labels.VIDEO) and events(driver) == ["video:Mum"]


def test_web_unknown_language(whatsapp):
    driver = whatsapp(labels="Zed|Zod|Zud|Zad")
    assert driver.call(driver.open("Mum").title, labels.VOICE) and events(driver) == ["voice:Mum"]


def test_web_opens_a_number(whatsapp):
    driver = whatsapp()
    assert driver.open("Mum", "919876543210").fit == EXACT
    assert driver.open("Raju", "447700900123").title == "+447700900123"
    assert all(ok for ok, _text in driver.check())


def test_web_signed_out_or_gone(whatsapp, server):
    with pytest.raises(WhatsAppError, match="Scan the QR code"):
        whatsapp(signedout=1).open("Mum")
    driver = whatsapp()
    browser_control.browsers.close_all()
    driver.open("Mum")
    with pytest.raises(WhatsAppError, match="not open any more"):
        driver.call("Dad", labels.VOICE)


def test_web_leaves_the_tab_in_use_alone(whatsapp, server):
    driver = whatsapp()
    other = f"http://localhost:{server.server_port}/?extra=1&names=Shop"
    browser_control.browsers.get("chrome").call(lambda b: b.goto(other))
    driver.show()
    assert browser_control.browsers.get("chrome").call(lambda b: b.page().url) == other


# ── The Mac app ─────────────────────────────────────────────────────────────

class Accessibility:
    """macOS' ApplicationServices, for one WhatsApp window kept in dictionaries."""

    kAXValueCGPointType, kAXValueCGSizeType = 1, 2

    def __init__(self):
        self.trusted, self.keyboard, self.pressed = True, True, []
        self.search = self.control("AXTextField", "Search", 60, 50, 300, 30)
        self.rows = self.control("AXGroup", "", 60, 100, 300, 600)
        self.header = self.control("AXGroup", "", 400, 0, 800, 100)
        self.window = self.control("AXWindow", "WhatsApp", 0, 0, 1200, 800, self.search, self.rows, self.header)

    def control(self, role, name, left, top, width, height, *children):
        made = {"AXRole": role, "AXTitle": name, "AXPosition": NS(x=left, y=top), "AXSize": NS(width=width, height=height),
                "AXChildren": list(children)}
        for child in children:
            child["AXParent"] = made
        return made

    def add(self, parent, *children):
        parent["AXChildren"] = list(children)
        for child in children:
            child["AXParent"] = parent

    def AXIsProcessTrusted(self):
        return self.trusted

    def AXUIElementCreateApplication(self, pid):
        return {"AXFocusedWindow": self.window, "AXWindows": [self.window]}

    def AXUIElementSetMessagingTimeout(self, app, seconds):
        pass

    def AXUIElementCopyAttributeValue(self, element, name, _):
        return (0, element[name]) if name in element else (-25212, None)

    def AXUIElementSetAttributeValue(self, element, name, value):
        if self.keyboard:
            element[name] = value

    def AXValueGetValue(self, value, kind, _):
        return True, value

    def AXUIElementPerformAction(self, element, name):
        if "press" not in element:
            return -25206
        self.pressed.append(element["AXTitle"])
        element["press"]()
        return 0


@pytest.fixture
def mac(monkeypatch):
    from core import appidentity, mac_support, mouse_control, screenact
    from core.whatsapp import desktop, driver
    from core.whatsapp.mac import MacDriver
    ax = Accessibility()
    monkeypatch.setitem(sys.modules, "ApplicationServices", ax)
    monkeypatch.setattr(mouse_control, "refusal", lambda: "")
    monkeypatch.setattr(appidentity, "running", lambda name: [NS(pid=7)] if name == "WhatsApp" else [])
    monkeypatch.setattr(appidentity, "focus", lambda window: True)
    monkeypatch.setattr(mac_support, "IS_MAC", True)
    for module in (desktop, driver):
        monkeypatch.setattr(module, "time", NS(monotonic=time.monotonic, sleep=lambda s: time.sleep(0.01)))

    def show_chat(name="Mum"):
        voice, end = (ax.control("AXButton", label, left, 20, 40, 40) for label, left in (("\u200eVoice call", 1000), ("End call", 600)))
        voice["press"] = lambda: ax.add(ax.window, ax.search, ax.rows, ax.header, end)
        end["press"] = lambda: ax.add(ax.window, ax.search, ax.rows, ax.header)
        ax.add(ax.header, ax.control("AXStaticText", name, 420, 25, 100, 20), voice, ax.control("AXButton", "Search", 1060, 20, 40, 40))

    def type_text(text, **how):
        assert how == {"clear_first": True, "paste": True} and ax.search["AXFocused"]
        row = ax.control("AXCell", "", 60, 100, 300, 60, ax.control("AXStaticText", "Mum", 100, 110, 80, 20))
        row["press"] = show_chat
        ax.add(ax.rows, row)
        return screenact.Act(True)
    monkeypatch.setattr(screenact, "type_text", type_text)
    monkeypatch.setattr(mac_support, "open_with", lambda link: show_chat("+91 98765 43210") or link == "whatsapp://send?phone=919876543210")
    ax.driver = MacDriver({**SETTINGS, "search_wait": 0.5, "launch_wait": 0.5})
    return ax


def test_mac_searches_calls_and_hangs_up(mac):
    opened = mac.driver.open("mum")
    assert (opened.title, opened.fit) == ("Mum", EXACT)
    assert mac.driver.call("Mum", labels.VOICE) and mac.driver.hang_up()
    assert [name.strip("\u200e") for name in mac.pressed] == ["", "Voice call", "End call"]
    assert "video" in str(pytest.raises(WhatsAppError, mac.driver.call, "Mum", labels.VIDEO).value)


def test_mac_opens_a_number(mac):
    assert mac.driver.open("Raju", "919876543210").title == "+91 98765 43210"


def test_mac_types_only_into_the_search_box(mac):
    mac.keyboard = False
    with pytest.raises(WhatsAppError, match="cursor"):
        mac.driver.open("Mum")
    assert mac.rows["AXChildren"] == []


def test_mac_says_what_is_missing(mac, monkeypatch):
    from core import appidentity
    mac.add(mac.window, mac.header)
    with pytest.raises(WhatsAppError, match="signed in"):
        mac.driver.open("Mum")
    monkeypatch.setattr(appidentity, "running", lambda name: [])
    monkeypatch.setattr("actions.open_app.launch", lambda name: "")
    with pytest.raises(WhatsAppError, match="did not open"):
        mac.driver.open("Mum")
    mac.trusted = False
    with pytest.raises(WhatsAppError, match="Accessibility"):
        mac.driver.open("Mum")


# ── The Windows app ─────────────────────────────────────────────────────────

@pytest.fixture
def window(server, monkeypatch, tmp_path):
    """The page in a window called WhatsApp, as the Windows app is. Returns a function that reads its title."""
    from core import appidentity, mouse_control, screenview
    chrome = browser_control.find_browser("chrome") or browser_control.find_browser("edge")
    if not chrome:
        pytest.skip("no browser to show the page in")
    server.handler.extra = urlencode({"names": "Mum|Dad|Şule Öztürk"})
    program = subprocess.Popen([chrome, f"--app=http://127.0.0.1:{server.server_port}/", f"--user-data-dir={tmp_path}",
                                "--no-first-run", "--no-default-browser-check", "--window-size=1200,800"])
    monkeypatch.setattr(appidentity, "_own_pids", lambda: {os.getpid()})
    monkeypatch.setattr(screenview, "is_own_pid", lambda pid: pid == os.getpid())
    monkeypatch.setattr("core.confirm.pending_title", lambda: "")
    mouse_control.set_enabled(True)
    yield lambda: [title for _h, _pid, title in appidentity._windows_top_level() if title.startswith("WhatsApp")]
    mouse_control.set_enabled(False)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(program.pid)], capture_output=True)


def _becomes(window, title):
    """Windows shows a page's new title a moment after the page has changed."""
    end = time.monotonic() + 5
    while window() != [title] and time.monotonic() < end:
        time.sleep(0.1)
    return window() == [title] or window()


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_windows_calls_through_ui_automation(window):
    from core.whatsapp.windows import WindowsDriver
    end = time.monotonic() + 20
    while not window() and time.monotonic() < end:
        time.sleep(0.2)
    with WindowsDriver({**SETTINGS, "app_name": "WhatsApp", "launch_wait": 20.0}, print) as driver:
        try:
            opened = driver.open("Şule Öztürk")
        except WhatsAppError:
            print(*driver.read(), sep="\n")                 # shown when the test fails
            raise
        assert (opened.title, opened.fit) == ("Şule Öztürk", EXACT)
        assert driver.call(opened.title, labels.VOICE)
        assert _becomes(window, "WhatsApp voice:Şule Öztürk") is True
        assert driver.hang_up()
        assert _becomes(window, "WhatsApp ended") is True
        assert all(ok for ok, _text in driver.check())
