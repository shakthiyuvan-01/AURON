"""Which AI model answers, and what happens when one cannot: the provider chain, Gemini, Ollama,
the local model, image questions and the Gemini stand-in. Every request is answered by the test."""
import asyncio
import base64
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import gemini_fallback, vision  # noqa: E402
from core.providers import gemini, local_gguf, manager, ollama  # noqa: E402


class Reply:
    def __init__(self, data=None, status=200):
        self.data, self.status_code, self.text, self.ok = data, status, json.dumps(data), status < 400

    def json(self):
        return self.data

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"{self.status_code} error")


@pytest.fixture()
def net(monkeypatch):
    """``net.answers`` maps part of an address to a reply, a list of replies, or an error."""
    me = NS(answers={}, sent=[])

    def ask(url, **kwargs):
        me.sent.append((url, kwargs))
        for part, answer in me.answers.items():
            if part in url:
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if isinstance(answer, Exception):
                    raise answer
                return answer if isinstance(answer, Reply) else Reply(answer)
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(requests, "get", ask)
    monkeypatch.setattr(requests, "post", ask)
    return me


# ── The chain ────────────────────────────────────────────────────────────────

class Model:
    default_model = "standard"

    def __init__(self, name, *answers, ready=True):
        self.name, self.answers, self.ready, self.asked = name, list(answers), ready, []

    def available(self):
        return self.ready

    def generate(self, **request):
        self.asked.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer
    chat = generate


@pytest.fixture()
def chain(monkeypatch):
    monkeypatch.setattr(manager, "_breaker", {})
    monkeypatch.setattr(manager, "_success_cache", {})

    def use(*models):
        monkeypatch.setattr(manager, "_ALL", {m.name: m for m in models})
        monkeypatch.setenv("AI_PROVIDER_ORDER", ",".join(m.name for m in models))
        return manager.ProviderManager()
    return use


def test_the_next_model_answers_when_the_first_fails(chain):
    first, off, second = Model("a", RuntimeError("500 broken")), Model("b", "never", ready=False), Model("c", "Hello")
    ai = chain(first, off, second)
    assert ai.generate("Hi", system="Be kind") == "Hello" and (ai.last_used, ai.last_model) == ("c", "standard")
    assert ai.generate("Hi") == "Hello" and len(first.asked) == 1          # the broken one rests for a while
    assert manager.is_cooling_down("a") and 60 < ai.status()["circuit_open"]["a"] <= 90
    assert ai.status()["available"] == {"a": True, "b": False, "c": True}
    assert ai.chat([{"role": "user", "content": "Hi"}], model="big") == "Hello" and ai.last_model == "big"
    assert manager._cached_provider("big") == "c"


def test_a_used_up_quota_rests_longer(chain):
    ai = chain(Model("a", RuntimeError("429 quota")))
    assert ai.generate("Hi") == "[AI error: all providers failed - a: 429 quota]"
    assert ai.status()["circuit_open"]["a"] > 200
    manager.cooldown_provider("a", 900)
    assert ai.status()["circuit_open"]["a"] > 800


def test_one_model_can_be_asked_for(chain):
    ai = chain(Model("a", "from a"), Model("b", "from b"))
    assert ai.generate("Hi", provider="b") == "from b" and manager.get_provider(" B ").name == "b"
    assert [p.name for p in ai._build_candidates(None)] == ["a", "b"]
    assert ai._race(ai.chain, "generate", {"prompt": "Hi"}) in ("from a", "from b") and ai._race([], "generate", {}) is None


def test_broken_json_is_asked_for_again(chain):
    model = Model("a", 'Sure: {"a": 1,}', "no idea", '```json\n{"a": 2}\n```')
    ai = chain(model)
    assert ai.generate_json("Count") == {"a": 2}
    assert "invalid JSON" in model.asked[1]["prompt"] and "ONLY the JSON object" in model.asked[2]["prompt"]
    assert chain(Model("a", "never json")).generate_json("Count", retries=1) == {}


def test_a_draft_is_checked_by_the_bigger_model(chain):
    model = Model("a", "2+2=5", "2+2=4")
    assert chain(model).draft_verify("2+2?") == "2+2=4" and "2+2=5" in model.asked[1]["prompt"]
    assert chain(Model("a", "draft", RuntimeError("x"))).draft_verify("q") == "draft"


# ── Gemini ───────────────────────────────────────────────────────────────────

def said(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_gemini_text_and_pictures(net, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_MODEL", "flash")
    me = gemini.GeminiProvider()
    net.answers["flash:generateContent"] = [said(" Hi "), said("A cat"), Reply({"error": "thinking not supported"}, 400), said("{}"),
                                            {}, said(" ")]
    assert me.generate("Hello", system="Be kind", model="gpt-4o") == "Hi"           # another maker's model name is replaced
    assert net.sent[0][1]["json"]["contents"][0]["parts"][0]["text"] == "Be kind\n\nHello"
    assert me.vision([{"mime_type": "image/png", "data": "QUJD"}], "What is it?") == "A cat"
    parts = net.sent[1][1]["json"]["contents"][0]["parts"]
    assert parts[0]["text"] == "What is it?" and parts[1]["inline_data"] == {"mime_type": "image/png", "data": "QUJD"}
    assert me.vision("Plan", "QUJD", fast=True) == "{}"
    assert "thinkingConfig" not in net.sent[3][1]["json"]["generationConfig"]
    for problem in ("no usable vision response", "empty vision response"):
        with pytest.raises(RuntimeError, match=problem):
            me.vision("What?", "QUJD")
    with pytest.raises(ValueError, match="without image data"):
        me.vision("What?", "")


# ── Ollama ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def local(net, monkeypatch):
    for name in ("OLLAMA_URL", "OLLAMA_HOST", "OLLAMA_AUTOSTART", "OLLAMA_KEEP_ALIVE", "OLLAMA_FALLBACK_KEEP_ALIVE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OLLAMA_MODEL", "tiny")
    monkeypatch.setenv("AI_PROVIDER_ORDER", "ollama")
    for name, value in (("_tags", (0.0, set())), ("_capabilities", {}), ("_process", None), ("_next_start", 0.0), ("_start_wait", 60.0)):
        monkeypatch.setattr(ollama.OllamaProvider, name, value)
    monkeypatch.setattr(ollama.time, "sleep", lambda s: None)
    monkeypatch.setattr(ollama.atexit, "register", lambda f: None)
    monkeypatch.setattr(ollama.shutil, "which", lambda name: "/bin/ollama")
    started = net.started = []
    server = NS(code=None, poll=lambda: server.code)

    def popen(args, **_):
        started.append(args)
        net.answers["/api/tags"] = {"models": [{"name": "tiny:latest"}]}
        return server
    net.server = server
    monkeypatch.setattr(ollama.subprocess, "Popen", popen)
    return net


def test_ollama_is_started_only_when_it_is_the_chosen_model(local, monkeypatch):
    me = ollama.OllamaProvider()
    monkeypatch.setenv("AI_PROVIDER_ORDER", "gemini,ollama")
    assert not me.available() and me.keep_alive() == "2m"
    monkeypatch.setenv("AI_PROVIDER_ORDER", "ollama,gemini")
    monkeypatch.setenv("OLLAMA_AUTOSTART", "0")
    assert not me.available() and local.started == []
    monkeypatch.delenv("OLLAMA_AUTOSTART")
    assert me.available() and local.started == [["/bin/ollama", "serve"]] and me.keep_alive() == "30m"
    assert not me._try_autostart()                                      # one is running already
    stopped = []
    monkeypatch.setattr(ollama, "stop_process_tree", stopped.append)
    me.shutdown()
    me.shutdown()
    assert stopped == [local.server]
    monkeypatch.setenv("OLLAMA_URL", "box:1234/")
    assert me.base_url == "http://box:1234"


def test_ollama_without_the_model_or_the_program(local, monkeypatch):
    me = ollama.OllamaProvider()
    local.answers["/api/tags"] = {"models": [{"name": "other"}]}
    assert not me.available()
    local.answers["/api/tags"] = Reply({}, 500)
    monkeypatch.setattr(ollama.OllamaProvider, "_tags", (0.0, set()))
    monkeypatch.setattr(ollama.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", "/nowhere")
    assert not me.available() and local.started == []


def test_ollama_answers_without_its_thoughts(local):
    me = ollama.OllamaProvider()
    local.answers["/api/show"] = {"capabilities": ["thinking"]}
    local.answers["/api/chat"] = [{"message": {"content": "<think>hmm</think> Hello"}, "eval_count": 3, "total_duration": 2e9},
                                  {"message": {"content": ""}}, Reply("no memory", 500)]
    assert me.generate("Hi", system="Be kind") == "Hello"
    body = local.sent[-1][1]["json"]
    assert body["think"] is False and [m["role"] for m in body["messages"]] == ["system", "user"]
    assert me.last_stats["output_tokens"] == 3 and me.last_stats["seconds"] == 2.0
    with pytest.raises(ValueError, match="empty response"):
        me.generate("Hi")
    with pytest.raises(RuntimeError, match="Ollama 500"):
        me.generate("Hi")


def test_a_crashed_ollama_is_brought_back_mid_question(local):
    local.answers["/api/chat"] = [requests.ConnectionError("gone"), {"message": {"content": "Back"}}]
    assert ollama.OllamaProvider().generate("Hi") == "Back" and len(local.started) == 1


# ── The local model file ─────────────────────────────────────────────────────

def test_the_local_model_starts_answers_and_uses_tools(net, monkeypatch, tmp_path):
    model = tmp_path / "m.gguf"
    model.write_text("x")
    monkeypatch.setenv("HF_GGUF_MODEL", str(model))
    monkeypatch.setenv("LLAMA_SERVER_PATH", "llama-server")
    monkeypatch.setenv("AI_PROVIDER_ORDER", "gemini")
    monkeypatch.delenv("HF_GGUF_BASE_URL", raising=False)
    monkeypatch.delenv("HF_GGUF_DEVICE", raising=False)
    monkeypatch.setattr(local_gguf.LocalGGUFProvider, "_process", None)
    monkeypatch.setattr(local_gguf.time, "sleep", lambda s: None)
    started, server = [], NS(code=1)
    server.poll = lambda: server.code
    monkeypatch.setattr(local_gguf.subprocess, "Popen", lambda args, **k: (started.append(args), server)[1])
    me = local_gguf.LocalGGUFProvider()
    assert not me.available() and started == []                         # only a fallback: never loaded for that
    monkeypatch.setenv("AI_PROVIDER_ORDER", "local_gguf")
    assert not me.available() and "--n-gpu-layers" in started[0]        # it ended at once
    server.code = None
    net.answers["/health"] = [requests.ConnectionError(), requests.ConnectionError(), requests.ConnectionError(), {}]
    assert me.available()
    call = {"tool_calls": [{"id": "1"}]}
    net.answers["/v1/chat"] = [{"choices": [{"message": {"content": " Hi "}}]}, {"choices": [{"message": {"content": ""}}]},
                               {"choices": [{"message": call}]}, {"choices": []}, {"choices": [{"message": {}}]}]
    assert me.generate("Hello", system="s") == "Hi"
    with pytest.raises(ValueError, match="empty response"):
        me.generate("Hello")
    assert me.chat_with_tools([], []) == call
    for problem in ("no chat choices", "neither text nor tool calls"):
        with pytest.raises(ValueError, match=problem):
            me.chat_with_tools([], [])


# ── Questions about pictures ─────────────────────────────────────────────────

def picture(width=2000):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (width, 500), "red").save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


@pytest.fixture()
def eyes(net, monkeypatch):
    monkeypatch.setattr(vision, "_cooldown", {})
    for name in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL"):
        monkeypatch.setenv(name, "")
    monkeypatch.delenv("OPENROUTER_BASE_URL", raising=False)
    monkeypatch.setenv("VISION_PROVIDER_ORDER", "openrouter,groq,custom,ollama,unknown")
    monkeypatch.setattr(ollama.OllamaProvider, "_tags", (0.0, set()))
    monkeypatch.setenv("OLLAMA_AUTOSTART", "0")
    return net


def choice(content):
    return {"choices": [{"message": {"content": content}}]}


def test_a_picture_question_moves_on_to_a_working_model(eyes, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "a")
    monkeypatch.setenv("GROQ_API_KEY", "b")
    eyes.answers["openrouter"] = Reply("limit", 429)
    eyes.answers["groq"] = choice([{"text": "A red"}, {"text": "square"}])
    assert vision.describe("What is it?", picture(), "image/png") == "A red square" and vision.last_provider == "groq"
    sent = eyes.sent[-1][1]["json"]["messages"][0]["content"][1]["image_url"]["url"]
    from PIL import Image
    assert max(Image.open(io.BytesIO(base64.b64decode(sent.split(",")[1]))).size) == 1280      # made smaller first
    vision.describe("Again?", picture(10))
    assert sum("openrouter" in url for url, _ in eyes.sent) == 1 and vision.status()["cooling_down"] == ["openrouter"]


def test_no_model_can_see(eyes):
    with pytest.raises(RuntimeError) as failure:
        vision.describe("What?", "not a picture")
    assert "OPENROUTER_API_KEY not set" in str(failure.value) and "llava not installed" in str(failure.value)
    assert vision.status()["configured"]["groq"] is False


def test_custom_and_local_picture_models(eyes, monkeypatch):
    for name, value in (("VISION_API_KEY", "k"), ("VISION_BASE_URL", "https://mine/v1/"), ("VISION_MODEL", "m")):
        monkeypatch.setenv(name, value)
    eyes.answers["https://mine/v1/chat/completions"] = [choice("Mine"), choice(" ")]
    eyes.answers["/api/tags"] = {"models": [{"name": "llava:latest"}]}
    eyes.answers["/api/chat"] = [{"message": {"content": "Local"}}, {"message": {}}]
    assert vision.describe("", picture(10)) == "Mine" and vision.describe("", picture(10)) == "Local"
    with pytest.raises(RuntimeError, match="empty vision answer"):
        vision.describe("", picture(10))
    assert all("api/chat" not in url for url, _ in eyes.sent[-2:-1])
    with pytest.raises(RuntimeError):
        vision.describe("", picture(10), skip=("ollama",))


# ── Standing in for Gemini ───────────────────────────────────────────────────

def test_another_model_answers_when_gemini_is_busy(monkeypatch):
    import core.providers
    from google.genai import models
    errors = []

    def busy(self, *, model, contents, config=None):
        if errors:
            raise errors[0]
        return "from Gemini"

    async def busy_later(self, **request):
        return busy(self, **request)
    monkeypatch.setattr(models.Models, "generate_content", busy)
    monkeypatch.setattr(models.AsyncModels, "generate_content", busy_later)
    monkeypatch.setattr(gemini_fallback, "_installed", False)
    answers = ["Stand-in"]
    asked = []
    monkeypatch.setattr(core.providers, "AI", NS(last_used="groq", generate=lambda prompt, system="", **k: (
        asked.append((prompt, system)), answers[0])[1]))
    assert gemini_fallback.install() and gemini_fallback.install()

    def ask(contents, config=None):
        return models.Models.generate_content(None, model="m", contents=contents, config=config)
    assert ask("Hi") == "from Gemini"
    errors.append(RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert ask("Hi", {"system_instruction": "Be kind"}).text == "Stand-in" and asked[-1] == ("Hi", "Be kind")
    assert ask(["One", {"role": "user", "parts": [{"text": "Two"}, "Three"]}]).provider == "groq"
    assert asked[-1][0] == "One\n\nTwo\n\nThree"
    assert asyncio.run(models.AsyncModels.generate_content(None, model="m", contents="Hi")).text == "Stand-in"
    for contents, config in ((["Look", b"image"], None), ("Hi", {"tools": [1]}), ([{"parts": [{"inline_data": 1}]}], None), (5, None)):
        with pytest.raises(RuntimeError, match="429"):
            ask(contents, config)
    answers[0] = "[AI error: none]"
    with pytest.raises(RuntimeError, match="429"):
        ask("Hi")
    errors[0] = RuntimeError("400 bad request")
    with pytest.raises(RuntimeError, match="400"):
        ask("Hi")
