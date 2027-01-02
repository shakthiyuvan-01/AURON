"""AURON around the conversation: shortcuts, STOP, closing, barge-in, check-ins, routines and start-up."""
import asyncio
import sys
import threading
from types import SimpleNamespace as NS

import pytest

import assistant_kit
from core import companion, main, tts, updater, vision
from core.assistant import background, context, listening


@pytest.fixture()
def live(monkeypatch, private_files):
    return assistant_kit.make(monkeypatch, private_files)


def dispatch(live, text):
    return asyncio.run(live._dispatch_open_command(text))


# ── shortcuts that need no AI ──

@pytest.fixture()
def tools(live):
    ran = []

    async def run(call):
        ran.append((call.name, dict(call.args)))
        return NS(response={"result": f"{call.name} ok"})
    live._execute_tool = run
    return ran


def test_open_a_project(live, monkeypatch):
    seen = []
    report = "Project: shop\n12 files.\nGemini reviewed 3 files.\nmore"
    monkeypatch.setattr(main, "review_project", lambda parameters, player: (seen.append(parameters), report)[1])
    assert dispatch(live, "hey auron, open my project called shop and review all the files.") == "Project: shop 12 files. The detailed findings are on screen."
    assert seen == [{"project": "shop"}] and live.ui.shown == [("PROJECT REVIEW", report)]
    report += "\nGemini review could not run: quota"
    assert "did not complete" in dispatch(live, "open project shop")
    report = "No such project."
    assert dispatch(live, "open project shop") == report


def test_social_and_call_shortcuts(live, monkeypatch):
    from core import call_intents, social_intents, task_agent
    seen = []

    async def social(tool, args):
        return f"{tool} {args['action']}"
    monkeypatch.setattr(live, "_run_social_tool", social)
    monkeypatch.setattr(social_intents, "match", lambda c: ("youtube_account", {"action": "comments"}) if "youtube" in c else None)
    assert dispatch(live, "read my youtube comments") == "youtube_account comments"
    monkeypatch.setattr(task_agent, "start", lambda text, log, finished: (finished(NS(message="Called Raju.")), f"started {text}")[1])
    monkeypatch.setattr(call_intents, "match", lambda c: {"who": "Raju", "app": "phone"} if c.startswith("call") else None)
    monkeypatch.setattr(call_intents, "handle", lambda command, start_task, **_: (seen.append(command), start_task("call him"))[1])
    assert dispatch(live, "call Raju") == "started call him"
    assert live.spoken == ["Called Raju."] and live.chat_log == [("AURON", "Called Raju.")] and seen[0]["who"] == "Raju"


def test_task_agent_shortcuts(live, monkeypatch):
    from core import task_agent
    running = [True, False]
    monkeypatch.setattr(task_agent, "is_stop_command", lambda c: c == "stop the task")
    monkeypatch.setattr(task_agent, "stop_current", lambda: running.pop(0))
    monkeypatch.setattr(task_agent, "match_task", lambda t: "steps" if t.startswith("do this task") else None)
    monkeypatch.setattr(task_agent, "start", lambda text, log, finished: (finished(NS(message="Finished.")), "Working on it.")[1])
    assert [dispatch(live, "stop the task") for _ in "12"] == ["Stopping the task.", "No task is running."]
    assert dispatch(live, "do this task: 1. x 2. y") == "Working on it." and live.spoken == ["Finished."]


def test_browser_and_mouse_shortcuts(live, monkeypatch):
    from core import mouse_intents, web_tasks
    monkeypatch.setattr(web_tasks, "handle", lambda c: f"searched {c.get('query')}")
    monkeypatch.setattr(mouse_intents, "handle", lambda c: f"mouse {c['action']}")
    assert dispatch(live, "open chrome and search for reddit").startswith("searched")
    assert dispatch(live, "right click").startswith("mouse ")


def test_notes_galaxy_and_studio_shortcuts(live, tools, monkeypatch):
    from core import quick_notes
    from core.studio_window import StudioWindow
    monkeypatch.setattr(quick_notes, "handle", lambda c: f"note {c['action']}")
    assert dispatch(live, "remember this: buy milk") == "note save" and live.ui.notes == 1
    assert dispatch(live, "open knowledge galaxy") == "knowledge_galaxy ok"
    assert dispatch(live, "open 3d studio") == "design_3d ok" and dispatch(live, "gesture mode on") == "design_3d ok"
    monkeypatch.setattr(StudioWindow, "is_open", staticmethod(lambda: True))
    dispatch(live, "make a red cube")
    assert [t[0] for t in tools[:3]] == ["knowledge_galaxy", "design_3d", "design_3d"] and tools[1][1] == {"action": "open"}


def test_camera_questions_are_answered_and_remembered(live, monkeypatch):
    from actions import camera_vision
    seen = []
    monkeypatch.setattr(camera_vision, "match", lambda c: "camera" in c)
    monkeypatch.setattr(camera_vision, "handle", lambda c, speak: "A desk.")
    monkeypatch.setattr(vision, "last_provider", "gemini", raising=False)
    live._log_seen = lambda *a: seen.append(a)
    assert dispatch(live, "what do you see through my camera") == "A desk." and seen[0][0] == "camera" and live.ui.providers == ["gemini"]


def test_fast_actions_and_plain_chat(live, tools, monkeypatch):
    from core import fast_intents
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
    monkeypatch.setattr(main.asyncio, "sleep", sleep)
    monkeypatch.setattr(fast_intents, "match", lambda c: [("open_app", {"app_name": "Notepad"}), ("computer_control", {"action": "type"})] if "notepad" in c else None)
    assert dispatch(live, "open notepad and type hi") == "open_app ok computer_control ok" and pauses == [1.2]
    assert dispatch(live, "how are you") is None and dispatch(live, "open the pod bay doors") is None
    monkeypatch.setattr(main, "open_app", lambda parameters, **k: f"Opened {parameters['app_name']}.")
    monkeypatch.setattr("core.web_tasks.match_all", lambda c: [])
    assert dispatch(live, "open chrome and youtube") == "Opened chrome. Opened youtube."


# ── typed text, STOP and closing ──

def test_typed_text_runs_on_the_loop_and_stop_cancels_it(live, wait_for):
    asked = []

    async def answer(text):
        asked.append(text)
        await asyncio.sleep(30)
    live._process_text_chat = answer
    live._loop = asyncio.new_event_loop()
    thread = threading.Thread(target=live._loop.run_forever, daemon=True)
    thread.start()
    live._on_text_command("  ")
    live._on_text_command(" hello ")
    wait_for(lambda: asked == ["hello"])
    assert live.ui.said("You: hello") and len(live._active_chat_futures) == 1
    live.interrupt()
    assert live._active_chat_futures == set() and live._stop_requested and live.ui.states[-1] == "LISTENING"
    mic = NS(stopped=0)
    mic.stop = lambda: setattr(mic, "stopped", mic.stopped + 1)
    live._mic_stream = mic
    live.shutdown()
    live.shutdown()
    thread.join(5)
    assert mic.stopped == 1 and live._closing and not thread.is_alive()


def test_goodbye_waits_for_the_voice(live, qapp, monkeypatch):
    from core import lifecycle
    ended, naps = [], []
    live.ui._app = qapp

    def sleep(seconds):
        naps.append(seconds)
        live._is_speaking = len(naps) == 1
    monkeypatch.setattr(main.time, "sleep", sleep)
    monkeypatch.setattr(lifecycle, "stop_helpers", lambda: ended.append("helpers"))
    monkeypatch.setattr(main._os, "_exit", ended.append)
    monkeypatch.setattr("PyQt6.QtCore.QMetaObject.invokeMethod", lambda app, name, kind: ended.append(name))
    live._quit_after_goodbye()
    assert ended == ["quit", "helpers", 0] and naps == [0.2, 0.2, 12]


def test_captured_screens_are_described(live, monkeypatch):
    monkeypatch.setattr(vision, "describe", lambda q, b64, mime, **k: "A browser.")
    live._on_screen_captured(b"x" * 2000, "image/png")
    live._on_live_screen_captured(b"x", "image/png")
    assert live.spoken == ["A browser."] * 2 and live.ui.said("(2,000 bytes)")
    monkeypatch.setattr(vision, "describe", lambda *a, **k: 1 / 0)
    live._on_screen_captured(b"x", "image/png")
    live._on_live_screen_captured(b"x", "image/png")
    assert live.ui.said("ERR: Screen vision failed") and live.ui.said("ERR: Live screen vision failed")


def test_hand_gestures_toggle_and_give_the_webcam_to_the_studio(live, monkeypatch):
    from actions import hand_gesture_control

    class Service:
        def __init__(self, on_gesture, camera_id):
            self.is_running, self.tell = False, on_gesture

        def start(self):
            self.is_running = True
            self.tell("palm")

        def stop(self):
            self.is_running = False
    monkeypatch.setattr(hand_gesture_control, "HandGestureService", Service)
    live._on_toggle_gesture()
    assert live.ui.said("GESTURE: palm") and live._gesture_service.is_running
    live._on_toggle_gesture()
    assert live._gesture_service is None
    live._on_toggle_gesture()
    live._stop_media_gestures()
    assert live._gesture_service is None and live.ui.said("paused for 3D Studio")


# ── the phone remote ──

def test_the_phone_remote_key(live, monkeypatch):
    from dashboard import server
    assert live._make_remote_key() is None and live.ui.said("Phone remote unavailable") and live._forget_phones() == 0
    outcome = ["declined", "added"]
    monkeypatch.setattr(server, "ensure_firewall_rule_async", lambda report: report(outcome.pop(0)))
    phones = NS(error="", new_key=lambda: "123", get_url=lambda: "u", get_auto_login_url=lambda k: f"a{k}", get_manual_url=lambda: "m",
                status_text=lambda: "on", get_trust_url=lambda: "t", get_fingerprint=lambda: "f", paired_count=2, forget_devices=lambda: None)
    live._dashboard = phones
    assert live._make_remote_key() == ("u", "123", "a123", "m", "on", "t", "f") and live.ui.said("click Yes on the Windows prompt")
    live._make_remote_key()
    assert live.ui.said("now lets your phone reach") and live._forget_phones() == 2
    live._make_remote_key()
    phones.error = "port in use"
    assert live._make_remote_key() is None and live.ui.said("port in use")
    live._on_phone_connected()
    assert live.ui.phone


# ── talking over AURON ──

@pytest.fixture()
def voice(live, monkeypatch):
    calls = []
    for name in ("pause_playback", "resume_playback"):
        monkeypatch.setattr(tts, name, lambda _n=name: calls.append(_n))
    monkeypatch.setattr(tts, "is_playing", lambda: False)
    live._is_speaking = True
    live._english_only_listening = lambda: False
    return calls


def heard(duration=0.0, speaking=True, ended=False):
    return NS(speaking=speaking, duration=duration, ended=ended, started=False)


def test_talking_over_auron_pauses_then_cancels(live, voice):
    live._on_user_voice(heard(0.1))
    assert voice == []
    live._on_user_voice(heard(0.5))
    assert voice == ["pause_playback"] and live._barge_paused and live.ui.states[-1] == "LISTENING"
    generation = live._speech_generation
    live._on_user_voice(heard(1.5))
    assert live._speech_generation == generation + 1 and live.ui.said("You spoke over AURON")


def test_her_own_echo_stops_the_pausing(live, voice):
    alarms = []
    vad = NS(speech_seconds=lambda e: 0.4, false_alarm=lambda: alarms.append(1))
    for _ in range(2):
        live._on_user_voice(heard(0.5))
        live._on_user_voice(heard(speaking=False, ended=True), vad)
    assert alarms == [1, 1] and voice == ["pause_playback", "resume_playback"] * 2 and live.ui.states[-1] == "SPEAKING"
    live._on_user_voice(heard(0.5))
    assert not live._barge_paused
    live._barge_in_enabled = False
    live._on_user_voice(heard(5))
    assert len(voice) == 4


def test_only_english_cancels_with_english_only_listening(live, voice):
    live._english_only_listening = lambda: True
    live._cancel_reply_for_english_speech("stop")
    live._on_user_voice(heard(0.5))
    live._on_user_voice(heard(3))
    assert not live.ui.said("You spoke over AURON")
    live._cancel_reply_for_english_speech("what time is it")
    assert live.ui.said("You spoke over AURON")


def test_other_languages_are_ignored_and_logged(live, monkeypatch):
    from core import language_gate
    monkeypatch.setattr(language_gate, "should_accept", lambda t: NS(english=t == "hello", reason="Telugu"))
    assert live._passes_language_gate("hello") and not live._passes_language_gate("namaste") and live.ui.said("(Telugu): namaste")
    monkeypatch.setattr(language_gate, "should_accept", lambda t: 1 / 0)
    assert live._passes_language_gate("anything")


def test_a_chosen_microphone_model_goes_first(live):
    from core.safe_store import write_json
    assert live._gemini_mic_models() == list(live._GEMINI_MIC_MODELS)
    listening.API_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_json(listening.API_CONFIG_PATH, {"gemini_live_model": "models/my-transcribe"})
    assert live._gemini_mic_models()[0] == ("my-transcribe", "TEXT") and len(live._gemini_mic_models()) == 4
    assert live._gemini_mic_model_missing(RuntimeError("404 model")) and not live._gemini_mic_model_missing(RuntimeError("timeout"))
    live._stt_language_hint = True
    assert live._transcription_config() is not None


# ── unprompted: greeting, check-ins, routines ──

@pytest.fixture()
def quiet(live, monkeypatch):
    """No waiting, a model that repeats its orders, and no real companion."""
    from core.providers import manager
    naps, asked = [], []
    real_sleep = asyncio.sleep

    async def sleep(seconds):
        if seconds:
            naps.append(seconds)
        await real_sleep(0)
    monkeypatch.setattr(background.asyncio, "sleep", sleep)
    live.reply = "All is well."
    monkeypatch.setattr(manager, "ProviderManager", lambda: NS(generate=lambda prompt, **k: (asked.append(prompt), live.reply)[1]))
    monkeypatch.setattr(companion, "get_companion", lambda: NS(system_block=lambda: "warm", next_nudge=lambda idle: live.nudge,
                        state=NS(data={"last_seen": 5, "session_started": 1})))
    live.nudge, live.naps, live.asked = None, naps, asked
    return live


def test_finished_background_tasks_are_announced(quiet):
    asyncio.run(quiet._announce_background_task("[BACKGROUND TASK FINISHED] trip"))
    assert quiet.spoken == ["All is well."]
    quiet._on_text_command = quiet.asked.append
    quiet.request_say("[BACKGROUND TASK FAILED] trip")
    quiet.request_say("say hi")
    assert "A background task finished" in quiet.spoken[1] and quiet.asked[-1] == "say hi"


@pytest.fixture()
def startup(quiet, monkeypatch):
    """AURON starting two days before Christmas, after a chat about a robot arm."""
    from core.festivals import Festival
    quiet.festival = Festival("Christmas", 2)
    quiet.chat = [{"role": "Asha", "text": "Help me with the robot arm code"}, {"role": "AURON", "text": "The gripper is next."}]
    quiet.saved = []
    monkeypatch.setattr(background, "_user_name", lambda: "Asha")
    monkeypatch.setattr(background, "next_festival", lambda day: quiet.festival)
    monkeypatch.setattr(background, "last_messages", lambda count: quiet.chat)
    monkeypatch.setattr(background, "append_chat", lambda role, text: quiet.saved.append(text))
    monkeypatch.setattr(companion, "get_companion", lambda: NS(
        system_block=lambda: "warm", next_nudge=lambda idle: None,
        state=NS(data={"last_seen": 5, "session_started": 1}, active_projects=lambda limit: [])))
    return quiet


def test_auron_greets_then_asks_about_the_festival_and_the_last_chat(startup):
    asyncio.run(startup._run_routine_builtin("greeting"))
    assert startup.spoken[0].startswith("Good ") and startup.spoken[0].endswith(", Asha.")
    assert startup.spoken[1:] == ["All is well. All is well."] and startup.saved == startup.spoken
    assert "Christmas is the day after tomorrow" in startup.asked[0] and "The gripper is next." in startup.asked[1]


def test_only_the_greeting_when_there_is_nothing_to_ask(startup):
    startup.festival, startup.chat = None, []
    asyncio.run(startup._greet_on_startup())
    assert len(startup.spoken) == 1 and startup.asked == []


def test_the_festival_question_is_asked_without_an_ai(startup):
    startup.reply = ""
    asyncio.run(startup._greet_on_startup())
    assert startup.spoken[1] == "Christmas is the day after tomorrow. How are you preparing for it?"


def test_a_user_who_is_already_talking_is_not_interrupted(startup, monkeypatch):
    async def meanwhile(prompt):
        startup._last_user_speech += 1
        return "Ready for Christmas?"
    monkeypatch.setattr(startup, "_companion_line", meanwhile)
    startup._introduced = True          # and the first-run welcome already said hello
    asyncio.run(startup._greet_on_startup())
    assert startup.spoken == []


def test_festivals_are_checked_again_on_a_new_day(startup, monkeypatch):
    import time
    from datetime import date, datetime, timedelta
    monkeypatch.setattr(background, "datetime", NS(now=lambda: datetime(2026, 12, 23, 9)))
    startup._last_user_speech = time.monotonic() - 300
    assert not startup._festival_check_due()
    startup._festival_day = date.today() - timedelta(days=1)
    assert startup._festival_check_due()

    async def run():
        task = asyncio.create_task(startup._run_companion_loop())
        while len(startup.naps) < 3:
            await asyncio.sleep(0)
        startup._closing = True
        await task
    asyncio.run(run())
    assert startup.spoken == ["All is well."] and not startup._festival_check_due()


@pytest.mark.parametrize("reply", ["(silence)", "N/A", "", None])
def test_the_companion_may_stay_quiet(quiet, reply):
    quiet.reply = reply
    assert asyncio.run(quiet._companion_line("say something")) == ""


def test_check_ins(quiet, monkeypatch):
    async def run():
        task = asyncio.create_task(quiet._run_companion_loop())
        while not quiet.asked:
            quiet.nudge = "ask about the trip" if len(quiet.naps) > 2 else None
            await asyncio.sleep(0)
        quiet._closing = True
        await task
    asyncio.run(run())
    assert quiet.asked[0] == "ask about the trip" and quiet.naps[0] == 60
    assert quiet.ui.said("AURON: All is well.") and quiet.spoken[0] == "All is well."


def test_routines(quiet, monkeypatch):
    monkeypatch.setattr(background, "load_memory", dict)
    asyncio.run(quiet._run_routine_builtin("checkin"))
    assert quiet.ui.said("Routine check-in delivered")
    quiet.nudge = "ask about lunch"
    asyncio.run(quiet._run_routine_builtin("checkin"))
    assert quiet.asked[-1] == "ask about lunch" and len(quiet.spoken) == 2
    quiet._is_speaking = True
    asyncio.run(quiet._run_routine_builtin("checkin"))
    assert quiet.ui.said("skipped while AURON is speaking") and len(quiet.spoken) == 2


def test_computer_alerts_wait_for_silence(quiet):
    alerts = ["hot", "hotter"]

    def check():
        quiet._is_speaking = len(alerts) == 2
        return alerts.pop(0) if alerts else None
    quiet._sys_monitor = NS(check=check)

    async def run():
        task = asyncio.create_task(quiet._run_system_monitor())
        while alerts or quiet.naps.count(10) < 4:
            await asyncio.sleep(0)
        task.cancel()
    asyncio.run(run())
    assert quiet.spoken == ["hotter"]


# ── start-up ──

def test_run_starts_every_part_even_if_some_fail(live, monkeypatch):
    from core import push_to_talk
    from core.routines import auron_adapter
    from core.tasks import desktop
    from dashboard import server
    parts, sent = [], []
    monkeypatch.setattr(main, "keep_running", lambda name, job, tell: parts.append(name))

    async def broadcast(message):
        sent.append(message)
        asyncio.get_running_loop().call_soon(task[0].cancel)
    monkeypatch.setattr(server, "DashboardServer", lambda: NS(set_connect_callback=lambda f: None, serve=None, broadcast=broadcast))
    monkeypatch.setattr(desktop, "attach", lambda live: 1 / 0)
    monkeypatch.setattr(auron_adapter, "attach", lambda live: 1 / 0)
    monkeypatch.setattr(push_to_talk, "start", lambda: "SYS: hold F9 to talk")
    task = []

    async def run():
        task.append(asyncio.create_task(live.run()))
        await asyncio.gather(*task, return_exceptions=True)
    asyncio.run(run())
    assert {"The phone remote", "The microphone", "Self-improvement", "The computer health check", "The check-in timer"} <= set(parts)
    assert sent == [{"type": "status", "state": "active"}] and live.ui.said("hold F9") and live.ui.said("AURON online")


def test_phone_commands_reach_the_chat(live):
    asked = []

    async def answer(text):
        asked.append(text)
    live._process_text_chat = answer

    async def run():
        queue = asyncio.Queue()
        live._dashboard = NS(_command_queue=queue)
        for text in ("", "lights on"):
            queue.put_nowait(text)
        task = asyncio.create_task(live._process_dashboard_commands())
        while not asked:
            await asyncio.sleep(0.01)
        task.cancel()
    asyncio.run(run())
    assert asked == ["lights on"] and live.ui.said("[Phone]: lights on")


@pytest.fixture()
def hooks(live, monkeypatch):
    import faulthandler
    failures = []
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(faulthandler, "enable", lambda **k: None)
    monkeypatch.setattr(main, "threading", threading)
    monkeypatch.setattr(main.telemetry, "log_failure", lambda kind, exc, **k: failures.append((type(exc).__name__, k.get("thread"))))
    main._install_crash_guards()
    return failures


def test_a_crash_is_logged_not_fatal(live, hooks):
    try:
        raise ValueError("in a slot")
    except ValueError as e:
        sys.excepthook(ValueError, e, e.__traceback__)

    def broken():
        raise KeyError("in a thread")
    for target in (broken, sys.exit):
        thread = threading.Thread(target=target, name="worker")
        thread.start()
        thread.join()
    log = (main.BASE_DIR.parent / "Runtime" / "auron_crash.log").read_text(encoding="utf-8")
    assert "ValueError: in a slot" in log and "in worker" in log and hooks == [("ValueError", None), ("KeyError", "worker")]


@pytest.fixture()
def program(live, monkeypatch, qapp):
    """main() with its window, assistant and data stores replaced."""
    from core import confirm, lifecycle, neural_memory
    from core.data import database
    from core.memory import memory_tool, session_search
    log = []
    monkeypatch.setattr(main, "_install_crash_guards", lambda: None)
    monkeypatch.setattr(main.telemetry, "start", lambda: None)
    monkeypatch.setattr(main.telemetry, "mark_startup", lambda name: None)
    instance = NS(acquire=lambda: True, listen=lambda show: log.append("listen"), closing=lambda: log.append("closing"))
    monkeypatch.setattr(lifecycle, "SingleInstance", lambda: instance)
    monkeypatch.setattr(lifecycle, "stop_helpers", lambda: log.append("helpers"))
    monkeypatch.setattr(main._os, "_exit", lambda code: log.append(f"exit {code}"))
    for module, name in ((memory_tool, "get_memory_store"), (session_search, "init_search"), (neural_memory, "start"), (database, "init_db")):
        monkeypatch.setattr(module, name, lambda: 1 / 0)       # none of these may stop AURON from opening
    monkeypatch.setattr(confirm, "bind", lambda *a: None)
    window = NS(_pending_greeting="", on_onboarded=None)
    ui = NS(_win=window, _app=NS(aboutToQuit=NS(connect=lambda f: None)), request_confirmation=None,
            write_log=log.append, wait_for_api_key=lambda: None, root=NS(mainloop=lambda: None))
    monkeypatch.setattr(main, "JarvisUI", lambda: ui)
    monkeypatch.setattr(main, "threading", NS(Thread=lambda target, args=(), **k: NS(start=lambda: target(*args)), Timer=None))
    return NS(log=log, ui=ui, instance=instance)


def test_main_runs_the_assistant_and_leaves_nothing_behind(program, monkeypatch):
    async def run():
        program.log.append("running")
        program.ui._win.on_onboarded("Welcome")
    monkeypatch.setattr(main, "JarvisLive", lambda ui: NS(run=run, speak=program.log.append, _announce_third_api=lambda: None, _closing=False, shutdown=lambda: program.log.append("shutdown")))
    main.main()
    assert program.log == ["listen", "running", "Welcome", "closing", "shutdown", "helpers", "exit 0"]


def test_main_says_why_nothing_answers(program, monkeypatch):
    monkeypatch.setattr(main, "JarvisLive", lambda ui: 1 / 0)
    monkeypatch.setattr(tts, "shutdown", lambda timeout: program.log.append("voice off"))
    main.main()
    assert any("AURON could not start: ZeroDivisionError" in line for line in program.log) and "voice off" in program.log


def test_a_second_auron_shows_the_first(program):
    program.instance.acquire = lambda: False
    main.main()
    assert program.log == []


def test_version_flag_prints_the_installed_build_and_opens_nothing(program, monkeypatch, tmp_path, capsys):
    build = tmp_path / "version.json"
    build.write_text('{"version": "1.0.987", "commit": "abc1234"}', encoding="utf-8")
    monkeypatch.setattr(updater, "STATE_FILE", tmp_path / "never_updated.json")
    monkeypatch.setattr(updater, "APP_VERSION_FILE", build)
    monkeypatch.setattr(sys, "argv", ["main.py", "--version"])
    main.main()
    assert capsys.readouterr().out == "AURON v1.0.987\n"
    assert program.log == []


# ── context ──

@pytest.mark.parametrize("error, seconds", [
    ("retryDelay: '90s'", 90), ("retryDelay: 5s", 60), ("retry in 1h2m3s", 3723), ("limit per day", 86400), ("429", 300)])
def test_how_long_to_leave_gemini_alone(error, seconds):
    assert context._gemini_retry_delay_seconds(error) == seconds


def test_the_key_and_prompt_have_sources(live, monkeypatch):
    from core.safe_store import write_json
    monkeypatch.setenv("GEMINI_API_KEY", " env ")
    assert context._get_api_key() == "env"
    monkeypatch.delenv("GEMINI_API_KEY")
    context.API_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_json(context.API_CONFIG_PATH, {"gemini_api_key": "saved"})
    assert context._get_api_key() == "saved"
    assert "You are AURON" in context._load_system_prompt()
