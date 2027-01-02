"""A message in, an answer out: prompts, provider fallback, tool calls, code notes and pictures."""
import asyncio
import base64
from types import SimpleNamespace as NS

import pytest

import assistant_kit
from core import companion, learned_rules, neural_memory, vision, window_context
from core.assistant import chat
from core.providers import AI, manager


@pytest.fixture()
def live(monkeypatch, private_files):
    live = assistant_kit.make(monkeypatch, private_files)
    monkeypatch.setattr(chat, "threading", NS(Thread=assistant_kit.IdleThread))
    monkeypatch.setattr(chat, "_get_api_key", lambda: "K")
    monkeypatch.setattr(chat, "recent_chat_context", lambda: "earlier: hi")
    monkeypatch.setattr(window_context, "describe_foreground", lambda: "Notepad is in front")
    monkeypatch.setattr(learned_rules, "learn_from_utterance", lambda text: None)
    memory = NS(context_message=lambda text: "remembers: tea", observe_exchange=lambda *a: None)
    monkeypatch.setattr(neural_memory, "get_memory", lambda: memory)
    cooled = {}
    monkeypatch.setattr(manager, "cooldown_provider", lambda name, seconds: cooled.update({name: seconds}))
    monkeypatch.setattr(manager, "is_cooling_down", lambda name: name in cooled)
    live.cooled, live.tools = cooled, []

    async def run_tool(call):
        live.tools.append((call.name, dict(call.args or {})))
        return NS(response={"result": f"{call.name} done"})
    live._execute_tool = run_tool

    async def no_shortcut(text):
        return None
    live._dispatch_open_command = no_shortcut
    return live


class Provider:
    """An OpenAI-style provider that gives the prepared messages one after another."""
    default_model, last_model = "small", ""

    def __init__(self, *replies, ready=True):
        self.replies, self.ready, self.asked = list(replies), ready, []

    def available(self):
        return self.ready

    def chat_with_tools(self, history, tools, model, max_tokens, temperature):
        self.asked.append([dict(item) for item in history])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def order(monkeypatch, **providers):
    monkeypatch.setattr(manager, "provider_order", lambda: list(providers))
    monkeypatch.setattr(manager, "get_provider", providers.get)


def ask(live):
    return asyncio.run(live._chat_with_provider_chain([{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]))


def tool_call(name, arguments, **more):
    return {"type": "function", "function": {"name": name, "arguments": arguments}, **more}


def test_tool_results_go_back_to_the_model(live, monkeypatch):
    provider = Provider({"tool_calls": [tool_call("open_app", '{"app_name": "Paint"}', id="a"), tool_call("bad", "{")]},
                        {"content": [{"text": "Paint "}, {"text": "is open."}]})
    order(monkeypatch, groq=provider)
    assert ask(live) == "Paint is open." and live.tools == [("open_app", {"app_name": "Paint"})]
    results = [m for m in provider.asked[1] if m["role"] == "tool"]
    assert results[0] == {"role": "tool", "tool_call_id": "a", "content": "open_app done"}
    assert results[1]["tool_call_id"] == "groq-call-0-1" and "Tool call failed" in results[1]["content"]
    assert live.ui.said("Answered by groq (small)") and live.ui.providers[-1] == "groq"


def test_the_old_function_call_format_works(live, monkeypatch):
    order(monkeypatch, groq=Provider({"function_call": {"name": "reminder", "arguments": {"message": "tea"}}}, {"content": "Set."}))
    assert ask(live) == "Set." and live.tools == [("reminder", {"message": "tea"})]


def test_a_model_that_never_stops_calling_tools_is_stopped(live, monkeypatch):
    provider = Provider(*[{"tool_calls": [tool_call("x", "{}")] * 12}] * 9)
    order(monkeypatch, groq=provider)
    assert "I stopped after several groq tool steps" in ask(live)
    assert len(provider.asked) == 6 and len(live.tools) == 6 * 8


def test_failing_providers_hand_over_to_the_next(live, monkeypatch):
    order(monkeypatch, groq=Provider(RuntimeError("429 too many")), xkiro=Provider(ready=False),
          mistral=Provider("nonsense"), ollama=Provider({"content": "Hello"}))
    assert ask(live) == "Hello" and live.cooled == {"groq": 300}
    assert live.ui.said("skipping it for 5 minutes") and live.ui.said("xkiro is not configured") and live.ui.said("malformed")
    order(monkeypatch, groq=Provider({"content": "never asked"}), ollama=Provider({"content": "Again"}))
    assert ask(live) == "Again"


def test_without_tools_the_model_may_not_claim_actions(live, monkeypatch):
    seen = []
    order(monkeypatch, groq=Provider({"content": ""}))
    monkeypatch.setattr(AI, "chat", lambda messages, **k: (seen.append(messages), "Plain answer")[1])
    monkeypatch.setattr(AI, "status", lambda: {"last_used": "pollinations"})
    monkeypatch.setattr(AI, "last_model", "p1", raising=False)
    assert ask(live) == "Plain answer" and "Never claim an app was opened" in seen[0][0]["content"]
    assert live.ui.said("Answered by pollinations (p1)")


@pytest.mark.parametrize("key, model, reason", [("", "", "OPENROUTER_API_KEY is not"), ("k", "", "OPENROUTER_MODEL must"), ("k", "x-embed", "embedding-only")])
def test_openrouter_needs_a_chat_model(live, monkeypatch, key, model, reason):
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    monkeypatch.setenv("OPENROUTER_MODEL", model)
    order(monkeypatch, openrouter=None)
    monkeypatch.setattr(AI, "chat", lambda **k: "[AI error: none]")
    assert ask(live) == "[AI error: none]" and live.ui.said(reason)


@pytest.mark.parametrize("name, module, cls", [("openrouter", "openrouter", "OpenRouterProvider"), ("xkiro", "xkiro", "XkiroProvider"), ("aimlapi", "aimlapi", "AimlapiProvider")])
def test_named_providers_answer(live, monkeypatch, name, module, cls):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_MODEL", "chatty")
    monkeypatch.setattr(__import__(f"core.providers.{module}", fromlist=["x"]), cls, lambda: Provider({"content": "yes"}))
    assert asyncio.run(getattr(live, f"_chat_with_{name}_tools")([{"role": "user", "content": "hi"}])) == "yes"
    assert live.ui.providers == [name]


# ── Gemini ──

class Gemini:
    """google-genai's client: each step is (text, [function calls]) or an error."""

    def __init__(self, monkeypatch, *steps):
        self.steps, self.asked = list(steps), []
        monkeypatch.setattr(chat.genai, "Client", lambda api_key: NS(aio=NS(models=self)))

    def _next(self, contents):
        self.asked.append(list(contents))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        parts = [chat.types.Part.from_text(text=t) for t in step[0]] + [chat.types.Part.from_function_call(name=n, args=a) for n, a in step[1]]
        return parts

    async def generate_content(self, model, contents, config):
        parts = self._next(contents)
        return NS(text="".join(p.text or "" for p in parts), function_calls=[p.function_call for p in parts if p.function_call],
                  candidates=[NS(content=chat.types.Content(role="model", parts=parts))])

    async def generate_content_stream(self, model, contents, config):
        parts = self._next(contents)

        async def chunks():
            for part in parts:
                yield NS(candidates=[NS(content=chat.types.Content(role="model", parts=[part]))])
            yield NS(candidates=[])
        return chunks()


@pytest.mark.parametrize("streamed", [False, True])
def test_gemini_calls_tools_and_answers(live, monkeypatch, streamed):
    gemini = Gemini(monkeypatch, ([], [("open_app", {"app_name": "Paint"})]), (["Paint ", "is open."], []))
    feed = NS(said=[], streamed_final=False)
    feed.feed = feed.said.append

    async def run():
        chat._REPLY_SPEECH.set(feed if streamed else None)
        return await live._chat_with_gemini_tools([{"role": "system", "content": "s"}, {"role": "user", "content": "open paint"}])
    assert asyncio.run(run()) == "Paint is open." and live.tools == [("open_app", {"app_name": "Paint"})]
    answer = gemini.asked[1][-1].parts[0].function_response
    assert answer.name == "open_app" and answer.response == {"result": "open_app done"}
    assert feed.said == (["Paint ", "is open."] if streamed else []) and feed.streamed_final is streamed


def test_gemini_tool_chains_are_bounded(live, monkeypatch):
    Gemini(monkeypatch, *[([], [("x", {})])] * 7)
    assert "I stopped after several tool steps" in asyncio.run(live._chat_with_gemini_tools([{"role": "user", "content": "go"}]))


def test_used_up_gemini_tries_backup_keys_then_rests(live, monkeypatch):
    from core import settings_store
    turned = []
    monkeypatch.setattr(settings_store, "gemini_keys", lambda: ["a", "b", "c"])
    monkeypatch.setattr(settings_store, "rotate_gemini_key", lambda: turned.append(1) or True)
    gemini = Gemini(monkeypatch, RuntimeError("429 quota"), (["Hi from b"], []))
    order(monkeypatch, gemini=None)
    assert ask(live) == "Hi from b" and turned == [1]
    gemini.steps = [RuntimeError("429 quota, retry in 2h5m")] * 3
    monkeypatch.setattr(AI, "chat", lambda **k: "[AI error: none]")
    ask(live)
    assert live.ui.said("skipping it for about 2h 5m") and live.cooled == {"gemini": 7500}
    ask(live)
    assert live.ui.said("GEMINI_QUOTA_COOLDOWN_ACTIVE") and gemini.steps == []


# ── the whole message ──

@pytest.fixture()
def feed(live):
    feed = NS(calls=[], streamed_final=False)
    feed.add = lambda text: feed.calls.append(("add", text))
    feed.close = lambda: feed.calls.append("close")
    feed.cancel = lambda: feed.calls.append("cancel")
    live._start_reply_speech = lambda: feed
    return feed


def answer_with(live, reply):
    seen = []

    async def chain(messages):
        seen.append(messages)
        if isinstance(reply, Exception):
            raise reply
        return reply
    live._chat_with_provider_chain = chain
    return seen


def test_recent_looks_reach_the_model(live, feed):
    from core.memory import recent_looks
    recent_looks.add("screen", "what is open", "A train ticket to Pune")
    seen = answer_with(live, "Pune.")
    asyncio.run(live._process_text_chat("where am I going"))
    assert "train ticket to Pune" in seen[0][-2]["content"] and seen[0][-1]["content"] == "where am I going"


def test_the_model_gets_everything_it_should_know(live, feed, monkeypatch):
    monkeypatch.setattr(companion, "get_companion", lambda: NS(observe_user=lambda t: None, context_message=lambda: "in a good mood", system_block=lambda: "BE WARM"))
    monkeypatch.setattr(learned_rules, "learn_from_utterance", lambda text: {"rule": "be brief"})
    seen = answer_with(live, "Sure.")
    asyncio.run(live._process_text_chat("help me"))
    contents = [m["content"] for m in seen[0]]
    assert "BE WARM" in contents[0] and "single fenced Markdown code block" in contents[0]
    assert contents[1:] == ["Notepad is in front", "in a good mood", "earlier: hi", "remembers: tea", "help me"]
    assert live.ui.said("Learned rule: be brief") and live.ui.said("AURON: Sure.") and live.spoken == ["Sure."]
    assert live.chat_log == [("AURON", "Sure.")] and feed.calls == ["cancel"]


def test_a_streamed_reply_is_not_spoken_twice(live, feed):
    feed.streamed_final = True
    answer_with(live, "Sure.")
    asyncio.run(live._process_text_chat("help me"))
    assert live.spoken == [] and feed.calls == ["close"]


def test_shortcuts_answer_without_a_model(live, feed):
    async def shortcut(text):
        return "Opened Chrome."
    live._dispatch_open_command = shortcut
    seen = answer_with(live, "no")
    asyncio.run(live._process_text_chat("open chrome"))
    assert seen == [] and live.spoken == ["Opened Chrome."] and live.chat_log == [("AURON", "Opened Chrome.")]


def test_no_answer_and_errors_return_to_listening(live, feed):
    answer_with(live, "")
    asyncio.run(live._process_text_chat("hello"))
    assert live.ui.said("(no response)") and live.ui.states[-1] == "LISTENING"
    answer_with(live, RuntimeError("no internet"))
    asyncio.run(live._process_text_chat("hello"))
    assert "text chat didn't work. no internet" in live.spoken[0] and feed.calls == ["cancel"] * 3


def test_the_phone_sees_the_reply(live, feed):
    sent = []

    async def broadcast(message):
        sent.append(message["text"])
    live._dashboard = NS(broadcast=broadcast)
    answer_with(live, "Sure.")

    async def run():
        await live._process_text_chat("hello")
        await asyncio.sleep(0)
    asyncio.run(run())
    assert sent == ["Sure."]


@pytest.fixture()
def eyes(monkeypatch):
    seen = []
    monkeypatch.setattr(vision, "describe", lambda text, b64, mime, **k: (seen.append((base64.b64decode(b64), mime)), "A cat.")[1])
    monkeypatch.setattr(vision, "last_provider", "gemini", raising=False)
    return seen


def test_a_picture_path_goes_to_the_vision_model(live, eyes, tmp_path):
    picture = tmp_path / "cat.png"
    picture.write_bytes(b"PNG")
    asyncio.run(live._process_text_chat(f"what is in {picture}"))
    assert eyes == [(b"PNG", "image/png")] and live.spoken == ["A cat."] and live.ui.providers == ["gemini"]


def test_looking_at_the_screen_or_camera(live, eyes, monkeypatch):
    from actions import screen_processor
    from core import screen_sight
    monkeypatch.setattr(screen_sight, "_picture", lambda: (b"SCREEN", "image/jpeg"))
    monkeypatch.setattr(screen_processor, "_capture_camera", lambda: (b"CAMERA", "image/jpeg"))
    asyncio.run(live._process_text_chat("read my screen"))
    asyncio.run(live._process_text_chat("look at me"))
    assert [e[0] for e in eyes] == [b"SCREEN", b"CAMERA"]
    from core.memory import recent_looks
    assert [(look["from"], look["question"]) for look in recent_looks.looks()] == [("screen", "read my screen"), ("camera", "look at me")]


# ── code ──

def test_code_is_saved_and_shown_not_read_aloud(live, monkeypatch):
    import shutil
    import subprocess
    started = []
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/code")
    monkeypatch.setattr(subprocess, "Popen", lambda command, **k: started.append(command))
    answer_with(live, "Here:\n```python\nprint(1)\n```\nand\n```weird\nx\n```")
    live._start_reply_speech = lambda: None
    asyncio.run(live._process_text_chat("write code"))
    saved = sorted((live.app / "Data" / "Generated Code").iterdir())
    assert [p.suffix for p in saved] == [".py", ".txt"] and saved[0].read_text(encoding="utf-8") == "print(1)\n"
    assert started[0][:2] == ["/bin/code", "--reuse-window"] and len(started[0]) == 4
    assert live.ui.shown[0][0] == "CODE NOTE" and "opened it in Visual Studio Code" in live.spoken[0]


def test_code_without_vs_code_is_still_saved(live, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(chat.Path, "is_file", lambda self: False)
    monkeypatch.setattr(chat._mac_support, "vscode_cli", lambda: None)
    note = live._save_and_show_code("```js\nx\n```")
    assert "could not be opened" in note["message"] and note["paths"][0].exists()
    assert live._save_and_show_code("no code") is None



def test_a_switched_off_view_is_not_taken_and_the_ai_knows_why(live, monkeypatch, tmp_path):
    from actions import screen_processor
    from core import permissions, screen_sight, vision
    picture = tmp_path / "me.png"
    picture.write_bytes(b"png")
    for module, name in ((screen_sight, "look"), (screen_processor, "_capture_camera"), (vision, "describe")):
        monkeypatch.setattr(module, name, lambda *a, **k: pytest.fail("it looked"))
    told = []

    async def answer(messages):
        told.append(messages[-2]["content"])
        return "It's switched off."
    live._chat_with_provider_chain = answer
    permissions.switch({kind.name: False for kind in permissions.KINDS})
    for text, what in (("read my screen", "the screen"), ("look at the camera", "the camera"),
                       (f"what is in {picture}", "your files")):
        asyncio.run(live._process_text_chat(text))
        assert f"Access to {what} is switched off" in told.pop()
