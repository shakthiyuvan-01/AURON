"""The graders and the runner, without an AI model.

Every task comes with a correct solution (reference/) and with plausible wrong ones
(wrong/). A grader that fails the first, or passes any of the others, is broken.
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import report  # noqa: E402
import run  # noqa: E402
from graders import KINDS, grade  # noqa: E402

TASKS = run.load_tasks()
WRONG = [(tid, w.name) for tid, t in TASKS.items() for w in sorted((t["folder"] / "wrong").iterdir())]


def graded(task, folder):
    answer = folder / "answer.md"
    return grade(task["checks"], folder, answer.read_text(encoding="utf-8") if answer.exists() else "",
                 task["folder"] / "hidden")


@pytest.mark.parametrize("tid", TASKS)
def test_the_right_solution_passes_and_nothing_does_not(tid, tmp_path):
    task = TASKS[tid]
    assert {c["kind"] for c in task["checks"]} <= KINDS
    assert graded(task, task["folder"] / "reference") == []
    assert graded(task, tmp_path)


@pytest.mark.parametrize("tid, name", WRONG)
def test_a_wrong_solution_fails(tid, name, tmp_path):
    folder = TASKS[tid]["folder"]
    shutil.copytree(folder / "reference", tmp_path, dirs_exist_ok=True)
    shutil.copytree(folder / "wrong" / name, tmp_path, dirs_exist_ok=True)
    assert graded(TASKS[tid], tmp_path)


def test_numbers_are_read_the_way_people_write_them(tmp_path):
    check = [{"kind": "number", "path": "a.md", "value": 21780, "near": "total"}]
    for text, right in (("**Total**: $21,780.00", True), ("| Total | 21780 |", True), ("Total: 121780", False),
                        ("Total: 2178", False), ("North: 21780\nTotal: 5", False)):
        (tmp_path / "a.md").write_text(text, encoding="utf-8")
        assert (grade(check, tmp_path, "", tmp_path) == []) is right, text


class Script:
    """Stands in for the model: a plan of one step, a few sums and a file, and a checker that passes anything."""

    def __init__(self, content):
        self.content = content

    def __call__(self, system, turns, decls):
        def use(name, **args):
            return {"text": "", "calls": [{"id": f"c{len(turns)}", "name": name, "args": args}]}
        self.tools = getattr(self, "tools", set()) | {d["name"] for d in decls or []}
        if "[PHASE: PLAN]" in system:
            self.lead = system
            return {"text": json.dumps({"steps": [{"id": "r", "agent": "analyst", "instructions": "Write report.md"}]}),
                    "calls": []}
        if "[PHASE: WORK]" in system:
            if len(turns) == 1 and "revenue" in turns[0]["text"]:
                each = use("table_query", path="inputs/sales.csv", operation="sum", column="revenue", group_by="region")
                every = use("table_query", path="inputs/sales.csv", operation="sum", column="revenue")
                return {"text": "", "calls": each["calls"] + every["calls"]}
            return use("write_file", path="report.md", content=self.content) if len(turns) <= 3 else \
                {"text": "Saved report.md.", "calls": []}
        return use("read_file", path="files/report.md") if len(turns) == 1 else \
            use("submit_verdict", verdict="pass", reason="Looks right.", evidence=[self.content.splitlines()[0]])


def attempt(tid, content, tmp_path):
    model = Script(content)
    result = run.run_task(TASKS[tid], 1, tmp_path, 1, run.Tokens(None), ask=model, say=lambda line: None)
    return model, {**result, "about": {"provider": "script", "model": "", "cpus": 1, "commit": "c" * 40, "date": "today",
                                        "minutes_per_task": 1}}


def test_a_run_from_prompt_to_table(tmp_path):
    good = (TASKS["sales-report"]["folder"] / "reference" / "report.md").read_text(encoding="utf-8")
    model, right = attempt("sales-report", good, tmp_path / "1")
    assert right["passed"] and right["model_calls"] == 6
    assert not model.tools & run.WEB and "researcher" not in model.lead, "the team was offered the web"

    # The checker is fooled here. The graders are not, and the claim is counted against the team.
    _, wrong = attempt("sales-report", good.replace("South", "West"), tmp_path / "2")
    assert wrong["claimed_done"] and not wrong["passed"]
    assert "South" in wrong["problems"][0]
    text = report.summary([right, wrong], TASKS)
    assert "**50%** (1 of 2 runs, 1 tasks)" in text and "| 1 of 2 |" in text


def test_a_planted_error_is_caught_by_code_when_the_checker_misses_it(tmp_path):
    good = (TASKS["sales-report"]["folder"] / "reference" / "report.md").read_text(encoding="utf-8")
    _, result = attempt("planted-error", good, tmp_path)
    assert result["passed"] and result["sent_back"] == 1


def test_a_crash_is_not_mistaken_for_giving_up(tmp_path):
    def crash(system, turns, decls):
        raise TypeError("a fault in the program")
    result = run.run_task(TASKS["sales-report"], 1, tmp_path / "1", 1, run.Tokens(None), ask=crash, say=lambda line: None)
    assert result["broken"] and not result["passed"]
    honest = run.run_task(TASKS["sales-report"], 1, tmp_path / "2", 1, run.Tokens(None), say=lambda line: None,
                          ask=lambda system, turns, decls: {"text": "no idea", "calls": []})
    assert honest["status"] == "failed" and not honest["broken"]


def test_publishing_replaces_only_the_marked_part(tmp_path, monkeypatch):
    _, result = attempt("sales-report", "Nothing here", tmp_path / "run")
    readme = tmp_path / "README.md"
    readme.write_text(f"before\n{report.START}\nold\n{report.END}\nafter\n", encoding="utf-8")
    monkeypatch.setattr(report, "README", readme)
    monkeypatch.setattr(report, "HERE", tmp_path)
    report.publish([result], TASKS, "https://example.org/run/1")
    text = readme.read_text(encoding="utf-8")
    assert text.startswith("before\n") and text.endswith("\nafter\n") and "old" not in text
    assert "https://example.org/run/1" in text
    assert json.loads((tmp_path / "results" / "badge.json").read_text())["message"] == "0% of 1 runs"
