"""Shopping lists, quizzes, build guides, the disk map, code changes and the notes galaxy."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import auron_plugins, code_project, knowledge_galaxy  # noqa: E402


@pytest.fixture()
def ai(monkeypatch):
    """The AI answers with whatever the test queues; an exception is raised."""
    import core.providers
    answers, asked = [], []

    def answer(**request):
        asked.append(request["prompt"])
        reply = answers.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(core.providers, "AI", NS(generate=answer, generate_json=answer))
    return NS(answers=answers, asked=asked)


@pytest.fixture()
def plugin(private_files, monkeypatch):
    folder = private_files(auron_plugins)
    opened = []
    monkeypatch.setattr(auron_plugins.webbrowser, "open", opened.append)

    def run(action, player=None, **parameters):
        return auron_plugins.auron_plugins({"action": action, **parameters}, player=player)
    run.opened, run.folder = opened, folder
    return run


# ── Ready-made tools ─────────────────────────────────────────────────────────

def test_a_shopping_list_from_start_to_finish(plugin):
    assert plugin("shopping_list") == plugin("shopping_clear").replace("already ", "") == "Your shopping list is empty."
    assert plugin("shopping_add", item="Milk") == "Added Milk to your shopping list."
    assert plugin("shopping_add", item="milk") == "milk is already on the shopping list."
    plugin("shopping_add", item="Eggs")
    assert plugin("shopping_check", item="MILK") == "MILK checked off."
    assert plugin("shopping_list") == "Shopping list:\n[x] Milk\n[ ] Eggs"
    assert plugin("shopping_check", item="milk").endswith("put back on the list.")
    assert plugin("shopping_remove", item="eggs") == "Removed eggs from your shopping list."
    assert plugin("shopping_list") == "Shopping list:\n[ ] Milk"
    assert plugin("shopping_clear") == "Cleared the shopping list."
    for action in ("shopping_remove", "shopping_check"):
        assert "couldn't find Tea" in plugin(action, item="Tea")
    assert {plugin(a) for a in ("shopping_add", "shopping_remove", "shopping_check")} == {
        "Tell me the item to add.", "Tell me which item to remove.", "Tell me which item you bought."}
    assert "Unknown" in plugin("shopping_steal") and "Choose shopping_add" in plugin("dance")


def test_a_damaged_list_starts_again(plugin):
    auron_plugins.DATA_DIR.mkdir(parents=True)
    auron_plugins.STATE_FILE.write_text("{broken")
    assert plugin("shopping_list") == "Your shopping list is empty."


QUESTIONS = {"questions": [
    {"question": "Capital of France?", "options": ["A. Rome", "B. Paris", "C. Oslo", "D. Bonn"], "answer": "B",
     "explanation": "Paris since 987."},
    "not a question",
    {"question": "2+2?", "options": ["A. 4", "B. 5", "C. 6", "D. 7"], "answer": "A"}]}


def test_a_quiz_keeps_score(plugin, ai):
    assert "isn't an active quiz" in plugin("quiz_answer", answer="A")
    ai.answers.append(QUESTIONS)
    first = plugin("quiz_start", topic="Mixed", count=99, difficulty="impossible")
    assert first.startswith("Quiz: Mixed · Question 1/2\nCapital of France?\nA. Rome")
    assert "Create 10 multiple-choice" in ai.asked[0] and "medium difficulty" in ai.asked[0]
    assert plugin("quiz_answer", answer="maybe") == "Choose A, B, C or D."
    after = plugin("quiz_answer", answer="b")
    assert after.startswith("Correct. Paris since 987.") and "Question 2/2" in after
    assert plugin("quiz_answer", answer="C") == "Not quite. The answer is A.\n\nQuiz complete: 1/2 correct."
    assert plugin("quiz_answer", answer="A") == "Quiz complete: 1/2 correct."


def test_a_quiz_that_cannot_be_made(plugin, ai):
    ai.answers += [RuntimeError("offline"), {"questions": []}]
    assert "topic first" in plugin("quiz_start")
    assert plugin("quiz_start", topic="x") == "I couldn't create a quiz right now: offline"
    assert "didn't return a usable quiz" in plugin("quiz_start", topic="x")


def test_a_build_guide_is_saved_and_shown(plugin, ai):
    ai.answers += ["1. Cut the wood.", RuntimeError("offline"), "[AI error: none]", ""]
    shown = []
    said = plugin("build_guide", player=NS(show_content=lambda *a: shown.append(a)), topic="Bird House!", details="pine")
    guide = plugin.folder / "Data" / "Build Guides" / "bird-house.md"
    assert said == f"Build guide created: {guide}"
    assert guide.read_text(encoding="utf-8") == "# Bird House!\n\n1. Cut the wood.\n"
    assert shown == [("BUILD GUIDE", "1. Cut the wood.")] and "pine" in ai.asked[0]
    assert "couldn't create the guide" in plugin("build_guide", topic="x")
    assert plugin("build_guide", topic="x") == "[AI error: none]"
    assert "did not return a guide" in plugin("build_guide", topic="x")
    assert "what you want a build guide for" in plugin("build_guide")


def test_the_disk_map_puts_the_biggest_first(plugin, tmp_path):
    folder = tmp_path / "stuff"
    (folder / "big <b>" / "deep").mkdir(parents=True) if sys.platform != "win32" else (folder / "big & b" / "deep").mkdir(parents=True)
    next(folder.iterdir()).joinpath("deep", "film.bin").write_bytes(b"0" * 5000)
    (folder / "small.txt").write_text("x")
    said = plugin("disk_map", path=str(folder))
    report = (auron_plugins.DATA_DIR / "disk-map.html").read_text(encoding="utf-8")
    assert "Disk map opened" in said and plugin.opened[0].endswith("disk-map.html")
    assert report.index("big &") < report.index("small.txt") and "<b>Drive" not in report and "big <b>" not in report
    assert auron_plugins._dir_size(folder) == (5001, False) and auron_plugins._dir_size(folder, limit=1)[1] is True
    (tmp_path / "empty").mkdir()
    assert "no readable items" in plugin("disk_map", path=str(tmp_path / "empty"))
    assert "couldn't open that folder" in plugin("disk_map", path=str(tmp_path / "nowhere"))


# ── Changing code in a project ───────────────────────────────────────────────

@pytest.fixture()
def project(tmp_path, monkeypatch, ai):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "app.py").write_bytes(b"\xef\xbb\xbfprint('hello')\nx = 1\n")
    (root / ".env").write_text("KEY=1")
    opened = []
    monkeypatch.setattr(code_project, "_open_project", opened.append)
    monkeypatch.setattr(code_project, "__file__", str(tmp_path / "app" / "actions" / "code_project.py"))

    def change(*answers, **kwargs):
        ai.answers[:] = answers
        return code_project.code_project({"project": str(root), "task": "say bye"}, **kwargs)
    change.root, change.opened, change.backups = root, opened, tmp_path / "app" / "Data" / "Code Backups"
    return change


def edit(old, new, path="app.py"):
    return {"summary": "Done.", "changes": [{"path": path, "edits": [{"old": old, "new": new}]}]}


def test_a_code_change_is_made_backed_up_and_reported(project):
    log = []
    answer = edit("'hello'", "'bye'")
    answer["new_files"] = [{"path": "docs/notes.md", "content": "New\n"}]
    said = project({"files": ["app.py", "docs/notes.md", "app.py"]}, answer, player=NS(write_log=log.append))
    assert said.startswith("Done.\nChanged files: app.py, docs/notes.md") and "did not run project checks" in said
    assert (project.root / "app.py").read_bytes() == b"\xef\xbb\xbfprint('bye')\nx = 1\n"
    assert (project.root / "docs" / "notes.md").read_text() == "New\n"
    assert [p.read_bytes() for p in project.backups.rglob("app.py")] == [b"\xef\xbb\xbfprint('hello')\nx = 1\n"]
    assert project.opened == [project.root] and log == ["[Code Agent] Changed: app.py, docs/notes.md"]


@pytest.mark.parametrize("plan, answer, says", [
    ({"files": ["../other.py"]}, None, "Unsafe project-relative path"),
    ({"files": ["/etc/passwd"]}, None, "Unsafe project-relative path"),
    ({"files": [".git/config"]}, None, "cannot be edited"),
    ({"files": [".env"]}, None, "won't edit a sensitive file"),
    ({"files": []}, None, "couldn't identify which project files"),
    ({"files": "app.py"}, None, "couldn't identify which project files"),
    ({"files": ["app.py"]}, "text", "did not return a valid edit plan"),
    ({"files": ["app.py"]}, {"changes": []}, "no applicable file changes"),
    ({"files": ["app.py"]}, edit("x = 1", "x = 2", path="other.py"), "unreviewed file"),
    ({"files": ["app.py"]}, edit("missing", "x"), "no longer matches"),
    ({"files": ["app.py"]}, edit("", "x"), "non-empty exact old text"),
    ({"files": ["app.py"]}, {"changes": [{"path": "app.py", "edits": "all"}]}, "Invalid edits"),
    ({"files": ["app.py"]}, {"new_files": [{"path": "sneaky.py", "content": "x"}]}, "not approved"),
    ({"files": ["new.py"]}, {"new_files": [{"path": "new.py", "content": " "}]}, "content is empty"),
    (RuntimeError("offline"), None, "Code edit failed: offline"),
])
def test_an_unsafe_or_unclear_change_touches_nothing(project, plan, answer, says):
    before = {p: p.read_bytes() for p in project.root.rglob("*") if p.is_file()}
    assert says in project(plan, answer)
    assert {p: p.read_bytes() for p in project.root.rglob("*") if p.is_file()} == before


def test_a_failed_write_puts_every_file_back(project, monkeypatch):
    real, spoken = code_project.os.replace, []

    def replace(source, target):
        if Path(target).name == "b.py":
            raise OSError("disk full")
        real(source, target)
    monkeypatch.setattr(code_project.os, "replace", replace)
    answer = edit("x = 1", "x = 2")
    answer["new_files"] = [{"path": "a.py", "content": "a"}, {"path": "b.py", "content": "b"}]
    said = project({"files": ["app.py", "a.py", "b.py"]}, answer, speak=spoken.append)
    assert said == "Code edit failed: disk full" and "left the project files unchanged" in spoken[0]
    assert (project.root / "app.py").read_bytes().endswith(b"x = 1\n") and not (project.root / "a.py").exists()


def test_which_project(private_files, monkeypatch):
    private_files()
    home = Path.home()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert "Give me the project folder" in code_project.code_project({"project": "shop"})
    ask = {"project": "shop", "task": "x"}
    assert "couldn't find project 'shop'" in code_project.code_project(ask)
    for parent in ("Desktop", "Projects"):
        (home / parent / "shop").mkdir(parents=True)
    assert "multiple matching projects" in code_project.code_project(ask)


# ── The notes galaxy ─────────────────────────────────────────────────────────

class Window:
    def __init__(self):
        self.calls, self.visible, self.ready = [], False, True
        self.loaded = NS(is_set=lambda: True)

    def open(self):
        self.visible = True

    def close_galaxy(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def wait_ready(self):
        return self.ready

    def call(self, name, data, **_):
        self.calls.append((name, data))


@pytest.fixture()
def galaxy(tmp_path, monkeypatch, private_files):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "tea.md").write_text("# Tea\nGreen tea brews at 80 degrees.", encoding="utf-8")
    private_files(knowledge_galaxy.knowledge_notes)
    window, saved = Window(), {}
    index = NS(notes_dir=notes, nodes=[1], graph=lambda: {"nodes": [1]},
               ask=lambda q, butler: {"answer": f"About {q}"}, remember=lambda text: {"title": text})
    monkeypatch.setattr(knowledge_galaxy, "_window", lambda create=True: window)
    monkeypatch.setattr(knowledge_galaxy, "_pushed_root", None)
    monkeypatch.setattr(knowledge_galaxy.knowledge_notes, "shared_index", lambda *a, **k: (saved.update(scan=(a, k)), index)[1])
    monkeypatch.setattr(knowledge_galaxy.knowledge_notes, "save_settings", lambda **k: saved.update(k))
    monkeypatch.setattr(knowledge_galaxy, "HOST", {"submit": None, "listen": None, "speak": None})
    yield NS(window=window, index=index, saved=saved, notes=notes, run=lambda **p: knowledge_galaxy.knowledge_galaxy(p))
    knowledge_galaxy.galaxy_intents.clear_focus()


def test_opening_the_galaxy_loads_the_notes_once(galaxy):
    greeting = knowledge_galaxy.knowledge_notes.greeting(1, False)
    assert galaxy.run() == greeting and galaxy.run(action="open") == greeting
    assert [name for name, _ in galaxy.window.calls] == ["load"]
    galaxy.run(action="rescan")
    assert len(galaxy.window.calls) == 2 and galaxy.saved["scan"][1] == {"rescan": True}
    galaxy.index.nodes = []
    assert "no markdown notes" in galaxy.run()
    assert galaxy.run(action="close") == "Closed the knowledge galaxy." and not galaxy.window.visible


def test_asking_and_remembering_open_the_galaxy(galaxy):
    assert galaxy.run(action="ask", question="tea") == "About tea" and galaxy.window.visible
    assert [name for name, _ in galaxy.window.calls] == ["load", "status", "answer"]
    assert galaxy.run(action="ask") == "What would you like to ask your notes?"
    assert "Mugs" in galaxy.run(action="remember", text="Mugs")
    assert galaxy.window.calls[-1] == ("addNode", {"title": "Mugs"})


def test_the_notes_folder_and_the_butler(galaxy):
    assert "can't find a folder" in galaxy.run(action="folder", path="/nowhere")
    galaxy.run(action="open", path=f'"{galaxy.notes}"')
    assert galaxy.saved["notes_dir"] == str(galaxy.notes)
    assert galaxy.run(action="butler", on="true").startswith("Butler mode engaged")
    assert galaxy.saved["butler_mode"] is True and galaxy.window.calls[-1] == ("setButler", {"on": True})
    assert galaxy.run(action="butler", on=False).startswith("Butler mode off")


def test_a_galaxy_that_does_not_load(galaxy):
    galaxy.window.ready = False
    assert galaxy.run() == galaxy.run(action="folder", path=str(galaxy.notes)) == "The knowledge galaxy page did not load."
    assert galaxy.run(action="ask", question="tea") == "About tea" and galaxy.window.calls == []
    assert "don't know the galaxy action 'dance'" in galaxy.run(action="dance")


def test_typing_and_talking_to_the_galaxy(galaxy):
    spoken, heard = [], []
    knowledge_galaxy.HOST.update(speak=spoken.append, listen=lambda: heard.append(True))
    knowledge_galaxy._on_submit("what do my notes say about tea?")
    assert spoken and "tea" in spoken[0].lower()
    knowledge_galaxy._on_listen()
    assert heard and galaxy.window.calls[-1][1]["state"] == "listening"
    typed = []
    knowledge_galaxy.HOST["submit"] = typed.append
    knowledge_galaxy._on_submit("hello")
    assert typed == ["hello"]
