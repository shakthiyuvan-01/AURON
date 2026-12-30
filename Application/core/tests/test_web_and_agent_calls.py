"""Reading web pages safely, the agents' model calls, the text helper and flights. No request leaves the PC."""
import base64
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


@pytest.fixture()
def site(monkeypatch):
    pages = {}

    def find(host, port):
        if host not in ADDRESSES:
            raise socket.gaierror
        return [(0, 0, 0, "", (ADDRESSES[host], port))]

    def get(url, **options):
        assert options["allow_redirects"] is False
        page = pages[url]
        if isinstance(page, Exception):
            raise page
        return page
    monkeypatch.setattr(web.socket, "getaddrinfo", find)
    monkeypatch.setattr(requests, "get", get)
    return pages


@pytest.mark.parametrize("url", ["http://router.example/admin", "http://me.example", "https://cloud.example/keys", "file:///etc/passwd",
                                 "http://", "http://nowhere.example"])
def test_private_addresses_are_never_read(site, url):
    with pytest.raises(web.Refused):
        web.fetch_document(url)


def test_a_public_page_cannot_send_auron_inside(site):
    site["http://news.example/a"] = Page(status=302, to="http://router.example/admin")
    with pytest.raises(web.Refused, match="private network"):
        web.fetch_document("http://news.example/a")
    assert "private network" in web.fetch_page("http://news.example/a")


def test_a_page_becomes_its_text(site):
    site["http://news.example/a"] = Page(status=301, to="/b")
    site["http://news.example/b"] = Page(b"<html><title>Tea</title><nav>Menu</nav><article><h1>Tea prices</h1><p>" + b"Up by ten. " * 30
                                         + b"</p><li>Assam</li><script>x()</script></article></html>")
    page = web.fetch_document("http://news.example/a")
    assert page["url"] == "http://news.example/b" and page["title"] == "Tea" and page["text"].startswith("## Tea prices\nUp by ten.")
    assert page["text"].endswith("- Assam") and "Menu" not in page["text"]
    site["http://news.example/c"] = Page(b"x" * 9000, "text/plain")
    assert "[page truncated at 2000 of 9000 characters]" in web.fetch_page("http://news.example/c", 10)


@pytest.mark.parametrize("page, problem", [
    (Page(status=404), "answered 404"), (Page(b"\x00", "image/png"), "not a readable page"), (Page(b"<html></html>"), "no readable text"),
    (Page(broken=True), "broke off"), (requests.Timeout(), "could not load the page"), (Page(b"%PDF-junk", "application/pdf"), "could not read"),
    (Page(status=302, to="/a"), "too many redirects")])
def test_a_page_that_cannot_be_read_says_why(site, page, problem):
    site["http://news.example/a"] = page
    with pytest.raises(web.FetchError, match=problem):
        web.fetch_document("http://news.example/a")
    assert problem in web.fetch_page("http://news.example/a")


# ── The agents' model calls ──────────────────────────────────────────────────

TURNS = [{"role": "user", "text": "Add 2 and 2"},
         {"role": "model", "text": "", "calls": [{"id": "1", "name": "sum", "args": {"a": 2}, "sig": base64.b64encode(b"signed").decode()}]},
         {"role": "tool", "results": [{"id": "1", "name": "sum", "result": 4}]}]
TOOLS = [{"name": "sum", "description": "Adds", "parameters": {"type": "OBJECT", "properties": {"a": {"type": "INTEGER"}}}, "handler": print}]


def test_an_agent_turn_on_a_standard_provider(monkeypatch):
    from core.providers import manager
    asked, replies = [], [{"content": " Four "}, {"tool_calls": [{"function": {"name": "sum", "arguments": '{"a": 1}'}}]}]

    def talk(messages, tools, **_):
        asked.append((messages, tools))
        if not replies:
            raise RuntimeError("429 slow down")
        return replies.pop(0)
    monkeypatch.setenv("AI_PROVIDER_ORDER", "openrouter,ollama")
    providers = {"ollama": NS(available=lambda: True, chat_with_tools=talk), "openrouter": NS(available=lambda: False, chat_with_tools=talk)}
    monkeypatch.setattr(manager, "get_provider", providers.get)
    assert brain.ask("Be exact", TURNS, TOOLS) == {"text": "Four", "calls": []}                # the first one isn't set up
    messages, tools = asked[0]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"] and messages[3]["content"] == "4"
    assert tools[0]["function"]["parameters"] == {"type": "object", "properties": {"a": {"type": "integer"}}}
    call = brain.ask("Be exact", TURNS, TOOLS)["calls"][0]
    assert (call["name"], call["args"]) == ("sum", {"a": 1})
    with pytest.raises(brain.NoModel) as failure:
        brain.ask("Be exact", TURNS, None)
    assert failure.value.transient                                                            # worth trying again later
    providers["ollama"] = NS(available=lambda: True)
    with pytest.raises(brain.NoModel, match="cannot run tool calls") as failure:
        brain.ask("Be exact", TURNS, None)
    assert not failure.value.transient
    monkeypatch.setenv("AI_PROVIDER_ORDER", "nobody")
    with pytest.raises(brain.NoModel, match="no tool-capable provider"):
        brain.ask("Be exact", TURNS, None)


def test_an_agent_turn_on_gemini(monkeypatch):
    from google import genai
    from google.genai import types
    asked = []

    def part(text=None, call=None, thought=False, sig=None):
        return NS(text=text, function_call=call, thought=thought, thought_signature=sig)
    answers = [RuntimeError("bad thought signature"),
               [part("hidden", thought=True), part("Adding."), part(call=NS(id="", name="sum", args={"a": 3}), sig=b"new")], []]

    def generate(model, contents, config):
        asked.append(contents)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return NS(candidates=[NS(content=NS(parts=answer), finish_reason="STOP")])
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("AI_PROVIDER_ORDER", "gemini")
    monkeypatch.setattr(genai, "Client", lambda **k: NS(models=NS(generate_content=generate)))
    said = brain.ask("Be exact", TURNS, TOOLS)
    assert said["text"] == "Adding." and said["calls"][0]["args"] == {"a": 3} and base64.b64decode(said["calls"][0]["sig"]) == b"new"
    assert isinstance(asked[0][0], types.Content)
    assert asked[0][1].parts[0].thought_signature == b"signed" and asked[1][1].parts[0].thought_signature is None
    with pytest.raises(brain.NoModel, match="empty answer"):
        brain.ask("Be exact", TURNS, None)


# ── The text helper ──────────────────────────────────────────────────────────

def test_the_text_helper_falls_back_to_gemini(monkeypatch):
    import core.providers
    from core import llm_client
    from google import genai
    chain, direct = ["From the chain", "[AI error: x]", "[AI error: x]", "[AI error: x]"], [NS(text=" Direct "), NS(text="")]
    monkeypatch.setattr(core.providers, "AI", NS(generate=lambda *a, **k: chain.pop(0)))
    monkeypatch.setattr(genai, "Client", lambda **k: NS(models=NS(generate_content=lambda **request: direct.pop(0))))
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    model = llm_client.make_model("Be kind")
    assert model.generate_content(["Hi", "there"]).text == "From the chain" and llm_client.chat("Hi", system="s") == "Direct"
    with pytest.raises(RuntimeError, match="empty response"):
        llm_client.chat("Hi")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setattr(llm_client, "CONFIG_PATH", Path("/nowhere/keys.json"))
    with pytest.raises(RuntimeError, match="No LLM providers"):
        llm_client.chat("Hi")


# ── Flights ──────────────────────────────────────────────────────────────────

def test_flights_are_read_from_the_page(monkeypatch):
    from google import genai

    import core.providers
    from actions import browser_control, flight_finder
    pages, opened, spoken = ["Best departing flights 2 hr"], [], []
    flights = '[{"airline": "IndiGo", "departure": "06:00", "arrival": "08:00", "stops": 0, "price": "5,200", "currency": "INR"},' \
              ' {"airline": "Air India", "stops": 2, "price": "4,100", "currency": "INR"}]'

    def browser(command, *a, **k):
        if command["action"] == "go_to":
            opened.append(command["url"])
        return pages[0] if command["action"] == "get_text" else ""

    def busy(**k):
        raise RuntimeError("429")
    monkeypatch.setattr(browser_control, "browser_control", browser)
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(genai, "Client", lambda **k: NS(models=NS(generate_content=busy)))
    monkeypatch.setattr(core.providers, "AI", NS(generate=lambda *a, **k: f"Here: {flights}", chat=lambda *a, **k: flights))
    monkeypatch.setattr(flight_finder, "_get_api_key", lambda: "k", raising=False)

    def find(**p):
        return flight_finder.flight_finder({"origin": "Chennai", "destination": "Delhi", "date": "2027-01-05", **p}, speak=spoken.append)
    said = find(cabin="business", passengers=2)
    assert "IndiGo" in said and "2 stops" in said and "cheapest option is Air India" in said
    assert "Chennai" in opened[0] and "2027-01-05" in opened[0]
    pages[0] = ""
    assert "Could not retrieve flight data" in find()
    assert "origin and destination" in find(origin="") and "departure date" in find(date="")
