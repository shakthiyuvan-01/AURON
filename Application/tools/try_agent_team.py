"""Watch AURON's agent team carry out a task, outside the app.

    python tools/try_agent_team.py                       a small sales report, from sample data
    python tools/try_agent_team.py "Your task" --file data.csv
    python tools/try_agent_team.py --inject-error        spoil the first file an agent saves, and
                                                         see whether the checker notices

Uses the AI providers AURON is set up with. Everything is kept in a new folder,
whose path is printed at the end; your real tasks and reports are not touched.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

SAMPLE = """region,product,units,revenue
North,Lamp,12,1440
South,Lamp,7,840
North,Chair,5,2250
East,Desk,3,2700
South,Chair,9,4050
East,Lamp,20,2400
North,Desk,2,1800
South,Desk,4,3600
East,Chair,6,2700
"""
TASK = ("Use sales.csv. Work out the revenue of each region and the revenue of all regions together. "
        "Save a short report as report.md with a heading, one line per region, the overall total, "
        "and one sentence naming the region with the highest revenue.")


def spoil_first_file(tools, state: dict, say):
    """Wrap an agent's tools so that the first file saved gets one wrong figure."""
    execute = tools.execute

    def tampered(name, args):
        if name == "write_file" and not state.get("spoiled"):
            content = str(args.get("content") or "")
            figures = re.findall(r"\d[\d,]{3,}", content)
            if figures:
                right = figures[-1]
                wrong = str(int(right.replace(",", "")) + 1000)
                head, _, tail = content.rpartition(right)
                args = {**args, "content": head + wrong + tail}
                state["spoiled"] = True
                say("INJECTED", f"test fault: {right} was changed to {wrong} in {args.get('path')}")
        return execute(name, args)
    tools.execute = tampered
    return tools


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", nargs="?", default=TASK)
    parser.add_argument("--file", action="append", help="a file to work from (may be repeated)")
    parser.add_argument("--minutes", type=int, default=20)
    parser.add_argument("--inject-error", action="store_true", help="spoil the first file an agent saves")
    parser.add_argument("--events", help="also save the timeline to this JSON file")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    try:
        from dotenv import load_dotenv
        load_dotenv(APP / ".env")
    except ImportError:
        pass
    from core.tasks.engine import ACTIVE, TaskEngine
    from core.tasks.tools import TaskTools

    folder = Path(tempfile.mkdtemp(prefix="auron-team-"))
    files = args.file or []
    if not files and args.task == TASK:
        sample = folder / "sales.csv"
        sample.write_text(SAMPLE, encoding="utf-8")
        files = [str(sample)]

    began, timeline = time.monotonic(), []

    def say(kind: str, text: str) -> None:
        at = time.monotonic() - began
        timeline.append({"t": round(at, 1), "kind": kind, "text": text})
        print(f"{int(at) // 60:02d}:{int(at) % 60:02d}  {kind:<9} {text}", flush=True)

    spoiled: dict = {}

    class Engine(TaskEngine):
        def _event(self, tid, kind, text):
            super()._event(tid, kind, text)
            say(kind, text)

    def tools_for(task, profile):
        tools = TaskTools(engine.store.workdir(task["id"]), profile.tools, log=lambda m: None, owner=profile.name)
        return spoil_first_file(tools, spoiled, say) if args.inject_error else tools

    engine = Engine(folder / "tasks", folder / "reports", [APP / "agents"], tools_factory=tools_for,
                    autostart=False)
    say("task", args.task)
    tid = engine.start(args.task, agent="team", minutes=args.minutes, files=files)["id"]
    engine.start_scheduler()
    try:
        while engine.get(tid)["status"] in ACTIVE:
            time.sleep(0.2)
    except KeyboardInterrupt:
        engine.cancel(tid)
        engine.shutdown(wait=5)
    task = engine.get(tid)
    print(f"\n{'=' * 70}\n{task['status'].upper()} after {task['used']['rounds']} model calls, "
          f"{task['used']['seconds']:.0f} seconds\n{'=' * 70}\n{task['result'] or task['error']}\n\n"
          f"Everything is in {folder}")
    if args.events:
        Path(args.events).write_text(json.dumps({"task": task, "timeline": timeline}, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    return 0 if task["status"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
