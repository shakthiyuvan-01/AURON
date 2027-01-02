"""The third API: where it stands in the order, how it is asked, and its one-time setup."""
import asyncio
import os
from types import SimpleNamespace as NS

import pytest
import requests

from core import settings_store, third_api
from core.assistant import background
from core.providers import manager, sandbase


@pytest.fixture()
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_store, "API_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(settings_store, "ENV_FILE", tmp_path / ".env")
    (tmp_path / ".env").write_text("XKIRO_API_KEY=k\n")
    return tmp_path


@pytest.mark.parametrize("saved, wanted", [
    # what .env.example and the two choices in Settings wrote before the update
    ("gemini,aimlapi,xkiro,openrouter,ollama,local_gguf", "gemini,aimlapi,xkiro,sandbase,openrouter,local_gguf"),
    ("ollama,local_gguf,gemini,aimlapi,xkiro,openrouter", "gemini,aimlapi,xkiro,sandbase,openrouter,local_gguf"),
    ("gemini, xkiro, Ollama", "gemini,xkiro,sandbase"),
    ("ollama", "sandbase"),
    ("gemini,local_gguf", "gemini,sandbase,local_gguf"),
    ("local_gguf,gemini,aimlapi,xkiro,openrouter", "local_gguf,gemini,aimlapi,xkiro,sandbase,openrouter"),
    ("sandbase,gemini", "sandbase,gemini"),
])
def test_old_orders_get_the_third_api(saved, wanted):
    assert third_api.new_order(saved) == wanted
    assert third_api.new_order(wanted) == wanted


def test_the_order_is_saved_for_an_old_install(files, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_ORDER", "gemini,xkiro,ollama")
    assert third_api.apply_order() is True
    assert os.environ["AI_PROVIDER_ORDER"] == "gemini,xkiro,sandbase"
    text = (files / ".env").read_text()
    assert "gemini,xkiro,sandbase" in text and "XKIRO_API_KEY" in text
    assert third_api.apply_order() is False
    monkeypatch.setenv("AI_PROVIDER_ORDER", "")
    assert third_api.apply_order() is False


def test_it_is_the_third_fallback_by_default(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER_ORDER", raising=False)
    assert manager.provider_order()[3] == "sandbase"
    assert all(order.split(",").index("sandbase") >= 3 for order in settings_store.PROVIDER_ORDERS.values())


@pytest.fixture()
def api(monkeypatch):
    seen = NS(sent=[], message={"content": " Hi "})

    def post(url, json, timeout, headers):
        seen.sent.append((url, json, headers))
        return NS(raise_for_status=lambda: None, json=lambda: {"choices": [{"message": seen.message}]})
    monkeypatch.setattr("core.providers.streaming.requests.post", post)
    monkeypatch.delenv("SANDBASE_API_KEY", raising=False)
    return seen


def test_the_free_model_is_asked_with_the_users_key(api, monkeypatch):
    me = sandbase.SandbaseProvider()
    assert not me.available()
    monkeypatch.setenv("SANDBASE_API_KEY", "mine")
    assert me.available() and me.generate("Hello", system="Be kind", model="gpt-4o") == "Hi"
    url, body, headers = api.sent[-1]
    assert url == "https://api.sandbase.ai/v1/chat/completions" and headers == {"Authorization": "Bearer mine"}
    assert body["model"] == "deepseek/deepseek-v4.1-flash:free" and body["messages"][0]["role"] == "system"
    api.message = {"tool_calls": [1]}
    assert me.chat_with_tools([], [{"type": "function"}])["tool_calls"] == [1]
    assert api.sent[-1][1]["tool_choice"] == "auto"
    me.check("another")
    assert api.sent[-1][2] == {"Authorization": "Bearer another"}
    api.message = {}
    with pytest.raises(ValueError):
        me.check("another")


@pytest.fixture()
def unset(files, monkeypatch):
    monkeypatch.setenv("SANDBASE_API_KEY", "")
    monkeypatch.setattr(third_api, "on_connected", None)
    return files


@pytest.mark.parametrize("key, error, said", [
    ("", None, "Paste your key"), ("a b", None, "contains spaces"),
    ("bad", requests.HTTPError(response=NS(status_code=401)), "did not accept"),
    ("full", requests.HTTPError(response=NS(status_code=429)), "reached its limit"),
    ("good", requests.ConnectionError(), "did not answer"),
])
def test_a_key_that_does_not_work_is_not_kept(unset, monkeypatch, key, error, said):
    def check(key):
        raise error
    monkeypatch.setattr(manager, "get_provider", lambda name: NS(check=check))
    ok, text = third_api.connect(key)
    assert not ok and said in text and not third_api.has_key() and not third_api.take_news()
    assert "SANDBASE" not in (unset / ".env").read_text() and third_api.should_ask()


class Starting(background.Background):
    """AURON starting, with what it says kept in order."""

    def __init__(self):
        self.events = []

    def _say_first(self, line):
        self.events.append(line)


def test_auron_says_it_once_and_before_the_greeting(unset, monkeypatch):
    from core.routines import auron_adapter
    auron = Starting()
    monkeypatch.setattr(manager, "get_provider", lambda name: NS(check=lambda key: None))
    monkeypatch.setattr(auron_adapter, "session_started", lambda awake: auron.events.append("GREETING"))
    asyncio.run(auron._open_session())
    assert auron.events == ["GREETING"]                      # no key: nothing is claimed

    assert third_api.connect(" sb-good ") == (True, "The TAD API successfully generated.")
    assert os.environ["SANDBASE_API_KEY"] == "sb-good" and not third_api.should_ask()
    text = (unset / ".env").read_text()
    assert "SANDBASE_API_KEY" in text and "sb-good" not in text       # encrypted on disk
    auron.events.clear()
    asyncio.run(auron._open_session())                       # connected during setup, said at the start
    asyncio.run(auron._open_session())
    assert auron.events == ["The TAD API successfully generated.", "GREETING", "GREETING"]

    auron.events.clear()
    monkeypatch.setattr(third_api, "on_connected", auron._announce_third_api)
    third_api.connect("sb-new")                              # while AURON runs: said at once
    assert auron.events == ["The TAD API successfully generated."]


def test_older_installs_are_asked_until_they_say_no(unset, qapp):
    from PyQt6.QtWidgets import QWidget
    from core.ui.third_api_overlay import ThirdApiOverlay
    parent = QWidget()
    ThirdApiOverlay(parent)._later.click()
    assert third_api.should_ask()
    dialog = ThirdApiOverlay(parent)
    dialog._never.click()
    assert dialog._dismissed and not third_api.should_ask()
