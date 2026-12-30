"""Turn eval results into the tables, the badge and the published file.

    python evals/report.py results/*/results.jsonl                  print the tables
    python evals/report.py results/*/results.jsonl --publish URL    also write evals/results/ and the README
                                                                    table; URL is the public run they came from
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
README = HERE.parent / "README.md"
APP_LIMIT = 20 * 60             # seconds AURON itself gives a task
START, END = "<!-- evals:start -->", "<!-- evals:end -->"


def _time(seconds: float) -> str:
    return f"{int(seconds) // 60}m {int(seconds) % 60:02d}s"


def _percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "n/a"


def _tokens(runs: list[dict]) -> str:
    counted = [r["tokens"]["input"] + r["tokens"]["output"] for r in runs if r["tokens"]]
    return f"{median(counted) / 1000:.1f}k" if counted else "n/a"


def table(results: list[dict], tasks: dict) -> str:
    """One line per task."""
    rows = ["| Task | Kind | Passed | Median time | Median tokens |", "|---|---|---|---|---|"]
    for tid, task in tasks.items():
        runs = [r for r in results if r["task"] == tid]
        if runs:
            rows.append(f"| {task['title']} (`{tid}`) | {task['category']} | {sum(r['passed'] for r in runs)} of {len(runs)} "
                        f"| {_time(median(r['seconds'] for r in runs))} | {_tokens(runs)} |")
    return "\n".join(rows)


def summary(results: list[dict], tasks: dict) -> str:
    """The whole suite in one table, including how often the team claimed work that was wrong."""
    n = len(results)
    if not n:
        return "No results."
    passed = sum(r["passed"] for r in results)
    wrong = sum(r["claimed_done"] and not r["passed"] for r in results)
    claimed = sum(r["claimed_done"] for r in results)
    about = results[0]["about"]
    return "\n".join([
        "| | |", "|---|---|",
        f"| **Pass rate** | **{_percent(passed, n)}** ({passed} of {n} runs, {len({r['task'] for r in results})} tasks) |",
        f"| Passed within the app's own limit of 20 minutes | {sum(r['passed'] and r['seconds'] <= APP_LIMIT for r in results)} of {n} |",
        f"| Said \"done\", but the result was wrong | {wrong} of {claimed} |",
        f"| Said itself that it did not finish | {n - claimed} |",
        f"| Median time for a task (limit: {about['minutes_per_task']} minutes) | {_time(median(r['seconds'] for r in results))} |",
        f"| Median model calls for a task | {median(r['model_calls'] for r in results):.0f} |",
        f"| Median tokens for a task | {_tokens(results)} |",
        f"| Model | {about['model'] or about['provider']} on {about['cpus']} CPUs, no GPU needed |"
        if about["provider"] == "ollama" else f"| Model | {about['model'] or about['provider']} |"])


def publish(results: list[dict], tasks: dict, source: str) -> None:
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    about = results[0]["about"]
    name = re.sub(r"[^a-z0-9.]+", "-", (about["model"] or about["provider"]).lower())
    rows = [{k: v for k, v in r.items() if k != "about"} for r in results]
    (folder / f"{name}.json").write_text(json.dumps({"source": source, "about": about, "runs": rows}, indent=1,
                                                    ensure_ascii=False) + "\n", encoding="utf-8")
    passed = sum(r["passed"] for r in results)
    rate = 100 * passed / len(results)
    (folder / "badge.json").write_text(json.dumps({
        "schemaVersion": 1, "label": f"agent evals ({about['model'] or about['provider']})",
        "message": f"{rate:.0f}% of {len(results)} runs",
        "color": "brightgreen" if rate >= 90 else "green" if rate >= 75 else "yellow" if rate >= 50 else "orange"}) + "\n",
        encoding="utf-8")
    text = README.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"README.md needs the lines {START} and {END}")
    body = (f"{summary(results, tasks)}\n\n<details>\n<summary>Results for each task</summary>\n\n"
            f"{table(results, tasks)}\n\n</details>\n\nMeasured on {about['date']} at commit `{about['commit'][:7]}`, "
            f"in [a public run]({source}).")
    head, rest = text.split(START, 1)
    README.write_text(f"{head}{START}\n{body}\n{END}{rest.split(END, 1)[1]}", encoding="utf-8")


def main() -> None:
    from run import load_tasks
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path, help="results.jsonl files")
    parser.add_argument("--publish", metavar="URL", help="write the results into the repository")
    args = parser.parse_args()
    tasks = load_tasks()
    results = [json.loads(line) for f in args.files for line in f.read_text(encoding="utf-8").splitlines()]
    setups = {(r["about"]["commit"], r["about"]["provider"], r["about"]["model"]) for r in results}
    if len(setups) > 1:
        raise SystemExit(f"these results come from different code or models: {sorted(setups)}")
    if len({(r["task"], r["trial"]) for r in results}) < len(results):
        raise SystemExit("the same try of the same task appears twice")
    results.sort(key=lambda r: (r["task"], r["trial"]))
    print(summary(results, tasks) + "\n\n" + table(results, tasks))
    if args.publish:
        publish(results, tasks, args.publish)


if __name__ == "__main__":
    main()
