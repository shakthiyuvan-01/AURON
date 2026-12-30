"""The last few things AURON saw on the screen or through the camera.

Kept apart from MEMORY.md, so looking at the screen never pushes out facts the
user asked AURON to keep. Only the newest ``KEEP`` answers stay, in
``core/data/recent_looks.json`` on this computer; pictures are never saved.
They are sent to the AI with each chat message, as data and not as instructions.
"""
from __future__ import annotations

import time

from core import outcome, safe_store
from core.memory.threat_patterns import scan_for_threats
from core.neural_memory import data_dir
from core.telemetry import redact

KEEP = 5
_QUESTION, _ANSWER = 120, 300


def _path():
    return data_dir() / "recent_looks.json"


def _short(text: str, limit: int) -> str:
    text = " ".join(redact(str(text or "")).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def looks() -> list[dict]:
    """What is saved, oldest first."""
    saved = safe_store.read_json(_path()).get("looks")
    return [look for look in saved if isinstance(look, dict)] if isinstance(saved, list) else []


def add(angle: str, question: str, answer: str) -> bool:
    """Save one answer. False if there was none, or it reads like an attack on AURON."""
    if not str(answer or "").strip() or scan_for_threats(f"{question}\n{answer}", scope="strict"):
        return False
    look = {"time": time.strftime("%Y-%m-%d %H:%M"), "from": "camera" if angle == "camera" else "screen",
            "question": _short(question, _QUESTION), "answer": _short(answer, _ANSWER)}

    def change(data: dict) -> None:
        saved = data.get("looks")
        data["looks"] = [*(saved if isinstance(saved, list) else []), look][-KEEP:]
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_store.update_json(path, change)
    return True


def clear() -> int:
    """Forget them all, in the safety copy too. Returns how many there were."""
    count = len(looks())
    if _path().exists():
        safe_store.write_json(_path(), {"looks": []})
    return count


def context_message() -> str:
    """The saved looks for the AI, or "" when there are none."""
    lines = [f"[{look.get('time', '')}] {look.get('from', 'screen')}: {look.get('question', '')} -> {look.get('answer', '')}"
             for look in looks()]
    if not lines:
        return ""
    return ("What you saw recently on the user's screen or camera. It may have changed since, "
            "so look again when the user asks about now.\n" + outcome.untrusted("screen", "\n".join(lines)))
