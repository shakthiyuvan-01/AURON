"""The chat log, and facts saved by AURON's first memory.

    chat_history.jsonl  one {"ts", "role", "text"} line per message
    long_term.json      {"identity": {"name": {"value": "..."}}, ...}, no longer written

What AURON remembers today is in MEMORY.md and USER.md (memory_engine.py) and in
Neural Memory (core/neural_memory).
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from core.legacy_name import adopt_legacy_dir
from core.safe_store import read_json
from core.user_paths import app_dir

_BLOCK = 64 * 1024
_lock = threading.Lock()


def _own_folder() -> Path:
    app = app_dir()
    folder, misplaced = app / "core" / "memory", app / "core" / "core" / "memory"
    # Earlier versions run from source wrote one folder too deep.
    for name in ("chat_history.jsonl", "long_term.json"):
        if (misplaced / name).is_file() and not (folder / name).exists():
            try:
                (misplaced / name).replace(folder / name)
            except OSError as error:
                print(f"[Memory] {name} could not be moved: {error}")
                return misplaced
    return folder


_MEMORY_DIR = _own_folder()
# A PC with this folder on D: keeps its chats there.
_SHARED_DIR = adopt_legacy_dir(Path("D:/AURON_Memory"))
CHAT_HISTORY_DIR = _SHARED_DIR if _SHARED_DIR.exists() else _MEMORY_DIR
CHAT_LOG_PATH = CHAT_HISTORY_DIR / "chat_history.jsonl"
MEMORY_PATH = _MEMORY_DIR / "long_term.json"


def load_memory() -> dict:
    """Facts by category, from the first memory."""
    return {category: facts for category, facts in read_json(MEMORY_PATH).items() if isinstance(facts, dict)}


def _known_facts() -> list[str]:
    from core.memory.memory_tool import get_memory_store

    store = get_memory_store()
    facts = [*store.user_entries, *store.memory_entries]
    for entries in load_memory().values():
        for key, entry in entries.items():
            value = entry.get("value") if isinstance(entry, dict) else entry
            if value:
                facts.append(f"{key}: {value}")
    return list(dict.fromkeys(facts))


def search_memory(query: str, limit: int = 8) -> str:
    """The saved facts that share the most words with ``query``, one per line."""
    words = {word for word in re.findall(r"\w+", query.lower()) if len(word) > 2}
    scored = [(len(words & set(re.findall(r"\w+", fact.lower()))), fact) for fact in _known_facts()]
    best = sorted((pair for pair in scored if pair[0]), key=lambda pair: -pair[0])[:limit]
    return "\n".join(f"- {fact}" for _, fact in best) or "Nothing saved about that."


# ── Chat log ─────────────────────────────────────────────────────────────────

def append_chat(role: str, text: str) -> None:
    text = (text or "").strip()
    if not text:
        return
    entry = {"ts": datetime.now().isoformat(timespec="seconds"), "role": role, "text": text}
    try:
        with _lock:
            CHAT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with CHAT_LOG_PATH.open("a", encoding="utf-8") as log:
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as error:
        print(f"[Memory] The chat was not saved: {error}")


def last_messages(count: int) -> list[dict]:
    """The newest messages, oldest first, without reading a long log in full."""
    tail = b""
    try:
        with _lock, CHAT_LOG_PATH.open("rb") as log:
            at = log.seek(0, os.SEEK_END)
            while at and tail.count(b"\n") <= count:
                step = min(_BLOCK, at)
                at = log.seek(at - step)
                tail = log.read(step) + tail
    except OSError:
        return []
    messages = []
    for line in tail.decode("utf-8", errors="replace").splitlines()[-count:]:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("text"):
            messages.append(entry)
    return messages


def recent_chat_context(max_msgs: int = 30, max_chars: int = 1400) -> str:
    """The end of the chat, whole messages only, for the system prompt."""
    kept: list[str] = []
    room = max_chars
    for entry in reversed(last_messages(max_msgs)):
        line = f"{entry.get('role', '?')}: {entry['text']}"
        if len(line) > room:
            if not kept:
                kept.append(line[:room] + "…")
            break
        kept.append(line)
        room -= len(line) + 1
    if not kept:
        return ""
    return ("[EARLIER IN YOUR CHATS WITH THE USER: background only, do not read it back]\n"
            + "\n".join(reversed(kept)) + "\n")
