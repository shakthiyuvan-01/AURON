"""What the user switched off in Settings > Permissions stays off, whichever way AURON tries it."""
import asyncio
import sys
import threading
from types import SimpleNamespace as NS

import pytest

from core import permissions as p
from core.tool_registry import ToolRegistry, ToolSpec


@pytest.fixture(autouse=True)
def switches(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "path", lambda: tmp_path / "permissions.json")
    monkeypatch.setattr(p, "_off", None)


def off(*kinds):
    p.switch({kind: False for kind in kinds})


def forbidden(*_a, **_k):
    raise AssertionError("this was used although it is switched off")


# ── The switches ──

def test_everything_is_allowed_until_it_is_switched_off_and_that_is_remembered(monkeypatch):
    assert all(p.allowed(kind.name) for kind in p.KINDS)
    off(p.CAMERA, p.FILES)
    monkeypatch.setattr(p, "_off", None)                # AURON starts again
    assert [k.name for k in p.KINDS if not p.allowed(k.name)] == [p.CAMERA, p.FILES]
    p.switch({p.CAMERA: True})
    assert p.allowed(p.CAMERA) and not p.allowed(p.FILES)
    with pytest.raises(p.SwitchedOff, match="your files is switched off.*Settings > Permissions"):
        p.require(p.FILES)


def test_nothing_is_allowed_while_the_choice_cannot_be_read(monkeypatch):
    def locked(_path):
        raise PermissionError("in use")
    real = p.load_json
    monkeypatch.setattr(p, "load_json", locked)
    assert not p.allowed(p.SCREEN)
    monkeypatch.setattr(p, "load_json", real)
    assert p.allowed(p.SCREEN)


# ── Tools ──

def tool_names():
    from core.assistant.tool_declarations import TOOL_DECLARATIONS
    return {tool["name"] for tool in TOOL_DECLARATIONS}


def test_it_is_known_for_every_tool_what_it_uses():
    assert tool_names() - p.known_tools() == set(), "add the new tool to core/permissions.py"
    assert p.known_tools() - tool_names() == set(), "core/permissions.py lists a tool that is gone"
    assert not p.NEEDS_NOTHING & (p._ALWAYS.keys() | p._SOMETIMES.keys())


def test_the_arguments_a_decision_rests_on_exist():
    from core.assistant.tool_declarations import TOOL_DECLARATIONS
    tools = {t["name"]: t["parameters"].get("properties") or {} for t in TOOL_DECLARATIONS}
    for name, decide in p._SOMETIMES.items():
        asked = []
        decide(lambda arg: asked.append(arg) or "")
        assert set(asked) <= tools[name].keys(), name


@pytest.mark.parametrize("tool, args, uses", [
    ("run_command", {"command": "dir"}, (p.FILES,)),
    ("send_message", {}, (p.MESSAGES,)),
    ("screen_process", {"angle": "Camera"}, (p.CAMERA,)),
    ("screen_process", {}, (p.SCREEN,)),
    ("computer_control", {"action": "screenshot"}, (p.SCREEN,)),
    ("computer_control", {"action": "type"}, ()),
    ("meeting_assistant", {"action": "start"}, (p.SCREEN, p.MICROPHONE)),
    ("meeting_assistant", {"action": "stop"}, ()),
    ("browser_control", {"url": "FILE:///C:/secret.txt"}, (p.FILES,)),
    ("browser_control", {"url": "https://example.com"}, ()),
    ("food_nutrition", {}, (p.CAMERA,)),
    ("food_nutrition", {"path": "lunch.jpg"}, (p.FILES,)),
    ("weather_report", {}, ()),
])
def test_what_a_call_uses(tool, args, uses):
    assert p.needed(tool, args) == uses


def test_a_tool_is_refused_before_the_user_is_asked_and_works_again_when_switched_on():
    asked, ran = [], []
    registry = ToolRegistry(approve=lambda *a: asked.append(a) or True, log=lambda _: None)
    registry.register(ToolSpec("file_controller", "", {"type": "OBJECT", "properties": {}},
                               lambda args: ran.append(args) or "done"))
    off(p.FILES)
    result = registry.call("file_controller", {})
    assert result.status == "refused" and "Settings > Permissions" in result.text
    assert not asked and not ran
    p.switch({p.FILES: True})
    assert registry.call("file_controller", {}).status == "ok"


# ── Where the picture is taken, the sound recorded and the mail read ──

def test_no_picture_of_the_screen_is_taken(monkeypatch):
    from actions import screen_processor
    from core import screen_windows, screenview, window_context
    monkeypatch.setattr(screen_windows, "_grabber", forbidden)
    monkeypatch.setattr(screenview, "all_windows", forbidden)
    monkeypatch.setattr(window_context, "foreground_window", forbidden)
    off(p.SCREEN)
    for take in (screen_windows.capture, screen_processor._capture_screen):
        with pytest.raises(p.SwitchedOff):
            take()
    assert "switched off" in screenview.look().reason
    assert window_context.describe_foreground() == ""
    assert window_context.capture_foreground_jpeg() is None


def test_the_camera_is_not_opened(monkeypatch):
    from actions import camera_vision, screen_processor
    monkeypatch.setattr(screen_processor, "_CV2", True)
    monkeypatch.setattr(screen_processor, "cv2", NS(VideoCapture=forbidden, CAP_ANY=0, CAP_DSHOW=0,
                                                   CAP_AVFOUNDATION=0), raising=False)
    off(p.CAMERA)
    with pytest.raises(p.SwitchedOff):
        screen_processor._frame_from(0)
    for answer in (camera_vision.look("what is this"), camera_vision._Watcher().start(lambda _t: None)):
        assert "the camera is switched off" in answer


def test_watching_through_the_camera_ends_when_it_is_switched_off(monkeypatch):
    import numpy as np
    from actions import camera_vision, screen_processor
    monkeypatch.setattr(screen_processor, "cv2", NS(), raising=False)
    reads, said, released = [], [], threading.Event()
    off(p.CAMERA)
    cap = NS(read=lambda: reads.append(1) or (True, np.zeros((4, 4, 3), np.uint8)), release=released.set)
    camera_vision._Watcher()._run(cap, said.append)
    assert len(reads) == 10 and released.is_set() and "switched off" in said[0]      # 10: the warm-up


def test_the_microphone_is_not_opened(monkeypatch):
    from core import audio_devices
    monkeypatch.setattr(audio_devices, "sd", NS(InputStream=forbidden))
    off(p.MICROPHONE)
    with pytest.raises(p.SwitchedOff):
        audio_devices.MicStream(lambda *a: None).start()


def test_listening_waits_until_the_microphone_is_allowed(monkeypatch):
    from core import local_hearing, push_to_talk
    from core.assistant import listening
    monkeypatch.setattr(push_to_talk, "on_change", lambda _f: None)
    lines = []

    class Reached(BaseException):
        pass

    def models():
        raise Reached

    host = NS(ui=NS(write_log=lines.append, muted=False), _closing=False, _gemini_mic_models=models)
    off(p.MICROPHONE)
    naps = []

    async def nap(_s):
        naps.append(1)
        if len(naps) == 3:
            p.switch({p.MICROPHONE: True})
    monkeypatch.setattr(listening.asyncio, "sleep", nap)
    monkeypatch.setattr(local_hearing, "only_here", lambda: False)
    with pytest.raises(Reached):
        asyncio.run(listening.Listening._run_microphone(host))
    assert len(naps) == 3 and len(lines) == 2
    assert "the microphone is switched off" in lines[0] and "on again" in lines[1]


def test_a_meeting_stops_recording_the_call(monkeypatch):
    from actions.meeting_assistant import MeetingAssistant
    off(p.MICROPHONE)
    monkeypatch.setitem(sys.modules, "sounddevice", NS(InputStream=forbidden))
    told = []
    meeting = MeetingAssistant(on_update=told.append)
    meeting._listen(threading.Event(), {"device": 1, "channels": 1, "samplerate": 16000})
    assert "the microphone is switched off" in told[0]["summary"]


def test_mail_calls_and_chats_are_left_alone(monkeypatch):
    from core import call_intents, chat_takeover, composio_integration, mouse_control
    off(p.MESSAGES)
    with pytest.raises(p.SwitchedOff):
        composio_integration._execute(NS(), "GMAIL_FETCH_EMAILS", {})
    assert "your messages is switched off" in call_intents.handle({"action": "call", "app": "whatsapp", "who": "Asha"})
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: True)
    assert "your messages is switched off" in chat_takeover.problem()


def test_a_film_on_this_computer_is_a_file(tmp_path):
    from actions import video_player
    film = tmp_path / "film.mp4"
    film.write_bytes(b"x")
    assert video_player._as_local_file(str(film)) == film
    off(p.FILES)
    assert video_player._as_local_file("https://example.com/film.mp4") is None
    with pytest.raises(p.SwitchedOff):
        video_player._as_local_file(str(film))


def test_the_file_tool_does_not_touch_the_switches(private_files, monkeypatch):
    from pathlib import Path
    from actions import file_controller
    monkeypatch.setattr(p, "path", lambda: Path.home() / "AURON" / "permissions.json")
    for name in ("permissions.json", "permissions.json.bak"):
        with pytest.raises(file_controller.FileError, match="Only you"):
            file_controller.resolve(str(Path.home() / "AURON" / name))
    assert file_controller.resolve(str(Path.home() / "AURON" / "notes.txt"))


def test_hand_control_ends_when_the_camera_is_switched_off(monkeypatch):
    import numpy as np
    import cv2
    from actions import hand_gesture_control
    from core.studio_gesture import StudioGestureService
    opened, released = [], []

    def read():
        off(p.CAMERA)
        return True, np.zeros((8, 8, 3), np.uint8)
    camera = NS(isOpened=lambda: True, set=lambda *a: None, read=read, release=lambda: released.append(1))
    monkeypatch.setattr(cv2, "VideoCapture", lambda *a: opened.append(1) or camera)
    monkeypatch.setattr(hand_gesture_control, "HandTracker",
                        lambda **k: NS(process=lambda frame: [], close=lambda: None))
    for _ in range(2):                          # the second time it isn't even opened
        service = StudioGestureService(lambda _p: None, lambda _t: None)
        service.start()
        service._thread.join(5)
        assert not service.is_running and "the camera is switched off" in service.error
    assert opened == [1] and released == [1]


def test_a_task_on_screen_needs_the_screen_and_for_some_steps_files(monkeypatch):
    from core import mouse_control, task_agent
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: True)
    looked = []

    def decide(_prompt, _image):
        looked.append(1)
        if len(looked) == 2:
            off(p.SCREEN)
        return '{"action":"find_file","name":"secret.txt"}'
    monkeypatch.setattr(task_agent, "_find_file", forbidden)
    off(p.FILES)
    result = task_agent.TaskAgent("find it", observe=task_agent.Observation, decide=decide, act=NS(), settle=None,
                                  pause=0, watch_esc=False).run()
    assert "your files is switched off" in result.log[0]
    assert result.status == "failed" and "the screen is switched off" in result.message and len(looked) == 2
    assert "the screen is switched off" in task_agent.start("find it")


def test_opening_a_project_by_a_short_command_needs_files(monkeypatch, private_files):
    import assistant_kit
    from core import main
    live = assistant_kit.make(monkeypatch, private_files)
    monkeypatch.setattr(main, "review_project", forbidden)
    off(p.FILES)
    assert "your files is switched off" in asyncio.run(live._dispatch_open_command("open project shop"))
