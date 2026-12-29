"""Starting twice, and leaving nothing behind when AURON closes."""
import os
import subprocess
import sys
import textwrap
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))

from core import lifecycle  # noqa: E402

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


class HelperTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(lifecycle, "_children", [])
        patch.start()
        self.addCleanup(patch.stop)

    def test_programs_and_their_children_are_ended(self):
        import psutil
        parent = lifecycle.track(subprocess.Popen(
            [sys.executable, "-c", "import subprocess, sys, time;"
             "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(60)"]))
        self.addCleanup(parent.kill)
        deadline = time.monotonic() + 10
        while not (family := psutil.Process(parent.pid).children()) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(family)
        lifecycle.stop_helpers()
        self.assertIsNotNone(parent.poll())
        self.assertEqual(psutil.wait_procs(family, timeout=5)[1], [])

    def test_closing_never_waits_for_a_stuck_helper(self):
        lifecycle.track(mock.Mock(poll=lambda: None, pid=-1, terminate=lambda: time.sleep(5)))
        started = time.monotonic()
        lifecycle.stop_helpers(timeout=0.3)
        self.assertLess(time.monotonic() - started, 2)


@unittest.skipUnless(__import__("importlib.util").util.find_spec("PyQt6"), "needs PyQt6")
class SingleInstanceTests(unittest.TestCase):
    def setUp(self):
        self.name = f"auron-test-{uuid.uuid4().hex[:8]}"
        self.addCleanup(lambda: lifecycle.SingleInstance(self.name).path.unlink(missing_ok=True))

    def first(self, body: str) -> subprocess.Popen:
        """Another AURON in its own process, holding the lock."""
        code = textwrap.dedent("""
            import sys, os, time
            sys.path.insert(0, sys.argv[1])
            from PyQt6.QtCore import QCoreApplication, QTimer
            from core.lifecycle import SingleInstance
            app = QCoreApplication([])
            one = SingleInstance(sys.argv[2])
            assert one.acquire(0)
        """) + textwrap.dedent(body)
        proc = subprocess.Popen([sys.executable, "-c", code, str(APP), self.name],
                                stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        return proc

    def test_second_start_shows_the_first_window(self):
        first = self.first("""
            one.listen(lambda: print("shown", flush=True))
            print("ready", flush=True)
            app.exec()
        """)
        self.assertFalse(lifecycle.SingleInstance(self.name).acquire(5))
        self.assertEqual(first.stdout.readline().strip(), "shown")

    def test_waits_for_one_that_is_closing(self):
        self.first("""
            print("ready", flush=True)
            time.sleep(1)
            os._exit(0)
        """)
        second = lifecycle.SingleInstance(self.name)
        self.assertTrue(second.acquire(10))
        self.assertIsNotNone(second._file)       # it really holds the lock now
        second._file.close()

    def test_a_crash_does_not_block_the_next_start(self):
        self.first("print('ready', flush=True); time.sleep(60)").kill()
        second = lifecycle.SingleInstance(self.name)
        self.assertTrue(second.acquire(5))
        self.assertIsNotNone(second._file)
        second._file.close()

    def test_a_stuck_one_does_not_block_the_next_start(self):
        self.first("print('ready', flush=True); time.sleep(60)")
        self.assertTrue(lifecycle.SingleInstance(self.name).acquire(0.5))

    def test_can_be_switched_off(self):
        with mock.patch.dict(os.environ, {"AURON_ALLOW_MULTIPLE": "1"}):
            self.assertTrue(lifecycle.SingleInstance(self.name).acquire(0))


if __name__ == "__main__":
    unittest.main()
