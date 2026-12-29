"""Browser automation failures, against a real Chromium when one is available.

The timeout tests need no browser. For the others set AURON_TEST_CHROMIUM to a
Chromium or Chrome executable (or let Playwright's own one be found).
"""
import http.server
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import browser_control as bc  # noqa: E402

PAGE = (b"<title>Shop</title><button onclick=\"document.title='bought'\">Buy</button>"
        b"<button disabled>Pay</button><input aria-label=Name>")


def chromium() -> str:
    for path in (os.environ.get("AURON_TEST_CHROMIUM", ""), "/opt/pw-browsers/chromium"):
        if path and Path(path).is_file():
            return path
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            return p.chromium.executable_path if Path(p.chromium.executable_path).is_file() else ""
    except Exception:
        return ""


def do(action, **kw):
    return bc.browser_control({"action": action, **kw})


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.object(bc, "browsers", bc.Browsers()),
                      mock.patch.dict(os.environ, {"LOCALAPPDATA": folder.name}),
                      mock.patch.dict(bc.PAGE_ACTIONS)):
            patch.start()
            self.addCleanup(patch.stop)


class TimeoutTests(Base):
    def test_a_step_that_was_given_up_on_never_runs_later(self):
        ran = []
        bc.PAGE_ACTIONS["hang"] = lambda s, a: time.sleep(1.0)
        bc.PAGE_ACTIONS["mark"] = lambda s, a: ran.append(1) or "marked"
        with mock.patch.object(bc, "_CALL_TIMEOUT", 0.2), mock.patch.object(bc, "_BUSY_WAIT", 0.2):
            self.assertIn("didn't respond", do("hang", browser="chrome"))
            self.assertIn("still busy", do("mark"))
            time.sleep(1.2)
            self.assertEqual(ran, [])
            self.assertEqual(do("mark"), "marked")

    def test_an_error_without_a_message_is_still_reported(self):
        def boom(s, a):
            raise ValueError()
        bc.PAGE_ACTIONS["boom"] = boom
        self.assertIn("ValueError", do("boom", browser="chrome"))


CHROMIUM = chromium()


@unittest.skipUnless(CHROMIUM, "no Chromium to drive")
class RealBrowserTests(Base):
    @classmethod
    def setUpClass(cls):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(404 if self.path == "/missing" else 200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(PAGE)

            def log_message(self, *args):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        super().setUp()
        from playwright.sync_api import BrowserType
        real = BrowserType.launch_persistent_context
        self.fail_launch = False

        def launch(this, folder, **options):
            if self.fail_launch:
                raise RuntimeError("launch refused")
            return real(this, folder, headless=True, executable_path=CHROMIUM, args=["--no-sandbox"])

        patch = mock.patch.object(BrowserType, "launch_persistent_context", launch)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: bc.browsers.close_all())

    def open(self):
        do("get_url", browser="chrome")
        self.assertEqual(do("go_to", url=self.url), f"Opened {self.url}.")

    def test_works_again_after_a_failed_launch(self):
        self.fail_launch = True
        self.assertIn("launch refused", do("get_url", browser="chrome"))
        self.fail_launch = False
        self.assertEqual(do("get_url"), "about:blank")

    def test_recovers_when_the_person_closes_the_window(self):
        self.open()
        bc.browsers.get().call(lambda s: s._context.close())
        self.assertIn("has been closed", do("click", text="Buy"))
        self.assertEqual(do("go_to", url=self.url), f"Opened {self.url}.")
        self.assertEqual(do("click", text="Buy"), 'Clicked "Buy".')

    def test_recovers_when_the_browser_crashes(self):
        self.open()
        bc.browsers.get()._kill()
        time.sleep(0.5)
        self.assertEqual(do("go_to", url=self.url), f"Opened {self.url}.")

    def test_recovers_when_the_tab_is_closed(self):
        self.open()
        bc.browsers.get().call(lambda s: s._page.close())
        self.assertIn("has been closed", do("get_text"))
        self.assertEqual(do("go_to", url=self.url), f"Opened {self.url}.")

    def test_continues_in_the_tab_that_is_left(self):
        self.open()
        do("new_tab", url=self.url + "second")
        self.assertEqual(do("close_tab"), "Closed the tab.")
        self.assertEqual(do("get_url"), self.url)

    def test_failed_address_is_explained_and_the_next_one_opens(self):
        self.open()
        self.assertIn("doesn't exist", do("go_to", url="http://nope.invalid"))
        self.assertEqual(do("go_to", url=self.url), f"Opened {self.url}.")

    def test_error_pages_are_not_reported_as_opened(self):
        self.open()
        self.assertIn("error 404", do("go_to", url=self.url + "missing"))

    def test_missing_disabled_and_unfocused_targets(self):
        self.open()
        self.assertIn("couldn't find", do("click", text="Nope"))
        self.assertIn("No box is selected", do("type", text="hi"))
        self.assertIn("greyed out", do("click", text="Pay"))


if __name__ == "__main__":
    unittest.main()
