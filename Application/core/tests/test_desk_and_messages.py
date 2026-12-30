"""Saved workspaces, phone calls, Telegram, Slack and Discord, folders, wallpapers, 3D scenes and the capture button."""
import asyncio
import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.append(str(Path(__file__).resolve().parents[1]))

from actions import (design_3d, discord_control, folder_analyzer, nasa_wallpaper, screen_overlay,  # noqa: E402
                     slack_control, telegram_control)
from core import call_intents, workspace_snapshots  # noqa: E402

# ── Saved workspaces ─────────────────────────────────────────────────────────


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    import psutil
    ws = workspace_snapshots
    monkeypatch.setattr(ws.mac_support, "IS_MAC", False)
    monkeypatch.setattr(ws, "get_user_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(ws, "_pids_with_windows", lambda: {1, 2, 3, 4})
    for name in ("LOCALAPPDATA", "APPDATA", "PROGRAMFILES"):
        monkeypatch.setenv(name, str(tmp_path / name))
    monkeypatch.setenv("PROGRAMFILES(X86)", "")
    monkeypatch.setattr(ws.shutil, "which", lambda name: "code" if name == "code" else None)
    paint = tmp_path / "Paint.exe"
    chrome = tmp_path / "PROGRAMFILES" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    for program in (paint, chrome):
        program.write_text("")
    project = tmp_path / "my project"
    project.mkdir()
    sessions = tmp_path / "LOCALAPPDATA" / "Google" / "Chrome" / "User Data" / "Default" / "Sessions"
    sessions.mkdir(parents=True)
    (sessions / "Tabs_1").write_bytes(b"\x00https://github.com/x\x00junk https://www.google.com/search?q=tea\x01https://github.com/x\x00")
    storage = tmp_path / "APPDATA" / "Code" / "User" / "globalStorage" / "storage.json"
    storage.parent.mkdir(parents=True)
    storage.write_text(json.dumps({"profileAssociations": {"workspaces": {
        project.as_uri(): 1, "file:///gone/away": 1, "vscode-remote://x": 1}}}))
    running = [(1, "Paint.exe", str(paint)), (2, "explorer.exe", "C:\\explorer.exe"), (3, "x.exe", "C:\\Windows\\System32\\x.exe"),
               (9, "hidden.exe", "C:\\hidden.exe"), (4, "paint.exe", str(paint))]

    def processes(fields):
        def no_folder():
            raise psutil.AccessDenied(1)
        return [NS(info={"pid": p, "name": n, "exe": e}, cwd=no_folder) for p, n, e in running]
    monkeypatch.setattr(psutil, "process_iter", processes)
    launched = []
    # its own subprocess: other tests' background threads start programs through the shared one
    monkeypatch.setattr(ws, "subprocess", NS(**{**vars(ws.subprocess), "Popen": lambda args, **k: launched.append(args)}))
    return NS(running=running, launched=launched, paint=paint, chrome=chrome, project=project,
              do=lambda action, name="", **k: ws.workspace_snapshot({"action": action, "name": name, **k}))


def test_a_workspace_is_saved_and_brought_back(desk):
    assert "No saved workspaces yet" in desk.do("list")
    assert desk.do("save", "Coding") == "Saved 'Coding': 1 apps, 1 browser tabs, 1 VS Code folders."
    assert desk.do("list").startswith("Saved workspaces: Coding (")
    desk.running.clear()
    assert desk.do("restore", "cod") == "Restored 'Coding': Chrome (1 tabs), VS Code (my project), Paint."
    assert desk.launched[0] == [str(desk.chrome), "--new-window", "https://github.com/x"]
    assert desk.launched[1:] == [["code", str(desk.project)], [str(desk.paint)]]


def test_what_is_open_already_is_left_alone(desk):
    desk.do("save", "Coding")
    desk.launched.clear()
    desk.do("restore", "Coding")
    assert [str(desk.paint)] not in desk.launched
    assert desk.do("restore") == "Which workspace should I bring back?"
    assert "don't have a workspace called 'x'" in desk.do("restore", "x")
    assert desk.do("delete", "cod") == "No workspace named 'cod'."            # deleting needs the whole name
    assert desk.do("delete", "coding") == "Deleted 'coding'." and "No saved" in desk.do("list")


# ── Phone calls ──────────────────────────────────────────────────────────────

class Phone:
    """The screen during a call: which names can be found on it."""

    def __init__(self, *names, clicks=True):
        self.names, self.clicks, self.did = names, clicks, []

    def find(self, names, timeout, roles=()):
        return next((n for n in names if n in self.names), None)

    def click(self, element):
        self.did.append(("click", element))
        return self.clicks

    def __getattr__(self, name):
        return lambda *a: self.did.append((name, *a))


@pytest.fixture()
def call(monkeypatch):
    from core import mouse_control
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: True)
    monkeypatch.setattr(call_intents.time, "sleep", lambda s: None)

    def place(phone, who="Raju", app="whatsapp", video=False, book=None, **kwargs):
        return call_intents.handle({"who": who, "app": app, "video": video}, log=lambda t: None, steps=phone, book=book or {}, **kwargs)
    return place


def test_whatsapp_calls_by_name(call):
    phone = Phone("Search", "Raju", "Video call", "Call")
    assert call(phone, app="phone", video=True) == "Starting a WhatsApp video call with Raju."       # Phone Link has no video
    assert [d for d in phone.did if d[0] == "click"] == [("click", "Raju"), ("click", "Video call"), ("click", "Call")]
    for names, problem in (((), "WhatsApp did not open"), (("Search",), "not in your WhatsApp chats"),
                           (("Search", "Raju"), "could not find WhatsApp's call button")):
        assert problem in call(Phone(*names))


def test_phone_link_problems_go_to_the_task_agent(call):
    tasks = []
    book = {"Raju": "+91 98"}
    for names in ((), ("Calls",), ("Calls", "Search"), ("Calls", "Search", "Call")):
        call(Phone(*names), app="phone", book=book, start_task=tasks.append)
    assert len(tasks) == 4 and "Type +9198 in the dial pad" in tasks[0]
    assert "not in your phone's contacts" in call(Phone("Calls", "Search"), app="phone")
    assert "could not press Call" in call(Phone("Calls", "Search", "Call", clicks=False), app="phone", book=book)
    broken = Phone()
    broken.find = lambda *a, **k: 1 / 0
    assert "the direct way failed" in call(broken)


def test_calls_from_a_mac_go_to_facetime(call, monkeypatch):
    from core import mac_support
    opened = []
    monkeypatch.setattr(call_intents.sys, "platform", "darwin")
    monkeypatch.setattr(mac_support, "open_with", lambda *a: opened.append(a) or len(opened) == 1)
    assert "FaceTime is ready to call 044 1234 5678" in call(None, "044 1234 5678", "phone")
    assert opened == [("tel:04412345678",)] and "couldn't open FaceTime" in call(None, "044 1234 5678", "phone")
    assert "don't have Raju's number" in call(None, "Raju", "phone")


def test_contacts_come_from_the_profile_and_the_file(tmp_path, monkeypatch):
    from core import user_profile
    monkeypatch.setattr(user_profile, "load_profile", lambda: {"contacts": {"Amma": "044 11", "Raju": "1"}})
    monkeypatch.setattr(call_intents, "CONTACTS_PATH", tmp_path / "contacts.json")
    call_intents.CONTACTS_PATH.write_text('{"Raju": "+91 22", "_note": "x", "Empty": ""}')
    assert call_intents._contacts() == {"Amma": "044 11", "Raju": "+91 22"}
    assert call_intents.resolve("raju anna") == ("Raju", "+9122") and call_intents.resolve("ama") == ("Amma", "04411")


# ── Telegram, Slack and Discord ──────────────────────────────────────────────

CHATS = ((telegram_control, "telegram_send", {"telegram_bot_token": "t", "telegram_chat_id": 5}),
         (slack_control, "slack_send", {"slack_webhook_url": "https://hook"}),
         (discord_control, "discord_send", {"discord_webhook_url": "https://hook"}))


@pytest.fixture()
def chat(tmp_path, monkeypatch):
    for module, _, _ in CHATS:
        monkeypatch.setattr(module, "CONFIG_PATH", tmp_path / "keys.json")
        monkeypatch.setattr(module, "_bot_started", False)
        monkeypatch.setattr(module.threading, "Thread", lambda target, daemon: NS(start=target))
    return lambda **config: (tmp_path / "keys.json").write_text(json.dumps(config))


@pytest.mark.parametrize("module, name, config", CHATS)
def test_sending_a_message(chat, monkeypatch, module, name, config):
    send, sent = getattr(module, name), []
    replies = [NS(status_code=200, text="", json=lambda: {"ok": True}), NS(status_code=500, text="down", json=dict)]

    def post(url, json, timeout):
        sent.append(json)
        return replies.pop(0) if replies else 1 / 0
    monkeypatch.setattr(module.requests, "post", post)
    chat()
    assert "What should I send" in send({}) and "isn't set up yet" in send({"message": "Hi"}) and sent == []
    chat(**config)
    assert send({"text": " Hi " + "x" * 5000}).startswith("Sent to") and "Hi x" in str(sent[0]) and len(str(sent[0])) < 4100
    refused = send({"message": "Hi"})
    assert "down" in refused or "500" in refused
    assert "couldn't reach" in send({"message": "Hi"})


class Stop(BaseException):
    """Ends an endless listening loop."""


def test_telegram_obeys_only_its_owner(chat, monkeypatch):
    def message(number, sender, text):
        return {"update_id": number, "message": {"chat": {"id": sender}, "text": text}}
    batches = [{"result": [message(1, 5, "lights on"), message(2, 666, "delete all"), message(3, 5, " "), message(4, 5, "crash")]}]
    asked, done, replies = [], [], []

    def get(url, params, timeout):
        asked.append(dict(params))
        if not batches:
            raise Stop
        return NS(json=lambda: batches.pop(0))

    def command(text):
        done.append(text)
        if text == "crash":
            raise RuntimeError("x")
    monkeypatch.setattr(telegram_control.requests, "get", get)
    monkeypatch.setattr(telegram_control.requests, "post", lambda url, json, timeout: replies.append(json["chat_id"]))
    chat()
    telegram_control.start_telegram_bot(command)
    assert asked == []
    chat(telegram_bot_token="t", telegram_chat_id="5")
    with pytest.raises(Stop):
        telegram_control.start_telegram_bot(command)
    assert done == ["lights on", "crash"] and replies == ["5", "5"] and asked[1]["offset"] == 5
    telegram_control.start_telegram_bot(command)                               # only one listener
    assert len(asked) == 2


def test_discord_listens_in_its_own_channel(chat, monkeypatch):
    handlers, done, sent = {}, [], []

    class Client:
        user = "auron"

        def __init__(self, intents):
            pass

        def event(self, function):
            handlers[function.__name__] = function

        def run(self, token):
            async def send(text):
                sent.append(text)

            async def deliver():
                await handlers["on_ready"]()
                for author, channel, text in (("yuvan", 7, "open notes"), ("auron", 7, "me"), ("yuvan", 8, "wrong room"), ("yuvan", 7, "")):
                    await handlers["on_message"](NS(author=author, content=text, channel=NS(id=channel, send=send)))
            asyncio.run(deliver())
            raise RuntimeError("signed out")
    monkeypatch.setitem(sys.modules, "discord", NS(Intents=NS(default=lambda: NS()), Client=Client))
    chat(discord_bot_token="t", discord_channel_id=7)
    discord_control.start_discord_bot(done.append)
    assert done == ["open notes"] and len(sent) == 1


def test_slack_ignores_other_bots(chat, monkeypatch):
    done, posted, answered = [], [], []

    class Socket:
        def __init__(self, app_token, web_client):
            self.socket_mode_request_listeners = []

        def send_socket_mode_response(self, response):
            answered.append(response)

        def connect(self):
            for event in ({"type": "message", "text": "play music", "channel": "C"}, {"type": "message", "text": "x", "bot_id": "B"}):
                self.socket_mode_request_listeners[0](self, NS(type="events_api", envelope_id="1", payload={"event": event}))
            raise RuntimeError("closed")
    for name, content in {"slack_sdk": NS(), "slack_sdk.socket_mode": NS(SocketModeClient=Socket),
                          "slack_sdk.socket_mode.request": NS(SocketModeRequest=object),
                          "slack_sdk.socket_mode.response": NS(SocketModeResponse=lambda envelope_id: envelope_id),
                          "slack_sdk.web": NS(WebClient=lambda token: NS(chat_postMessage=lambda **k: posted.append(k)))}.items():
        monkeypatch.setitem(sys.modules, name, content)
    chat(slack_bot_token="b")
    slack_control.start_slack_bot(done.append)
    chat(slack_bot_token="b", slack_app_token="a")
    slack_control.start_slack_bot(done.append)
    assert done == ["play music"] and posted[0]["channel"] == "C" and answered == ["1", "1"]


# ── Folders and wallpapers ───────────────────────────────────────────────────

def test_a_folder_is_explained(tmp_path):
    def explain(path):
        return folder_analyzer.analyze_folder({"path": str(path)})
    folder = tmp_path / "stuff"
    (folder / "Photos").mkdir(parents=True)
    assert "is empty" in explain(folder / "Photos")
    (folder / "a.py").write_text("x" * 2048)
    (folder / "b.xyz").write_text("x")
    said = explain(f'"{folder}"')
    assert "1 folder(s), 2 file(s), 2.0 KB total." in said and "a.py  —  Python script, 2.0 KB" in said and "XYZ file, 1 B" in said
    assert "That's a Python script" in explain(folder / "a.py")
    for i in range(45):
        (folder / f"n{i}").write_text("")
    assert "…and 8 more." in explain(folder)
    assert "couldn't find that path" in explain(tmp_path / "gone") and "give me a folder" in folder_analyzer.analyze_folder()
    assert folder_analyzer._resolve("Desktop") == Path.home() / "Desktop"


def test_the_nasa_picture_becomes_the_wallpaper(tmp_path, monkeypatch):
    import requests
    days, walls, asked = [404, "video", "image"], [], []

    class Page:
        def __init__(self, kind):
            self.kind, self.status_code = kind, kind if isinstance(kind, int) else 200

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError("no")

        def json(self):
            return {"media_type": self.kind, "url": "https://x/m31.gif?x", "title": "Andromeda!", "date": "2026-01-01",
                    "explanation": "A galaxy. It is big. Very."}

        def iter_content(self, size):
            return [b"pic", b"ture"]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def get(url, **k):
        asked.append(k.get("params", {}).get("date"))
        return Page(days.pop(0) if "api.nasa" in url else "file")
    monkeypatch.setattr(nasa_wallpaper.requests, "get", get)
    monkeypatch.setattr(nasa_wallpaper, "_WALLPAPER_DIR", tmp_path)
    monkeypatch.setattr(nasa_wallpaper, "_set_wallpaper", walls.append)
    said = nasa_wallpaper.nasa_wallpaper({"date": "2026-01-03"}, player=NS(write_log=lambda t: None))
    assert said.endswith('"Andromeda!". A galaxy. It is big.') and asked[:3] == ["2026-01-03", "2026-01-02", "2026-01-01"]
    assert walls[0].read_bytes() == b"picture" and walls[0].name == "apod_2026-01-01_Andromeda.jpg"
    days.append("image")
    assert 'is "Andromeda!"' in nasa_wallpaper.nasa_wallpaper({"action": "info"}) and len(walls) == 1
    days.append(429)
    assert "rate limit" in nasa_wallpaper.nasa_wallpaper()
    days += ["video"] * 7
    assert "No still APOD image" in nasa_wallpaper.nasa_wallpaper()
    assert "YYYY-MM-DD" in nasa_wallpaper.nasa_wallpaper({"date": "yesterday"})


# ── 3D Studio by voice, and the capture button ───────────────────────────────

@pytest.fixture()
def studio(tmp_path, monkeypatch):
    from core import studio_scenes
    ran, results = [], {}
    window = NS(open=lambda: ran.append("open"), close_studio=lambda: ran.append("close"),
                set_gesture_mode=lambda on: f"gesture {on}",
                run=lambda command: (ran.append(command), {"message": "Done.", **results.get(command["op"], {})})[1])
    monkeypatch.setattr(design_3d, "_studio", lambda: window)
    monkeypatch.setattr(design_3d, "OUT_DIR", tmp_path / "out")
    for name, value in list(vars(studio_scenes).items()):
        if isinstance(value, Path):
            monkeypatch.setattr(studio_scenes, name, tmp_path / name)
    return NS(ran=ran, results=results, do=lambda action, **p: design_3d.design_3d({"action": action, **p}))


def test_design_words_become_scene_commands(studio):
    assert "Opened AURON 3D Studio" in studio.do("") and "Closed" in studio.do("close")
    for spoken, command in ((("move", {"direction": "up", "amount": 2}), {"op": "transform", "move": "up", "amount": 2}),
                            (("rotate", {"degrees": 45}), {"op": "transform", "rotate": 45}),
                            (("scale", {"factor": 2, "target": ""}), {"op": "transform", "scale": 2}),
                            (("remove", {"target": "cube1"}), {"op": "delete", "target": "cube1"}),
                            (("color", {"color": "red"}), {"op": "material", "color": "red"})):
        assert studio.do(spoken[0], **spoken[1]) == "Done." and studio.ran[-1] == command
    assert studio.do("gesture", on="off") == "gesture False" and studio.do("gesture") == "gesture True"


def test_scenes_and_models_are_saved_and_loaded(studio, tmp_path):
    studio.results["save"] = {"data": '{"objects": [1]}'}
    assert "Saved the scene" in studio.do("save", name="robot") and studio.do("load", name="robot") == "Done."
    assert studio.ran[-1] == {"op": "load", "data": '{"objects": [1]}'}
    assert "can't find a saved scene called ghost" in studio.do("load", name="ghost")
    assert studio.do("export") == "The export did not finish."
    studio.results["export"] = {"export": {"format": "glb", "data": base64.b64encode(b"3d").decode()}}
    studio.do("export", name="my: robot")
    assert (tmp_path / "out" / "my robot.glb").read_bytes() == b"3d"
    studio.results["export"] = {"export": {"format": "obj", "data": "v 1"}}
    studio.do("export", name="robot", format="obj")
    assert (tmp_path / "out" / "robot.obj").read_text() == "v 1"


def test_importing_a_model_brings_its_files(studio, tmp_path):
    (tmp_path / "a.bin").write_bytes(b"mesh")
    model = tmp_path / "chair.gltf"
    model.write_text('{"buffers": [{"uri": "a.bin"}, {"uri": "data:x"}], "images": [{"uri": "gone.png"}]}')
    assert studio.do("import", path=f'"{model}"') == "Done." and set(studio.ran[-1]["files"]) == {"chair.gltf", "a.bin"}
    (tmp_path / "x.txt").write_text("")
    assert "I can import .glb" in studio.do("import", path=str(tmp_path / "x.txt"))
    assert "there is no file" in studio.do("import", path="gone.glb")


def test_the_capture_button_sends_a_small_picture(qapp, monkeypatch):
    import io

    from PIL import Image
    shots = []
    button = screen_overlay.FloatingCaptureButton

    class Screen:
        monitors = [None, {}]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def grab(self, monitor):
            return NS(rgb=bytes(1000 * 800 * 3), size=(1000, 800))
    monkeypatch.setattr(screen_overlay.mss, "mss", Screen)
    button.show_snap_button(lambda data, mime: shots.append((data, mime)))
    shown = button.instance()
    assert shown.isVisible() and not shown.grab().isNull()
    shown.mousePressEvent(None)
    data, mime = shots[0]
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (450, 360)
    monkeypatch.setattr(screen_overlay.mss, "mss", lambda: 1 / 0)
    shown.mousePressEvent(None)
    assert len(shots) == 1
    assert screen_overlay._compress(b"not a picture") == (b"not a picture", "image/png")
    button.hide_snap_button()
    assert button.instance() is None and not shown.isVisible()
    shown.deleteLater()
