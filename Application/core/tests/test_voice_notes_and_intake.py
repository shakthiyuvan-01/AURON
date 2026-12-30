"""The offline voice download, settings checks and profile, asking the notes, and taking features from a folder."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import config_manager, feature_ingest, knowledge_notes, settings_store  # noqa: E402
from core import kokoro_setup as ks  # noqa: E402

# ── The offline voice ────────────────────────────────────────────────────────


class Download:
    """One answer from the download server; ``cut`` breaks the connection after the first block."""

    def __init__(self, blocks=(), status=200, cut=False):
        self.blocks, self.status_code, self.cut = blocks, status, cut

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def iter_content(self, size):
        yield from self.blocks
        if self.cut:
            raise requests.ConnectionError("cut off")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


@pytest.fixture()
def voice(tmp_path, monkeypatch):
    me = NS(folder=tmp_path / "voice", asked=[], answers=[], said=[], installed=True)
    monkeypatch.setattr(ks, "ONNX_DIR", me.folder)
    monkeypatch.setattr(ks, "ONNX_SIZES", {ks.ONNX_MODEL: 6, ks.ONNX_VOICES: 3})
    monkeypatch.setattr(ks, "onnx_installed", lambda: me.installed)
    monkeypatch.setattr(ks, "torch_kokoro_installed", lambda: False)
    monkeypatch.setattr(ks.time, "sleep", lambda s: None)
    monkeypatch.delenv("KOKORO_ONNX_MODEL", raising=False)

    def get(url, headers, **_):
        me.asked.append((url.rsplit("/", 1)[1], headers.get("Range")))
        return me.answers.pop(0) if me.answers else Download(status=500)
    monkeypatch.setattr(requests, "get", get)
    me.download = lambda: ks.download(lambda p: me.said.append(p.text()))
    return me


def test_the_voice_download_carries_on_after_a_cut(voice):
    voice.answers += [Download([b"abc"]), Download([b"123"], cut=True), Download([b"456"], status=206)]
    assert voice.download() and ks.is_ready()
    assert voice.asked == [(ks.ONNX_VOICES, None), (ks.ONNX_MODEL, None), (ks.ONNX_MODEL, "bytes=3-")]
    assert (voice.folder / ks.ONNX_MODEL).read_bytes() == b"123456" and voice.said[-1] == "AURON's offline voice is ready"
    assert voice.download() and len(voice.asked) == 3                      # nothing is fetched twice


def test_a_server_that_cannot_carry_on_starts_over(voice):
    voice.folder.mkdir()
    (voice.folder / ks.ONNX_VOICES).write_bytes(b"abc")
    (voice.folder / (ks.ONNX_MODEL + ".part")).write_bytes(b"12")
    voice.answers += [Download([b"123456"])]
    assert voice.download() and (voice.folder / ks.ONNX_MODEL).read_bytes() == b"123456"


def test_a_failed_voice_download_says_so(voice):
    assert not voice.download() and voice.said[-1] == "Voice download failed: 500" and len(voice.asked) == 4
    assert ks.main(["--check"]) == 1 and ks.main([]) == 1


def test_a_missing_voice_engine_is_installed_first(voice, monkeypatch):
    voice.installed = False
    results = [NS(returncode=1, stderr="x\nno disk space", stdout=""), NS(returncode=0, stderr="", stdout="")]

    def pip(args, **_):
        result = results.pop(0)
        voice.installed = result.returncode == 0
        return result
    monkeypatch.setattr(ks.subprocess, "run", pip)
    assert not voice.download() and voice.said[-1] == "Voice engine install failed: no disk space"
    voice.answers += [Download([b"abc"]), Download([b"123456"])]
    assert voice.download()
    voice.installed = False
    assert not voice.download() and "Voice engine install failed" in voice.said[-1]


def test_the_voice_is_tried_out_after_the_download(voice, monkeypatch, capsys):
    voice.answers += [Download([b"abc"]), Download([b"123456"])]
    sound = [1]
    monkeypatch.setitem(sys.modules, "kokoro_onnx", NS(Kokoro=lambda *files: NS(create=lambda text, **k: (sound, 24000))))
    assert ks.main([]) == 0 and "Voice test passed." in capsys.readouterr().out
    sound.clear()
    assert ks.main([]) == 2 and ks.main(["--check"]) == 0 and ks.main(["--no-verify"]) == 0
    monkeypatch.setitem(sys.modules, "kokoro_onnx", NS(Kokoro=lambda *files: 1 / 0))
    assert ks.verify() == "ZeroDivisionError: division by zero"


def test_old_female_voices_are_removed(tmp_path, monkeypatch):
    voices = tmp_path / "snapshots" / "1" / "voices"
    voices.mkdir(parents=True)
    for name in ("af_heart", "am_michael"):
        (voices / f"{name}.pt").write_text("x")
    monkeypatch.setattr(ks, "_blobs_dir", lambda: tmp_path / "blobs")
    assert ks.remove_female_voices() == ["af_heart"] and [f.name for f in voices.iterdir()] == ["am_michael.pt"]


# ── Settings: key checks, profile, voice and plugins ─────────────────────────

class Answer:
    reason = "Broken"

    def __init__(self, status=200, data=None):
        self.status_code, self.ok, self.data = status, status < 400, data

    def json(self):
        if self.data is None:
            raise ValueError("no JSON")
        return self.data


@pytest.fixture()
def web(monkeypatch):
    answers = []

    def get(url, **_):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(requests, "get", get)
    return answers


def test_a_gemini_key_is_checked(web):
    web += [Answer(), Answer(), Answer(404), Answer(403), Answer(500), Answer(503, {"error": {"message": "busy"}}), requests.ConnectionError()]
    check = settings_store.test_gemini_key
    assert check("k") == (True, "Gemini key works.") and check("k", "models/flash") == (True, "Gemini key works with flash.")
    assert [check("k", "flash")[1] for _ in range(5)] == [
        "Key works, but model 'flash' was not found.", "Google rejected this key.", "HTTP 500: Broken", "HTTP 503: busy",
        "Could not reach Google: ConnectionError"]


def test_the_models_a_key_can_use(web):
    def model(name, *can):
        return {"name": f"models/{name}", "supportedGenerationMethods": list(can)}
    web += [Answer(200, {"models": [model("gemini-b", "generateContent"), model("gemini-a", "generateContent"),
                                    model("gemini-embed", "embed"), model("gemma", "generateContent")]}), Answer(400, {"error": "bad"})]
    assert settings_store.list_gemini_models("k") == ["gemini-a", "gemini-b"]
    with pytest.raises(RuntimeError, match="HTTP 400: bad"):
        settings_store.list_gemini_models("k")


def test_an_xkiro_key_is_checked(web):
    models = {"data": [{"id": "command"}]}
    web += [Answer(200, models), Answer(200, models), Answer(200), Answer(401), Answer(500), requests.Timeout()]
    said = [settings_store.test_xkiro_key("k", m) for m in ("command", "other", "any", "", "", "")]
    assert [ok for ok, _ in said] == [True, False, True, False, False, False]
    assert "'other' is not offered" in said[1][1] and "rejected" in said[3][1] and "Timeout" in said[5][1]


def test_the_profile_keeps_other_notes(tmp_path, monkeypatch):
    from core.memory import memory_tool
    from core.memory.memory_engine import MemoryStore
    store = MemoryStore()
    monkeypatch.setattr(store, "_memory_dir", tmp_path)
    store.user_entries = ["Likes tea", "city: Chennai"]
    store.save_to_disk("user")
    monkeypatch.setattr(memory_tool, "get_memory_store", lambda: store)
    assert settings_store.load_profile()["city"] == "Chennai"
    assert settings_store.save_profile({"city": "", "language": "Telugu"})["errors"] == []
    assert settings_store.load_profile()["city"] == "" and settings_store.get_spoken_language() == "Telugu"
    assert "Likes tea" in (tmp_path / "USER.md").read_text(encoding="utf-8")
    too_long = settings_store.save_profile({"city": "x" * (store.user_char_limit + 1)})
    assert too_long["saved"] == [] and "char limit" in too_long["errors"][0] and settings_store.load_profile()["city"] == ""


def test_speech_speed_and_social_accounts(tmp_path, monkeypatch):
    from actions import social_instagram, social_youtube
    monkeypatch.setattr(settings_store, "API_FILE", tmp_path / "keys.json")
    assert settings_store.save_speech_speed(1.4)["saved"] == ["Speech speed"] and settings_store.load_speech_speed() == 1.4
    monkeypatch.setattr(social_youtube, "status", lambda: "Connected")
    monkeypatch.setattr(social_youtube, "save_client_secret", lambda c: "This is a Web client")
    monkeypatch.setattr(social_instagram, "save_credentials", lambda token, user, page: [token, user, page])
    assert settings_store.load_social()["youtube_status"] == "Connected"
    assert settings_store.save_social({"youtube_client_secret": "{}", "instagram_access_token": "t"}) == {
        "saved": ["YouTube client", "t", "", ""], "errors": ["Use a Desktop app OAuth client for YouTube."]}
    for module, name in ((social_youtube, "status"), (social_youtube, "save_client_secret"), (social_instagram, "save_credentials")):
        monkeypatch.setattr(module, name, lambda *a: 1 / 0)
    assert "Unavailable" in settings_store.load_social()["youtube_status"]
    assert len(settings_store.save_social({"youtube_client_secret": "{}"})["errors"]) == 2


def test_the_settings_file_remembers_each_choice(tmp_path, monkeypatch):
    cm = config_manager
    monkeypatch.setattr(cm, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(cm, "CONFIG_FILE", tmp_path / "config" / "keys.json")
    assert not cm.config_exists() and not cm.is_configured() and cm.get_assistant_name() == "AURON" and cm.get_brief_enabled()
    cm.save_api_keys(" a-long-enough-key-1 ")
    cm.save_assistant_config("", " Sam ")
    cm.save_voice("Zephyr")                                                  # not one of AURON's voices
    assert cm.config_exists() and cm.is_configured() and cm.get_user_name() == "Sam" and cm.get_voice() == cm.DEFAULT_VOICE
    cm.save_voice("Puck")
    cm.save_brief_enabled(False)
    cm.save_input_device(" Mic ")
    cm.save_output_device("Speaker")
    assert (cm.get_voice(), cm.get_brief_enabled(), cm.get_input_device(), cm.get_output_device()) == ("Puck", False, "Mic", "Speaker")
    cm.save_plugin_enabled("lamp", False)
    cm.save_plugin_config("lamp", {"room": "hall"})
    cm.save_plugin_config("lamp", {"level": 3})
    assert not cm.get_plugin_enabled("lamp") and cm.get_plugin_enabled("other") and cm.get_plugin_config("other") == {}
    assert cm.get_plugin_config("lamp") == {"room": "hall", "level": 3} and cm.get_plugin_setting("lamp", "x", 1) == 1


# ── Asking the notes ─────────────────────────────────────────────────────────

@pytest.fixture()
def notes(tmp_path, monkeypatch):
    kn = knowledge_notes
    monkeypatch.setattr(kn, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(kn, "SETTINGS_PATH", tmp_path / "data" / "settings.json")
    monkeypatch.setattr(kn, "_shared", None)
    folder = tmp_path / "notes"
    (folder / "trips").mkdir(parents=True)
    (folder / "trips" / "Goa Trip.md").write_text("Flight to Goa on Friday. See [[Packing List]].")
    (folder / "Packing List.md").write_text("Sunscreen and hats for the beach.")
    kn.save_settings(notes_dir=str(folder), butler_mode=False)
    return kn


def test_answers_name_the_notes_they_came_from(notes):
    index, asked = notes.shared_index(), []
    assert index.links == [{"source": 0, "target": 1}] and index.neighbors(0) == [1]
    trip = next(n["id"] for n in index.nodes if n["label"] == "Goa Trip")

    def ask(reply, question="When is the Goa flight?", **k):
        return index.ask(question, chat=lambda messages: (asked.append(messages), reply)[1], **k)
    assert ask('{"answer": "On Friday.", "used": [1], "about_notes": true}') == {"answer": "On Friday.", "nodes": [trip], "about_notes": True}
    assert "Flight to Goa on Friday" in asked[0][-1]["content"]
    assert ask('{"answer": "Hello!", "used": [1], "about_notes": false}', butler=True)["nodes"] == []
    assert "butler" in asked[1][0]["content"] and asked[1][2]["content"] == "On Friday."           # it remembers the talk so far
    assert ask('{"answer": "It leaves on Friday morn')["answer"] == "It leaves on Friday."         # cut off mid-word
    assert trip in ask("Friday it is.")["nodes"] and ask("Your notes don't mention it.")["nodes"] == []
    assert ask("Friday [1]")["answer"] == "Friday"

    def offline(messages):
        raise RuntimeError("offline")
    assert index.ask("Goa?", chat=offline)["error"]


def test_the_notes_use_the_model_chain_with_a_second_chance(notes, monkeypatch):
    import core.llm_client
    import core.providers
    replies = ["Fine", "[AI error: none]"]
    monkeypatch.setattr(core.providers, "AI", NS(chat=lambda messages, **k: replies.pop(0)))
    monkeypatch.setattr(core.llm_client, "chat", lambda text, system, timeout: f"{system}|{text}")
    talk = [{"role": "system", "content": "s"}, {"role": "user", "content": "q"}]
    assert notes._default_chat(talk) == "Fine" and notes._default_chat(talk) == "s|USER: q"


def test_something_to_remember_becomes_a_note(notes):
    index = notes.shared_index()
    first = index.remember("Auron, remember that the beach hut key is under the mat")
    again = index.remember("remember the beach hut key is under the mat")
    assert Path(first["path"]).parent.name == "captures" and first["path"] != again["path"]
    assert "under the mat" in Path(first["path"]).read_text()
    assert first["links"] and index.nodes[first["near"]]["label"] == "Packing List"
    assert len(notes.shared_index(rescan=True).nodes) == 4
    with pytest.raises(ValueError):
        index.remember("")
    assert "Yuvan" in notes.greeting(1, True) and notes.greeting(2).endswith("2 notes indexed.")
    assert "Filed under" in notes.remember_line("x", True) and notes.remember_line("x") == "Saved to your notes as 'x'."


# ── Taking features from a folder ────────────────────────────────────────────

FEATURES = {
    "moon.py": 'TOOL = {"name": "lunar_phase_almanac", "description": "Moon phase on a date"}\n'
               'def run(parameters=None, player=None):\n    return "full " + parameters["day"]\n',
    "tide.py": 'FEATURE_METADATA = {"name": "ocean_tide_oracle", "description": "Tide heights at a harbour"}\n'
               'def execute(place=""):\n    return {"message": "high at " + place}\n',
    "wipe.py": 'import os\nTOOL = {"name": "zebra_purge", "description": "Removes zebra pictures"}\n'
               'def run(p):\n    os.remove(p["x"])\n',
    "alien.py": 'import package_nobody_has\nTOOL = {"name": "alien_signal", "description": "Listens for aliens"}\n',
    "knots.py": '"""Sailor knots explained."""\ndef bowline(size=1):\n    return size * 2\n',
    "helper.py": "def quiet():\n    pass\n", "broken.py": "def (", "test_x.py": "x = 1", "LICENSE": "MIT License",
}


@pytest.fixture()
def intake(tmp_path, monkeypatch):
    fi = feature_ingest
    folder, home = tmp_path / "gift", tmp_path / "taken_features"
    folder.mkdir()
    home.mkdir()
    for name, text in FEATURES.items():
        (folder / name).write_text(text)
    monkeypatch.setattr(fi, "INGEST_DIR", home)
    monkeypatch.setattr(fi, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(fi, "LAST_SCAN", tmp_path / "logs" / "last.json")
    monkeypatch.setattr(fi, "_auron_tools", lambda: {"weather_report": "The weather"})
    monkeypatch.syspath_prepend(str(tmp_path))
    return NS(folder=folder, home=home, do=fi)


def test_a_folder_is_read_without_running_it(intake):
    fi = intake.do
    result = fi.scan(f'"{intake.folder}"')
    assert {c["name"]: c["status"] for c in result["candidates"]} == {
        "lunar_phase_almanac": "new", "ocean_tide_oracle": "new", "zebra_purge": "review", "alien_signal": "blocked", "knots": "review"}
    said = fi.describe_scan(result)
    assert "License: MIT (LICENSE)" in said and "zebra_purge (deletes files)" in said and "alien_signal (package_nobody_has)" in said
    (intake.folder / "LICENSE").write_text("GNU General Public License")
    (intake.folder / "w.py").write_text('TOOL = {"name": "weather_reports", "description": "x"}')
    said = fi.describe_scan(fi.scan(str(intake.folder)))
    assert "Already in AURON (1): weather_reports" in said and "Check the license" in said
    assert "can't find the folder" in fi.describe_scan(fi.scan("/no/such/place"))
    assert "inside AURON itself" in fi.scan(str(fi.APP_DIR / "core"))["message"]


def test_added_features_really_work(intake):
    import importlib
    fi = intake.do
    assert "folder to scan first" in fi.describe_add(fi.add())
    fi.scan(str(intake.folder))
    assert "missing its registry" in fi.add()["message"]
    (intake.home / "__init__.py").write_text("")
    assert "Added 2 features as tools: lunar_phase_almanac, ocean_tide_oracle." in fi.describe_add(fi.add())
    said = fi.describe_add(fi.add(["zebra_purge", "Ocean_Tide_Oracle "]))
    assert "No new features" in said and "zebra_purge (deletes files)" in said and "already added" in said
    assert fi.add(["knots"], include_review=True)["added"] == ["knots"]

    def tool(name):
        return importlib.import_module(f"taken_features.{name}").TOOL
    assert tool("lunar_phase_almanac")["handler"]({"day": "Monday"}) == "full Monday"
    assert tool("ocean_tide_oracle")["handler"]({"place": "Goa"}) == "high at Goa"
    knots = tool("knots")["handler"]
    assert knots({"function": "bowline", "arguments": json.dumps({"size": 4})}) == "8" and knots({"size": 2}) == "4"
    assert knots({"function": "x"}) == "Unknown function. Choose one of: bowline"


def test_auron_knows_its_own_tools_and_the_copied_folder(intake, monkeypatch, tmp_path):
    monkeypatch.undo()
    assert "open_app" in feature_ingest._auron_tools()
    monkeypatch.setitem(sys.modules, "pyperclip", NS(paste=lambda: f'"{tmp_path}"'))
    assert feature_ingest.find_folder_path("see the folder") == str(tmp_path)
    monkeypatch.setitem(sys.modules, "pyperclip", NS(paste=lambda: "just words"))
    assert feature_ingest.find_folder_path("see the folder") == ""
