"""Every tool AURON offers follows the same rules, whichever file it lives in."""
import ast
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # as main.py is started

from core.action_loader import ActionRecord, ActionRegistry, _validate, discover_actions  # noqa: E402
from core.tool_arguments import fit, fit_call  # noqa: E402

ACTIONS = Path(__file__).resolve().parents[2] / "actions"

try:
    from core import main as auron_main
except BaseException as _error:               # GUI packages or a display missing
    auron_main, WHY = None, repr(_error)[:120]
else:
    WHY = ""
needs_app = pytest.mark.skipif(auron_main is None, reason=f"core.main cannot be imported here: {WHY}")


# ── The arguments ───────────────────────────────────────────────────────────

SCHEMA = {"type": "OBJECT", "properties": {
    "text": {"type": "STRING"}, "on": {"type": "BOOLEAN"}, "count": {"type": "INTEGER"},
    "ratio": {"type": "NUMBER"}, "items": {"type": "ARRAY"}, "data": {"type": "OBJECT"}, "free": {}}}


@pytest.mark.parametrize("sent, used", [
    ({"text": 5}, {"text": "5"}), ({"text": True}, {"text": "true"}), ({"text": ["a", 1]}, {"text": "a, 1"}),
    ({"text": {"a": [1]}}, {"text": '{"a": [1]}'}), ({"text": [["a"]]}, {"text": '[["a"]]'}),
    ({"on": "false"}, {"on": False}), ({"on": "Yes"}, {"on": True}), ({"on": 1}, {"on": True}),
    ({"count": "3"}, {"count": 3}), ({"count": 3.0}, {"count": 3}),
    ({"ratio": "0.5"}, {"ratio": 0.5}), ({"ratio": 2}, {"ratio": 2}),
    ({"items": "one"}, {"items": ["one"]}), ({"items": [1]}, {"items": [1]}),
    ({"data": '{"a": 1}'}, {"data": {"a": 1}}), ({"data": ""}, {"data": {}}),
    ({"text": None, "count": None}, {}), ({"free": 5, "other": [1]}, {"free": 5, "other": [1]}),
])
def test_values_are_fitted_to_the_declared_type(sent, used):
    assert fit(SCHEMA, sent) == used


@pytest.mark.parametrize("sent", [{"on": "maybe"}, {"count": "many"}, {"count": "inf"}, {"count": [1]},
                                  {"ratio": "nan"}, {"data": "not json"}, {"data": "[1]"}])
def test_unusable_values_are_explained(sent):
    with pytest.raises(ValueError, match=f"'{next(iter(sent))}' must be"):
        fit(SCHEMA, sent)


def test_tools_without_a_declaration_get_what_was_sent():
    assert fit_call([{"name": "a", "parameters": SCHEMA}], "b", {"text": 5}) == {"text": 5}
    assert fit(None, {"text": 5}) == {"text": 5}


# ── The files in actions/ ───────────────────────────────────────────────────

def _registry():
    problems = []
    registry = discover_actions(ACTIONS, logger=lambda s: problems.append(s) if "rejected" in s else None)
    return registry, problems


@needs_app
def test_every_tool_file_is_valid():
    registry, problems = _registry()
    assert problems == []
    assert len(registry.names()) >= 34


@needs_app
def test_only_reviewed_tools_count_as_harmless():
    """A "read" tool may run without asking, so it must not open programs or windows,
    write files, or look through the camera, the screen or the user's folders."""
    _registry()
    marked = {n for n in sys.modules if n.startswith("actions.")
              and (getattr(sys.modules[n], "TOOL", None) or {}).get("risk") == "read"}
    assert marked == {"actions.web_search", "actions.live_info"}


@pytest.mark.parametrize("path", sorted(ACTIONS.glob("*.py")), ids=lambda p: p.stem)
def test_no_file_hides_every_error(path):
    """A bare ``except:`` also swallows Ctrl+C and AURON's own shutdown."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    assert [n.lineno for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.type is None] == []


@pytest.mark.parametrize("tool, error", [
    (None, "No module-level TOOL"), ({"name": "a b"}, "identifier"), ({"name": "a"}, "description"),
    ({"name": "a", "description": "d", "parameters": {}}, "OBJECT"),
    ({"name": "a", "description": "d"}, "handler"),
])
def test_broken_tool_files_are_refused_with_the_reason(tool, error):
    record = _validate(NS(TOOL=tool), "x.py")
    assert not record.valid and error in record.error


def test_one_broken_file_does_not_stop_the_others(tmp_path):
    good = 'def run(parameters, speak=None):\n    return "ok"\n' \
           'TOOL = {"name": "%s", "description": "d", "handler": run}\n'
    (tmp_path / "contract_a.py").write_text(good % "a", encoding="utf-8")
    (tmp_path / "contract_b.py").write_text(good % "a", encoding="utf-8")
    (tmp_path / "contract_c.py").write_text("import nothing_like_this", encoding="utf-8")
    (tmp_path / "contract_d.py").write_text(good % "core_tool", encoding="utf-8")
    (tmp_path / "contract_e.py").write_text("x = 1", encoding="utf-8")
    log = []
    registry = discover_actions(tmp_path, {"core_tool"}, log.append)
    assert registry.names() == {"a"} and registry.has("a")
    assert registry.run("a", {}) == "ok"
    assert [d["name"] for d in registry.get_tool_declarations()] == ["a"]
    assert sum("rejected" in line for line in log) == 3


def test_a_crashing_tool_is_reported_not_raised():
    def crash(parameters):
        raise RuntimeError("no disk")
    log = []
    registry = ActionRegistry({"a": ActionRecord("a", handler=crash, valid=True)}, log.append)
    assert registry.run("a", {}) == "Tool 'a' failed: no disk"
    assert "crashed" in log[0]
    assert "not available" in registry.run("b", {})


# ── The running app ─────────────────────────────────────────────────────────

WRONG = {"STRING": 5, "BOOLEAN": "true", "INTEGER": "5", "NUMBER": "5", "ARRAY": "x", "OBJECT": "{}"}
RIGHT = {"STRING": str, "BOOLEAN": bool, "INTEGER": int, "NUMBER": (int, float), "ARRAY": list, "OBJECT": dict}


@needs_app
def test_every_declared_tool_gets_the_types_it_declares():
    names = [d["name"] for d in auron_main.TOOL_DECLARATIONS]
    assert len(names) == len(set(names))
    for declaration in auron_main.TOOL_DECLARATIONS:
        assert declaration["description"].strip(), declaration["name"]
        properties = (declaration.get("parameters") or {}).get("properties") or {}
        kinds = {name: str(p["type"]).upper() for name, p in properties.items()}
        fitted = fit_call(auron_main.TOOL_DECLARATIONS, declaration["name"],
                          {name: WRONG[kind] for name, kind in kinds.items()})
        for name, kind in kinds.items():
            assert isinstance(fitted[name], RIGHT[kind]), f"{declaration['name']}.{name}"


@needs_app
def test_the_ai_is_told_about_exactly_what_each_tool_file_accepts():
    """A setting missing from the list can't be used, and an extra one is silently ignored."""
    registry, _ = _registry()
    listed = {d["name"]: d.get("parameters") or {} for d in auron_main.TOOL_DECLARATIONS}
    for declaration in registry.get_tool_declarations():
        name = declaration["name"]
        if name in listed:
            theirs, ours = declaration["parameters"], listed[name]
            assert set(theirs.get("properties", {})) == set(ours.get("properties", {})), name
            assert theirs.get("required", []) == ours.get("required", []), name


def test_xml_with_its_own_entities_is_not_opened(tmp_path):
    from actions import file_processor, live_info
    bomb = '<!DOCTYPE a [<!ENTITY b "x"><!ENTITY c "&b;&b;">]><a>&c;</a>'
    results = {}
    for name, text in {"good": "<a>1</a>", "bad": "<a>", "bomb": bomb}.items():
        path = tmp_path / f"{name}.xml"
        path.write_text(text, encoding="utf-8")
        results[name] = file_processor.handle_json(path, "validate", {})
    assert "is well-formed" in results["good"]
    assert "isn't well-formed" in results["bad"]
    assert "didn't open it" in results["bomb"]
    with mock.patch.object(live_info, "_get", lambda url: NS(content=bomb.encode())), pytest.raises(ValueError):
        live_info.cricket_scores()


def _call(name, args):
    ui = mock.MagicMock(muted=True)
    app = NS(ui=ui, speak=mock.MagicMock(), speak_error=mock.MagicMock())
    app._request_user_confirmation = lambda key, title, detail, run: f"ASKED {title}\n{detail}"
    with mock.patch("core.companion.get_companion", side_effect=RuntimeError("not in tests")):
        response = asyncio.run(auron_main.JarvisLive._execute_tool(app, NS(id="1", name=name, args=args)))
    return response.response["result"], app


@needs_app
def test_a_tool_never_sees_the_wrong_type():
    seen = []
    with mock.patch.object(auron_main, "scheduler", lambda parameters, **_: seen.append(parameters) or "ok"):
        assert _call("scheduler", {"action": 5})[0] == "ok"
    assert seen == [{"action": "5"}]


@needs_app
def test_an_unusable_value_is_returned_to_the_ai():
    with mock.patch.object(auron_main, "flight_finder", lambda **_: pytest.fail("ran")):
        result, _ = _call("flight_finder", {"passengers": "several"})
    assert "'passengers' must be a whole number" in result


@needs_app
def test_a_tool_that_raises_is_reported_and_auron_carries_on():
    def crash(**_):
        raise RuntimeError("no disk")
    with mock.patch.object(auron_main, "scheduler", crash):
        result, app = _call("scheduler", {"action": "list"})
    assert result == "Tool 'scheduler' failed: no disk"
    app.speak_error.assert_called_once()


@needs_app
def test_what_the_ai_sends_is_not_printed(capsys):
    with mock.patch("core.safe_store.update_json"):
        _call("set_voice", {"mode": "gemini", "api_key": "top-secret"})
    assert "top-secret" not in capsys.readouterr().out


@needs_app
def test_risky_calls_ask_first():
    with mock.patch.object(auron_main, "game_updater", lambda **_: "updated"):
        assert _call("game_updater", {"shutdown_when_done": True})[0].startswith("ASKED")
        assert _call("game_updater", {"shutdown_when_done": "false"})[0] == "updated"
    with mock.patch("core.composio_integration.run_composio", lambda args: "ran"):
        send = {"action": "execute", "tool_slug": "GMAIL_SEND_EMAIL", "arguments": json.dumps({"to": "a@b.c"})}
        result = _call("composio", send)[0]
        assert result.startswith("ASKED") and "a@b.c" in result
        assert _call("composio", {**send, "tool_slug": "GMAIL_FETCH_EMAILS"})[0] == "ran"
    with mock.patch("actions.command_runner._run", lambda *_: pytest.fail("ran")):
        with mock.patch("core.confirm._show_cb", None):
            assert "have not done it" in _call("run_command", {"command": "echo", "confirm": True})[0]
