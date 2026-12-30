"""Reading web pages safely, the agents' model calls, the text helper and flights. No request leaves the PC."""
import socket
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.append(str(Path(__file__).resolve().parents[1]))

from core.tasks import brain, web  # noqa: E402

# ── Reading a page ───────────────────────────────────────────────────────────

ADDRESSES = {"news.example": "93.184.216.34", "router.example": "192.168.1.1", "me.example": "127.0.0.1", "cloud.example": "169.254.169.254"}


class Page:
    encoding = "utf-8"

    def __init__(self, body=b"", kind="text/html", status=200, to=None, broken=False):
        self.body, self.status_code, self.broken = body, status, broken
        self.headers = {"Content-Type": kind, **({"Location": to} if to else {})}
        self.is_redirect = bool(to)

    def iter_content(self, size):
        if self.broken:
            raise requests.ConnectionError("cut")
        yield self.body

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


@pytest.fixture()
def site(monkeypatch):
    pages = {}

    def find(host, port, type=0):
        if host not in ADDRESSES:
            raise socket.gaierror
        return [(0, 0, 0, "", (ADDRESSES[host], port))]

    def get(_session, url, **options):
        assert options["allow_redirects"] is False
        page = pages[url]
        if isinstance(page, Exception):
            raise page
        return page
    monkeypatch.setattr(web.socket, "getaddrinfo", find)
    monkeypatch.setattr(requests.Session, "get", get)
    return pages


@pytest.mark.parametrize("url", ["http://router.example/admin", "http://me.example", "https://cloud.example/keys", "file:///etc/passwd",
                                 "http://", "http://user@news.example"])
def test_private_addresses_are_never_read(site, url):
    with pytest.raises(web.Refused):
        web.fetch_document(url)


def test_a_public_page_cannot_send_auron_inside(site):
    site["http://news.example/a"] = Page(status=302, to="http://router.example/admin")
    with pytest.raises(web.Refused, match="not on the public internet"):
        web.fetch_document("http://news.example/a")


def test_a_page_becomes_its_text(site):
    site["http://news.example/a"] = Page(status=301, to="/b")
    site["http://news.example/b"] = Page(b"<html><title>Tea</title><nav>Menu</nav><article><h1>Tea prices</h1><p>" + b"Up by ten. " * 30
                                         + b"</p><li>Assam</li><script>x()</script></article></html>")
    page = web.fetch_document("http://news.example/a")
    assert page["url"] == "http://news.example/b" and page["title"] == "Tea" and page["text"].startswith("Tea prices\nUp by ten.")
    assert page["text"].endswith("Assam") and "Menu" not in page["text"]
    site["http://news.example/c"] = Page(b"x" * 9000, "text/plain")
    assert "[cut: 8990 more characters]" in web.fetch_page("http://news.example/c", 10)


@pytest.mark.parametrize("page, problem", [
    (Page(status=404), "error 404"), (Page(b"\x00", "image/png"), "not a page to read"), (Page(b"<html></html>"), "no text on the page"),
    (Page(broken=True), "could not be reached"), (requests.Timeout(), "could not be reached"), (Page(b"%PDF-junk", "application/pdf"), "no text on the page"),
    (Page(status=302, to="/a"), "keeps redirecting")])
def test_a_page_that_cannot_be_read_says_why(site, page, problem):
    site["http://news.example/a"] = page
    with pytest.raises(web.FetchError, match=problem):
        web.fetch_document("http://news.example/a")


def test_an_address_that_does_not_exist_is_reported(site):
    with pytest.raises(web.FetchError, match="nowhere.example was not found"):
        web.fetch_document("http://nowhere.example")


# ── The agents' model calls ──────────────────────────────────────────────────

TURNS = [{"role": "user", "text": "Add 2 and 2"},
         {"role": "model", "text": "", "calls": [{"id": "1", "name": "sum", "args": {"a": 2}, "signature": "c2lnbmVk"}]},
         {"role": "tool", "results": [{"id": "1", "name": "sum", "result": "4"}]}]
TOOLS = [{"name": "sum", "description": "Adds", "parameters": {"type": "OBJECT", "properties": {"a": {"type": "INTEGER"}}}, "handler": print}]


def test_an_agent_turn_on_a_standard_provider(monkeypatch):
    from core.providers import manager
    asked, replies = [], [{"content": " Four "}, {"tool_calls": [{"function": {"name": "sum", "arguments": '{"a": 1}'}}]}]

    def talk(messages, tools, **_):
        asked.append((messages, tools))
        if not replies:
            raise requests.HTTPError("slow down", response=NS(status_code=429))
        return replies.pop(0)
    monkeypatch.setenv("AI_PROVIDER_ORDER", "openrouter,ollama")
    providers = {"ollama": NS(available=lambda: True, chat_with_tools=talk), "openrouter": NS(available=lambda: False, chat_with_tools=talk)}
    rested = []
    monkeypatch.setattr(manager, "get_provider", providers.get)
    monkeypatch.setattr(manager, "cooldown_provider", lambda name, seconds: rested.append(name))
    assert brain.ask("Be exact", TURNS, TOOLS) == {"text": "Four", "calls": []}                # the first one isn't set up
    messages, tools = asked[0]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"] and messages[3]["content"] == "4"
    assert tools[0]["function"]["parameters"] == {"type": "object", "properties": {"a": {"type": "integer"}}}
    call = brain.ask("Be exact", TURNS, TOOLS)["calls"][0]
    assert (call["name"], call["args"]) == ("sum", {"a": 1})
    with pytest.raises(brain.NoModel, match="ollama: error 429") as failure:
        brain.ask("Be exact", TURNS, TOOLS)
    assert failure.value.transient and rested == ["ollama"]                                                            # worth trying again later
    providers["ollama"] = NS(available=lambda: True)                                          # it cannot use tools
    with pytest.raises(brain.NoModel, match="no tool-capable provider") as failure:
        brain.ask("Be exact", TURNS, None)
    assert not failure.value.transient
    monkeypatch.setenv("AI_PROVIDER_ORDER", "nobody")
    with pytest.raises(brain.NoModel, match="no tool-capable provider"):
        brain.ask("Be exact", TURNS, None)


def test_an_agent_turn_on_gemini(monkeypatch):
    sent = []
    answers = [(429, {}), (200, {"candidates": [{"content": {"parts": [
        {"text": "hidden", "thought": True}, {"text": "Adding."},
        {"functionCall": {"name": "sum", "args": {"a": 3}}, "thoughtSignature": "bmV3"}]}}]}), (200, {})]

    class Reply:
        def __init__(self, status, body):
            self.status_code, self.json = status, lambda: body

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError("refused", response=self)

    def post(url, json, headers, timeout):
        sent.append((headers["x-goog-api-key"], json))
        return Reply(*answers.pop(0))
    monkeypatch.setattr("actions.web_search.gemini_key_list", lambda: ["used-up", "k"])
    monkeypatch.setenv("AI_PROVIDER_ORDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(brain.requests, "post", post)
    said = brain.ask("Be exact", TURNS, TOOLS)
    assert [key for key, _ in sent] == ["used-up", "k"]                  # the second key takes over
    assert said["text"] == "Adding." and said["calls"][0]["args"] == {"a": 3} and said["calls"][0]["signature"] == "bmV3"
    body = sent[1][1]
    assert body["contents"][1]["parts"][0]["thoughtSignature"] == "c2lnbmVk"
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "sum" and "handler" not in str(body["tools"])
    with pytest.raises(brain.NoModel):                                   # an empty answer is no answer
        brain.ask("Be exact", TURNS, None)


# ── The text helper ──────────────────────────────────────────────────────────

def test_the_text_helper_answers_or_says_why_not(monkeypatch):
    import core.providers
    from core import llm_client
    asked, answers = [], [" From the chain ", "[AI error: x]", "", RuntimeError("offline")]

    def generate(prompt, system, max_tokens):
        asked.append((prompt, system))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(core.providers, "AI", NS(generate=generate))
    assert llm_client.chat("Hi", system="Be kind") == "From the chain" and asked == [("Hi", "Be kind")]
    for problem in ("Check the keys", "Check the keys", "offline"):
        with pytest.raises(RuntimeError, match=problem):
            llm_client.chat("Hi")


# ── Flights ──────────────────────────────────────────────────────────────────

def test_flights_are_read_from_the_page(monkeypatch):
    from actions import flight_finder
    pages, opened, asked = ["IndiGo 06:00 ₹5,200"], [], []
    answers = ["IndiGo, 06:00 to 08:00, nonstop, 5,200 INR.", "NONE.", RuntimeError("no provider")]

    def chat(prompt, system):
        asked.append(prompt)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr("core.llm_client.chat", chat)
    monkeypatch.setattr(flight_finder, "_page_text", lambda url: opened.append(url) or pages[0])

    def find(**p):
        return flight_finder.flight_finder({"origin": "Chennai", "destination": "Delhi", "date": "2099-01-05", **p})
    assert "IndiGo, 06:00" in find(cabin="business", passengers=2)
    assert all(part in opened[0] for part in ("Chennai", "2099-01-05", "2+adults", "business+class"))
    assert "₹5,200" in asked[0]
    assert "no flights" in find() and "couldn't sum them up" in find()
    pages[0] = ""
    assert "showed no prices" in find()
    assert "I need where" in find(origin="") and "I need where" in find(date="")
    assert "already passed" in find(date="2020-01-01") and "before the departure" in find(return_date="2098-01-01")
