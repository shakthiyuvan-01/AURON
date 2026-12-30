"""The PC itself: health, warnings, music keys, where it is, keyboard, clipboard, messages and the webcam."""
import sys
import time
from types import SimpleNamespace as NS

import psutil
import pytest

from actions import (camera_vision, computer_control, music_control, pc_health, project_review, send_message,
                     system_monitor)
from core import device_location

GB = 1024 ** 3


# ── health ──

@pytest.fixture()
def pc(monkeypatch):
    def process(name, mb, cpu):
        return NS(info={"name": name, "memory_info": NS(rss=mb * 1024 ** 2)}, memory_info=lambda: NS(rss=mb * 1024 ** 2), cpu_percent=lambda i: cpu)
    pc = NS(ram=50.0, cpu=5.0, temp=None, gpu=None, battery=None)
    gone = NS(info={"name": "gone", "memory_info": NS(rss=1)}, memory_info=lambda: (_ for _ in ()).throw(psutil.NoSuchProcess(1)), cpu_percent=lambda i: 0)
    processes = [process("chrome.exe", 300, 10), process("chrome.exe", 200, 30), process("code.exe", 400, 4), process("System Idle Process", 1, 900), gone]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: processes)
    monkeypatch.setattr(psutil, "cpu_percent", lambda interval=None: pc.cpu)
    monkeypatch.setattr(psutil, "cpu_count", lambda: 4)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: NS(percent=pc.ram, used=8 * GB, total=16 * GB))
    monkeypatch.setattr(psutil, "sensors_battery", lambda: pc.battery, raising=False)
    monkeypatch.setattr(psutil, "disk_usage", lambda p: NS(free=100 * GB, total=400 * GB, percent=75))
    monkeypatch.setattr(psutil, "disk_partitions", lambda all: [NS(opts="rw", fstype="ntfs", mountpoint="C:", device="C:\\"), NS(opts="cdrom", fstype="", mountpoint="D:", device="D:")])
    monkeypatch.setattr(system_monitor, "cpu_temperature", lambda: pc.temp)
    monkeypatch.setattr(system_monitor, "gpu_percent", lambda: pc.gpu)
    return pc


def health(**args):
    return pc_health.system_diagnostics(args)


def test_who_uses_the_memory_and_processor(pc):
    assert health(action="ram", limit="x") == "Memory: 50% used (8.0 of 16.0 GB).\nBiggest users:\n1. chrome x2: 500 MB\n2. code: 400 MB\n3. gone: 0 MB"
    assert "1. chrome: 10.0% CPU, 500 MB" in health(action="cpu", limit=1) and "code" not in health(action="cpu", limit=1)
    assert health(action="storage") == "Drives:\nC: 100 GB free of 400 GB (75% used)"
    assert health() == "PC status: CPU 5%; memory 50% (8.0/16.0 GB); This PC has no battery; it runs on mains power; system drive 100 GB free"


@pytest.mark.parametrize("state, text", [((99.6, True, 0), "fully charged"), ((50, True, 0), "50%, charging"), ((50, False, 5400), "about 1 h 30 min left"), ((50, False, psutil.POWER_TIME_UNKNOWN), "on battery power")])
def test_battery(pc, state, text):
    pc.battery = NS(percent=state[0], power_plugged=state[1], secsleft=state[2])
    assert text in health(action="battery")


def test_brightness(monkeypatch):
    level, scripts = ["40"], []
    monkeypatch.setattr(pc_health.sys, "platform", "win32")

    def run(command, **k):
        scripts.append(command[-1])
        if "WmiSetBrightness" in command[-1] and level[0]:
            level[0] = command[-1].split("Brightness=")[1].rstrip("}")
        return NS(stdout=level[0])
    monkeypatch.setattr(pc_health.subprocess, "run", run)
    assert health(action="brightness") == "Screen brightness is 40%." and health(action="dim", level="150") == "Brightness set to 100%."
    assert "number from 0 to 100" in health(action="brightness", level="low")
    level[0] = ""
    assert "can't read" in health(action="brightness") and "external monitors" in health(action="brightness", level=5)
    monkeypatch.setattr(pc_health.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert "couldn't change" in health(action="brightness", level=5)
    monkeypatch.setattr(pc_health.sys, "platform", "darwin")
    monkeypatch.setattr(pc_health.mac_support, "brightness", lambda: 70)
    monkeypatch.setattr(pc_health.mac_support, "set_brightness", lambda v: v < 50)
    assert "70%" in health(action="brightness") and "set to 5%" in health(action="brightness", level=5) and "built-in" in health(action="brightness", level=80)
    monkeypatch.setattr(pc_health.sys, "platform", "linux")
    assert "Windows and macOS only" in health(action="brightness", level=5)


def test_warnings_are_rare_and_useful(pc):
    monitor = system_monitor.SystemMonitor({"temp": 80})
    assert monitor.check() is None
    pc.cpu = 99
    assert [bool(monitor.check()) for _ in range(6)] == [False, False, True, False, False, False]       # only after three, then quiet
    pc.cpu, pc.ram, pc.temp, pc.gpu = 5, 95, 85, 99
    text = monitor.check()
    assert "Memory is 95 percent full. chrome is using the most." in text and "85 degrees" in text and "graphics card is at 99" in text
    assert monitor.check() is None
    status = system_monitor.get_system_status()
    assert status["cpu_temp_c"] == 85 and status["ram_used_gb"] == 8 and status["process_count"] > 0


def test_temperature_and_graphics_readings(monkeypatch):
    monkeypatch.setattr(psutil, "sensors_temperatures", lambda: {"cpu": [NS(current=61)]}, raising=False)
    assert system_monitor.cpu_temperature() == 61
    monkeypatch.setattr(psutil, "sensors_temperatures", dict, raising=False)
    monkeypatch.setattr(system_monitor.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "wmi", NS(WMI=lambda namespace: NS(MSAcpi_ThermalZoneTemperature=lambda: [NS(CurrentTemperature=3331.5)])))
    assert round(system_monitor.cpu_temperature()) == 60
    monkeypatch.setattr(system_monitor.sys, "platform", "linux")

    def missing(name):
        raise OSError
    monkeypatch.setattr(system_monitor.ctypes, "CDLL", missing)
    monkeypatch.setattr(system_monitor, "_nvml", None)
    assert system_monitor.gpu_percent() is None and system_monitor._nvml is False
    card = NS(nvmlInit_v2=lambda: 0, nvmlDeviceGetHandleByIndex_v2=lambda i, h: 0, nvmlDeviceGetUtilizationRates=lambda h, u: 0)
    monkeypatch.setattr(system_monitor.ctypes, "CDLL", lambda name: card)
    monkeypatch.setattr(system_monitor, "_nvml", None)
    assert system_monitor.gpu_percent() == 0.0


# ── music ──

@pytest.fixture()
def speakers(monkeypatch):
    log = NS(taps=[], started=[], opened=[])
    monkeypatch.setattr(music_control, "tap", lambda key, times=1: log.taps.append((key, times)))
    monkeypatch.setattr(music_control.subprocess, "Popen", lambda command, **k: log.started.append(command))
    monkeypatch.setattr(music_control.webbrowser, "open", log.opened.append)
    monkeypatch.setattr(music_control.threading, "Timer", lambda s, f, args: NS(start=lambda: f(*args)))
    monkeypatch.setattr(music_control, "_first_existing", lambda paths: None)
    return log


def test_media_keys(speakers):
    for action, key in (("pause", ("play_pause", 1)), ("skip", ("next", 1)), ("prev", ("previous", 1)), ("louder", ("volume_up", 6)), ("mute", ("mute", 1))):
        assert music_control.music_control({"action": action}) and speakers.taps[-1] == key
    assert music_control.music_control() == "Resumed playback."


def test_songs_use_spotify_then_youtube(speakers, monkeypatch):
    page = '"videoId":"shortshorts" /shorts/shortshorts "videoId":"abcdefghijk"'.replace("shortshorts", "sssssssssss")
    monkeypatch.setattr(music_control.requests, "get", lambda *a, **k: NS(text=page))
    assert music_control.music_control({"query": "Yellow on Spotify"}, player=NS(write_log=lambda t: None)) == "Playing 'Yellow on Spotify' in your browser."
    assert speakers.opened == ["https://www.youtube.com/watch?v=abcdefghijk"]

    def offline(*a, **k):
        raise music_control.requests.ConnectionError
    monkeypatch.setattr(music_control.requests, "get", offline)
    assert "web player with results" in music_control.play_song("Yellow") and "web player" in music_control.music_control({"action": "open"})
    monkeypatch.setattr(music_control, "spotify_app", lambda: "/apps/spotify")
    monkeypatch.setattr(music_control.sys, "platform", "darwin")
    assert music_control.play_song("Yellow") == "Playing 'Yellow' on Spotify." and speakers.started[-1] == ["open", "spotify:search:Yellow"]
    assert speakers.taps[-1] == ("play_pause", 1) and music_control.open_spotify() == "Opened Spotify."
    monkeypatch.setattr(music_control, "_chrome", lambda: "/chrome")
    music_control.open_in_browser("https://x")
    assert speakers.started[-1] == ["/chrome", "https://x"]


# ── where this PC is ──

@pytest.fixture()
def place(tmp_path, monkeypatch):
    for name in ("_CONFIG", "_CACHE", "_SETTINGS"):
        monkeypatch.setattr(device_location, name, tmp_path / "location" / name)
    monkeypatch.setattr(device_location, "_remembered", None)
    monkeypatch.delenv("HOME_CITY", raising=False)
    monkeypatch.setattr(device_location, "_from_windows", lambda: None)
    return monkeypatch


def test_the_city_someone_set_always_wins(place):
    place.setattr(device_location, "_get_json", lambda *a, **k: 1 / 0)
    assert device_location.get_device_city("Home") == "Home"
    device_location._SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    device_location._SETTINGS.write_text('{"city": " Goa "}')
    assert device_location.get_device_city() == "Goa"
    place.setenv("HOME_CITY", "Pune")
    assert device_location.get_device_location() == {"status": "success", "city": "Pune", "source": "manual_override"}


def test_the_address_is_looked_up_once_and_remembered(place):
    asked = []

    def fetch(url, timeout=3):
        asked.append(url)
        if "ipwho" in url:
            raise OSError
        return {"city": "Delhi", "lat": 1, "lon": 2}
    place.setattr(device_location, "_get_json", fetch)
    assert device_location.get_device_city() == "Delhi" and device_location.get_device_city() == "Delhi" and len(asked) == 2
    place.setattr(device_location, "_remembered", None)
    assert device_location.get_device_location()["source"] == "ip-api.com" and len(asked) == 2                 # from disk
    place.setattr(device_location, "_get_json", lambda *a, **k: 1 / 0)
    assert device_location.get_device_location(force_refresh=True)["city"] == "Delhi"                       # stale beats nothing


def test_windows_location(monkeypatch):
    monkeypatch.setattr(device_location.sys, "platform", "win32")
    monkeypatch.setattr(device_location.subprocess, "run", lambda *a, **k: NS(stdout="18.5,73.8\n"))
    monkeypatch.setattr(device_location, "_get_json", lambda url: {"address": {"town": "Kothrud"}})
    assert device_location._from_windows()["city"] == "Kothrud"
    monkeypatch.setattr(device_location, "_get_json", lambda url: 1 / 0)
    assert device_location._from_windows() is None


# ── keyboard, clipboard, screen ──

@pytest.fixture()
def hands(monkeypatch):
    """A keyboard, mouse and clipboard that only write down what they were told."""
    from PIL import Image
    log = []
    board = NS(text="before")
    keys = NS(hotkey=lambda *k: log.append(("hotkey", *k, board.text) if "v" in k else ("hotkey", *k)), press=lambda k: log.append(("press", k)),
              write=lambda t, interval: log.append(("write", t)), screenshot=lambda: Image.new("RGB", (2000, 1000)), size=lambda: (1000, 500))
    mouse = NS(refusal=lambda: "", move_to=lambda x, y, duration=0: log.append(("move", x, y)) or "Moved.", click=lambda b, c: log.append(("click", b, c)) or f"Clicked {b}.",
               drag_to=lambda x, y, start: log.append(("drag", start, x, y)) or "Dragged.", scroll=lambda d, n: log.append(("scroll", d, n)) or "Scrolled.")
    monkeypatch.setattr(computer_control, "_keys", lambda: keys)
    monkeypatch.setattr(computer_control, "_mouse", lambda: mouse)
    monkeypatch.setattr(computer_control, "_chord", lambda *k: k)
    monkeypatch.setattr(computer_control, "clipboard_text", lambda: board.text)
    monkeypatch.setattr(computer_control, "set_clipboard", lambda t: setattr(board, "text", t))
    # Its own clock, so that a thread left running by another test isn't written down too.
    monkeypatch.setattr(computer_control, "time", NS(sleep=lambda s: log.append(("wait", s)) if s >= 1 else None, strftime=time.strftime))
    return NS(log=log, board=board, mouse=mouse)


def control(action, **args):
    return computer_control.computer_control({"action": action, **args}, player=NS(write_log=lambda t: None))


def test_typing_and_pasting(hands):
    assert control("type", text="hello") == 'Typed "hello".' and hands.log == [("write", "hello")]
    control("smart_type", text="నమస్తే")
    assert hands.log[1:] == [("hotkey", "ctrl", "a"), ("press", "delete"), ("hotkey", "ctrl", "v", "నమస్తే")] and hands.board.text == "before"
    assert control("paste", text="x" * 80) == f'Pasted "{"x" * 57}...".' 
    assert control("copy") == "before" and control("type") == "There's no text to type." and control("clear_field") == "Cleared the field."
    assert control("hotkey", keys="Ctrl + C") == "Pressed ctrl+c." and control("hotkey") == "Which keys?" and control("press") == "Pressed Enter."


def test_mouse_actions(hands):
    control("click", x=5, y=6)
    control("double_click")
    control("right_click")
    control("move", x=1, y=2)
    control("drag", x1=1, y1=2, x2=3, y2=4)
    control("scroll")
    assert hands.log == [("move", 5, 6), ("click", "left", 1), ("click", "left", 2), ("click", "right", 1), ("move", 1, 2), ("drag", (1, 2), 3, 4), ("scroll", "down", 3)]


def test_nothing_is_pressed_while_control_is_off(hands):
    hands.mouse.refusal = lambda: "Computer control is off."
    for action in computer_control.INPUT_ACTIONS:
        assert control(action, text="x", keys="a", description="y") == "Computer control is off."
    assert hands.log == [] and control("wait", seconds=99) == "Waited 30 s." and "don't know the action" in control("dance")


def test_corner_stop_and_errors(hands):
    for name, reply in (("FailSafeException", "Stopped: the mouse"), ("MouseControlOff", "off"), ("ValueError", "That didn't work: off")):
        def fail(*a, _e=type(name, (Exception,), {}), **k):
            raise _e("off")
        hands.mouse.scroll = fail
        assert control("scroll").startswith(reply)


def test_finding_and_clicking_what_is_described(hands, monkeypatch):
    from google import genai

    from actions import web_search
    replies = {"a": RuntimeError("429"), "b": 'Here: {"found": true, "point": [500, 250]}'}

    def client(api_key):
        def generate(**k):
            if isinstance(replies[api_key], Exception):
                raise replies[api_key]
            return NS(text=replies[api_key])
        return NS(models=NS(generate_content=generate))
    monkeypatch.setattr(genai, "Client", client)
    monkeypatch.setattr(web_search, "gemini_key_list", lambda: list(replies))
    monkeypatch.setattr(computer_control.sys, "platform", "win32")
    assert control("screen_find", description="Send") == "500,500"
    monkeypatch.setattr(computer_control.sys, "platform", "darwin")
    assert control("screen_click", description="Send") == 'Clicked "Send" at 250, 250.' and hands.log == [("move", 250, 250), ("click", "left", 1)]
    replies["b"] = '{"found": false}'
    assert control("screen_find", description="Send") == "NOT_FOUND" and "I can't see" in control("screen_click", description="Send")
    replies["b"] = RuntimeError("500")
    assert "screen reader failed" in control("screen_find", description="Send")
    del replies["b"]
    assert "out of quota" in control("screen_find", description="Send")
    replies.clear()
    assert "needs a Gemini key" in control("screen_find", description="Send") and "Describe what" in control("screen_find")


def test_screenshots_and_form_data(hands, monkeypatch, tmp_path):
    from actions import file_controller
    monkeypatch.setattr(file_controller, "folder", lambda key: tmp_path / key)
    assert "Saved a screenshot" in control("screenshot") and len(list((tmp_path / "pictures").glob("*.png"))) == 1
    assert control("random_data", type="email").endswith("@example.com") and len(control("random_data", type="password")) == 14
    assert control("random_data", type="shoe size").startswith("test-shoe_size-")
    monkeypatch.setattr(computer_control, "saved_detail", lambda f: "Pune" if f == "city" else "")
    assert control("user_data", field="city") == "Pune" and "don't have your name" in control("user_data")


def test_switching_windows_on_a_mac(monkeypatch):
    from core import mac_support
    monkeypatch.setattr(computer_control.sys, "platform", "darwin")
    found = ["Notes", ""]
    monkeypatch.setattr(mac_support, "osascript", lambda script: found.pop(0))
    assert computer_control.focus_window("notes") == "Switched to Notes."
    for title, why in (("x", "No open app"), (" ", "Which window")):
        with pytest.raises(computer_control.ControlError, match=why):
            computer_control.focus_window(title)
    monkeypatch.setattr(computer_control.sys, "platform", "linux")
    with pytest.raises(computer_control.ControlError, match="only works on"):
        computer_control.focus_window("x")


# ── messages ──

@pytest.fixture()
def chat(monkeypatch):
    log = []
    monkeypatch.setattr(send_message.webbrowser, "open", lambda url: log.append(("open", url)))
    monkeypatch.setattr(send_message, "launch", lambda name: log.append(("launch", name)))
    monkeypatch.setattr(send_message, "focus_window", lambda title: log.append(("focus", title)))
    monkeypatch.setattr(send_message, "paste_text", lambda text: log.append(("paste", text)))
    monkeypatch.setattr(send_message, "_press", lambda *k, pause=0: log.append(k))
    monkeypatch.setattr(send_message.time, "sleep", lambda s: None)
    monkeypatch.setattr(send_message, "find_app", lambda key: True)
    return log


def send(receiver="Ravi", text="hi", platform="whatsapp"):
    return send_message.send_message({"receiver": receiver, "message_text": text, "platform": platform}, player=NS(write_log=lambda t: None))


def test_sending_through_an_app(chat):
    assert send() == "Sent to Ravi on WhatsApp."
    assert chat == [("launch", "WhatsApp"), ("focus", "WhatsApp"), ("ctrl", "f"), ("ctrl", "a"), ("paste", "Ravi"), ("enter",), ("paste", "hi"), ("enter",)]
    chat.clear()
    send(platform="Discord")
    assert ("down",) in chat
    chat.clear()
    assert send("@ravi", platform="telegram app") == "Sent to @ravi on Telegram." and chat[0] == ("open", "tg://resolve?domain=ravi")


def test_sending_to_a_number(chat, monkeypatch):
    assert send("98765 43210", "a b") == "Sent to 98765 43210 on WhatsApp." and chat[0] == ("open", "whatsapp://send?phone=919876543210&text=a+b")
    monkeypatch.setattr(send_message, "find_app", lambda key: False)
    chat.clear()
    send("+14155550100")
    assert chat[0][1].startswith("https://web.whatsapp.com/send?phone=14155550100") and "isn't installed" in send()


def test_sending_through_websites(chat):
    assert send(platform="insta") == "Sent to Ravi on Instagram." and chat.count(("tab",)) == 4 and "instagram.com" in chat[0][1]
    chat.clear()
    assert send(platform="fb") == "Sent to Ravi on Messenger." and chat[-2:] == [("paste", "hi"), ("enter",)]


def test_nothing_is_sent_when_something_is_missing(chat, monkeypatch):
    assert send("") == "Who should I send it to?" and send(text=" ") == "What should the message say?" and chat == []

    def closed(title):
        raise computer_control.ControlError("no window")
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(send_message, "focus_window", closed)
    monkeypatch.setattr(send_message.time, "monotonic", lambda: next(clock))
    assert send() == "I didn't send it: WhatsApp didn't open." and not any(c[0] == "paste" for c in chat)


# ── the webcam ──

def test_keep_watching_speaks_only_on_change(monkeypatch):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    from actions import screen_processor
    from core import vision
    dark, bright = np.zeros((48, 64, 3), np.uint8), np.full((48, 64, 3), 255, np.uint8)
    frames = [dark] * 12 + [bright] * 2 + [dark] * 2
    released, said, asked = [], [], []

    class Camera:
        def isOpened(self):
            return True

        def read(self):
            return (True, frames.pop(0)) if frames else (False, None)

        def release(self):
            released.append(1)
    monkeypatch.setattr(screen_processor, "_CV2", True)
    monkeypatch.setattr(screen_processor, "cv2", cv2)
    monkeypatch.setattr(cv2, "VideoCapture", lambda *a: Camera())
    monkeypatch.setattr(screen_processor, "_get_camera_index", lambda: 0)
    answers = ["You are at a desk.", "The light came on.", "NO_CHANGE"]
    monkeypatch.setattr(vision, "describe", lambda prompt, b64, mime: (asked.append(prompt), answers.pop(0))[1])
    watcher = camera_vision._Watcher()
    watcher.INTERVAL = watcher.MIN_GAP = 0
    assert "I'm watching" in watcher.start(said.append)
    watcher._thread.join(10)
    assert said == ["You are at a desk.", "The light came on.", "I lost the webcam picture, so I've stopped watching."]
    assert "Earlier you said: \"You are at a desk.\"" in asked[1] and len(asked) == 3 and released == [1] and watcher.latest_jpeg() is None
    assert watcher.stop() == "I wasn't watching the camera."


# ── project reviews ──

def test_a_project_is_reviewed_without_its_secrets(private_files, monkeypatch):
    from google import genai
    private_files()
    root = project_review.Path.home() / "Documents" / "shop"
    (root / "node_modules").mkdir(parents=True)
    (root / "node_modules" / "x.js").write_text("ignored")
    (root / "app.py").write_text('API_KEY = "sk-123"\nprint(1)\n')
    (root / ".env").write_text("SECRET=1")
    (root / "logo.png").write_bytes(b"\0")
    (root / "bad.txt").write_bytes(b"\xff\xfe\xfa")
    (root / "Makefile").write_text("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----")
    monkeypatch.setattr(project_review.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(project_review.os, "startfile", lambda p: None, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    asked = []
    monkeypatch.setattr(genai, "Client", lambda api_key: NS(models=NS(generate_content=lambda model, contents, config: asked.append(contents) or NS(text="Looks fine."))))
    report = project_review.review_project({"project": "Shop"})
    assert "Read 2 text/source files" in report and "skipped 3 files" in report and "Gemini reviewed 1 source batch" in report and report.endswith("Looks fine.")
    assert "sk-123" not in asked[0] and "abc" not in asked[0] and "[REDACTED]" in asked[0] and "ignored" not in asked[0]
    monkeypatch.setattr(genai, "Client", lambda api_key: 1 / 0)
    assert "Gemini review could not run" in project_review.review_project({"project": str(root)})
    (project_review.Path.home() / "Downloads" / "shop").mkdir(parents=True)
    assert "more than one matching project" in project_review.review_project({"project": "shop"})
    assert "Tell me the project" in project_review.review_project()
    assert project_review.review_project({"project": "zzz"})
