"""AURON speaks while the AI is still writing, and times the pause before its first word."""
import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as NS

import pytest

import assistant_kit
from core import telemetry, tts
from core.assistant import chat
from core.providers import aimlapi, local_gguf, openrouter, sandbase, streaming, xkiro

WORDS = ["It ", "is ", "sunny ", "in ", "Chennai. ", "Tomorrow ", "it ", "rains — ", "all ", "day."]
CALL = [{"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "weather", "arguments": ""}}]},
        {"tool_calls": [{"index": 0, "function": {"arguments": '{"city": '}}]},
        {"tool_calls": [{"index": 0, "function": {"arguments": '"Pune"}'}}]}]


def events(*deltas, end=True):
    lines = [": keep-alive", ""]
    for delta in deltas:
        lines += ["data: " + json.dumps({"choices": [{"delta": delta}]}), ""]
    return lines + (["data: [DONE]"] if end else [])


@pytest.fixture()
def server():
    """A server that writes ``answers`` one event at a time, and waits for ``go`` after the first sentence."""
    me = NS(answers=[], asked=[], go=threading.Event(), refuses=False)
    me.go.set()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            me.asked.append(body)
            if me.refuses or not body.get("stream"):
                text = b"{}" if body.get("stream") else json.dumps(
                    {"choices": [{"message": {"content": "In one piece."}}]}).encode()
                self.send_response(400 if body.get("stream") else 200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for line in me.answers.pop(0):
                data = (line + "\n").encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()
                if "Chennai" in line:
                    me.go.wait(10)
            self.wfile.write(b"0\r\n\r\n")

        def log_message(self, *args):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    me.url = f"http://127.0.0.1:{httpd.server_port}"
    yield me
    me.go.set()
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(params=["aimlapi", "openrouter", "xkiro", "sandbase", "local_gguf"])
def provider(request, server, monkeypatch):
    name = request.param
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv(f"{name.upper()}_API_KEY", "k")
    monkeypatch.setenv(f"{name.upper()}_BASE_URL", server.url)
    monkeypatch.setenv("OPENROUTER_MODEL", "some/model")
    monkeypatch.setenv("HF_GGUF_BASE_URL", server.url)
    monkeypatch.setattr(sandbase, "BASE_URL", server.url)
    return {"aimlapi": aimlapi.AimlapiProvider, "openrouter": openrouter.OpenRouterProvider, "xkiro": xkiro.XkiroProvider,
            "sandbase": sandbase.SandbaseProvider, "local_gguf": local_gguf.LocalGGUFProvider}[name]()


def test_every_ai_hands_over_its_answer_while_it_writes(provider, server):
    server.answers = [events(*({"content": w} for w in WORDS))]
    server.go.clear()
    heard, done = [], []
    worker = threading.Thread(target=lambda: done.append(provider.chat_with_tools([], [], on_text=heard.append)))
    worker.start()
    deadline = time.monotonic() + 5
    while len(heard) < 5 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert heard == WORDS[:5] and not done                    # the server has not written the rest yet
    server.go.set()
    worker.join(5)
    assert done[0]["content"] == "".join(WORDS) == "".join(heard)


def test_a_server_that_cannot_stream_is_asked_again(provider, server):
    server.refuses = True
    heard = []
    assert provider.chat_with_tools([], [], on_text=heard.append)["content"] == "In one piece."
    assert heard == [] and [a.get("stream") for a in server.asked] == [True, None]


def test_nothing_changes_when_nobody_listens(provider, server):
    assert provider.chat_with_tools([], [])["content"] == "In one piece." and "stream" not in server.asked[0]


def test_a_tool_call_is_put_together_from_its_pieces():
    both = [{"role": "assistant", "content": None, "reasoning_content": "The user "}, {"reasoning_content": "asks."}, *CALL,
            {"tool_calls": [{"index": 1, "id": "c2", "function": {"name": "time", "arguments": "{}"}}]}]
    message = streaming.read_events(events(*both), lambda text: None)
    assert message["reasoning_content"] == "The user asks." and "content" not in message
    assert [(c["id"], c["function"]) for c in message["tool_calls"]] == [
        ("c1", {"name": "weather", "arguments": '{"city": "Pune"}'}), ("c2", {"name": "time", "arguments": "{}"})]


@pytest.mark.parametrize("lines", [events({"content": "Half"}, end=False),
                                   events({"content": "Half"}, end=False) + ['data: {"error": {"message": "overloaded"}}']])
def test_half_an_answer_is_an_error(lines):
    with pytest.raises((RuntimeError, ConnectionError), match="broke off"):
        streaming.read_events(lines, lambda text: None)


# ── the whole way to the voice ──

@pytest.fixture()
def live(monkeypatch, private_files):
    from core.providers import manager
    live = assistant_kit.make(monkeypatch, private_files)
    monkeypatch.setattr(manager, "_cooldown", {}, raising=False)
    monkeypatch.setattr(manager, "provider_order", lambda: ["first", "second"])
    monkeypatch.setattr(manager, "is_cooling_down", lambda name: False)
    monkeypatch.setattr(manager, "get_provider", lambda name: live.ais[name])

    async def tool(call):
        live.used.append((call.name, call.args))
        return NS(response={"result": "31 degrees"})
    live.used, live._execute_tool = [], tool
    return live


class AI:
    def __init__(self, *steps):
        self.steps = list(steps)

    def available(self):
        return True

    def chat_with_tools(self, messages, tools, model, tokens, temperature, on_text=None):
        return streaming.read_events(self.steps.pop(0), on_text or (lambda text: None))


def reply(live):
    feed = tts.SpeechFeed()

    async def run():
        chat._REPLY_SPEECH.set(feed)
        return await live._chat_with_provider_chain([{"role": "user", "content": "weather?"}])
    answer = asyncio.run(run())
    parts = []
    feed.close()
    while (part := feed.get(timeout=0.1)):
        parts.append(part)
    return answer, feed, parts


def test_what_is_said_around_a_tool_is_spoken_in_order(live):
    live.ais = {"first": AI(events({"content": "Let me look."}, *CALL), events(*({"content": w} for w in WORDS)))}
    answer, feed, parts = reply(live)
    assert answer == "".join(WORDS) and feed.streamed_final and live.used == [("weather", {"city": "Pune"})]
    assert parts == ["Let me look.", "It is sunny in Chennai.", "Tomorrow it rains — all day."]


def test_another_ais_answer_is_not_mixed_into_half_of_the_first(live):
    live.ais = {"first": AI(events({"content": "It is snowing. And"}, end=False)),
                "second": AI(events(*({"content": w} for w in WORDS)))}
    answer, feed, parts = reply(live)
    assert answer == "".join(WORDS) and parts == [] and not feed.streamed_final       # so it is spoken from the start


def test_a_stopped_reply_ends_the_request():
    feed = tts.SpeechFeed()
    feed.cancel()
    owner = NS(ui=NS(set_ai_provider=lambda n: None))

    async def run():
        chat._REPLY_SPEECH.set(feed)
        return await chat.Chat._chat_with_compatible_tools(
            owner, [], AI(events({"content": "Hello. "}, {"content": "More."})), "first")
    with pytest.raises(streaming.NoLongerWanted):
        asyncio.run(run())


# ── the pause ──

@pytest.fixture()
def clock(monkeypatch, tmp_path):
    now = NS(t=100.0)
    monkeypatch.setattr(telemetry, "LOG_PATH", tmp_path / "events.jsonl")
    monkeypatch.setattr(telemetry, "_timings", {})
    monkeypatch.setattr(telemetry, "_pause", {})
    monkeypatch.setattr(telemetry, "time", NS(monotonic=lambda: now.t))
    return now


def test_each_part_of_the_pause_is_timed(clock):
    telemetry.pause_begins(spoke_until=99.4)
    clock.t += 1.5
    telemetry.pause_words()
    clock.t += 0.3
    telemetry.pause_words()                      # only the first words count
    telemetry.pause_ends()
    telemetry.pause_ends()                       # nor does the next sentence
    stats = telemetry.timings()
    assert {n: (s["count"], round(s["median"], 2)) for n, s in stats.items()} == {
        "pause.hearing": (1, 0.6), "pause.thinking": (1, 1.5), "pause.voice": (1, 0.3), "pause": (1, 2.4)}
    assert "Pause before I speak: usually 2.4 s (hearing 600 ms, thinking 1.5 s, voice 300 ms)." in telemetry.report()


def test_a_sound_that_answers_nothing_is_not_timed(clock):
    telemetry.pause_ends()
    telemetry.pause_begins()
    telemetry.pause_ends()                       # a chime before there is an answer
    assert telemetry.timings() == {}
    clock.t += 1
    telemetry.pause_words()
    telemetry.pause_ends()
    assert "pause.hearing" not in telemetry.timings() and telemetry.timings()["pause"]["median"] == 1


def test_the_first_sound_played_ends_the_pause(monkeypatch):
    import numpy as np
    ended = []
    monkeypatch.setattr(tts, "_ctl", tts._Control())        # another test may have closed AURON for good
    stream = NS(start=lambda: None, write=lambda block: ended.append("sound"), stop=lambda: None, latency=0)
    monkeypatch.setattr(tts._out, "open", lambda *a: stream)
    monkeypatch.setattr(telemetry, "pause_ends", lambda: ended.append("timed"))
    tts.play(np.ones(24_000, dtype=np.float32) * 0.1, 24_000)
    assert ended[:2] == ["timed", "sound"] and ended.count("timed") == 1


def test_the_detector_knows_when_the_user_was_last_heard():
    import numpy as np
    from core.voice_activity import VoiceActivityDetector
    vad = VoiceActivityDetector()
    assert vad.last_voice is None
    t = np.arange(1024) / 16000
    voice = (8000 * np.sin(2 * np.pi * 220 * t)).astype(np.int16).tobytes()
    for _ in range(10):
        vad.process(voice)
    heard = vad.last_voice
    vad.process(bytes(2048))
    assert heard is not None and vad.last_voice == heard
