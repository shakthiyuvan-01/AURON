"""Performance numbers, the event log and restarting background jobs."""
import asyncio
import json
import logging
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from core import supervisor, telemetry


class _TelemetryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / "Runtime" / "events.jsonl"
        for patch in (mock.patch.object(telemetry, "LOG_PATH", self.log),
                      mock.patch.dict(telemetry._timings, clear=True),
                      mock.patch.dict(telemetry._startup, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def events(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


class EventLogTests(_TelemetryCase):
    def test_failure_says_what_and_where(self):
        try:
            {}["missing"]
        except KeyError as e:
            telemetry.log_failure("weather", e, step="fetch")
        event, = self.events()
        self.assertEqual((event["area"], event["level"], event["step"]), ("weather", "error", "fetch"))
        self.assertIn("KeyError", event["message"])
        self.assertIn("test_failure_says_what_and_where", event["where"])

    def test_keys_never_reach_the_file(self):
        with mock.patch.dict("os.environ", {"MY_SERVICE_TOKEN": "plain-looking-value"}):
            telemetry.log_event("x", "GET https://a.b/c?key=abc123&x=1 AIza" + "B" * 35,
                                detail="sent plain-looking-value with Bearer abcdefghijkl",
                                url="https://api.telegram.org/bot123456:" + "C" * 30 + "/getMe")
        text = self.log.read_text(encoding="utf-8")
        for secret in ("abc123", "AIzaB", "plain-looking-value", "abcdefghijkl", "CCCC"):
            self.assertNotIn(secret, text)
        self.assertIn("x=1", text)

    def test_file_is_rotated(self):
        with mock.patch.object(telemetry, "MAX_BYTES", 500):
            for n in range(60):
                telemetry.log_event("x", f"event {n}")
        files = sorted(p.name for p in self.log.parent.iterdir())
        self.assertEqual(files, ["events.jsonl", "events.jsonl.1", "events.jsonl.2"])
        self.assertEqual(self.events()[-1]["message"], "event 59")

    def test_unwritable_folder_is_harmless(self):
        self.log.parent.write_text("a file where the folder should be")
        telemetry.log_event("x", "y")
        telemetry.log_failure("x", ValueError("z"))

    def test_many_threads_write_whole_lines(self):
        threads = [threading.Thread(target=lambda: [telemetry.log_event("x", "y") for _ in range(50)])
                   for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.events()), 400)

    def test_warnings_from_logging_are_kept(self):
        record = logging.LogRecord("providers", logging.WARNING, "", 0, "slow %s", ("gemini",), None)
        telemetry._FromLogging().emit(record)
        self.assertEqual(self.events()[0]["message"], "slow gemini")


class TimingTests(_TelemetryCase):
    def test_failures_are_counted_and_passed_on(self):
        with telemetry.timed("ai.gemini"):
            pass
        with self.assertRaises(ValueError), telemetry.timed("ai.gemini"):
            raise ValueError
        with self.assertRaises(asyncio.CancelledError), telemetry.timed("ai.gemini"):
            raise asyncio.CancelledError              # the user pressed STOP
        with self.assertRaises(KeyError), telemetry.timed("ai.gemini", ignore=KeyError):
            raise KeyError
        stats = telemetry.timings()["ai.gemini"]
        self.assertEqual((stats["count"], stats["failures"]), (2, 1))

    def test_tool_result_decides_success(self):
        answers = {"good": "It is sunny.", "bad": "Tool 'bad' failed: offline"}

        class Live:
            @telemetry.timed_tool
            async def run(self, call):
                return types.SimpleNamespace(response={"result": answers[call.name]})

        for name in answers:
            result = asyncio.run(Live().run(types.SimpleNamespace(name=name)))
            self.assertEqual(result.response["result"], answers[name])
        stats = telemetry.timings()
        self.assertEqual((stats["tool.good"]["failures"], stats["tool.bad"]["failures"]), (0, 1))
        self.assertEqual([e["tool"] for e in self.events()], ["bad"])

    def test_report(self):
        self.assertIn("No replies", telemetry.report())
        self.assertIsNone(telemetry.last_reply())
        telemetry.mark_startup("window")
        for seconds in (1.0, 2.0, 9.0):
            telemetry.record("reply", seconds)
        telemetry.record("tool.web_search", 0.25, ok=False)
        self.assertEqual(telemetry.last_reply(), 9.0)
        text = telemetry.report()
        for part in ("window after", "MB now", "Replies: 3, usually 2.0 s, slowest 9.0 s",
                     "web_search 250 ms (1 of 1 failed)"):
            self.assertIn(part, text)


class FreezeTests(_TelemetryCase):
    def test_a_stuck_loop_is_reported_once_with_the_line(self):
        watch = telemetry.LoopWatch(limit=0.2)

        def blocks_the_loop():
            time.sleep(0.8)

        async def assistant():
            watch.beat()
            blocks_the_loop()
            watch.beat()

        thread = threading.Thread(target=lambda: asyncio.run(assistant()))
        thread.start()
        found = 0
        while thread.is_alive():
            found += watch.check()
            time.sleep(0.05)
        self.assertEqual(found, 1)
        self.assertIn("blocks_the_loop", self.events()[0]["where"])
        self.assertIn("responding again", self.events()[1]["message"])

    def test_a_freeze_is_logged_before_its_end_on_a_slow_computer(self):
        watch = telemetry.LoopWatch(limit=0)
        reading, read_stack = threading.Event(), telemetry.traceback.extract_stack

        def slowly(frame):
            reading.set()
            time.sleep(0.3)
            return read_stack(frame)

        watch.beat()
        with mock.patch.object(telemetry.traceback, "extract_stack", slowly):
            checking = threading.Thread(target=watch.check)
            checking.start()
            self.assertTrue(reading.wait(5))
            watch.beat()
            checking.join()
        self.assertEqual([e["message"] for e in self.events()],
                         ["the assistant stopped responding", "the assistant is responding again"])

    def test_waking_from_sleep_is_not_a_freeze(self):
        watch = telemetry.LoopWatch(limit=5)
        clock = {"now": 100.0}
        with mock.patch.object(telemetry.time, "monotonic", lambda: clock["now"]):
            watch.beat()
            self.assertFalse(watch.check())
            clock["now"] += 3600              # neither thread ran: the PC slept
            self.assertFalse(watch.check())
            clock["now"] += 1
            self.assertFalse(watch.check())


class SupervisorTests(_TelemetryCase):
    def run_job(self, outcomes):
        """Run a job that raises or returns the given outcomes, one per start."""
        starts, told = [], []

        async def job():
            starts.append(1)
            outcome = outcomes[len(starts) - 1]
            if outcome:
                raise outcome

        async def go():
            await asyncio.wait_for(supervisor.keep_running("The microphone", job, told.append), 5)

        with mock.patch.object(supervisor, "FIRST_WAIT_S", 0.001):
            asyncio.run(go())
        return len(starts), told

    def test_a_failed_job_is_started_again(self):
        starts, told = self.run_job([OSError("gone"), None])
        self.assertEqual((starts, told), (2, []))
        self.assertEqual(self.events()[0]["job"], "The microphone")

    def test_the_user_is_told_once(self):
        starts, told = self.run_job([OSError("gone")] * 6 + [None])
        self.assertEqual((starts, len(told)), (7, 1))
        self.assertIn("The microphone keeps failing", told[0])

    def test_stopping_auron_stops_the_job(self):
        async def go():
            task = supervisor.keep_running("x", lambda: asyncio.sleep(60), print)
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.assertTrue(task.cancelled())
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
