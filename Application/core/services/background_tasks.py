"""The slow jobs AURON does for itself: scoring its answers, tuning its instructions and
clearing out old notes. Each job decides for itself whether it is switched on."""
from __future__ import annotations

import asyncio
import logging
from typing import Callable

log = logging.getLogger("background_tasks")

_HOUR = 3600


def _score() -> dict:
    from core.services.eval_harness import run_eval
    return run_eval() or {}


def _tune(force: bool = False) -> dict:
    from core.services.self_optimize import run_cycle
    return run_cycle(force) or {}


def _tidy() -> dict:
    from core.services.curator import maybe_run
    return maybe_run() or {}


def _score_news(done: dict) -> str:
    if done.get("error"):
        return ""
    warning = f" ⚠️ {done['regression']}" if done.get("regression") else ""
    return f"Answer quality: {done.get('overall', 0)}%{warning}"


def _tune_news(done: dict) -> str:
    if done.get("kept"):
        return f"Tuning improved {done.get('target')}: {done.get('baseline')}% to {done.get('candidate')}%"
    if done.get("error") or done.get("skipped"):
        return ""
    return f"Tuning tried {done.get('target')} without a gain, so nothing changed"


def _tidy_news(done: dict) -> str:
    return f"Archived {done['archived']} old notes" if done.get("archived") else ""


# job, what to say about it, seconds before the first run, seconds between runs
_JOBS = (
    (_score, _score_news, 300, 24 * _HOUR),
    (_tune, _tune_news, 2 * _HOUR, 7 * 24 * _HOUR),
    (_tidy, _tidy_news, _HOUR, _HOUR),              # keeps its own, longer schedule
)


class BackgroundTaskManager:
    def __init__(self, jarvis=None, ui=None):
        self.ui = ui
        self._running: list[asyncio.Task] = []

    async def start(self) -> None:
        if not self._running:
            self._running = [asyncio.create_task(self._repeat(*job)) for job in _JOBS]

    async def stop(self) -> None:
        for task in self._running:
            task.cancel()
        self._running = []

    async def trigger_eval(self) -> dict:
        return await self._run(_score, _score_news)

    async def trigger_optimize(self) -> dict:
        return await self._run(lambda: _tune(True), _tune_news)

    async def _repeat(self, job: Callable, news: Callable, first: int, every: int) -> None:
        await asyncio.sleep(first)
        while True:
            try:
                await self._run(job, news)
            except Exception as error:             # tried again at the next turn
                log.warning("background job failed: %s", error)
            await asyncio.sleep(every)

    async def _run(self, job: Callable, news: Callable) -> dict:
        """One run on a worker thread, so the conversation goes on."""
        done = await asyncio.to_thread(job)
        said = news(done)
        if said:
            log.info(said)
            if self.ui:
                self.ui.write_log(f"SYS: {said}")
        return done
