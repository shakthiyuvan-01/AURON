"""Offline tests for AI-planned desktop tasks: what a plan may contain, and that
nothing runs before the user confirms it on screen."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import desktop  # noqa: E402
from core import confirm  # noqa: E402


class DesktopPlanCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.desktop = self.home / "Desktop"
        self.desktop.mkdir()
        (self.home / "secret.txt").write_text("secret")
        (self.desktop / "a.txt").write_text("hello")

        self.shown = []
        self.log = []
        self.reply = "[]"
        for patcher in (
            mock.patch.object(desktop, "_get_desktop", lambda: self.desktop),
            mock.patch.object(desktop, "_ask_gemini_for_desktop_plan", lambda task: self.reply),
            mock.patch.object(confirm, "_pending", None),
            mock.patch.object(confirm, "_show_cb", lambda title, detail: self.shown.append(detail)),
            mock.patch.object(confirm, "_hide_cb", None),
            mock.patch.object(confirm, "_log_cb", self.log.append),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def ask(self, steps, action="task", task="do it"):
        self.reply = steps if isinstance(steps, str) else json.dumps(steps)
        return desktop.desktop_control({"action": action, "task": task})

    def confirm_and_wait(self):
        before = len(self.log)
        confirm.resolve(True)
        for _ in range(200):
            if len(self.log) > before:
                return self.log[-1]
            time.sleep(0.01)
        self.fail("the confirmed plan never finished")

    def assertRefused(self, steps):
        result = self.ask(steps)
        self.assertIn("Nothing was done", result)
        self.assertEqual(self.shown, [])
        self.assertEqual(confirm.pending_title(), "")


class RefusalTests(DesktopPlanCase):
    def test_python_is_never_executed(self):
        marker = self.home / "ran"
        for code in (
            f"open({str(marker)!r}, 'w')",
            f"os_path.os.system('touch {marker}')",
            "().__class__.__base__.__subclasses__()",
            "ctypes.windll.kernel32.ExitProcess(0)",
            "```python\nprint('hi')\n```",
        ):
            with self.subTest(code=code):
                self.assertRefused(code)
        self.assertFalse(marker.exists())

    def test_no_interpreter_entry_points_left(self):
        source = Path(desktop.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^[^#\n]*\b(exec|eval|compile)\(")

    def test_unknown_or_malformed_steps(self):
        for steps in (
            "", "null", "UNSAFE", [], {}, ["copy"], [None],
            [{"step": "delete", "name": "a.txt"}],
            [{"step": ["copy"]}],
            [{"step": "create_folder"}],
            [{"step": "create_folder", "name": 5}],
            [{"step": "list_desktop", "path": "/"}],
            [{"step": "shortcut", "name": "win+r"}],
            [{"step": "shortcut", "name": ["show_desktop"]}],
            [{"step": "list_desktop"}] * (desktop._MAX_STEPS + 1),
        ):
            with self.subTest(steps=steps):
                self.assertRefused(steps)

    def test_paths_outside_the_desktop(self):
        for name in (
            "../secret.txt", "..\\secret.txt", "x/../../secret.txt", ".", "",
            str(self.home / "secret.txt"), "~/secret.txt", "C:\\Windows\\win.ini",
            "C:x", "\\\\server\\share\\x", "//server/share/x", "a.txt:stream",
            "a\nb", "invoice\u202egpj.exe", "x" * 500,
        ):
            with self.subTest(name=name):
                self.assertRefused([{"step": "copy", "source": name, "destination": "b"}])
                self.assertRefused([{"step": "copy", "source": "a.txt", "destination": name}])
                self.assertRefused([{"step": "create_folder", "name": name}])

    def test_one_bad_step_refuses_the_whole_plan(self):
        self.assertRefused([{"step": "create_folder", "name": "ok"}, {"step": "run"}])
        self.assertFalse((self.desktop / "ok").exists())

    def test_link_that_leaves_the_desktop(self):
        try:
            (self.desktop / "link").symlink_to(self.home)
        except OSError:
            self.skipTest("this account cannot create links")
        self.assertRefused([{"step": "copy", "source": "link/secret.txt", "destination": "b"}])


class ConfirmationTests(DesktopPlanCase):
    STEPS = [{"step": "create_folder", "name": "New"},
             {"step": "copy", "source": "a.txt", "destination": "New"}]

    def test_waits_for_confirm_and_shows_the_real_steps(self):
        self.assertIn("[CONFIRMATION_PENDING]", self.ask(self.STEPS))
        self.assertFalse((self.desktop / "New").exists())
        self.assertIn("1. Create the folder 'New'", self.shown[0])
        self.assertIn("2. Copy 'a.txt' to 'New'", self.shown[0])
        self.confirm_and_wait()
        self.assertEqual((self.desktop / "New" / "a.txt").read_text(), "hello")

    def test_cancel_does_nothing(self):
        self.ask(self.STEPS)
        confirm.resolve(False)
        time.sleep(0.05)
        self.assertFalse((self.desktop / "New").exists())

    def test_unrecognised_action_cannot_skip_the_dialog(self):
        for action in ("tidy up", ""):
            with self.subTest(action=action):
                self.assertIn("[CONFIRMATION_PENDING]", self.ask(self.STEPS, action=action))
                self.assertFalse((self.desktop / "New").exists())
                confirm.resolve(False)

    def test_refuses_without_an_interface(self):
        with mock.patch.object(confirm, "_show_cb", None):
            self.assertIn("not done it", self.ask(self.STEPS))
        self.assertFalse((self.desktop / "New").exists())

    def test_agent_executor_uses_the_same_dialog(self):
        try:
            from core.agent.executor import _call_tool
        except ImportError as e:
            self.skipTest(str(e))
        self.reply = json.dumps(self.STEPS)
        result = _call_tool("desktop_control", {"action": "task", "task": "x"}, None)
        self.assertIn("[CONFIRMATION_PENDING]", result)
        self.assertIn("Create the folder 'New'", self.shown[0])


class RunTests(DesktopPlanCase):
    def test_copy_never_overwrites(self):
        (self.desktop / "b.txt").write_text("keep")
        result = desktop._run_plan([{"step": "copy", "source": "a.txt", "destination": "b.txt"},
                                    {"step": "create_folder", "name": "later"}])
        self.assertIn("Stopped at step 1 of 2", result)
        self.assertEqual((self.desktop / "b.txt").read_text(), "keep")
        self.assertFalse((self.desktop / "later").exists())

    def test_folder_cannot_be_copied_into_itself(self):
        (self.desktop / "box").mkdir()
        self.assertIn("into itself", desktop._run_plan(
            [{"step": "copy", "source": "box", "destination": "box/inner"}]))

    def test_copying_a_folder_leaves_out_links_to_elsewhere(self):
        (self.desktop / "box").mkdir()
        (self.desktop / "box" / "ok.txt").write_text("ok")
        try:
            (self.desktop / "box" / "leak").symlink_to(self.home / "secret.txt")
        except OSError:
            self.skipTest("this account cannot create links")
        desktop._run_plan([{"step": "copy", "source": "box", "destination": "box2"}])
        self.assertEqual([p.name for p in (self.desktop / "box2").iterdir()], ["ok.txt"])

    def test_path_is_checked_again_when_it_runs(self):
        steps = desktop._parse_plan(json.dumps(
            [{"step": "copy", "source": "sub/secret.txt", "destination": "b"}]))
        try:
            (self.desktop / "sub").symlink_to(self.home)
        except OSError:
            self.skipTest("this account cannot create links")
        self.assertIn("outside the desktop", desktop._run_plan(steps))
        self.assertFalse((self.desktop / "b").exists())

    def test_shortcut_sends_only_the_fixed_keys(self):
        fake = mock.Mock()
        with mock.patch.object(desktop, "_PYAUTOGUI", True), \
                mock.patch.object(desktop, "pyautogui", fake, create=True), \
                mock.patch.object(desktop, "_OS", "Windows"):
            desktop._run_plan([{"step": "shortcut", "name": "show_desktop"}])
        fake.hotkey.assert_called_once_with("win", "d")

    def test_read_only_steps(self):
        result = desktop._run_plan([{"step": s} for s in ("list_desktop", "desktop_stats", "disk_usage")])
        self.assertIn("a.txt", result)
        self.assertIn("GB free", result)
        self.assertNotIn("Stopped", result)


if __name__ == "__main__":
    unittest.main()
