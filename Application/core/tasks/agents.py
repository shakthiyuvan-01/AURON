"""The agents that can be given background work, one Markdown file each in agents/.

    ---
    name: analyst
    title: Data analyst
    description: when to choose this agent
    tools: read_file, table_query, write_file
    mode: agent
    minutes: 15
    rounds: 30
    ---
    Instructions for the model.

``mode`` says who runs it: ``agent`` works through the task with its tools,
``research`` follows core/tasks/research.py, ``team`` leads the others through
core/tasks/orchestrator.py, and ``verify`` is the team's checker.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MODES = ("agent", "research", "team", "verify")
_HEADER = re.compile(r"\A\s*---[ \t]*\n(.*?)\n---[ \t]*\n(.*)\Z", re.S)


@dataclass(frozen=True)
class AgentProfile:
    name: str
    title: str
    description: str
    instructions: str
    tools: list[str] = field(default_factory=list)
    mode: str = "agent"
    minutes: int = 15
    rounds: int = 40


def parse(text: str, file: str = "") -> AgentProfile:
    """Raises ValueError, saying what is wrong with the file."""
    match = _HEADER.match(text.lstrip("\ufeff").replace("\r\n", "\n"))
    if not match:
        raise ValueError(f"{file or 'the file'} does not start with a --- header ---")
    facts = {}
    for line in match[1].splitlines():
        key, colon, value = line.partition(":")
        if colon:
            facts[key.strip().lower()] = value.strip()
    name, mode = facts.get("name", ""), facts.get("mode") or "agent"
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
        raise ValueError(f"{file or 'the file'}: name must be lower-case letters, digits, - and _")
    if mode not in MODES:
        raise ValueError(f"{file or name}: mode must be one of {', '.join(MODES)}")
    try:
        minutes, rounds = int(facts.get("minutes") or 15), int(facts.get("rounds") or 40)
    except ValueError:
        raise ValueError(f"{file or name}: minutes and rounds must be whole numbers") from None
    return AgentProfile(name, facts.get("title") or name.title(), facts.get("description", ""), match[2].strip(),
                        [tool.strip() for tool in facts.get("tools", "").split(",") if tool.strip()],
                        mode, max(1, minutes), max(1, rounds))


def load(dirs, log=print) -> dict[str, AgentProfile]:
    """All profiles by name. A later folder replaces an agent of an earlier one."""
    found = {}
    for folder in dirs:
        for path in sorted(Path(folder).glob("*.md")):
            try:
                profile = parse(path.read_text(encoding="utf-8"), path.name)
            except (OSError, ValueError) as error:
                log(f"[Tasks] agent skipped: {error}")
                continue
            found[profile.name] = profile
    return found
