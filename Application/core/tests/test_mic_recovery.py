"""Voice input keeps recovering: unplugged microphone, no internet, bad key."""
import asyncio
import contextlib
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.append(str(Path(__file__).resolve().parents[1]))     # main.py imports "config" from core/
if sys.platform.startswith("linux"):
    sys.modules.setdefault("mouseinfo", None)  # pyautogui's helper exits Python without tkinter

try:
    import sounddevice  # noqa: F401
except (ImportError, OSError):                # no audio library needed for these tests
    sys.modules["sounddevice"] = types.SimpleNamespace(OutputStream=object, InputStream=object)

from core import audio_devices, local_hearing, mic_recovery  # noqa: E402
from core.mic_recovery import ConnectionEnded, MicrophoneLost, Recovery, classify  # noqa: E402


class ClassifyTests(unittest.TestCase):
    def test_problems_are_told_apart(self):
        import socket
        for error, kind in (
            (MicrophoneLost("Error opening InputStream"), "mic"),
            (KeyError("gemini_api_key"), "key"),
            (FileNotFoundError("api_keys.json"), "key"),
            (RuntimeError("1007 None. API key not valid. Please pass a valid API key."), "key"),
            (RuntimeError("429 RESOURCE_EXHAUSTED"), "quota"),
            (socket.gaierror(11001, "getaddrinfo failed"), "offline"),
            (TimeoutError("timed out during opening handshake"), "offline"),
            (RuntimeError("1006 None. abnormal closure"), "offline"),
            (ConnectionEnded("closed"), "other"),
            (RuntimeError("1011 internal error"), "other"),
        ):
            self.assertEqual(classify(error), kind, error)


class RecoveryTests(unittest.TestCase):
    def test_one_message_per_problem_and_growing_waits(self):
        r = Recovery()
        self.assertTrue(r.heard())
        tries = [r.failed(OSError("unreachable"), 0) for _ in range(6)]
        self.assertEqual([t[1] for t in tries], [2, 4, 8, 16, 30, 30])
        self.assertEqual([bool(t[2]) for t in tries], [True] + [False] * 5)
        self.assertTrue(r.heard())          # say that it is back, once
        self.assertFalse(r.heard())

    def test_routine_end_of_a_long_session_is_silent(self):
        r = Recovery()
        r.heard()
        self.assertEqual(r.failed(ConnectionEnded("bye"), 600)[1:], (0.5, ""))
        self.assertFalse(r.heard())

    def test_unplugged_after_hours_is_reported(self):
        r = Recovery()
        r.heard()
        self.assertIn("plugged in", r.failed(MicrophoneLost("gone"), 7200)[2])


class MicStreamTests(unittest.TestCase):
    def stream(self, active=True):
        mic = audio_devices.MicStream(callback=lambda *a: None)
        mic._pa_stream = types.SimpleNamespace(active=active)
        return mic

    def test_notices_a_microphone_that_stopped(self):
        mic = self.stream()
        self.assertEqual(mic.problem(), "")
        mic._last_frame -= 10
        self.assertIn("stopped", mic.problem())
        mic._deliver(b"\0\0", 1, None, None)
        self.assertEqual(mic.problem(), "")
        self.assertIn("disconnected", self.stream(active=False).problem())

    def test_tells_silence_from_sound(self):
        mic = self.stream()
        mic._deliver(b"\0" * 64, 32, None, None)
        self.assertTrue(mic.only_silence)
        mic._deliver(b"\0" * 63 + b"\1", 32, None, None)
        self.assertFalse(mic.only_silence)

    def test_devices_are_not_rescanned_during_another_recording(self):
        restart = mock.Mock()
        with mock.patch.object(audio_devices, "_restart_portaudio", restart):
            with audio_devices.in_use():
                self.assertFalse(audio_devices.rescan())
            restart.assert_not_called()
            self.assertTrue(audio_devices.rescan())
        restart.assert_called_once()


try:
    from core import main as auron_main
    from core.assistant import listening
except BaseException as _error:               # GUI packages or a display missing
    auron_main, WHY = None, repr(_error)[:120]
else:
    WHY = ""


class FakeMic:
    """Stands in for MicStream; delivers a frame every 20 ms until unplugged."""
    made: list = []

    def __init__(self, callback, **_):
        self.callback, self.gone, self.stopped = callback, False, threading.Event()
        self.only_silence = False
        FakeMic.made.append(self)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stopped.wait(0.02):
            if not self.gone:
                self.callback(b"\1\0" * 160, 160, None, None)

    def problem(self):
        return "the microphone was disconnected" if self.gone else ""

    def stop(self):
        self.stopped.set()


class FakeSession:
    """Two turns, then waits, like a live session nobody is talking to."""

    def __init__(self):
        self.turns = ["hello", "again"]

    async def send_realtime_input(self, **_):
        pass

    async def receive(self):
        if not self.turns:
            await asyncio.sleep(3600)
        text = self.turns.pop(0)
        yield types.SimpleNamespace(server_content=types.SimpleNamespace(
            input_transcription=types.SimpleNamespace(text=text)))


@unittest.skipIf(auron_main is None, f"core.main cannot be imported here: {WHY}")
class MicrophoneLoopTests(unittest.TestCase):
    def run_loop(self, connect, scenario):
        """Run the real microphone loop against fakes until scenario() returns."""
        FakeMic.made = []
        live = object.__new__(auron_main.JarvisLive)
        live.ui = types.SimpleNamespace(muted=False, write_log=mock.Mock(), set_input_level=lambda v: None)
        live._closing = live._is_speaking = live._barge_paused = False
        live._transcription_config = lambda: None
        live._passes_language_gate = lambda text: True
        live._cancel_reply_for_english_speech = lambda text: None
        live._on_user_voice = lambda *a: None
        live._on_text_command = mock.Mock()
        client = types.SimpleNamespace(aio=types.SimpleNamespace(live=types.SimpleNamespace(
            connect=lambda **_: connect())))

        async def go():
            loop = asyncio.create_task(live._run_microphone())
            try:
                await asyncio.wait_for(scenario(live), 8)
            finally:
                loop.cancel()
                await asyncio.gather(loop, return_exceptions=True)

        with mock.patch.object(listening.genai, "Client", return_value=client), \
                mock.patch.object(listening, "_get_api_key", lambda: self.key), \
                mock.patch("core.tts.is_own_echo", return_value=False), \
                mock.patch.object(audio_devices, "MicStream", FakeMic), \
                mock.patch.object(audio_devices, "rescan", self.rescan), \
                mock.patch.object(local_hearing, "MODEL_DIR", Path("not downloaded")), \
                mock.patch.object(mic_recovery, "_PROBLEMS", self.quick):
            asyncio.run(go())
        return live

    def setUp(self):
        self.key, self.rescan = "K", mock.Mock()
        self.quick = {k: (m, 60 if k == "key" else 0.1) for k, (m, _) in mic_recovery._PROBLEMS.items()}

    @staticmethod
    async def until(condition):
        while not condition():
            await asyncio.sleep(0.02)

    def said(self, live):
        return " | ".join(str(c.args[0]) for c in live.ui.write_log.call_args_list)

    def test_microphone_stays_open_between_turns(self):
        async def scenario(live):
            await self.until(lambda: live._on_text_command.call_count == 2)
        live = self.run_loop(lambda: contextlib.nullcontext(FakeSession()), scenario)
        self.assertEqual([c.args[0] for c in live._on_text_command.call_args_list], ["hello", "again"])
        self.assertEqual(len(FakeMic.made), 1)

    def test_unplugged_microphone_is_reopened(self):
        async def scenario(live):
            await self.until(lambda: FakeMic.made and "Microphone connected" in self.said(live))
            live._barge_paused = True
            FakeMic.made[0].gone = True
            await self.until(lambda: self.said(live).count("Microphone connected") == 2)
        live = self.run_loop(lambda: contextlib.nullcontext(FakeSession()), scenario)
        self.assertTrue(FakeMic.made[0].stopped.is_set())
        self.assertFalse(live._barge_paused)
        self.assertIn("I can't hear the microphone", self.said(live))
        self.rescan.assert_called()

    def test_comes_back_when_the_internet_does(self):
        attempts = []

        def connect():
            attempts.append(time.monotonic())
            if len(attempts) < 4:
                raise OSError("getaddrinfo failed")
            return contextlib.nullcontext(FakeSession())

        async def scenario(live):
            await self.until(lambda: "Microphone connected" in self.said(live))
        live = self.run_loop(connect, scenario)
        self.assertEqual(self.said(live).count("can't reach Google"), 1)

    def test_a_new_key_is_used_at_once(self):
        def connect():
            if self.key == "K":
                raise RuntimeError("1007 API key not valid")
            return contextlib.nullcontext(FakeSession())

        async def scenario(live):
            await self.until(lambda: "did not accept the API key" in self.said(live))
            self.key = "NEW"
            await self.until(lambda: "Microphone connected" in self.said(live))
        self.run_loop(connect, scenario)


if __name__ == "__main__":
    unittest.main()
