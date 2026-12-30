"""AURON's other windows: the lock screen, the video player, the globe and the 3D studio.

The camera, the face models, the media backend and the web pages are stand-ins.
"""
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import face_lock as fl  # noqa: E402


# ── Lock screen ──────────────────────────────────────────────────────────────

OWNER = np.array([1.0, 0.0, 0.0], np.float32)
STRANGER = np.array([0.0, 1.0, 0.0], np.float32)


@pytest.fixture()
def lock(qapp, monkeypatch, wait_for):
    """``lock.open(mode)`` shows the lock screen; ``lock.sees`` is what the camera finds in each frame:
    a face, None for nobody, or "two" for a crowd. The last one repeats."""
    from core import face_lock_ui as ui
    me = NS(ui=ui, sees=[OWNER], width=100, camera=True, unlocked=[], messages=[], screens=[])

    class Engine:
        def __init__(self, models):
            pass

        def detect(self, frame):
            now = me.sees.pop(0) if len(me.sees) > 1 else me.sees[0]
            if now is None:
                return None, 0
            return (0, 0, me.width, 100, now if not isinstance(now, str) else OWNER), 2 if isinstance(now, str) else 1

        def embed(self, frame, face):
            return face[4]

        def similarity(self, feature, enrolled):
            return fl.similarity(feature, enrolled)

    class Camera:
        def __init__(self, *a):
            pass

        def isOpened(self):
            return me.camera

        def read(self):
            return me.camera != "frozen", np.zeros((120, 160, 3), np.uint8)

        def release(self):
            pass
    import cv2
    monkeypatch.setattr(cv2, "VideoCapture", Camera)
    monkeypatch.setattr(fl, "FaceEngine", Engine)
    monkeypatch.setattr(fl, "ensure_models", lambda progress=None: {})
    monkeypatch.setattr(fl, "camera_source", lambda: (0, 0))
    monkeypatch.setattr(ui, "_ENROLL_INTERVAL", 0)
    fl.set_password("open sesame")

    def open_lock(mode="face"):
        screen = ui.FaceLockOverlay(mode=mode)
        screen.unlocked.connect(me.unlocked.append)
        screen.resize(500, 600)
        screen.start()
        me.screens.append(screen)
        return screen

    def enter(screen, password):
        screen._pw.setText(password)
        screen._submit_password()
    me.open, me.enter = open_lock, enter
    yield me
    for screen in me.screens:
        screen._stop_worker()
        screen._circle._timer.stop()
        screen.close()
        screen.deleteLater()


def test_the_password_unlocks(lock, wait_for):
    screen = lock.open("password")
    lock.enter(screen, "wrong")
    assert screen._status.text() == "Wrong password" and screen._pw.text() == ""
    lock.enter(screen, "open sesame")
    wait_for(lambda: lock.unlocked)
    assert lock.unlocked == ["password"] and screen._worker is None


def test_five_wrong_passwords_mean_a_wait(lock):
    screen = lock.open("password")
    for _ in range(5):
        lock.enter(screen, "wrong")
    assert "Too many attempts" in screen._status.text() and not screen._pw.isEnabled()
    lock.enter(screen, "open sesame")
    assert not screen._finished                                 # even the right one waits
    screen._end_lockout()
    screen._locked_until = 0
    lock.enter(screen, "open sesame")
    assert screen._finished


def test_the_first_time_records_a_face_after_the_password(lock, wait_for):
    screen = lock.open()
    assert "then look at the camera" in screen._status.text() and screen._worker is None
    lock.enter(screen, "open sesame")
    wait_for(lambda: lock.unlocked)
    assert lock.unlocked == ["enrolled"] and "Face recorded" in screen._status.text()
    assert np.allclose(fl.load_enrollment()[0], OWNER)


def test_only_the_owner_s_face_unlocks(lock, wait_for):
    fl.save_enrollment([OWNER] * 3)
    lock.sees[:] = [STRANGER]
    screen = lock.open()
    wait_for(lambda: screen._status.text() == "Face not recognised")
    lock.sees[:] = ["two"]
    wait_for(lambda: "Only one face" in screen._status.text())
    lock.sees[:] = [None]
    wait_for(lambda: screen._status.text() == "No face detected")
    assert lock.unlocked == []
    lock.sees[:] = [OWNER]
    wait_for(lambda: lock.unlocked)
    assert lock.unlocked == ["face"] and "Welcome back" in screen._status.text()
    screen.grab()


def test_a_flicker_of_the_right_face_is_not_enough(lock, qapp):
    from core.face_lock_ui import _VERIFY_STREAK
    fl.save_enrollment([OWNER] * 3)
    done, frames = [], [OWNER] * (_VERIFY_STREAK - 1) + [STRANGER] + [OWNER] * (_VERIFY_STREAK - 1) + [None]
    worker = lock.ui._ScanWorker(enroll=False)
    worker.done.connect(done.append)
    lock.sees[:] = frames
    worker.face_seen.connect(lambda seen: None if seen else setattr(worker, "_stop", True))
    worker.run()
    assert done == []


def test_recording_a_face_needs_it_close_and_clear(lock, wait_for):
    said = []
    worker = lock.ui._ScanWorker(enroll=True)
    worker.status.connect(lambda text: (said.append(text), "closer" in text and setattr(lock, "width", 100)))
    lock.width = 5
    lock.sees[:] = [OWNER] + [OWNER, STRANGER, np.array([0, 0, 1.0], np.float32)] * 4 + [OWNER]
    worker.run()
    assert "Move a little closer" in said and any("Couldn't get a clear scan" in text for text in said)
    assert said[-1] == "Face recorded" and fl.is_enrolled()


def test_the_camera_or_models_can_fail(lock, monkeypatch, wait_for):
    failures = []

    def scan(enroll=False):
        worker = lock.ui._ScanWorker(enroll)
        worker.failed.connect(lambda text: (failures.append(text), setattr(worker, "_stop", True)))
        worker.run()
    fl.save_enrollment([OWNER] * 3)
    lock.camera = False
    scan()
    lock.camera = "frozen"
    monkeypatch.setattr(lock.ui.time, "sleep", lambda s: None)
    scan()
    monkeypatch.setattr(fl, "load_enrollment", lambda: None)
    scan()
    monkeypatch.setattr(fl, "ensure_models", lambda progress: 1 / 0)
    scan()
    assert [text.split(".")[0] for text in failures] == [
        "Camera unavailable", "Camera stopped sending frames", "Couldn't read your saved face", "division by zero"]


def test_the_blue_dot_offers_the_password(lock):
    fl.save_enrollment([OWNER] * 3)
    lock.sees[:] = [None]
    screen = lock.open()
    screen._dot.click()
    assert not screen._pw.isHidden()
    screen._dot.click()
    assert screen._pw.isHidden()
    screen._on_failed("Camera unavailable")
    assert screen._status.text() == "Camera unavailable" and lock.unlocked == []


def test_face_models_are_checked_before_use(tmp_path, monkeypatch):
    import hashlib
    import io
    good = hashlib.sha256(b"model").hexdigest()
    monkeypatch.setattr(fl, "MODELS", {"detector": {"file": "d.onnx", "url": "https://x/d", "sha256": good}})
    monkeypatch.setattr(fl, "_models_dir", lambda: tmp_path)
    sent = [b"tampered", b"model"]
    monkeypatch.setattr(fl.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(sent.pop(0)))
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        fl.ensure_models()
    assert list(tmp_path.iterdir()) == []
    said = []
    assert fl.ensure_models(said.append) == {"detector": tmp_path / "d.onnx"} and len(said) == 1
    fl.ensure_models(said.append)
    assert len(said) == 1                                       # downloaded once


def test_the_face_engine_picks_the_biggest_face(monkeypatch):
    faces = [np.array([0, 0, 10, 10]), np.array([0, 0, 50, 50])]
    detector = NS(setInputSize=lambda size: None, detect=lambda frame: (1, faces))
    recognizer = NS(alignCrop=lambda frame, face: face, feature=lambda crop: np.array([[3.0, 4.0]]))
    monkeypatch.setattr(fl, "_CV2", True)
    monkeypatch.setattr(fl, "cv2", NS(FaceDetectorYN=NS(create=lambda *a: detector), FaceRecognizerSF=NS(create=lambda *a: recognizer)))
    engine = fl.FaceEngine({"detector": "d", "recognizer": "r"})
    frame = np.zeros((10, 10, 3))
    face, count = engine.detect(frame)
    assert face[2] == 50 and count == 2
    assert engine.similarity(engine.embed(frame, face), [[3.0, 4.0]]) == pytest.approx(1.0)
    faces.clear()
    assert engine.detect(frame) == (None, 0)
    monkeypatch.setattr(fl, "_CV2", False)
    with pytest.raises(RuntimeError, match="OpenCV 4.8"):
        fl.FaceEngine({})


def test_the_face_lock_command_line(monkeypatch, capsys):
    import getpass
    typed = iter(["one password", "another one", "short", "short", "good password", "good password"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt: next(typed))
    assert fl._cli(["--set-password"]) == 1 and fl._cli(["--set-password"]) == 1 and not fl.password_is_set()
    assert fl._cli(["--set-password"]) == 0 and fl.check_password("good password")
    fl.save_enrollment([OWNER] * 3)
    fl._cli(["--reset-face"])
    fl._cli(["--reset-face"])
    fl._cli(["--where"])
    said = capsys.readouterr().out
    assert "Enrolled face removed" in said and "No face was enrolled" in said and str(fl.data_dir()) in said


# ── Video player ─────────────────────────────────────────────────────────────

@pytest.fixture()
def player(qapp, monkeypatch):
    from core import video_window as vw

    class Media:
        """One media player: remembers what it was told."""

        def __init__(self):
            self.at, self.length, self.playing, self.source, self.moves = 0, 60_000, False, "", []

        def position(self):
            return self.at

        def duration(self):
            return self.length

        def setPosition(self, ms):
            self.at = ms
            self.moves.append(ms)

        def setSource(self, url):
            self.source = url.toString()

        def play(self):
            self.playing = True

        def pause(self):
            self.playing = False
        stop = pause
    window = vw.VideoWindow()
    window._player, window._sound = Media(), Media()
    monkeypatch.setattr(vw.VideoWindow, "_instance", window)
    yield window
    window._sync.stop()
    window.close()
    window.deleteLater()


def test_a_video_with_separate_sound_plays_in_step(player):
    from PyQt6.QtMultimedia import QMediaPlayer
    player.open_sig.emit("https://v/video", "https://v/sound", "Tea", False)
    assert player.windowTitle() == "Tea — AURON Player" and player._player.source == "https://v/video"
    assert player._player.playing and player._sound.playing and player._sync.isActive()
    assert player._audio.isMuted() and not player._sound_audio.isMuted()      # one sound, not two
    player._on_state(QMediaPlayer.PlaybackState.PlayingState)
    player._player.at = 5000
    player._keep_sound_in_step()
    assert player._sound.at == 5000
    player._player.at = 5100
    player._keep_sound_in_step()
    assert player._sound.at == 5000                                          # a small drift is left alone
    player._play_btn.click()
    assert not player._player.playing and not player._sound.playing
    player.pause_sig.emit(False)
    assert player._sound.at == 5100 and player._sound.playing


def test_seeking_stays_inside_the_video(player):
    player.open_sig.emit("a.mp4", "", "", True)
    assert player.windowTitle() == "AURON Player" and not player._sync.isActive()
    for ms, relative, lands in ((10_000, True, 10_000), (999_999, False, 59_500), (-90_000, True, 0)):
        player.seek_sig.emit(ms, relative)
        assert player._player.at == lands
    assert player._sound.moves == []


def test_the_player_shows_time_and_sound(player):
    player._on_duration(3_725_000)
    player._on_position(65_000)
    assert player._time.text() == "1:05 / 1:02:05" and player._seek.value() == 65_000
    player._set_muted(True)
    player._sound_btn.click()
    assert player.state["muted"] is False and player._sound_btn.toolTip() == "Sound off"


def test_closing_the_player_stops_it(player):
    from core.video_window import VideoWindow
    player.open_sig.emit("a.mp4", "", "x", True)
    player.active = True
    assert VideoWindow.is_open() and VideoWindow.instance() is player
    player._close_btn.click()
    assert not VideoWindow.is_open() and not player._player.playing and player.isHidden()


# ── Globe and 3D studio ──────────────────────────────────────────────────────

@pytest.fixture()
def page(qapp, monkeypatch):
    """Replaces the web view: ``page.answers`` maps part of a script to what the page returns."""
    from PyQt6 import QtWebEngineWidgets
    from PyQt6.QtCore import pyqtSignal
    from PyQt6.QtWidgets import QWidget
    me = NS(scripts=[], answers={}, loaded=[])

    def run(script, done=None):
        me.scripts.append(script)
        if done:
            done(next((answer for part, answer in me.answers.items() if part in script), None))

    class View(QWidget):
        loadFinished = pyqtSignal(bool)

        def __init__(self, parent=None):
            super().__init__(parent)

        def settings(self):
            return NS(setAttribute=lambda *a: None)

        def page(self):
            return NS(runJavaScript=run)

        def load(self, url):
            me.loaded.append(Path(url.toLocalFile()))
    monkeypatch.setattr(QtWebEngineWidgets, "QWebEngineView", View)
    return me


def in_background(wait_for, work):
    """Runs ``work`` on another thread, the way a tool does, while Qt keeps going."""
    result = []

    def run():
        try:
            result.append(work())
        except Exception as exc:
            result.append(exc)
    threading.Thread(target=run, daemon=True).start()
    wait_for(lambda: result)
    return result[0]


@pytest.fixture()
def dispose():
    windows = []
    yield windows.append
    for window in windows:
        window.close()
        window.deleteLater()


def test_the_globe_answers_tools_from_another_thread(page, wait_for, monkeypatch, dispose):
    from core import globe_window as gw
    monkeypatch.setattr(gw.GlobeWindow, "_instance", None)
    monkeypatch.setattr(gw, "_qt", None)
    assert not gw.GlobeWindow.is_open()
    globe = in_background(wait_for, gw.GlobeWindow.instance)
    dispose(globe)
    assert page.loaded[0].is_file() and page.loaded[0].parent.name == "globe"
    globe.open()
    wait_for(gw.GlobeWindow.is_open)
    waiting = []
    globe.when_ready(lambda: waiting.append(1))
    assert waiting == []
    globe._loaded(True)
    assert waiting == [1]
    page.answers["globe.flyTo"] = "Chennai"
    assert in_background(wait_for, lambda: globe.call("flyTo", 13.1, "80")) == "Chennai"
    assert page.scripts[-1] == 'window.globe && window.globe.flyTo(...[13.1, "80"])'
    globe.close_globe()
    wait_for(lambda: not gw.GlobeWindow.is_open())


@pytest.fixture()
def studio(page, wait_for, monkeypatch, dispose):
    from core import studio_window as sw
    monkeypatch.setattr(sw.StudioWindow, "_instance", None)
    monkeypatch.setattr(sw, "_dispatcher", None)
    window = in_background(wait_for, sw.StudioWindow.instance)
    dispose(window)
    window.loaded.set()
    return window


def test_the_studio_runs_a_scene_command(studio, page, wait_for):
    from core.studio_window import StudioWindow
    page.answers["Studio.run"] = '{"ok": true, "message": "Added a cube."}'
    said = in_background(wait_for, lambda: studio.run({"op": "add", "type": "cube"}))
    assert said["message"] == "Added a cube." and "cube" in page.scripts[-1]
    page.answers["Studio.run"] = '{"ok": true, "pending": true}'
    page.answers["takeExport"] = '{"name": "cube.stl"}'
    assert in_background(wait_for, lambda: studio.run({"op": "export"}))["export"] == {"name": "cube.stl"}
    page.answers.clear()
    assert in_background(wait_for, lambda: studio.run({"op": "add"}))["message"] == "The studio returned nothing."
    studio.open()
    wait_for(StudioWindow.is_open)
    studio.close_studio()
    wait_for(lambda: not StudioWindow.is_open())
    studio.loaded.clear()
    with pytest.raises(RuntimeError, match="did not load"):
        studio._eval("1", timeout=0.01)


def test_scenes_are_saved_and_opened_from_the_page(private_files):
    from core import studio_scenes, studio_window
    private_files(studio_scenes)
    bridge = studio_window._SceneBridge()
    saved = json.loads(bridge.saveScene("House", '{"objects": []}'))
    assert saved["ok"] and saved["name"] in bridge.listScenes()
    assert json.loads(bridge.loadScene(saved["name"])) == {"objects": []}
    assert bridge.loadScene("nothing here") == ""


@pytest.fixture()
def gestures(monkeypatch):
    from core import studio_gesture
    made = []

    class Service:
        error = ""

        def __init__(self, push, on_status):
            self.push, self.on_status, self.is_running = push, on_status, False
            made.append(self)

        def start(self):
            self.is_running = True

        def stop(self):
            self.is_running = False
    monkeypatch.setattr(studio_gesture, "StudioGestureService", Service)
    return made


def test_gesture_mode_in_the_studio(studio, page, gestures, wait_for, monkeypatch):
    freed, said = [], []
    monkeypatch.setattr(type(studio), "before_gesture_start", staticmethod(lambda: freed.append(True)))
    studio.on_gesture_status = said.append
    assert studio.set_gesture_mode(True).startswith("Gesture mode on") and freed == [True]
    assert studio.set_gesture_mode(True) == "Gesture mode is already on."
    service = gestures[0]
    service.push({"hands": [1]})
    service.push({"hands": [2]})                        # the page is still busy, so this one is dropped
    wait_for(lambda: any("feed" in s for s in page.scripts))
    assert [s for s in page.scripts if "feed" in s] == ['window.StudioGesture && StudioGesture.feed({"hands": [1]})']
    service.error = "x"
    service.on_status("The webcam stopped")
    assert not studio.gesture_mode() and said == ["The webcam stopped"]
    wait_for(lambda: 'setActive(false, "The webcam stopped")' in page.scripts[-1])
    studio._page_bridge.setGestureMode(True)
    studio.show()
    studio.hide()                                       # closing the studio frees the webcam
    assert not gestures[1].is_running and studio.set_gesture_mode(False) == "Gesture mode is already off."


def test_hand_poses_stream_from_the_camera(monkeypatch):
    import cv2

    from actions import hand_gesture_control
    from core.studio_gesture import StudioGestureService
    points = [NS(x=0.1 * (i % 5), y=0.05 * i, z=0.0) for i in range(21)]
    seen = [[], [NS(landmark=points)], [NS(landmark=points)], []]
    lens = NS(works=True, opened=True, released=0)
    camera = NS(isOpened=lambda: lens.opened, set=lambda *a: None, read=lambda: (lens.works, np.zeros((8, 8, 3), np.uint8)),
                release=lambda: setattr(lens, "released", lens.released + 1))
    monkeypatch.setattr(cv2, "VideoCapture", lambda *a: camera)
    pushed, said = [], []

    def process(frame):
        if not seen:
            raise RuntimeError("unplugged")
        return seen.pop(0)
    monkeypatch.setattr(hand_gesture_control, "HandTracker", lambda **k: NS(process=process, close=lambda: None))
    service = StudioGestureService(pushed.append, said.append)

    def run():
        service.start()
        service._thread.join(5)
        assert not service.is_running
    run()
    assert [len(p["hands"]) for p in pushed][:3] == [0, 1, 1] and len(pushed[1]["hands"][0]["pts"]) == 42
    assert said == ["Gesture mode on.", "Gesture mode stopped: unplugged"] and lens.released == 1
    lens.works = False
    monkeypatch.setattr("core.studio_gesture.time.sleep", lambda s: None)
    run()
    assert service.error == "The webcam stopped sending video."
    monkeypatch.setattr(hand_gesture_control, "HandTracker", lambda **k: 1 / 0)
    run()
    assert "could not start" in service.error
    lens.opened = False
    run()
    assert "can't open the webcam" in service.error
    service.stop()
