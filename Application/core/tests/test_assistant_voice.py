"""AURON's voice: which one speaks, what happens when it fails, and that STOP silences all of them."""
import base64
import io
import sys
import time
import wave
from types import SimpleNamespace as NS

import numpy as np
import pytest

import assistant_kit
from core import companion, tts
from core.assistant import speech
from core.safe_store import write_json


@pytest.fixture()
def live(monkeypatch, private_files):
    live = assistant_kit.make(monkeypatch, private_files)
    del live.speak
    (live.app / "core" / "config").mkdir(parents=True, exist_ok=True)
    (live.app / "core" / "persona").mkdir(parents=True, exist_ok=True)
    live.config = lambda **values: write_json(live.app / "core" / "config" / "api_keys.json", values)
    monkeypatch.setattr(companion, "get_companion", lambda: NS(speakable=lambda t: t, delivery=lambda t: ("", 2.0, "warmly")))
    now = lambda target, args=(), **k: NS(start=lambda: target(*args))
    monkeypatch.setattr(speech, "threading", NS(Thread=now))
    monkeypatch.setattr(speech, "_get_api_key", lambda: "K")
    live.played = []
    monkeypatch.setattr(tts, "play", lambda samples, rate, token=None, device=None: live.played.append((len(samples), rate)) or True)
    return live


class Engine:
    """A voice that remembers what it was asked to say."""
    speed = 1.0

    def __init__(self, fail=False):
        self.said, self.fail = [], fail

    def speak(self, text):
        if self.fail:
            raise RuntimeError("broken voice")
        self.said.append((text, self.speed))


@pytest.fixture()
def edge(monkeypatch):
    engine = Engine()
    monkeypatch.setattr(tts, "EdgeTTSEngine", lambda voice, speed=1.0: engine)
    return engine


@pytest.fixture()
def system_voice(live, monkeypatch):
    said = []
    monkeypatch.setattr(live, "_speak_windows_sapi", lambda text, speed=None: said.append(text), raising=False)
    return said


def test_the_chosen_voice_is_used(live, monkeypatch):
    calls = []
    for name in ("_speak_elevenlabs", "_speak_gemini_tts", "_speak_configured_tts"):
        monkeypatch.setattr(live, name, lambda text, *a, _n=name: calls.append((_n, text)), raising=False)
    live.config(tts_engine="edgetts")
    live.speak("**Hello** there")
    live.config(tts_engine="gemini")
    live.speak("Hi")
    write_json(live.app / "core" / "persona" / "persona_config.json", {"tts_mode": "elevenlabs"})
    live.speak("Hey")
    live.speak("```")
    live._closing = True
    live.speak("Too late")
    assert calls == [("_speak_configured_tts", "Hello there"), ("_speak_gemini_tts", "Hi"), ("_speak_elevenlabs", "Hey")]


@pytest.mark.parametrize("written, spoken", [
    ("# Title\n- one\n- two", "Title. one. two"), ("[site](https://a.b) & more", "site and more"),
    ("Look: ```py\nx=1\n``` done", "Code is shown in the code note"), ("wait... ok", "wait. ok"), ("!@#$%", ""),
])
def test_markdown_is_not_read_aloud(live, written, spoken):
    said = live._clean_text_for_speech(written)
    assert spoken in said if spoken else said == ""


def test_the_configured_voice_follows_the_mood_and_keeps_its_speed(live, monkeypatch):
    engine = Engine()
    monkeypatch.setattr(tts, "create_tts_player", lambda config: NS(_engine=engine, stop=lambda: None))
    live.config(tts_engine="edgetts")
    live.speak("Hello")
    live.speak("Again")
    assert engine.said == [("Hello", 2.0), ("Again", 2.0)] and engine.speed == 1.0
    assert live.ui.states == ["SPEAKING", "LISTENING"] * 2


def test_a_broken_voice_hands_over_to_edge_then_the_system(live, edge, system_voice, monkeypatch):
    monkeypatch.setattr(tts, "create_tts_player", lambda config: NS(_engine=Engine(fail=True)))
    live.config(tts_engine="fishaudio")
    live.speak("Hello")
    assert [t for t, _ in edge.said] == ["Hello"] and system_voice == []
    edge.fail = True
    live.speak("Hello")
    assert system_voice == ["Hello"] and not live._is_speaking


def test_edge_as_the_chosen_voice_falls_straight_to_the_system(live, edge, system_voice, monkeypatch):
    monkeypatch.setattr(tts, "create_tts_player", lambda config: NS(_engine=Engine(fail=True)))
    live.config(tts_engine="edgetts")
    live.speak("Hello")
    assert edge.said == [] and system_voice == ["Hello"]


def test_stop_cancels_what_was_already_requested(live, edge):
    generation, token = live._speech_generation, tts.current_token()
    stopped = []
    live._configured_tts_player = NS(stop=lambda: stopped.append(1), _engine=Engine())
    live._silence()
    assert live._speech_cancelled(generation, token) and stopped == [1]
    live._speak_configured_tts("old", {"tts_engine": "edgetts"}, generation, token)
    assert live._speak_edge_fallback("old", generation, token) is True
    live._speak_gemini_tts("old", generation, {}, token)
    assert edge.said == [] and live.played == []


# ── Kokoro ──

@pytest.fixture()
def kokoro(monkeypatch):
    from core import kokoro_setup
    monkeypatch.setattr(kokoro_setup, "onnx_ready", lambda: True)
    monkeypatch.setattr(kokoro_setup, "remove_female_voices", lambda: ["af"])
    return kokoro_setup


def test_kokoro_loads_in_the_background_while_edge_speaks(live, edge, kokoro, monkeypatch):
    engine, waiting = Engine(), []
    monkeypatch.setattr(tts, "create_tts_player", lambda config: NS(_engine=engine))
    monkeypatch.setattr(speech, "threading", NS(Thread=lambda target, args=(), name="", **k: NS(
        start=lambda: waiting.append((target, args)) if name == "AURON-Kokoro-Load" else target(*args))))
    live.config(tts_engine="kokoro")
    live.speak("One")
    live.speak("Two")
    assert [t for t, _ in edge.said] == ["One", "Two"] and len(waiting) == 1
    waiting[0][0](*waiting[0][1])
    live.speak("Three")
    assert engine.said[0][0] == "Three" and live.ui.said("Kokoro voice is ready")


def test_kokoro_that_cannot_load_is_left_alone_for_a_while(live, edge, kokoro, monkeypatch):
    tries = []

    def fail(config):
        tries.append(1)
        raise RuntimeError("no torch\nmore")
    monkeypatch.setattr(tts, "create_tts_player", fail)
    live.config(tts_engine="kokoro")
    live.speak("One")
    live.speak("Two")
    assert tries == [1] and live.ui.said("could not load (no torch)") and "no torch" in live._kokoro_status_note()


def test_kokoro_is_loaded_again_after_three_failures(live, edge):
    player = NS(_engine=Engine(fail=True))
    config = {"tts_engine": "kokoro"}
    live._configured_tts_player, live._configured_tts_signature = player, live._tts_signature(config)
    for _ in range(2):
        live._speak_configured_tts("x", config, live._speech_generation)
    assert live._configured_tts_player is player
    live._speak_configured_tts("x", config, live._speech_generation)
    assert live._configured_tts_player is None and len(edge.said) == 3


def test_missing_voice_files_are_downloaded(live, kokoro, monkeypatch):
    progress = NS(fraction=0.5, total_bytes=10, text=lambda: "half")
    monkeypatch.setattr(kokoro, "onnx_ready", lambda: False)
    monkeypatch.setattr(kokoro, "can_install", lambda: True)
    monkeypatch.setattr(kokoro, "is_ready", lambda: False)
    monkeypatch.setattr(kokoro, "download_onnx", lambda show: show(progress))
    monkeypatch.setattr(kokoro, "download", lambda show: False)
    with pytest.raises(RuntimeError, match="not installed yet"):
        live._ensure_offline_voice_files()
    monkeypatch.setattr(kokoro, "is_ready", lambda: True)
    live._ensure_offline_voice_files()


def test_the_voice_is_warmed_at_start(live, monkeypatch):
    warmed = []
    monkeypatch.setattr(live, "_kokoro_player_if_ready", lambda c: warmed.append(c["tts_engine"]), raising=False)
    monkeypatch.setattr(live, "_get_configured_tts_player", lambda c: warmed.append(c["tts_engine"]), raising=False)
    for name in ("gemini", "kokoro", "edgetts"):
        live.config(tts_engine=name)
        live._prewarm_configured_tts()
    assert warmed == ["kokoro", "kokoro", "edgetts"]


# ── Gemini voice ──

def wav(channels=1, width=2):
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(width)
        f.setframerate(24000)
        f.writeframes(b"\1\0" * 40 * channels)
    return base64.b64encode(data.getvalue()).decode()


def web(monkeypatch, reply, content=b""):
    import requests
    sent = []

    def post(url, **request):
        sent.append((url, request))
        if isinstance(reply, Exception):
            raise reply
        return NS(raise_for_status=lambda: None, json=lambda: reply, content=content)
    monkeypatch.setattr(requests, "post", post)
    return sent


def test_gemini_reads_the_reply_part_by_part(live, monkeypatch):
    sent = web(monkeypatch, {"output_audio": {"data": wav()}})
    live.config(tts_engine="gemini", speech_speed=1.5, gemini_tts_first_audio_seconds=5)
    live.speak("Sure, here it is. " + "This is one more sentence for you. " * 9)
    said = [r["json"]["input"][0]["content"][0] for _, r in sent]
    assert len(sent) >= 3 and live.played == [(40, 24000)] * len(sent)
    assert "warmly" in said[0]["annotations"][0]["style"] and sent[0][1]["headers"]["x-goog-api-key"] == "K"


@pytest.mark.parametrize("speed, words", [(1.5, "very fast"), (1.2, "brisk"), (0.8, "slowly"), (1.0, "Speak ")])
def test_the_speed_setting_becomes_an_instruction(live, speed, words):
    style = live._gemini_tts_style({"tts_speed": speed, "speech_speed": speed})
    assert (words in style) == (speed != 1.0)


def test_audio_is_found_in_the_steps_too(live, monkeypatch):
    web(monkeypatch, {"steps": [{"type": "model_output", "content": [{"type": "audio", "data": wav(2)}]}, {"type": "thought"}]})
    samples, rate = live._gemini_tts_audio("hi", None)
    assert samples.shape == (40, 2) and rate == 24000
    for reply, why in (({}, "no audio"), ({"output_audio": {"data": wav(width=1)}}, "sample width")):
        web(monkeypatch, reply)
        with pytest.raises(RuntimeError, match=why):
            live._gemini_tts_audio("hi", None)


@pytest.mark.parametrize("error, told, rests", [
    (RuntimeError("429 quota"), "rate-limited; using the local voice for 10 min", 600), (RuntimeError("bad"), "Gemini voice failed (bad)", 0)])
def test_gemini_failures_switch_voice_without_repeating(live, edge, monkeypatch, error, told, rests):
    monkeypatch.setattr(live, "_kokoro_player_if_ready", lambda c: None, raising=False)
    sent = web(monkeypatch, error)
    live.config(tts_engine="gemini", gemini_tts_first_audio_seconds=5)
    live.speak("Hello there my friend. How are you today?")
    assert live.ui.said(told) and " ".join(t for t, _ in edge.said).startswith("Hello there my friend")
    before = len(sent)
    live.speak("Next.")
    assert (len(sent) == before) == bool(rests) and edge.said[-1][0].startswith("Next")


def test_slow_gemini_gives_way_to_a_quick_kokoro(live, monkeypatch):
    engine = Engine()
    engine.first_audio_seconds = 0.5
    player = NS(_engine=engine)
    monkeypatch.setattr(live, "_kokoro_player_if_ready", lambda c: player, raising=False)
    monkeypatch.setattr(live, "_gemini_tts_audio", lambda *a: time.sleep(0.6), raising=False)
    live.config(tts_engine="gemini", gemini_tts_first_audio_seconds=0.1)
    live.speak("Hello there")
    assert engine.said[0][0].startswith("Hello there") and live.ui.said("Gemini voice was slow")
    assert live._gemini_tts_until > time.monotonic() + 100


# ── replies still being written ──

def test_a_streamed_reply_is_spoken_in_order(live, edge, monkeypatch):
    started = []
    monkeypatch.setattr(speech, "threading", NS(Thread=lambda target, args=(), **k: NS(start=lambda: started.append((target, args)))))
    monkeypatch.setattr(tts, "create_tts_player", lambda config: NS(_engine=edge))
    live.config(tts_engine="edgetts")
    feed = live._start_reply_speech()
    for piece in ("Hello there **friend**. ", "This is the second sentence. ", "Bye."):
        feed.feed(piece)
    feed.close()
    started[0][0]()
    assert " ".join(t for t, _ in edge.said) == "Hello there friend. This is the second sentence. Bye."
    live._closing = True
    assert live._start_reply_speech() is None


# ── ElevenLabs and the systems' own voices ──

def test_elevenlabs_plays_what_it_receives(live, monkeypatch):
    import miniaudio
    sent = web(monkeypatch, {}, b"mp3")
    monkeypatch.setattr(miniaudio, "decode", lambda data, **k: NS(samples=np.zeros(9), sample_rate=44100))
    live._speak_elevenlabs("hi")
    assert sent == []
    live.config(elevenlabs_api_key="E", speech_speed=1.7)
    live._speak_elevenlabs("hi")
    assert live.played == [(9, 44100)] and sent[0][1]["headers"]["xi-api-key"] == "E"
    assert 0.7 <= sent[0][1]["json"]["voice_settings"]["speed"] <= 1.2 and live.ui.states == ["SPEAKING", "LISTENING"]
    web(monkeypatch, RuntimeError("down"))
    live._speak_elevenlabs("hi")
    assert len(live.played) == 1


def test_the_windows_voice_prefers_a_male_one_and_obeys_stop(live, monkeypatch):
    from core.voice_defaults import SAPI_MALE_VOICES
    spoken = []

    class Voice:
        Rate, waits = 0, 0

        def GetVoices(self):
            return [NS(GetDescription=lambda: "Zira"), NS(GetDescription=lambda: f"Microsoft {SAPI_MALE_VOICES[0]}")]

        def Speak(self, text, flags):
            spoken.append((text, flags))

        def Pause(self):
            spoken.append("pause")

        def Resume(self):
            spoken.append("resume")

        def WaitUntilDone(self, ms):
            self.waits += 1
            if self.waits == 1:
                tts.pause_playback()
            if self.waits == 3 and self.stop:
                live._sapi_stop_event.set()
            return self.waits > 4
    voice = Voice()
    client = NS(Dispatch=lambda name: voice)
    monkeypatch.setitem(sys.modules, "pythoncom", NS(CoInitialize=lambda: None))
    monkeypatch.setitem(sys.modules, "win32com", NS(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(speech, "_os", NS(name="nt"))
    try:
        voice.stop = True
        live._speak_windows_sapi("Hello", 1.5)
        assert spoken == [("Hello", 1), "pause", "resume", ("", 3)] and voice.Rate > 0
        assert SAPI_MALE_VOICES[0] in voice.Voice.GetDescription()
        live._speak_windows_sapi("Not now")
        assert len(spoken) == 4
    finally:
        tts.resume_playback()


def test_the_mac_voice_stops_too(live, monkeypatch):
    import subprocess
    from core import mac_support
    ended = []
    monkeypatch.setattr(speech.sys, "platform", "darwin")
    monkeypatch.setattr(mac_support, "say_command", lambda text, speed: ["say", text] if text else [])
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: NS(poll=lambda: None, terminate=lambda: ended.append(cmd)))
    live._sapi_stop_event.set()
    live._speak_windows_sapi("Hello")
    live._speak_windows_sapi("")
    assert ended == [["say", "Hello"]] and live.ui.states == ["SPEAKING", "LISTENING"]
