"""Features that used to be Windows-only: workspaces, microphone, apps, calls, notes."""
import json
import os
import subprocess
import sys
import types
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
if sys.platform.startswith("linux"):
    sys.modules.setdefault("mouseinfo", None)
try:
    import sounddevice  # noqa: F401
except (ImportError, OSError):
    sys.modules["sounddevice"] = types.SimpleNamespace(OutputStream=object, InputStream=object)

from core import audio_devices, call_intents, mac_support, mic_recovery, mouse_control  # noqa: E402
from core import platform_support, workspace_snapshots as snaps  # noqa: E402

ON_MAC = sys.platform == "darwin"


def app(title, bundle, pid=900):
    return {"name": title.lower(), "title": title, "bundle_id": bundle, "pid": pid,
            "exe_path": f"/Applications/{title}.app"}


class WorkspaceTests(unittest.TestCase):
    """Saving and restoring on macOS, with the system calls replaced."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.opened = []
        self.running = [app("Notes", "com.apple.Notes"), app("Safari", "com.apple.Safari"),
                        app("Finder", "com.apple.finder"), app("AURON", "com.auron.assistant")]
        for target, name, value in (
            (mac_support, "IS_MAC", True),
            (mac_support, "open_apps", lambda: self.running),
            (mac_support, "open_with", lambda *a, **k: self.opened.append(a) or True),
            (mac_support, "safari_tabs", lambda: ["https://example.com/a"]),
            (snaps, "get_user_data_dir", lambda: self.home),
            (snaps.Path, "home", classmethod(lambda cls: self.home)),
        ):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_saves_apps_and_tabs_without_finder_or_auron(self):
        sessions = self.home / "Library/Application Support/Google/Chrome/Default/Sessions"
        sessions.mkdir(parents=True)
        (sessions / "Session_1").write_bytes(b"\0\1https://chrome.example/page\0")
        entry = snaps.save("study")
        self.assertEqual([a["title"] for a in entry["apps"]], ["Notes", "Safari"])
        self.assertEqual(entry["chrome_tabs"], ["https://chrome.example/page"])
        self.assertEqual(entry["safari_tabs"], ["https://example.com/a"])

    def test_safari_is_not_started_just_to_ask_for_tabs(self):
        self.running = [app("Notes", "com.apple.Notes")]
        self.assertEqual(snaps.save("x")["safari_tabs"], [])

    def test_restore_opens_only_what_is_missing(self):
        snaps.save("study")
        self.running = [app("Notes", "com.apple.Notes")]
        out = snaps.workspace_snapshot({"action": "restore", "name": "study"})
        self.assertEqual(self.opened, [("-b", "com.apple.safari", "https://example.com/a")])
        self.assertEqual(out, "Restored 'study': Safari (1 tabs).")

    def test_failed_opens_are_not_reported_as_restored(self):
        snaps.save("study")
        self.running = []
        with mock.patch.object(mac_support, "open_with", lambda *a, **k: False):
            self.assertEqual(snaps.restore("study")["opened"], [])

    @unittest.skipIf(os.name == "nt", "POSIX paths")
    def test_vscode_folders_keep_their_leading_slash(self):
        project = self.home / "my project"
        project.mkdir()
        storage = self.home / "Library/Application Support/Code/User/globalStorage/storage.json"
        storage.parent.mkdir(parents=True)
        uri = project.as_uri()
        storage.write_text(json.dumps({"profileAssociations": {"workspaces": {uri: "x"}}}))
        self.assertEqual(snaps.vscode_folders(), [str(project)])


class MicrophoneTests(unittest.TestCase):
    def convert(self, rate, chunk, channels=1, tone=440):
        n = np.arange(rate)
        wave = (8000 * np.sin(2 * np.pi * tone * n / rate)).astype(np.int16)
        frames = np.repeat(wave[:, None], channels, axis=1)
        conv = audio_devices._RateConverter(rate, 16000, 1024)
        blocks = [b for i in range(0, rate, chunk) for b in conv.convert(frames[i:i + chunk])]
        self.assertTrue(all(len(b) == 2048 for b in blocks))
        return np.frombuffer(b"".join(blocks), np.int16)

    def test_other_rates_become_16_khz(self):
        for rate in (8000, 24000, 44100, 48000):
            with self.subTest(rate=rate):
                out = self.convert(rate, 480, channels=2)
                self.assertGreater(out.size, 14000)
                peak = np.argmax(np.abs(np.fft.rfft(out))) * 16000 / out.size
                self.assertAlmostEqual(peak, 440, delta=2)
                self.assertAlmostEqual(np.abs(out[2000:]).max(), 8000, delta=250)

    def test_block_borders_make_no_difference(self):
        a, b = self.convert(44100, 441), self.convert(44100, 1777)
        size = min(a.size, b.size)
        self.assertLessEqual(np.abs(a[:size].astype(int) - b[:size]).max(), 1)

    def test_sound_too_high_for_16_khz_is_removed(self):
        out = self.convert(48000, 480, tone=12000)
        self.assertLess(np.abs(out[200:]).max(), 400)

    def test_uses_the_microphones_own_rate_when_16_khz_is_refused(self):
        made = []

        class Stream:
            active = True

            def __init__(self, samplerate, callback, channels, **_):
                if samplerate == 16000:
                    raise OSError("Invalid sample rate")
                made.append((samplerate, channels))
                self.callback = callback

            def start(self):
                self.callback(np.ones((48000, 1), np.int16), 48000, None, None)

        got = []
        mic = audio_devices.MicStream(callback=lambda data, *a: got.append(data))
        info = {"default_samplerate": 48000.0, "max_input_channels": 1}
        with mock.patch.object(audio_devices.sd, "InputStream", Stream, create=True), \
                mock.patch.object(audio_devices.sd, "query_devices", lambda *a: info, create=True):
            mic.start()
        self.assertEqual(made, [(48000, 1)])
        self.assertGreater(len(got), 10)

    def test_follows_a_new_default_microphone(self):
        mic = audio_devices.MicStream(callback=lambda *a: None)
        mic._pa_stream = types.SimpleNamespace(active=True)
        with mock.patch.object(audio_devices, "_listed_default", 5), \
                mock.patch.object(mac_support, "default_input_device", lambda: 9):
            self.assertEqual(mic.problem(), audio_devices.DEFAULT_CHANGED)
            with audio_devices.in_use():          # a rescan would be refused now
                self.assertEqual(mic.problem(), "")

    def test_switching_microphone_is_not_reported_as_a_fault(self):
        r = mic_recovery.Recovery()
        r.heard()
        kind, wait, message = r.failed(mic_recovery.MicrophoneChanged("x"), 100)
        self.assertEqual((kind, message), ("mic", ""))
        self.assertLess(wait, 1)
        self.assertTrue(r.heard())                # "Microphone connected"


class SilentFailureTests(unittest.TestCase):
    """Things a Mac used to claim it had done."""

    def test_unknown_app_is_not_reported_as_opened(self):
        from actions import open_app
        with mock.patch.object(mac_support, "IS_MAC", True), \
                mock.patch.object(open_app.sys, "platform", "darwin"), \
                mock.patch.object(open_app, "_focus_running", lambda n: None), \
                mock.patch.object(open_app, "_index", []), \
                mock.patch.object(mac_support, "installed_apps", lambda: [("Notes", "/x/Notes.app")]), \
                mock.patch.object(mac_support, "open_with", lambda *a: a == ("/x/Notes.app",)):
            self.assertIn("couldn't find", open_app.launch("qwertyzxcv"))
            self.assertEqual(open_app.launch("note"), "Opened Notes.")

    def test_call_needs_a_number_and_a_confirmation(self):
        links = []
        with mock.patch.object(call_intents.sys, "platform", "darwin"), \
                mock.patch.object(mouse_control, "is_enabled", lambda: True), \
                mock.patch.object(mac_support, "open_with", lambda *a: links.append(a) or True):
            say = lambda who, book: call_intents.handle({"who": who, "app": "phone"}, book=book,  # noqa: E731
                                                        log=lambda t: None)
            self.assertIn("number", say("Raju", {}))
            self.assertEqual(links, [])
            self.assertIn("Press Call", say("Raju", {"Raju": "+91 98765 43210"}))
        self.assertEqual(links, [("tel:+919876543210",)])

    def test_reminder_times_come_from_launch_agents(self):
        with TemporaryDirectory() as tmp:
            agents = Path(tmp) / "Library" / "LaunchAgents"
            agents.mkdir(parents=True)
            for stamp in ("20300102183000", "20300102070500", "20300103090000"):
                (agents / f"com.auron.assistant.reminder.{stamp}.plist").touch()
            with mock.patch.object(mac_support.Path, "home", classmethod(lambda cls: Path(tmp))):
                self.assertEqual(mac_support.reminder_times(date(2030, 1, 2)), ["07:05", "18:30"])


class NotesTests(unittest.TestCase):
    def test_only_a_mac_gets_the_list(self):
        with mock.patch.object(platform_support.platform, "system", lambda: "Windows"):
            self.assertEqual(platform_support.prompt_block(), "")
        with mock.patch.object(platform_support.platform, "system", lambda: "Darwin"):
            self.assertIn("NOT AVAILABLE", platform_support.prompt_block())


@pytest.mark.skipif(not ON_MAC, reason="needs macOS")
class RealMacTests(unittest.TestCase):
    def test_reads_do_not_crash(self):
        for read in (mac_support.default_input_device, mac_support.brightness, mac_support.gpu_percent):
            value = read()
            self.assertTrue(value is None or value >= 0, read.__name__)

    def test_frameworks_are_installed(self):
        import AppKit  # noqa: F401
        import ApplicationServices  # noqa: F401

    def test_finds_installed_apps(self):
        self.assertTrue(mac_support.find_app_path("Calculator"))
        self.assertFalse(mac_support.open_with("-a", "No Such App 4711"))

    @unittest.skipUnless(os.environ.get("CI"), "opens and closes Calculator")
    def test_save_quit_and_restore_a_real_app(self):
        """Each step in its own process: NSWorkspace only refreshes in a running event loop."""
        def step(code):
            r = subprocess.run([sys.executable, "-c", "import sys, time\nfrom core import mac_support as m, "
                                "workspace_snapshots as w\ncalc = lambda: [a for a in m.open_apps() "
                                "if a['bundle_id'].lower() == 'com.apple.calculator']\n" + code],
                               capture_output=True, text=True, timeout=50,
                               cwd=Path(__file__).resolve().parents[2], env=dict(os.environ, HOME=tmp))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r.stdout.strip()

        def wait_for(count):
            for _ in range(10):
                if step("print(len(calc()))") == str(count):
                    return
            self.fail(f"Calculator: expected {count} running")

        with TemporaryDirectory() as tmp:
            step("assert m.open_with('-a', 'Calculator')")
            wait_for(1)
            step("e = w.save('t'); assert any(a['bundle_id'].lower() == 'com.apple.calculator' for a in e['apps'])")
            step("assert m.quit_app(calc()[0]['pid'])")
            wait_for(0)
            self.assertIn("Calculator", step("print(w.restore('t')['opened'])"))
            wait_for(1)
            step("m.quit_app(calc()[0]['pid'])")


if __name__ == "__main__":
    unittest.main()
