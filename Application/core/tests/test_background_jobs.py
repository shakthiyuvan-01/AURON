"""AURON's slow jobs for itself."""
import asyncio

from core.services import background_tasks as jobs


class Window:
    def __init__(self):
        self.lines = []

    def write_log(self, text):
        self.lines.append(text)


def test_a_requested_run_is_forced_and_reported(monkeypatch):
    asked = []
    monkeypatch.setattr("core.services.self_optimize.run_cycle", lambda force=False: asked.append(force) or {
        "kept": True, "target": "tone", "baseline": 60, "candidate": 70})
    window = Window()
    assert asyncio.run(jobs.BackgroundTaskManager(ui=window).trigger_optimize())["kept"]
    assert asked == [True]
    assert window.lines == ["SYS: Tuning improved tone: 60% to 70%"]


def test_a_failed_job_runs_again_and_stops_when_asked(monkeypatch):
    runs = []

    def job():
        runs.append(1)
        raise RuntimeError("offline")

    async def scenario():
        monkeypatch.setattr(jobs, "_JOBS", ((job, lambda done: "", 0, 0.01),))
        manager = jobs.BackgroundTaskManager()
        await manager.start()
        await manager.start()                  # a second start changes nothing
        while len(runs) < 3:
            await asyncio.sleep(0.01)
        await manager.stop()
        await asyncio.sleep(0.05)
        count = len(runs)
        await asyncio.sleep(0.05)
        assert len(runs) == count
    asyncio.run(asyncio.wait_for(scenario(), 10))
