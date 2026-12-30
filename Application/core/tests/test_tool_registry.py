"""The registry every background tool call goes through: arguments, policy, limits, log."""
import json
import threading
import time

import pytest

from core.tasks import data
from core.tasks.tools import TaskTools
from core.tool_registry import (ACT, READ, WORKSPACE, InvalidArguments, ToolRegistry, ToolSpec,
                                redact, validate)

SCHEMA = {"type": "OBJECT", "properties": {
    "city": {"type": "STRING"}, "days": {"type": "INTEGER"}, "ratio": {"type": "NUMBER"},
    "metric": {"type": "BOOLEAN"}, "mode": {"type": "STRING", "enum": ["short", "long"]},
    "tags": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["city"]}


def tool(handler=lambda args: "ok", **fields):
    fields = {"name": "tool", "description": "d", "parameters": {"type": "OBJECT", "properties": {}},
              "risk": READ, **fields}
    return ToolSpec(handler=handler, **fields)


# ── Arguments ──

def test_arguments_are_read_as_their_types():
    assert validate({"city": "Chennai", "days": "3", "ratio": "0.5", "metric": "true", "mode": "LONG",
                     "tags": ["a", 1]}, SCHEMA) == \
        {"city": "Chennai", "days": 3, "ratio": 0.5, "metric": True, "mode": "long", "tags": ["a", "1"]}


@pytest.mark.parametrize("args, said", [
    ({}, "missing: city"),
    ({"town": "Chennai"}, "no argument called town"),
    ({"city": ["Chennai"]}, "city must be text"),
    ({"city": "x", "days": 2.5}, "whole number"),
    ({"city": "x", "days": True}, "must be a number"),
    ({"city": "x", "ratio": "nan"}, "finite"),
    ({"city": "x", "mode": "medium"}, "one of: short, long"),
    ({"city": "x", "metric": "maybe"}, "true or false"),
    ({"city": "x", "tags": "a"}, "must be a list"),
])
def test_bad_arguments_are_refused_with_the_reason(args, said):
    with pytest.raises(InvalidArguments, match=said):
        validate(args, SCHEMA)


def test_bad_arguments_never_reach_the_handler():
    ran = []
    reg = ToolRegistry()
    reg.register(tool(ran.append, parameters=SCHEMA))
    assert reg.run("tool", {"days": 3}).startswith("status=failed")
    assert ran == [] and reg.history()[-1]["status"] == "invalid"


# ── Policy ──

def test_a_tool_that_does_not_state_its_risk_cannot_run_unapproved():
    ran = []
    reg = ToolRegistry()
    spec = reg.register_tool({"name": "send_message", "description": "d",
                              "handler": lambda parameters: ran.append(parameters)})
    assert spec.risk == ACT
    assert "approval" in reg.run("send_message")
    assert ran == [] and reg.history()[-1]["status"] == "refused"


@pytest.mark.parametrize("answer, runs", [(True, 1), (False, 0), ("yes", 0), (None, 0)])
def test_only_a_plain_yes_approves(answer, runs):
    ran = []
    reg = ToolRegistry(approve=lambda spec, args: answer)
    reg.register(tool(lambda args: ran.append(1), risk=ACT))
    reg.run("tool")
    assert len(ran) == runs


def test_an_approval_that_breaks_is_a_no():
    def broken(spec, args):
        raise RuntimeError("no window")
    ran = []
    reg = ToolRegistry(approve=broken, log=lambda m: None)
    reg.register(tool(lambda args: ran.append(1), risk=ACT))
    reg.run("tool")
    assert ran == []


def test_unknown_and_duplicate_tools():
    reg = ToolRegistry()
    reg.register(tool())
    assert "not available" in reg.run("format_disk")
    with pytest.raises(ValueError):
        reg.register(tool())
    with pytest.raises(ValueError):
        tool(risk="harmless")


# ── Timeouts and retries ──

def test_a_slow_tool_is_unverified_not_failed():
    release = threading.Event()
    reg = ToolRegistry()
    reg.register(tool(lambda args: release.wait(5), timeout=0.05))
    began = time.monotonic()
    assert reg.run("tool").startswith("status=unverified")
    assert time.monotonic() - began < 2
    release.set()


@pytest.mark.parametrize("risk, error, calls", [
    (READ, ConnectionError("reset"), 3), (READ, ValueError("bad"), 1), (WORKSPACE, ConnectionError("reset"), 1)])
def test_only_reads_are_retried_and_only_when_it_may_help(monkeypatch, risk, error, calls):
    monkeypatch.setattr("core.tool_registry._RETRY_PAUSE", 0)
    seen = []

    def handler(args):
        seen.append(1)
        raise error
    reg = ToolRegistry()
    reg.register(tool(handler, risk=risk, retries=2))
    assert reg.run("tool").startswith("status=failed")
    assert len(seen) == calls == reg.history()[-1]["attempts"]


# ── The log ──

def test_every_call_is_logged_without_secrets(tmp_path):
    reg = ToolRegistry(log_path=tmp_path / "log.jsonl", owner="analyst")
    reg.register(tool(parameters={"type": "OBJECT", "properties": {"api_key": {"type": "STRING"}}}))
    reg.run("tool", {"api_key": "sk-very-secret"})
    reg.run("missing", {"password": "hunter2"})
    text = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert "secret" not in text.replace("[hidden]", "") and "hunter2" not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert [(r["owner"], r["tool"], r["status"]) for r in rows] == \
        [("analyst", "tool", "ok"), ("analyst", "missing", "refused")]


def test_long_values_are_shortened_in_the_log():
    assert len(redact({"text": "x" * 5000})["text"]) < 300


# ── The background agents' tools ──

@pytest.fixture
def folder(tmp_path):
    (tmp_path / "task" / "inputs").mkdir(parents=True)
    (tmp_path / "task" / "inputs" / "sales.csv").write_text(
        'region,amount\nNorth,"1,200"\nSouth,800.50\nnorth,\nNorth,300\n', encoding="utf-8")
    (tmp_path / "private.txt").write_text("private", encoding="utf-8")
    return tmp_path / "task"


def test_an_agent_only_has_the_tools_it_was_given(folder):
    tools = TaskTools(folder, ["read_file", "send_message", "run_command"], log=lambda m: None)
    assert [d["name"] for d in tools.declarations()] == ["read_file"]
    for name in ("send_message", "run_command", "write_file"):
        assert "not available" in tools.execute(name, {"path": "x", "content": "y"})


def test_memory_is_never_given_to_an_agent_with_the_web(folder):
    assert "recall_memory" not in TaskTools(folder, ["fetch_page", "recall_memory"]).names


@pytest.mark.parametrize("path", ["../private.txt", "inputs/../../private.txt", "tool_log.jsonl", "/etc/hosts"])
def test_reading_stays_in_the_task_folder(folder, path):
    tools = TaskTools(folder, ["read_file"])
    tools.execute("read_file", {"path": "inputs/sales.csv"})        # so that the log file exists
    assert tools.execute("read_file", {"path": path}).startswith("status=failed")


def test_writing_stays_in_the_task_folder(folder):
    tools = TaskTools(folder, ["write_file"])
    assert tools.execute("write_file", {"path": "../../out.txt", "content": "x"}).startswith("status=failed")
    assert not (folder.parent / "out.txt").exists()
    tools.execute("write_file", {"path": "files/report.md", "content": "x"})
    assert (folder / "files" / "report.md").read_text(encoding="utf-8") == "x"


def test_file_processor_cannot_unpack_outside_the_task_folder(folder, monkeypatch):
    import actions.file_processor as fp
    got = []
    monkeypatch.setitem(fp.TOOL, "handler", lambda parameters: got.append(parameters) or "ok")
    tools = TaskTools(folder, ["file_processor"])
    args = {"file_path": "inputs/sales.csv", "action": "extract"}
    assert tools.execute("file_processor", {**args, "destination": "../../elsewhere"}).startswith("status=failed")
    assert got == []
    tools.execute("file_processor", {**args, "destination": "out"})
    assert got[0]["destination"] == str((folder / "files" / "out").resolve())


def test_table_sums_are_exact_and_say_what_was_skipped(folder):
    path = folder / "inputs" / "sales.csv"
    assert data.table_query(path, "sum", "Amount") == "sum of amount: 2300.5\n(from 4 rows; 1 skipped, not a number)"
    grouped = data.table_query(path, "sum", "amount", group_by="region")
    assert "North: 1500" in grouped and "South: 800.5" in grouped
    assert "count: 3" in data.table_query(path, "count", where_column="region", where_value="NORTH")
    with pytest.raises(ValueError, match="columns are: region, amount"):
        data.table_query(path, "sum", "price")


@pytest.mark.parametrize("text, answer", [("(1240 - 980) / 980 * 100", "26.5306"), ("0.1 + 0.2", "0.3"),
                                          ("round(2/3, 2)", "0.67"), ("sum([1, 2, 3])", "6"), ("-2 ** 2", "-4")])
def test_calculate(text, answer):
    assert data.calculate(text) == answer


@pytest.mark.parametrize("text", ["__import__('os').system('x')", "9**9**9", "1/0", "x + 1", "'a' * 3",
                                  "(1).__class__", "", "1" * 600])
def test_calculate_is_not_a_way_to_run_code(text):
    with pytest.raises(ValueError):
        data.calculate(text)
