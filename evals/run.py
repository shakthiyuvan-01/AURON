"""Run AURON's agent team on a set of real tasks, and measure how often it is right.

    python evals/run.py --list                      the tasks
    python evals/run.py --smoke                     the three quick ones, as on every pull request
    python evals/run.py --trials 3 --out results    all of them, three times each
    python evals/run.py --task sales-report         one task

The team that runs is the one that ships: planner, agents, checker, tools and limits.
Only the web is switched off, so that a result does not depend on what is online that day.
See evals/README.md for what counts as a pass.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = ROOT / "Application"
TASKS = HERE / "tasks"
WEB = {"search_web", "web_search", "fetch_page"}
GRACE = 2100                    # seconds past its own time limit before a stuck task is stopped: the
                                # last answer may take 15 minutes, and be asked for twice

sys.path[:0] = [str(HERE), str(APP), str(APP / "tools")]

from graders import grade  # noqa: E402


def load_tasks() -> dict[str, dict]:
    tasks = {}
    for path in sorted(TASKS.glob("*/task.json")):
        task = json.loads(path.read_text(encoding="utf-8"))
        tasks[path.parent.name] = {**task, "id": path.parent.name, "folder": path.parent}
    return tasks


class Tokens:
    """Counts what Ollama reports for each request. Other providers are not counted."""

    def __init__(self, provider):
        self._lock = threading.Lock()
        self.used = None
        send = getattr(provider, "_post_chat", None)
        if send is None:
            return

        def counted(body):
            response = send(body)
            if response.ok:
                data = response.json()
                with self._lock:
                    used = self.used or {"input": 0, "output": 0}
                    self.used = {"input": used["input"] + (data.get("prompt_eval_count") or 0),
                                 "output": used["output"] + (data.get("eval_count") or 0)}
            return response
        provider._post_chat = counted

    def take(self) -> dict | None:
        with self._lock:
            used, self.used = self.used, None
        return used


def run_task(task: dict, trial: int, folder: Path, minutes: int, tokens: Tokens, ask=None, say=print) -> dict:
    """One attempt at one task, from the prompt to the verdict of the graders."""
    from core.tasks.engine import ACTIVE, TaskEngine
    from core.tasks.tools import TaskTools
    from try_agent_team import spoil_first_file

    began, planted = time.monotonic(), {}

    def note(kind: str, text: str) -> None:
        at = int(time.monotonic() - began)
        say(f"  {at // 60:02d}:{at % 60:02d}  {kind:<9} {text}")

    class OfflineTeam(TaskEngine):
        def agents(self, reload=False):
            """The shipped agents without web tools. The lead is told the same, so it does not plan for them."""
            return {name: dataclasses.replace(p, tools=[t for t in p.tools if t not in WEB])
                    for name, p in super().agents(reload).items() if p.mode != "research"}

        def _event(self, tid, kind, text):
            super()._event(tid, kind, text)
            note(kind, text)

    def tools_for(doc, profile):
        tools = TaskTools(engine.store.workdir(doc["id"]), profile.tools, log=lambda m: None, owner=profile.name)
        return spoil_first_file(tools, planted, note) if task.get("fault") else tools

    engine = OfflineTeam(folder / "tasks", folder / "reports", [APP / "agents"], tools_factory=tools_for,
                         ask_fn=ask, tick=0.2, autostart=False, log=lambda m: None,
                         context_fn=lambda: {"assistant_name": "AURON", "user_name": "", "language": ""})
    tokens.take()
    inputs = sorted((task["folder"] / "inputs").iterdir())
    tid = engine.start(task["prompt"], agent="team", minutes=minutes, files=inputs)["id"]
    engine.start_scheduler()
    stuck = False
    try:
        while engine.get(tid)["status"] in ACTIVE:
            time.sleep(0.2)
            if time.monotonic() - began > minutes * 60 + GRACE:
                stuck = True
                break
    finally:
        engine.shutdown(wait=5)
    doc = engine.get(tid)
    # Without the record of how it was checked, which may quote a mistake that was caught.
    answer = (doc["result"] or "").split("## How this was checked")[0]
    problems = grade(task["checks"], engine.store.workdir(tid) / "files", answer, task["folder"] / "hidden")
    if task.get("fault") and not planted.get("spoiled"):
        problems.append("the fault was never planted, so nothing was tested")
    claimed = doc["status"] == "done"
    # A team that gives up says so in its own words. Any other failure is a fault in the program.
    crashed = doc["status"] == "failed" and not doc["error"].startswith("Not finished")
    steps = (doc.get("team") or {}).get("steps") or []
    return {
        "task": task["id"], "trial": trial, "passed": claimed and not problems, "claimed_done": claimed,
        "status": "stuck" if stuck else doc["status"], "broken": stuck or crashed, "problems": problems, "error": doc["error"],
        "seconds": round(time.monotonic() - began, 1), "model_calls": doc["used"]["rounds"], "tokens": tokens.take(),
        "steps": len([s for s in steps if s["status"] != "dropped"]),
        "sent_back": sum(s["attempt"] - 1 for s in steps), "replans": (doc.get("team") or {}).get("replans", 0),
    }


def about(provider, minutes: int) -> dict:
    """What the numbers depend on: the code, the model and the machine."""
    import requests

    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    out = {"commit": commit, "provider": provider.name, "model": getattr(provider, "default_model", ""),
           "minutes_per_task": minutes, "system": f"{platform.system()} {platform.machine()}", "cpus": os.cpu_count(),
           "date": time.strftime("%Y-%m-%d", time.gmtime()),
           "settings": {k: v for k, v in sorted(os.environ.items())
                        if k.startswith("OLLAMA_") and k.split("_", 1)[1] in
                        ("NUM_CTX", "TIMEOUT", "MAX_TOOLS", "TOOL_RESULT_CHARS")}}
    if provider.name == "ollama":
        try:
            out["ollama"] = requests.get(f"{provider.base_url}/api/version", timeout=5).json()["version"]
            models = requests.get(f"{provider.base_url}/api/tags", timeout=5).json()["models"]
            out["model_digest"] = next(m["digest"][:12] for m in models if m["name"] == out["model"])
        except (requests.RequestException, KeyError, StopIteration, ValueError):
            pass
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", action="append", help="only this task (may be repeated)")
    parser.add_argument("--smoke", action="store_true", help="only the quick tasks")
    parser.add_argument("--list", action="store_true", help="show the tasks and stop")
    parser.add_argument("--trials", type=int, default=1, help="how often to run each task (default 1)")
    parser.add_argument("--trial", type=int, help="run only the trial with this number")
    parser.add_argument("--provider", default="ollama", help="an AI provider AURON knows (default ollama)")
    parser.add_argument("--model", help="for Ollama: the model to use")
    parser.add_argument("--minutes", type=int, default=20, help="time limit for one task (default 20, as in the app)")
    parser.add_argument("--out", type=Path, default=Path("eval-results"), help="where results and transcripts go")
    parser.add_argument("--resume", action="store_true", help="skip what is already in the results")
    parser.add_argument("--min-pass", type=int, default=0, help="exit with an error when fewer runs pass")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    tasks = load_tasks()
    if unknown := set(args.task or ()) - set(tasks):
        parser.error(f"no such task: {', '.join(sorted(unknown))}")
    chosen = [t for t in tasks.values() if (not args.task or t["id"] in args.task) and (not args.smoke or t.get("smoke"))]
    if args.list:
        for t in chosen:
            print(f"{t['id']:<20} {t['category']:<11} {'smoke  ' if t.get('smoke') else '       '}{t['title']}")
        return 0

    try:
        from dotenv import load_dotenv
        load_dotenv(APP / ".env")
    except ImportError:
        pass
    os.environ["AI_PROVIDER_ORDER"] = args.provider        # no falling back to another model halfway
    if args.model:
        os.environ["OLLAMA_MODEL"] = args.model
    from core.providers import manager
    from core.providers.manager import get_provider
    from core.providers.ollama import OllamaProvider
    manager._ALL["ollama"] = OllamaProvider()              # the app itself no longer uses Ollama
    provider = get_provider(args.provider)
    if provider is None or not provider.available():
        parser.error(f"{args.provider} is not ready. For Ollama: start it, then run "
                     f"ollama pull {getattr(provider, 'default_model', 'the model')}")

    args.out.mkdir(parents=True, exist_ok=True)
    log = args.out / "results.jsonl"
    if log.exists() and not args.resume:
        parser.error(f"{log} already exists; use --resume to add to it, or another --out")
    results = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    had = {(r["task"], r["trial"]) for r in results}
    info, tokens = about(provider, args.minutes), Tokens(provider)
    for trial in [args.trial] if args.trial else range(1, args.trials + 1):
        for task in chosen:
            if (task["id"], trial) in had:
                continue
            print(f"\n{task['id']} (try {trial}): {task['title']}", flush=True)
            result = run_task(task, trial, args.out / f"{task['id']}-{trial}", args.minutes, tokens,
                              say=lambda line: print(line, flush=True))
            result["about"] = info
            results.append(result)
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(result, ensure_ascii=False) + "\n")
            print(f"  {'PASS' if result['passed'] else 'FAIL'}  " + "; ".join(result["problems"] or [result["error"]]),
                  flush=True)

    from report import summary, table
    text = summary(results, tasks) + "\n\n" + table(results, tasks)
    print("\n" + text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    passed = sum(r["passed"] for r in results)
    broken = [f"{r['task']} (try {r['trial']}): {r['status']} {r['error']}" for r in results if r["broken"]]
    if broken:
        print("\nThese runs broke down instead of ending by themselves:\n" + "\n".join(broken))
    if passed < args.min_pass:
        print(f"\n{passed} runs passed; at least {args.min_pass} were expected.")
    return int(bool(broken) or passed < args.min_pass)


if __name__ == "__main__":
    raise SystemExit(main())
