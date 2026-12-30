"""Background tasks apart from the team: one agent, research, the model layer, and web pages."""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import requests

from core import outcome
from core.tasks import brain, research, web
from core.tasks.agents import load, parse
from core.tasks.brain import NoModel
from core.tasks.engine import TaskEngine, trim_turns

AGENTS = Path(__file__).resolve().parents[2] / "agents"


def say(text):
    return {"text": text, "calls": []}


def use(name, **args):
    return {"text": "", "calls": [{"id": "c1", "name": name, "args": args}]}


@pytest.fixture
def engine(tmp_path):
    made = []

    def make(model, **kw):
        events = []
        kw = {"tick": 0.01, "context_fn": lambda: {}, "log": lambda m: None, **kw}
        eng = TaskEngine(tmp_path / "tasks", tmp_path / "reports", [AGENTS], ask_fn=model,
                         notify=lambda event, task, text: events.append(event), **kw)
        eng.heard = events
        made.append(eng)
        return eng
    yield make
    for eng in made:
        eng.shutdown(wait=5)


def ended(eng, tid, status=("done", "failed", "cancelled")):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        task = eng.get(tid)
        if task["status"] in status and tid not in eng._flags:
            return task
        time.sleep(0.01)
    raise AssertionError(eng.get(tid))


# ── One agent ────────────────────────────────────────────────────────────────

def test_an_agent_works_with_its_tools_and_the_result_is_saved(engine):
    def model(system, turns, decls):
        assert "General assistant" in system
        return use("write_file", path="list.md", content="milk") if len(turns) == 1 else say("Saved list.md.")
    eng = engine(model)
    task = ended(eng, eng.start("Write a list")["id"])
    assert task["status"] == "done" and task["used"]["rounds"] == 2
    assert "Saved list.md." in Path(task["report"]).read_text(encoding="utf-8")
    assert (eng.store.workdir(task["id"]) / "files" / "list.md").read_text() == "milk"
    assert eng.heard == ["started", "done"]


def test_a_note_reaches_the_agent_and_the_limit_ends_the_work(engine):
    seen, noted = [], threading.Event()

    def model(system, turns, decls):
        if len(turns) == 1:
            noted.wait(5)
        seen.append((turns[-1].get("text") or "", decls is not None))
        return say("What I have.") if decls is None else use("list_files")
    eng = engine(model)
    tid = eng.start("x", rounds=3)["id"]
    assert eng.steer(tid, "Use rupees")
    noted.set()
    task = ended(eng, tid)
    assert task["status"] == "done" and task["result"] == "What I have."
    assert "Use rupees" in " ".join(text for text, _ in seen)
    assert "LAST TURN" in seen[-1][0] and seen[-1][1] is False


def test_a_restart_goes_on_where_it_stopped(engine):
    inside, let_go = threading.Event(), threading.Event()

    def slow(system, turns, decls):
        if len(turns) == 1:
            return use("notes", action="add", text="first")
        inside.set()
        let_go.wait(5)
        return use("notes", action="add", text="lost")
    eng = engine(slow)
    tid = eng.start("x")["id"]
    assert inside.wait(5)
    threading.Timer(0.1, let_go.set).start()
    eng.shutdown(wait=5)
    lengths = []
    again = engine(lambda system, turns, decls: lengths.append(len(turns)) or say("ok"))
    assert ended(again, tid)["status"] == "done" and lengths == [3]
    assert (again.store.workdir(tid) / "notes.md").read_text() == "- first\n"


def test_waiting_for_a_model_and_giving_up(engine, monkeypatch):
    monkeypatch.setattr("core.tasks.engine.QUOTA_WAIT", 0.01)
    monkeypatch.setattr("core.tasks.engine.MAX_WAITS", 2)

    def model(*_):
        raise NoModel("429", transient=True)
    eng = engine(model)
    task = ended(eng, eng.start("x")["id"])
    assert task["status"] == "failed" and eng.heard.count("waiting") == 2


def test_what_cannot_be_started(engine):
    eng = engine(lambda *_: say("x"), autostart=False)
    for args in ({"task": " "}, {"task": "x", "agent": "wizard"}, {"task": "x", "agent": "verifier"},
                 {"task": "x", "files": ["/no/such/file"]}):
        with pytest.raises(ValueError):
            eng.start(**args)
    later = eng.start("x", not_before=time.time() + 999)
    assert later["status"] == "scheduled" and eng.cancel(later["id"])
    assert eng.get(later["id"])["status"] == "cancelled" and not eng.cancel(later["id"])


def test_old_results_are_shortened_only_when_needed():
    turns = [{"role": "user", "text": "go"}] + [
        {"role": "tool", "results": [{"id": "1", "name": "t", "result": str(i) * 1000}]} for i in range(5)]
    assert trim_turns(turns, limit=10_000) is turns
    short = trim_turns(turns, limit=2_500, keep_recent=2)
    assert "left out" in short[1]["results"][0]["result"] and short[-2:] == turns[-2:]
    assert turns[1]["results"][0]["result"] == "0" * 1000


def test_the_agent_files():
    agents = load([AGENTS])
    assert {"general", "researcher", "team", "analyst", "verifier"} <= set(agents)
    for text in ("no header", "---\nname: Bad Name\n---\nx", "---\nname: a\nmode: magic\n---\nx",
                 "---\nname: a\nminutes: many\n---\nx"):
        with pytest.raises(ValueError):
            parse(text)


# ── Research ─────────────────────────────────────────────────────────────────

PAGES = {"https://a.example/x": "The bridge opened in May 1932 after eight years of work.",
         "https://b.example/y": "Its total length is 1,149 metres, measured in 2019."}


def researcher(system, turns, decls):
    stage, text = re.search(r"\[STAGE\]\n(\w+)", system)[1], turns[0]["text"]
    if stage == "PLAN":
        return say(json.dumps({"questions": [{"question": "When and how long?", "searches": ["bridge"]}]}))
    if stage == "READ":
        quote = next(page for page in PAGES.values() if page in text)
        return say(json.dumps({"findings": [{"claim": quote[:20], "quote": quote[4:40]},
                                            {"claim": "It is made of cheese", "quote": "The bridge is made of cheese"}]}))
    if stage == "REVIEW":
        return say('{"questions": []}')
    assert "cheese" not in text
    return say("It opened in 1932 [1] and is 1,149 m long [2][9].")


@pytest.fixture
def the_web(monkeypatch):
    rows = [{"title": u, "url": u, "snippet": "", "source": ""} for u in (*PAGES, "https://broken.example/")]
    monkeypatch.setattr("actions.web_search.results", lambda q, max_results=6: rows)

    def fetch(url):
        if url not in PAGES:
            raise web.FetchError("gone")
        return {"url": url, "title": "Page " + url, "text": PAGES[url]}
    monkeypatch.setattr(web, "fetch_document", fetch)


def test_research_reports_only_what_a_page_says(engine, the_web):
    eng = engine(researcher)
    task = ended(eng, eng.start("Tell me about the bridge", agent="researcher")["id"])
    assert task["status"] == "done", task["error"]
    assert task["result"].startswith("It opened in 1932 [1] and is 1,149 m long [2].")
    assert "1. Page https://a.example/x: https://a.example/x" in task["result"]
    assert len(task["research"]["findings"]) == 2


def test_research_that_finds_nothing_says_so(engine, monkeypatch):
    def offline(*_, **__):
        raise OSError("offline")
    monkeypatch.setattr("actions.web_search.results", offline)
    eng = engine(researcher)
    task = ended(eng, eng.start("x", agent="researcher")["id"])
    assert task["status"] == "failed" and "no page" in task["error"]


def test_research_goes_on_after_a_restart(engine, the_web):
    calls = []

    def interrupted(system, turns, decls):
        calls.append(re.search(r"\[STAGE\]\n(\w+)", system)[1])
        if calls.count("READ") == 2:
            raise NoModel("503", transient=True)
        return researcher(system, turns, decls)
    eng = engine(interrupted)
    tid = eng.start("x", agent="researcher")["id"]
    ended(eng, tid, ("waiting_quota",))
    eng.shutdown(wait=5)
    again = engine(researcher)
    again.store.update(tid, quota_until=0.0)
    task = ended(again, tid)
    assert task["status"] == "done" and len(task["research"]["findings"]) == 2


@pytest.mark.parametrize("quote, support", [
    ("the BRIDGE opened in “May” 1932", "missing"), ("The bridge opened in May 1932", "exact"),
    ("The bridge opened in May ... after eight years of work", "partial"), ("", "missing"),
    ("after eight years of work ... The bridge opened in May", "missing")])
def test_quotes_are_looked_up(quote, support):
    assert research.quote_support(quote, PAGES["https://a.example/x"]) == support


def test_replies_and_citations():
    assert research.parse_json('Sure {not json} ```json\n{"a": {"b": 1}}\n```') == {"a": {"b": 1}}
    assert research.parse_json("[1]") is None
    assert research.fix_citations("A [1, 7]. B [7]. C [2024](https://x).", {1}) == "A [1]. B. C [2024](https://x)."


# ── The model layer ──────────────────────────────────────────────────────────

TURNS = [{"role": "user", "text": "hi"},
         {"role": "model", "text": "", "calls": [{"id": "1", "name": "t", "args": {"a": 1}, "signature": "s"}]},
         {"role": "tool", "results": [{"id": "1", "name": "t", "result": "r"}]}, {"role": "user", "text": "more"}]


def test_a_conversation_in_each_providers_form():
    gemini = brain.to_gemini(TURNS)
    assert [c["role"] for c in gemini] == ["user", "model", "user"]        # neighbours of one role are joined
    assert gemini[1]["parts"][0]["thoughtSignature"] == "s"
    openai = brain.to_openai(TURNS, "sys")
    assert [m["role"] for m in openai] == ["system", "user", "assistant", "tool", "user"]
    assert json.loads(openai[2]["tool_calls"][0]["function"]["arguments"]) == {"a": 1}


class Provider:
    def __init__(self, answer):
        self.answer = answer

    def available(self):
        return True

    def chat_with_tools(self, messages, tools, **kw):
        assert tools[0]["function"]["parameters"]["type"] == "object"
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


DECLS = [{"name": "t", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}}]


def _providers(monkeypatch, **providers):
    from core.providers import manager
    monkeypatch.setattr(manager, "provider_order", lambda: list(providers))
    monkeypatch.setattr(manager, "get_provider", providers.get)
    monkeypatch.setattr(manager, "is_cooling_down", lambda name: False)
    monkeypatch.setattr(manager, "cooldown_provider", lambda name, seconds: None)


def test_the_next_provider_answers_when_one_fails(monkeypatch):
    call = {"id": "9", "function": {"name": "t", "arguments": '{"a": 2}'}}
    _providers(monkeypatch, one=Provider(requests.ConnectionError("https://x?key=SECRET")),
               two=Provider({"content": None, "tool_calls": [call]}))
    assert brain.ask("s", TURNS, DECLS) == {"text": "", "calls": [{"id": "9", "name": "t", "args": {"a": 2}}]}


def test_why_no_model_answered(monkeypatch):
    refused = requests.HTTPError("https://x?key=SECRET", response=type("R", (), {"status_code": 401})())
    _providers(monkeypatch, one=Provider(refused))
    with pytest.raises(NoModel) as caught:
        brain.ask("s", TURNS, DECLS)
    assert "401" in str(caught.value) and "SECRET" not in str(caught.value) and not caught.value.transient
    _providers(monkeypatch, one=Provider(requests.ConnectionError("x")))
    with pytest.raises(NoModel) as caught:
        brain.ask("s", TURNS, DECLS)
    assert caught.value.transient


# ── Web pages ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost:8080/", "http://192.168.1.1/admin", "http://[::1]/", "http://10.0.0.5",
    "http://169.254.169.254/latest", "file:///etc/passwd", "http://[::ffff:127.0.0.1]/", "http://user:pw@8.8.8.8/",
    "http://0.0.0.0/", "http://100.64.0.1/"])
def test_private_addresses_are_refused(url):
    with pytest.raises(web.Refused):
        web.check_url(url)


@pytest.fixture
def site(monkeypatch):
    """A real local site under a made-up public name; it is reached only through the pinned address."""
    hosts = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hosts.append(self.headers["Host"])
            if self.path == "/inside":
                self.send_response(302)
                self.send_header("Location", "http://192.168.1.1/")
                self.end_headers()
                return
            body = ("<title>Hello</title><nav>Menu</nav><main><p>One</p><table><tr><td>a</td><td>b</td></tr>"
                    "</table><script>bad()</script></main>").encode()
            self.send_response(404 if self.path == "/gone" else 200)
            self.send_header("Content-Type", "image/png" if self.path == "/picture" else "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = web._public_address
    monkeypatch.setattr(web, "_public_address", lambda url: "127.0.0.1" if "public.example" in url else real(url))
    monkeypatch.setattr("urllib.request.getproxies", dict)
    yield f"http://public.example:{server.server_port}", hosts
    server.shutdown()
    server.server_close()


def test_a_page_is_read_without_its_clutter(site):
    base, hosts = site
    assert web.fetch_document(base + "/#part") == {"url": base + "/", "title": "Hello", "text": "One\na | b"}
    assert hosts == [base.removeprefix("http://")]


@pytest.mark.parametrize("path, error, said", [
    ("/inside", web.Refused, "public internet"), ("/gone", web.FetchError, "404"),
    ("/picture", web.FetchError, "image/png")])
def test_pages_that_are_not_read(site, path, error, said):
    with pytest.raises(error, match=said):
        web.fetch_document(site[0] + path)


# ── The tool ─────────────────────────────────────────────────────────────────

def test_the_tool(engine, monkeypatch):
    from actions import background_tasks as bt
    from core.tasks import desktop
    eng = engine(lambda *_: say("Finished."))
    monkeypatch.setattr(desktop, "_engine", eng)
    monkeypatch.setattr(desktop, "_player", None)
    run = bt.background_tasks
    assert "task is missing" in run({"action": "start"}) and "no such task" in run({"action": "status"})
    assert "HH:MM" in run({"action": "start", "task": "x", "at": "soon"})
    tid = re.search(r"task_id=(\S+)", run({"action": "start", "task": "Do it"}))[1]
    ended(eng, tid)
    assert "Finished." in outcome.unwrap(run({"action": "result"}))
    assert tid in run({"action": "list"}) and "researcher:" in run({"action": "agents"})
    assert "not running" in run({"action": "cancel", "task_id": tid})
    later = run({"action": "start", "task": "Later", "at": "03:00"})
    assert "begins=" in later and "cancelled=true" in run({"action": "cancel"})
