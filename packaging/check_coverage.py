"""Fails when the parts of AURON that must not break lose their tests.

    python packaging/check_coverage.py coverage.json

The numbers are floors, a little under what the tests reach today. Raise one when
its tests improve; lower one only with a reason in the pull request.
"""
import json
import os
import sys

FLOORS = {
    "actions/command_runner.py": 95,
    "core/confirm.py": 75,
    "core/secret_store.py": 80,
    "core/task_agent.py": 85,
    "core/tool_arguments.py": 95,
    "core/tool_registry.py": 85,
    "core/assistant/live_tools.py": 90,
    "core/action_loader.py": 85,
    "dashboard/server.py": 85,
    "actions/browser_control.py": 80,
    "actions/file_controller.py": 80,
    "core/main.py": 75,
    "core/assistant/chat.py": 85,
    "core/assistant/speech.py": 80,
    "core/memory/memory_engine.py": 85,
    "core/updater.py": 80,
}
TOTAL_FLOOR = 70        # the README's coverage badge states this number; change both together


def main(report: str) -> int:
    with open(report, encoding="utf-8") as f:
        data = json.load(f)
    measured = {name.replace("\\", "/"): info["summary"]["percent_covered"] for name, info in data["files"].items()}
    rows = [(name, measured.get(name, 0.0), floor) for name, floor in FLOORS.items()]
    rows.append(("Everything", data["totals"]["percent_covered"], TOTAL_FLOOR))
    lines = ["| Part | Covered | Floor | |", "|---|---|---|---|"]
    lines += [f"| {name} | {got:.1f}% | {floor}% | {'ok' if got >= floor else 'TOO LOW'} |" for name, got, floor in rows]
    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"### Test coverage\n\n{text}\n")
    return int(any(got < floor for _, got, floor in rows))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
