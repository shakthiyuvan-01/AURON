"""Speech recognition on this computer: when it listens, what it hears, and how it is downloaded."""
import asyncio
import contextlib
import hashlib
import json
import os
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as NS

import numpy as np
import pytest

from core import local_hearing as lh
from core import mic_recovery
from core.tests import test_mic_recovery as mic

FRAME = 1024
_t = np.arange(FRAME) / lh.RATE
VOICE = (8000 * np.sin(2 * np.pi * 250 * _t)).astype(np.int16).tobytes()       # the detector takes this for a voice
QUIET = np.zeros(FRAME, np.int16).tobytes()


@pytest.fixture(autouse=True)
def setting(tmp_path, monkeypatch):
    path = tmp_path / "persona_config.json"
    monkeypatch.setattr(lh, "_CONFIG_PATH", path)
    monkeypatch.setattr(lh, "_seen", (-1.0, False))
    monkeypatch.setattr(lh, "MODEL_DIR", tmp_path / "model")
    changed = iter(range(1, 100))

    def choose(who):
        path.write_text(json.dumps({"hearing": who}))
        os.utime(path, (next(changed),) * 2)
    return choose


# ── the setting ──

def test_gemini_listens_until_the_user_chooses_this_computer(setting):
    assert not lh.only_here()
    setting("here")
    assert lh.only_here()
    setting("gemini")
    assert not lh.only_here()


def test_an_unreadable_setting_does_not_send_a_voice_out(setting, monkeypatch):
    setting("here")
    assert lh.only_here()
    setting("here")

    def locked(_path):
        raise PermissionError("in use")
    monkeypatch.setattr(lh, "load_json", locked)
    assert lh.only_here()


# ── hearing ──

def hear(feed, turns):
    """What the session passes to the recogniser, in seconds of sound per turn."""
    heard = []

    def recognise(samples):
        heard.append(round(len(samples) / lh.RATE, 1))
        return "" if len(heard) == 1 and turns is None else "words"

    async def go():
        session = lh.Session(recognise)
        await feed(session)
        for _ in range(turns or 1):
            async for reply in session.receive():
                assert reply.server_content.input_transcription.text == "words"
    asyncio.run(asyncio.wait_for(go(), 5))
    return heard


async def say(session, *parts):
    for frame, seconds in parts:
        for _ in range(round(seconds * lh.RATE / FRAME)):
            await session.send_realtime_input(audio=NS(data=frame))


def test_a_pause_ends_a_sentence_and_a_breath_does_not():
    async def feed(s):
        await say(s, (QUIET, 2), (VOICE, 1), (QUIET, .3), (VOICE, 1), (QUIET, 1), (VOICE, 1), (QUIET, 1))
    first, second = hear(feed, 2)
    assert 3.0 < first < 4.2 and 1.7 < second < 2.9       # with the second before, and the pause after


def test_letting_go_of_the_talk_key_ends_it_at_once():
    async def feed(s):
        await say(s, (QUIET, 1), (VOICE, 1))
        await s.send_realtime_input(audio_stream_end=True)
        assert s._said.qsize() == 1
        await s.send_realtime_input(audio_stream_end=True)
        assert s._said.qsize() == 1                        # nothing was said since
    hear(feed, 1)


def test_sound_that_stops_coming_ends_it(monkeypatch):
    monkeypatch.setattr(lh, "_LOST_S", 0.1)
    assert hear(lambda s: say(s, (QUIET, 1), (VOICE, 1)), 1)


def test_noise_without_words_is_not_a_request():
    async def feed(s):
        await say(s, (QUIET, 1), (VOICE, 1), (QUIET, 1), (VOICE, 1), (QUIET, 1))
    assert len(hear(feed, None)) == 2


def test_talking_without_a_pause_is_passed_on_in_pieces(monkeypatch):
    monkeypatch.setattr(lh, "_LONGEST_S", 3.0)
    assert len(hear(lambda s: say(s, (QUIET, 1), (VOICE, 5), (QUIET, 1)), 2)) == 2


# ── the download ──

@pytest.fixture()
def server(tmp_path, monkeypatch):
    shop = tmp_path / "shop"
    shop.mkdir()
    for name, data in (("vocab.txt", b"a b c"), ("encoder.onnx", b"x" * 3_000_000)):
        (shop / name).write_bytes(data)
    monkeypatch.setattr(lh, "FILES", {p.name: (p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest())
                                      for p in sorted(shop.iterdir())})
    monkeypatch.setattr(lh, "installed", lambda: True)
    handler = partial(type("Quiet", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=shop)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(lh, "_SOURCE", f"http://127.0.0.1:{httpd.server_port}/")
    yield shop
    httpd.shutdown()
    httpd.server_close()


def test_download(server):
    seen = []
    assert not lh.ready() and lh.download(seen.append) and lh.ready()
    assert [p.fraction for p in seen if p.total_bytes][-1] == 1.0
    (lh.MODEL_DIR / "vocab.txt").unlink()
    assert not lh.ready() and lh.download() and lh.ready()


def test_a_damaged_file_is_not_kept(server):
    (server / "encoder.onnx").write_bytes(b"y" * 3_000_000)
    seen = []
    assert not lh.download(seen.append)
    assert "damaged" in seen[-1].text() and not (lh.MODEL_DIR / "encoder.onnx").exists()


def test_an_older_copy_of_auron_says_so(monkeypatch):
    monkeypatch.setattr(lh, "installed", lambda: False)
    seen = []
    assert not lh.download(seen.append) and "Update AURON" in seen[0].text()


# ── standing in for Gemini ──

def test_gemini_is_tried_again_less_and_less_often(monkeypatch):
    now = NS(t=1000.0)
    monkeypatch.setattr(lh, "time", NS(monotonic=lambda: now.t))
    monkeypatch.setattr(lh, "ready", lambda: True)
    online = NS(now=False)
    monkeypatch.setattr(lh, "_google_answers", lambda: online.now)
    s = lh.StandIn()

    def waited():
        start = now.t
        while not asyncio.run(s.gemini_may_be_back()):
            now.t += 10
            online.now = now.t - start >= 90
        return now.t - start

    assert s.take_over("offline") and waited() == 90
    s.try_gemini()
    assert not s.reason and s.take_over("offline")
    online.now = True
    assert asyncio.run(s.gemini_may_be_back()) is False       # twice as long now
    s.gemini_worked()
    s.take_over("quota")
    now.t += 599
    assert not asyncio.run(s.gemini_may_be_back())
    now.t += 1
    assert asyncio.run(s.gemini_may_be_back())
    s.take_over("key")
    now.t += 9999
    assert not asyncio.run(s.gemini_may_be_back())            # waits for a new key


def test_without_the_model_or_with_a_broken_one_it_stays_with_gemini(monkeypatch):
    s = lh.StandIn()
    assert not s.take_over("offline")
    monkeypatch.setattr(lh, "ready", lambda: True)
    assert s.take_over("offline")
    s.failed()
    assert not s.reason and not s.take_over("offline")


# ── in the real microphone loop ──

class Here(mic.FakeSession):
    def __init__(self):
        self.turns = ["heard here"]


@pytest.fixture()
def loop(monkeypatch):
    if mic.auron_main is None:
        pytest.skip(mic.WHY)
    case = mic.MicrophoneLoopTests()
    case.setUp()
    monkeypatch.setattr(lh, "ready", lambda: True)
    monkeypatch.setattr(lh, "connect", lambda: contextlib.nullcontext(Here()))
    return case


def commands(live):
    return [c.args[0] for c in live._on_text_command.call_args_list]


def test_the_choice_keeps_the_microphone_away_from_gemini(loop, setting):
    setting("here")
    asked = []

    async def scenario(live):
        await loop.until(lambda: commands(live) == ["heard here"])
        assert asked == []
        setting("gemini")                                     # takes effect without a restart
        await loop.until(lambda: commands(live) == ["heard here", "hello", "again"])
    loop.run_loop(lambda: asked.append(1) or contextlib.nullcontext(mic.FakeSession()), scenario)


def test_the_choice_without_the_model_says_what_to_do(loop, setting, monkeypatch):
    setting("here")

    @contextlib.asynccontextmanager
    async def missing():
        raise mic_recovery.HearingNotDownloaded("not here")
        yield
    monkeypatch.setattr(lh, "connect", missing)
    asked = []

    async def scenario(live):
        await loop.until(lambda: "Settings > Audio" in loop.said(live))
        await asyncio.sleep(0.5)
    live = loop.run_loop(lambda: asked.append(1), scenario)
    assert asked == [] and loop.said(live).count("Settings > Audio") == 1


def test_this_computer_takes_over_and_hands_back(loop, monkeypatch):
    online = NS(now=False)
    monkeypatch.setattr(lh.StandIn, "_FIRST_WAIT", 0.0)
    monkeypatch.setattr(lh, "_google_answers", lambda: online.now)

    def connect():
        if not online.now:
            raise OSError("getaddrinfo failed")
        return contextlib.nullcontext(mic.FakeSession())

    async def scenario(live):
        await loop.until(lambda: commands(live) == ["heard here"])
        online.now = True
        await loop.until(lambda: commands(live) == ["heard here", "hello", "again"])
    said = loop.said(loop.run_loop(connect, scenario))
    assert said.count("this computer recognises") == 1 and "Gemini is listening again" in said
    assert "can't reach Google" not in said


def test_a_new_key_ends_the_stand_in(loop):
    def connect():
        if loop.key == "K":
            raise RuntimeError("1007 API key not valid")
        return contextlib.nullcontext(mic.FakeSession())

    async def scenario(live):
        await loop.until(lambda: commands(live) == ["heard here"])
        loop.key = "NEW"
        await loop.until(lambda: "hello" in commands(live))
    loop.run_loop(connect, scenario)


def test_a_stand_in_that_cannot_start_leaves_it_to_gemini(loop, monkeypatch):
    def broken():
        raise RuntimeError("the model cannot be loaded")
    monkeypatch.setattr(lh, "connect", broken)
    tries = []

    def connect():
        tries.append(time.monotonic())
        if len(tries) < 3:
            raise OSError("getaddrinfo failed")
        return contextlib.nullcontext(mic.FakeSession())

    async def scenario(live):
        await loop.until(lambda: "hello" in commands(live))
    loop.run_loop(connect, scenario)
