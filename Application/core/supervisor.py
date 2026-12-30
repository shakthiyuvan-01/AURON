"""core/supervisor.py — keep AURON's background jobs running.

A job started with ``asyncio.create_task`` that raises is gone until AURON is
restarted, and nobody is told: phone commands, check-ins or the microphone just
stop. ``keep_running`` starts the job again instead, waiting longer after each
failure, and tells the user once if it keeps failing.
"""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable

from core import telemetry

FIRST_WAIT_S, LONGEST_WAIT_S = 1.0, 300.0
SETTLED_S = 600.0          # a job that ran this long was fine; start counting again
TELL_AFTER = 3             # failures in a row before the user hears about it

_running: set[asyncio.Task] = set()     # asyncio itself only keeps weak references


async def _keep(label: str, job: Callable[[], Awaitable], tell: Callable[[str], None]) -> None:
    failures = 0
    while True:
        started = time.monotonic()
        try:
            await job()
            return                       # it finished by itself: nothing to restart
        except Exception as e:
            if time.monotonic() - started >= SETTLED_S:
                failures = 0
            failures += 1
            wait = min(LONGEST_WAIT_S, FIRST_WAIT_S * 2 ** min(failures - 1, 20))
            print(f"[Recovery] {label} stopped ({type(e).__name__}: {e}); again in {wait:.0f}s.")
            telemetry.log_failure("recovery", e, job=label, failures=failures, wait_s=wait)
            if failures == TELL_AFTER:
                try:
                    tell(f"SYS: {label} keeps failing. I'll keep trying in the background.")
                except Exception:
                    pass
        await asyncio.sleep(wait)


def keep_running(label: str, job: Callable[[], Awaitable],
                 tell: Callable[[str], None]) -> asyncio.Task:
    """Run ``job()`` on this loop and start it again when it fails.

    ``label`` is shown to the user, so write it as they would say it.
    """
    task = asyncio.get_running_loop().create_task(_keep(label, job, tell), name=f"AURON {label}")
    _running.add(task)
    task.add_done_callback(_running.discard)
    return task
