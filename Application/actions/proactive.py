"""What AURON says when it speaks first after a quiet spell."""
from __future__ import annotations

from datetime import datetime

_ANGLES = (
    "a small, practical suggestion for this time of day",
    "a follow-up on something the user is working on",
    "one short question that helps you know the user better",
    "an interesting fact close to one of the user's interests",
)


class ProactiveEngine:
    """Writes the prompt for a check-in, from a different angle each time."""

    def __init__(self) -> None:
        self._turn = -1

    def mark_triggered(self) -> None:
        self._turn += 1

    def build_prompt(self, memory: dict, now: datetime | None = None) -> str:
        known = []
        for category, facts in (memory or {}).items():
            for key, entry in facts.items():
                value = entry.get("value") if isinstance(entry, dict) else entry
                if value:
                    known.append(f"- {category}, {key}: {value}")
        now = now or datetime.now()
        return (
            f"It is {now:%A, %H:%M}. The user has been quiet for a while and you may say one thing first.\n"
            f"Offer {_ANGLES[max(self._turn, 0) % len(_ANGLES)]}. Use one or two short spoken sentences. "
            "Do not mention that it was quiet, and do not make up facts about the user.\n"
            f"What you know about the user:\n{chr(10).join(known[:25]) or '- nothing yet'}"
        )
