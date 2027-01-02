"""Self Improve from request to applied change and back: planning, checks, journal, repair and its panel.

Everything runs on a small copy of AURON in a temp folder, with a scripted model.
"""
import json

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

import window_kit
from core import learned_rules
from core.self_improve import agent, heal, journal, panel

GREET = 'def greet(name):\n    return "hi " + name\n'
SKILL = '''"""Says the time."""
def run(parameters=None, player=None):
    return "noon"


TOOL = {"name": "say_time", "description": "d", "parameters": {}, "handler": run}
'''


@pytest.fixture()
def app(private_files, monkeypatch):
    root = private_files(agent, journal, heal, learned_rules)
    (root / "actions" / "ingested").mkdir(parents=True)
    (root / "core" / "config").mkdir(parents=True)
    (root / "actions" / "greet.py").write_text('"""Greets."""\n' + GREET, encoding="utf-8")
    (root / "core" / "config" / "secret.py").write_text("KEY = 1\n", encoding="utf-8")
    monkeypatch.setattr(heal, "_last_error", None)
    return root


@pytest.fixture()
def model(monkeypatch):
    replies, asked = [], []

    def ask(prompt, system, max_tokens=8000):
        asked.append(prompt)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, "fake/model"
    monkeypatch.setattr(agent, "_ask_model", ask)
    ask.replies, ask.asked = replies, asked
    return ask


def edit(find, replace, path="actions/greet.py"):
    return (f"SUMMARY: Friendlier greeting.\n=== EDIT: {path} ===\n<<<<<<< FIND\n{find}\n=======\n{replace}\n"
            ">>>>>>> REPLACE\n=== END ===\n")


def create(path, body):
    return f"SUMMARY: New.\n=== CREATE: {path} ===\n```python\n{body}```\n=== END ===\n"


GOOD_EDIT = edit('return "hi " + name', 'return "hello " + name')


# ── planning ──

def test_a_plan_reads_the_right_files_and_changes_nothing_yet(app, model):
    model.replies += ['["actions/greet.py", "core/config/secret.py", "actions/missing.py"]', GOOD_EDIT]
    steps = []
    p = agent.plan("make the greeting friendlier", steps.append)
    assert p.summary == "Friendlier greeting." and p.stats == (1, 1) and p.model == "fake/model"
    assert not p.hot_loadable and '+    return "hello " + name' in p.diff
    assert "actions/greet.py" in steps[1] and "FILE actions/greet.py" in model.asked[1]
    assert "secret" not in model.asked[0] + model.asked[1]          # protected files are never even listed
    assert "hi " in (app / "actions" / "greet.py").read_text()


def test_a_bad_first_draft_is_sent_back_once(app, model):
    model.replies += ["[]", edit("return", "retrun ((").replace("return\n", 'return "hi " + name\n'), GOOD_EDIT]
    assert agent.plan("x greeting", lambda s: None).stats == (1, 1)
    assert "IT FAILED VALIDATION" in model.asked[2] and "syntax error" in model.asked[2]
    model.replies += ["none", "nothing here", "still nothing"]
    with pytest.raises(agent.PlanError, match="did not return any file changes"):
        agent.plan("x", lambda s: None)
    with pytest.raises(agent.PlanError, match="Tell me what to improve"):
        agent.plan("  ")


@pytest.mark.parametrize("path, why", [
    ("../outside.py", "outside AURON's folder"), ("core/config/api_keys.json", "protected"),
    ("core/self_improve/agent.py", "protected"), (".env", "protected"), ("actions/tool.exe", "files can be changed"),
])
def test_protected_and_foreign_paths_are_refused(app, path, why):
    with pytest.raises(agent.PlanError, match=why):
        agent.check_path(path)


def test_paths_are_cleaned_up(app):
    assert agent.check_path(" `Application/actions/greet.py` ") == "actions/greet.py"


@pytest.mark.parametrize("reply, why", [
    (edit("not there", "x"), "could not find the text"),
    (edit("a", "x"), "appears"),
    (edit("a", "x", "actions/none.py"), "does not exist"),
    ("=== EDIT: actions/greet.py ===\nnothing\n=== END ===\n", "no FIND/REPLACE pair"),
    (edit('return "hi " + name', 'return "hi " + name'), "would not alter"),
])
def test_replies_that_cannot_be_applied(app, reply, why):
    with pytest.raises(agent.PlanError, match=why):
        agent.parse_reply(reply)


def test_two_edits_to_one_file_and_loose_spaces(app):
    (app / "actions" / "greet.py").write_text("a = 1   \nb = 2\n", encoding="utf-8")
    _, changes = agent.parse_reply(edit("a = 1\nb = 2", "a = 9\nb = 2") + edit("a = 9", "a = 10"))
    assert [c.new for c in changes] == ["a = 10\nb = 2\n"] and changes[0].old == "a = 1   \nb = 2\n"


@pytest.mark.parametrize("old, new, problem", [
    ("", "", None),
    ("TOOL = {", "TOOLS = {", "no module-level TOOL"),
    ('"handler": run', '"other": run', "missing 'handler'"),
    ('"say_time"', '"say time"', "snake_case"),
    ('"handler": run', '"handler": gone', "'gone' is not defined"),
])
def test_a_new_skill_is_checked_without_running_it(old, new, problem):
    body = SKILL.replace(old, new) if old else SKILL
    found = agent.validate([agent.Change("actions/ingested/clock.py", None, body)])
    assert found == [] if problem is None else problem in found[0]


def test_json_is_checked_too():
    assert "invalid JSON" in agent.validate([agent.Change("docs/a.json", None, "{")])[0]
    assert agent.validate([agent.Change("docs/a.md", None, "{")]) == []


def test_large_files_are_sent_as_outline_and_excerpts(app):
    lines = [f"x{i} = {i}" for i in range(6000)] + ["def weather_colour():", "    return 1"]
    (app / "actions" / "big.py").write_text("\n".join(lines), encoding="utf-8")
    text = agent.file_context("actions/big.py", "improve weather colour")
    assert len(text) < 5000 and "6001: def weather_colour():" in text and "x5990 = 5990" in text


def test_models_are_tried_in_order(monkeypatch):
    from core.providers import manager, xkiro
    monkeypatch.setenv("XKIRO_API_KEY", "k")
    monkeypatch.setattr(xkiro, "_post", lambda body, key, timeout: {"choices": [{"message": {"content": " done "}}]})
    text, who = agent._ask_model("p", "s")
    assert text == "done" and who.startswith("xkiro/")

    class Chain:
        answer, last_used = "from chain", "gemini"

        def generate(self, *a, **k):
            return self.answer
    monkeypatch.setattr(manager, "ProviderManager", Chain)
    monkeypatch.setattr(xkiro, "_post", lambda *a, **k: 1 / 0)
    assert agent._ask_model("p", "s") == ("from chain", "gemini")
    Chain.answer = "[AI error] none"
    with pytest.raises(agent.PlanError, match="No AI provider answered"):
        agent._ask_model("p", "s")


# ── journal ──

def proposal(*changes, summary="s"):
    return agent.Proposal("req", summary, list(changes))


def test_applied_changes_can_be_undone(app):
    old = (app / "actions" / "greet.py").read_text(encoding="utf-8")
    p = proposal(agent.Change("actions/greet.py", old, "x = 1\n"), agent.Change("docs/new.md", None, "hello\n"))
    folder = journal.apply(p)
    assert (app / "actions" / "greet.py").read_text() == "x = 1\n" and (app / "docs" / "new.md").exists()
    assert (folder / "change.diff").read_text() == p.diff
    assert journal.history()[0]["created"] == ["docs/new.md"]
    assert journal.undo()["status"] == "undone"
    assert (app / "actions" / "greet.py").read_text(encoding="utf-8") == old and not (app / "docs" / "new.md").exists()
    with pytest.raises(LookupError):
        journal.undo(p.id)
    events = [json.loads(line)["event"] for line in journal.LOG_PATH.read_text().splitlines()]
    assert events == ["applied", "undone"]


def test_a_write_that_fails_half_way_is_rolled_back(app):
    (app / "actions" / "folder.md").mkdir()
    p = proposal(agent.Change("docs/one.md", None, "1"), agent.Change("actions/folder.md", None, "2"))
    with pytest.raises(OSError):
        journal.apply(p)
    assert not (app / "docs" / "one.md").exists()


def test_broken_journal_entries_are_skipped(app):
    assert journal.history() == []
    (journal.JOURNAL_DIR / "x").mkdir(parents=True)
    (journal.JOURNAL_DIR / "x" / "manifest.json").write_text("{")
    assert journal.history() == []


# ── repair ──

def crash(app):
    return (f'Traceback (most recent call last):\n  File "{app / "actions" / "greet.py"}", line 3, in greet\n'
            '    return "hi " + name\nTypeError: can only concatenate str\n')


FIX = {"find": 'return "hi " + name', "replace": 'return "hi " + str(name)', "explanation": "Accept any name."}


def test_a_crash_is_repaired_and_checked(app, monkeypatch):
    from core.providers import AI
    monkeypatch.setattr(AI, "generate_json", lambda *a, **k: json.dumps(FIX))
    heal.record_error(crash(app))
    shown = heal.heal(apply_change=False)
    assert shown["ok"] and shown["message"] == "Accept any name." and "str(name)" not in (app / "actions" / "greet.py").read_text()
    done = heal.heal()
    assert done["ok"] and "applied and verified" in done["message"]
    assert "str(name)" in (app / "actions" / "greet.py").read_text()


@pytest.mark.parametrize("reply, why", [("not json", "did not return JSON"), ({"find": ""}, "usable fix"),
                                        (OSError("down"), "no provider wrote a fix")])
def test_a_repair_without_a_usable_answer_changes_nothing(app, monkeypatch, reply, why):
    from core.providers import AI

    def generate(*a, **k):
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(AI, "generate_json", generate)
    result = heal.heal(crash(app))
    assert not result["ok"] and why in result["message"]


def test_nothing_to_repair(app):
    assert "Paste the traceback" in heal.heal()["message"]
    assert "not point at code I am allowed" in heal.heal("ValueError: x")["message"]


# ── panel ──

@pytest.fixture()
def tab(app, model, monkeypatch, qapp):
    window_kit.threads(monkeypatch, panel)
    host = QWidget()
    host._input = QLineEdit(host)
    log = QWidget()
    header, stack, side = panel.build_log_tabs(log)
    lay = QVBoxLayout(host)
    lay.addWidget(header)
    lay.addWidget(stack)
    host.show()
    side.host, side.stack, side.header = host, stack, header
    side.text = lambda: side._view.toPlainText().replace(panel._LS, "\n")
    yield side
    host.close()
    host.deleteLater()
    qapp.processEvents()
    panel._ACTIVE = None


def test_a_spoken_request_shows_the_diff_and_waits(tab, app, model):
    model.replies += ["[]", GOOD_EDIT]
    assert panel.submit("make the greeting friendlier")
    assert tab.stack.currentIndex() == 1 and not tab._actions.isHidden()
    assert '+    return "hello " + name' in tab.text() and "needs a restart" in tab.text()
    assert "hello" not in (app / "actions" / "greet.py").read_text()
    tab.handle("no")
    assert "Discarded" in tab.text() and tab._actions.isHidden()
    model.replies += ["[]", GOOD_EDIT, "[]", GOOD_EDIT]
    tab.handle("greeting please")
    tab.handle("another greeting")
    assert "Replacing the change" in tab.text()
    tab._apply_btn.click()
    assert "hello" in (app / "actions" / "greet.py").read_text() and not tab._restart_btn.isHidden()
    tab.handle("history")
    assert "[applied]" in tab.text()
    tab.handle("status")
    assert "Applied self-changes: 1" in tab.text()
    tab.handle("undo")
    assert "Undid" in tab.text() and "hello" not in (app / "actions" / "greet.py").read_text()
    tab.handle("undo")
    assert "no applied self-improvement" in tab.text()


@pytest.mark.parametrize("errors, text", [({}, "say_time is live"), ({"clock": "boom"}, "Loading failed: clock: boom")])
def test_a_new_skill_goes_live_without_a_restart(tab, app, model, monkeypatch, errors, text):
    monkeypatch.setattr(journal, "hot_load", lambda paths: (["say_time"], errors))
    model.replies += ["[]", create("actions/ingested/clock.py", SKILL)]
    tab.handle("add a clock skill")
    assert "It loads straight away" in tab.text()
    tab.handle("yes")
    assert text in tab.text() and (app / "actions" / "ingested" / "clock.py").read_text() == SKILL
    tab.handle("undo")
    assert not (app / "actions" / "ingested" / "clock.py").exists()


def test_problems_are_explained(tab, model, monkeypatch):
    model.replies.append(agent.PlanError("No AI provider answered"))
    tab.handle("do something")
    assert "Could not build a safe change" in tab.text() and "No AI provider answered" in tab.text()
    tab.handle("history")
    assert "No self-improvements yet" in tab.text()
    tab.handle("heal")
    assert "No recent traceback" in tab.text()
    tab._busy = True
    tab.handle("something else")
    tab.handle("heal")
    assert tab.text().count("Still working on the last request") == 2


def test_repair_from_the_panel(tab, app, monkeypatch):
    from core.providers import AI
    monkeypatch.setattr(AI, "generate_json", lambda *a, **k: dict(FIX))
    (app / "FATAL_CRASH.log").write_text(crash(app))
    tab.handle("diagnose")
    assert tab._pending is not None
    tab.handle("heal " + crash(app))
    assert "applied and verified" in tab.text() and "str(name)" in (app / "actions" / "greet.py").read_text()
    monkeypatch.setattr(heal, "apply", lambda p: {"ok": False, "message": "compile check failed"})
    tab._on_planned(("heal-apply", proposal(agent.Change("actions/greet.py", "a\n", "b\n"))))
    assert "compile check failed" in tab.text()
    monkeypatch.setattr(heal, "apply", lambda p: 1 / 0)
    tab._on_planned(("heal-apply", proposal(agent.Change("actions/greet.py", "a\n", "b\n"))))
    assert "Apply failed, nothing was changed" in tab.text()
    monkeypatch.setattr(heal, "propose", lambda t: 1 / 0)
    tab.handle("diagnose x")
    assert "Could not build a safe change" in tab.text()


def test_rules_are_managed_here(tab):
    tab.handle("learn always answer in metric units")
    assert learned_rules.list_rules()[0]["rule"] == "Always answer in metric units"
    tab.handle("rules")
    assert "Always answer in metric units" in tab.text()


def test_long_diffs_are_shortened(tab):
    tab._view.diff("\n".join(f"+line {i}" for i in range(2000)))
    assert "more lines (full diff is saved" in tab.text()


def test_tabs_switch_by_mouse_and_keyboard_and_change_the_hint(tab):
    log_tab, improve = tab.header.findChildren(panel._Tab)
    QTest.mouseClick(improve, Qt.MouseButton.LeftButton)
    assert tab.stack.currentIndex() == 1 and "add a" in tab.host._input.placeholderText()
    tab._busy = True
    tab.set_placeholder(True)
    assert "Working on it" in tab.host._input.placeholderText()
    QTest.keyClick(log_tab, Qt.Key.Key_A)
    assert tab.stack.currentIndex() == 1
    QTest.keyClick(log_tab, Qt.Key.Key_Space)
    assert tab.stack.currentIndex() == 0 and "Type a command" in tab.host._input.placeholderText()
    assert improve.grab().toImage() != log_tab.grab().toImage()


def test_restart_opens_a_fresh_auron_and_closes_this_one(tab, monkeypatch, qapp):
    started = []
    monkeypatch.setattr(panel.subprocess, "Popen", lambda cmd, **k: started.append(cmd))
    monkeypatch.setattr(type(qapp), "quit", staticmethod(lambda: started.append("quit")))
    tab.handle("restart")
    assert started[-1] == "quit" and "time.sleep(3)" in started[0][2] and not tab.host.isVisible()


def test_requests_without_a_panel_are_refused():
    panel._ACTIVE = None
    assert panel.submit("x") is False
