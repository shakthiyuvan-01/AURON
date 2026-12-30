"""How AURON itself is doing: start-up time, memory, and reply and tool times."""
from __future__ import annotations

from core import telemetry


def auron_performance(parameters=None, player=None, **_) -> str:
    return telemetry.report()


TOOL = {
    "name": "auron_performance",
    "description": (
        "How fast AURON itself is running: start-up time, its own memory use, reply times, "
        "slowest tools and failing AI providers. For the computer as a whole use system_status."
    ),
    "parameters": {"type": "OBJECT", "properties": {}},
    "handler": auron_performance,
}
