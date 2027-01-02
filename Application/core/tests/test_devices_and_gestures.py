"""Microphones and headsets, hand gestures, and the Mac versions of Windows features."""
import plistlib
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import hand_gesture_control as hands  # noqa: E402
from core import audio_devices as audio  # noqa: E402
from core import mac_support as mac  # noqa: E402

# ── Microphones and headsets ─────────────────────────────────────────────────


def device(name, inputs=0, outputs=0, rate=44100):
    return {"name": name, "max_input_channels": inputs, "max_output_channels": outputs, "default_samplerate": rate}


LAPTOP = [device("Microsoft Sound Mapper", 2, 2), device("Laptop Mic", 2), device("Speakers", 0, 2)]
HEADSET = [device("Headset (BT)", 1, 0, 16000), device("Headset (USB)", 1, 0, 48000),
           device("Headphones @bthhfenum", 0, 1), device("Headphones (3.0 BT)", 0, 2)]


@pytest.fixture()
def plugged(monkeypatch):
    devices = list(LAPTOP)
    monkeypatch.setattr(audio.sd, "query_devices", lambda *a: devices)
    return devices


def test_devices_are_listed_without_windows_placeholders(plugged):
    assert [d["name"] for d in audio.list_devices("input")] == ["Laptop Mic"]
    assert [d["index"] for d in audio.list_devices("output")] == [2]
    assert len(audio.list_devices()) == 3


def test_a_saved_device_is_found_by_name_after_its_number_changed(plugged):
    assert audio.resolve_device("laptop", "input") == 1
    plugged.insert(0, device("New Mic", 1))
    assert audio.resolve_device("laptop", "input") == 2
    assert audio.resolve_device(2, "Input") == 2 and audio.resolve_device(99, "input") is None
    assert audio.resolve_device("7", "input") == 7
    for default in (None, "", "default", "Gone Headset", 1.5):
        assert audio.resolve_device(default, "input") is None


def test_the_best_headset_is_picked(plugged):
    assert not audio.headset_connected("input")
    plugged += HEADSET
    assert audio.pick_headset("input")["name"] == "Headset (USB)"
    assert audio.pick_headset("output")["name"] == "Headphones (3.0 BT)"      # never the hands-free profile
    assert not audio._looks_like_headset("Primary Sound Headset")


def test_no_sound_system_means_no_devices(monkeypatch):
    monkeypatch.setattr(audio.sd, "query_devices", lambda: 1 / 0)
    assert audio.list_devices() == [] and audio.pick_headset("input") is None


def test_plugging_a_headset_in_and_out_is_noticed(plugged, monkeypatch):
    changes, headsets = [], []
    monitor = audio.DeviceMonitor(on_change=lambda i, o: changes.append(o), on_headset=lambda *e: headsets.append(e))
    steps = iter([lambda: plugged.extend(HEADSET), lambda: None, lambda: plugged.__delitem__(slice(3, None)), monitor.stop])
    monkeypatch.setattr(audio.time, "sleep", lambda s: next(steps)())
    monitor._run()
    assert len(changes) == 2 and changes[0][-1] == "Headphones (3.0 BT)"
    assert headsets == [("input", True, "Headset (USB)"), ("output", True, "Headphones (3.0 BT)"),
                        ("input", False, None), ("output", False, None)]


def test_a_microphone_windows_cannot_open_uses_its_own_route(monkeypatch):
    """PortAudio refuses twice, so sound comes through Windows Core Audio instead."""
    heard, stopped = [], []

    class Capture:
        def __init__(self, samplerate, channels):
            self.chunks = [b"", b"\x01\x00" * 4]

        def read_chunk(self, timeout_s):
            if self.chunks:
                return self.chunks.pop(0)
            time.sleep(0.001)
            raise OSError("gone")

        def stop(self):
            stopped.append(True)
    monkeypatch.setitem(sys.modules, "core.wasapi_mic", NS(WasapiMicCapture=Capture, WasapiMicError=OSError))
    monkeypatch.setattr(audio.sys, "platform", "win32")
    monkeypatch.setattr(audio.sd, "InputStream", lambda **k: 1 / 0)
    monkeypatch.setattr(audio.sd, "query_devices", lambda *a: device("Bad", 1))
    mic = audio.MicStream(lambda data, frames, *_: heard.append((data, frames)))
    mic.start()
    end = time.monotonic() + 5
    while not heard and time.monotonic() < end:
        time.sleep(0.005)
    assert mic.using_wasapi and heard == [(b"\x01\x00" * 4, 4)] and not mic.only_silence
    mic.stop()
    assert stopped and not mic.using_wasapi


def test_a_microphone_nothing_can_open(monkeypatch):
    monkeypatch.setattr(audio.sys, "platform", "linux")
    monkeypatch.setattr(audio.sd, "InputStream", lambda **k: 1 / 0)
    monkeypatch.setattr(audio.sd, "query_devices", lambda *a: device("Bad", 1))
    with pytest.raises(RuntimeError, match="Mic capture unavailable"):
        audio.MicStream(lambda *a: None).start()


def test_why_a_microphone_went_quiet(monkeypatch):
    stream = NS(active=True, start=lambda: None, stop=lambda: None, close=lambda: None)
    monkeypatch.setattr(audio.sd, "InputStream", lambda **k: stream)
    mic = audio.MicStream(lambda *a: None, device=1)
    mic.start()
    mic._pa_callback(np.zeros(4, np.int16), 4, None, None)
    assert mic.problem() == "" and mic.only_silence
    mic._last_frame -= 10
    assert mic.problem() == "the microphone stopped sending sound"
    stream.active = False
    assert mic.problem() == "the microphone was disconnected"
    mic.stop()


# ── Hand gestures ────────────────────────────────────────────────────────────

FINGERS = {"index": (8, 6), "middle": (12, 10), "ring": (16, 14), "pinky": (20, 18)}


def hand(*up, thumb_to_index=0.4, at=0.0, thumb_drop=0.0):
    """21 hand points with the named fingers raised."""
    points = [NS(x=0.5 + at, y=0.5, z=0.0) for _ in range(21)]
    for finger, (tip, joint) in FINGERS.items():
        points[tip].y = 0.4 if finger in up else 0.6
    points[4].x = 0.4 + at if "thumb" in up else 0.6 + at
    points[3].x = 0.5 + at
    points[8].x = points[4].x + (thumb_to_index if thumb_to_index > 0.1 else thumb_to_index)
    if thumb_to_index < 0.1:
        points[4].y = points[8].y
    points[4].y += thumb_drop
    return NS(landmark=points)


@pytest.mark.parametrize("shape, gesture", [
    (hand("thumb", "index", "middle", "ring", "pinky"), hands.Gesture.PALM),
    (hand("index", "middle"), hands.Gesture.PEACE),
    (hand("thumb"), hands.Gesture.THUMBS_UP),
    (hand(), hands.Gesture.FIST),
    (hand(thumb_drop=0.3), hands.Gesture.THUMBS_DOWN),
    (hand("thumb", thumb_drop=0.3), hands.Gesture.THUMBS_DOWN),
    (hand("index"), hands.Gesture.FIST),
    (hand("index", "middle", "ring"), hands.Gesture.NONE),
    (hand("index", thumb_to_index=0.01), hands.Gesture.PINCH),
    (hand("thumb", "index", "pinky", thumb_to_index=0.06), hands.Gesture.OK),
])
def test_hand_shapes_are_named(shape, gesture):
    assert hands.GestureRecognizer().recognize(shape) is gesture


@pytest.mark.parametrize("move, gesture", [((-0.3, 0), "swipe_left"), ((0.3, 0), "swipe_right"),
                                           ((0, -0.3), "swipe_up"), ((0, 0.3), "swipe_down"), ((0.05, 0), None)])
def test_moving_the_hand_is_a_swipe(move, gesture):
    eye = hands.GestureRecognizer()
    assert eye._detect_swipe((0.5, 0.5)) is None
    seen = eye._detect_swipe((0.5 + move[0], 0.5 + move[1]))
    assert (seen.value if seen else None) == gesture


@pytest.fixture()
def keys(monkeypatch):
    pressed = []
    monkeypatch.setattr(hands.pyautogui, "press", pressed.append)
    monkeypatch.setattr(hands.pyautogui, "click", lambda: pressed.append("click"))
    return pressed


def test_each_gesture_presses_its_key_and_not_twice_in_a_row(keys):
    do = hands.GestureActionExecutor()
    said = {g: do.execute(g) for g in hands.Gesture}
    assert keys == ["playpause", "volumemute", "prevtrack", "nexttrack", "volumeup", "volumedown", "click",
                    "brightnessup", "brightnessup", "brightnessup", "brightnessdown", "brightnessdown", "brightnessdown"]
    assert said[hands.Gesture.PINCH] == "Click" and said[hands.Gesture.PEACE] == "__TOGGLE__"
    assert said[hands.Gesture.NONE] == said[hands.Gesture.OK] == ""
    keys.clear()
    assert do.execute(hands.Gesture.PALM) == do.execute(hands.Gesture.PINCH) == "" and keys == []


def test_a_key_that_fails_is_reported(monkeypatch):
    def fail(key):
        raise RuntimeError("no screen")
    monkeypatch.setattr(hands.pyautogui, "press", fail)
    assert hands.GestureActionExecutor().execute(hands.Gesture.PALM) == "Error: no screen"


@pytest.fixture()
def camera(monkeypatch, keys):
    """A camera that shows each queued hand once, then the preview window is closed with Esc."""
    shown, frames = [], []
    lens = NS(open=True, released=False)
    lens.isOpened = lambda: lens.open
    lens.read = lambda: (bool(frames), np.zeros((120, 160, 3), np.uint8))
    lens.release = lambda: setattr(lens, "released", True)
    tracker = NS(process=lambda frame: frames.pop(0), close=lambda: None)
    monkeypatch.setattr(hands.cv2, "VideoCapture", lambda *a: lens)
    monkeypatch.setattr(hands.cv2, "imshow", lambda title, frame: shown.append(frame.copy()))
    monkeypatch.setattr(hands.cv2, "waitKey", lambda ms: 27 if not frames else -1)
    monkeypatch.setattr(hands.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(hands, "HandTracker", lambda: tracker)
    return NS(frames=frames, shown=shown, lens=lens, keys=keys)


def test_the_camera_loop_acts_on_a_hand_and_closes(camera):
    said = []
    service = hands.HandGestureService(said.append)
    camera.frames += [[], [hand("thumb", "index", "middle", "ring", "pinky")]]
    service.start()
    service._thread.join(5)
    assert said == ["Gesture control started", "Play / Pause media", "Gesture control stopped"]
    assert camera.keys == ["playpause"] and camera.lens.released and not service.is_running
    assert not camera.shown[0].any() and camera.shown[1].any()          # the hand is drawn on the preview
    service.stop()


def test_a_peace_sign_pauses(camera):
    said = []
    service = hands.HandGestureService(lambda text: (said.append(text), "paused" in text and setattr(service, "_running", False)))
    camera.frames.append([hand("index", "middle")])
    service._running = True
    service._loop()
    assert said[1] == "Gesture control paused" and service.is_paused and camera.keys == []
    service.resume()
    assert not service.is_paused
    service.pause()
    assert service.is_paused


def test_no_camera_or_no_hand_model(camera, monkeypatch):
    said = []
    monkeypatch.setattr(hands, "HandTracker", lambda: 1 / 0)
    service = hands.HandGestureService(said.append)
    service._loop()
    camera.lens.open = False
    service._loop()
    assert said == ["Gesture engine unavailable: division by zero", "Camera not available"]


def test_the_hand_tracker_uses_whichever_mediapipe_is_there(monkeypatch):
    closed = []
    found = NS(multi_hand_landmarks=["one"])
    legacy = NS(process=lambda rgb: found, close=lambda: closed.append("legacy"))
    frame = np.zeros((4, 4, 3), np.uint8)
    monkeypatch.setattr(hands, "mp", NS(solutions=NS(hands=NS(Hands=lambda **k: legacy))))
    tracker = hands.HandTracker()
    assert tracker.process(frame) == ["one"]
    found.multi_hand_landmarks = None
    assert tracker.process(frame) == []
    tracker.close()

    def tasks(self):
        self._Image, self._ImageFormat = lambda kind, data: data, NS(SRGB=1)
        self._task_landmarker = NS(detect=lambda image: NS(hand_landmarks=[["point"]]), close=lambda: closed.append("tasks"))
    monkeypatch.setattr(hands, "mp", NS())
    monkeypatch.setattr(hands.HandTracker, "_init_tasks", tasks)
    tracker = hands.HandTracker()
    assert tracker.process(frame)[0].landmark == ["point"]
    tracker.close()
    assert closed == ["legacy", "tasks"]


# ── On a Mac ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def on_mac(tmp_path, monkeypatch):
    """AURON believes it runs on a Mac; every command is recorded instead of run."""
    ran, answers = [], {}

    def run(args, **_):
        ran.append(args)
        text = " ".join(map(str, args))
        for part, answer in answers.items():
            if part in text:
                if isinstance(answer, Exception):
                    raise answer
                return NS(returncode=0 if answer is not None else 1, stdout=answer or "", stderr="denied")
        return NS(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(mac, "IS_MAC", True)
    monkeypatch.setattr(mac.subprocess, "run", run)
    monkeypatch.setattr(mac.subprocess, "Popen", lambda args, **k: ran.append(args))
    monkeypatch.setattr(mac.Path, "home", classmethod(lambda cls: tmp_path))
    return NS(ran=ran, answers=answers, home=tmp_path)


def test_mac_dialogs_and_failed_scripts(on_mac):
    assert mac.notify("Hi", 'say "x"') and '\\"x\\"' in on_mac.ran[0][2]
    on_mac.answers["display alert"] = None
    assert not mac.message_box("Broken")
    on_mac.answers["lock"] = on_mac.answers["keystroke"] = OSError("no osascript")
    assert not mac.lock_screen()
    mac.startfile("a.txt", "edit")
    assert on_mac.ran[-1] == ["open", "-t", "a.txt"]


def test_mac_media_keys_go_to_the_running_player(on_mac):
    on_mac.answers['application "Spotify" is running'] = "true"
    assert mac.media_key("next", 2)
    assert [r[2] for r in on_mac.ran[-2:]] == ['tell application "Spotify" to next track'] * 2
    on_mac.answers.clear()
    assert mac.media_key("play_pause") and on_mac.ran[-1][2] == 'tell application "Music" to playpause'
    assert mac.media_key("mute") and not mac.media_key("dance")


def test_mac_front_window_wallpaper_and_tabs(on_mac):
    on_mac.answers["front window"] = "Safari\nAURON - GitHub\n"
    assert mac.frontmost_window() == ("Safari", "AURON - GitHub")
    on_mac.answers["front window"] = None
    assert mac.frontmost_window() == ("", "")
    assert mac.set_wallpaper("sky.jpg") and "sky.jpg" in on_mac.ran[-1][2]
    on_mac.answers['application "Safari"'] = "https://a.com\nfavorites://\nhttp://b.com"
    assert mac.safari_tabs() == ["https://a.com", "http://b.com"]


def test_a_mac_reminder_is_scheduled_and_listed(on_mac):
    when = datetime(2027, 1, 2, 9, 30)
    ok, label = mac.schedule_reminder(when, "Tea's ready")
    plist = on_mac.home / "Library" / "LaunchAgents" / f"{label}.plist"
    job = plistlib.loads(plist.read_bytes())
    assert ok and job["StartCalendarInterval"] == {"Month": 1, "Day": 2, "Hour": 9, "Minute": 30}
    assert mac.reminder_times(when) == ["09:30"] and mac.reminder_times(datetime(2027, 1, 3)) == []
    on_mac.answers["launchctl load"] = None
    assert mac.schedule_reminder(when, "x") == (False, "denied") and not plist.exists()


def test_mac_apps_are_found_and_opened(on_mac, monkeypatch):
    apps = on_mac.home / "Applications"
    cli = apps / "Visual Studio Code.app" / "Contents" / "Resources" / "app" / "bin" / "code"
    cli.parent.mkdir(parents=True)
    cli.write_text("")
    (apps / "Tools" / "Paint.app" / "Helper.app").mkdir(parents=True)
    monkeypatch.setattr(mac, "_APP_FOLDERS", ())
    assert {n for n, _ in mac.installed_apps()} - {"Finder"} == {"Visual Studio Code", "Paint"}
    assert mac.find_app_path("paint").endswith("Paint.app") and mac.vscode_cli() == str(cli)
    assert mac.open_with("-a", "Paint")
    on_mac.answers["-a Ghost"] = None
    on_mac.answers["-a Slow"] = OSError()
    assert not mac.open_with("-a", "Ghost") and not mac.open_with("-a", "Slow")
    (apps / "Spotify.app").mkdir()
    assert mac.spotify_installed()


def test_mac_running_apps_can_be_listed_and_quit(on_mac, monkeypatch):
    def app(name, kind=0, url="/Applications/X.app"):
        return NS(bundleURL=lambda: url and NS(path=lambda: url), activationPolicy=lambda: kind, terminate=lambda: True,
                  localizedName=lambda: name, bundleIdentifier=lambda: "com.x", processIdentifier=lambda: 7)
    running = {7: app("Notes"), 8: app("Tool", url=None)}
    monkeypatch.setitem(sys.modules, "AppKit", NS(
        NSWorkspace=NS(sharedWorkspace=lambda: NS(runningApplications=lambda: [app("Notes"), app("Daemon", 1)])),
        NSRunningApplication=NS(runningApplicationWithProcessIdentifier_=running.get)))
    assert [a["title"] for a in mac.open_apps()] == ["Notes"]
    assert mac.quit_app(7) is True and mac.quit_app(8) is None and mac.quit_app(9) is None


def test_mac_windows_are_tiled(on_mac, monkeypatch):
    area = NS(origin=NS(x=0, y=80), size=NS(width=1000, height=700))
    screen = NS(frame=lambda: NS(size=NS(height=800)), visibleFrame=lambda: area)
    screens = [screen]
    monkeypatch.setitem(sys.modules, "AppKit", NS(NSScreen=NS(screens=lambda: screens)))
    assert mac.tile_front_window("right")
    assert "set position to {500, 20}" in on_mac.ran[-1][2] and "set size to {500, 700}" in on_mac.ran[-1][2]
    screens.clear()
    assert not mac.tile_front_window("left")


def test_mac_default_browser_and_graphics_load(on_mac):
    assert mac.default_browser_id() == ""
    path = on_mac.home / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    path.parent.mkdir(parents=True)
    path.write_bytes(plistlib.dumps({"LSHandlers": [{"LSHandlerURLScheme": "https", "LSHandlerRoleAll": "Com.Google.Chrome"}]}))
    assert mac.default_browser_id() == "com.google.chrome"
    on_mac.answers["ioreg"] = '"Device Utilization %"=12 "Device Utilization %"=40'
    assert mac.gpu_percent() == 40.0
    on_mac.answers["ioreg"] = ""
    assert mac.gpu_percent() is None


def test_mac_brightness_and_keys(on_mac, monkeypatch):
    level = [0.5]

    def read(display, value):
        value._obj.value = level[0]
        return 0

    def write(display, value):
        level[0] = value
        return 0
    monkeypatch.setattr(mac, "_displays", lambda: [1])
    monkeypatch.setattr(mac, "_display_services", lambda: NS(DisplayServicesGetBrightness=read, DisplayServicesSetBrightness=write))
    assert mac.brightness() == 50 and mac.set_brightness(130) and mac.brightness() == 100
    monkeypatch.setattr(mac, "_displays", lambda: [])
    assert mac.brightness() is None and not mac.set_brightness(10)
    monkeypatch.setattr(mac, "_coregraphics", lambda: NS(CGEventSourceKeyState=lambda source, code: code == 62))
    held = mac.key_state_reader()
    assert held(0x11) and not held(0x20) and not held(0x99)


def test_mac_put_back_from_the_trash(on_mac, monkeypatch):
    note = on_mac.home / "notes.txt"

    def finder(script, timeout=0):
        note.write_text("back")
        return ""
    monkeypatch.setattr(mac, "osascript", finder)
    assert mac.put_back(note) and not mac.put_back(note)          # never over a file that is there


def test_how_a_packaged_mac_app_starts_again(on_mac, monkeypatch):
    monkeypatch.setattr(mac.sys, "frozen", True, raising=False)
    monkeypatch.setattr(mac.sys, "executable", "/Applications/AURON.app/Contents/MacOS/AURON")
    assert mac._launch_command()[:2] == ["/usr/bin/open", "-a"] and mac._launch_command()[2].endswith("AURON.app")
