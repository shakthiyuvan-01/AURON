"""Chat takeover: recognising the request, reading the chat, and where an answer may and may not go."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from PIL import Image, ImageDraw

from core import chat_reader, chat_takeover, confirm, mouse_control
from core.chat_reader import ASK_USER, NO_CHAT, NOTHING_NEW, REPLY, Reading, Unreadable, parse_json, parse_spoken


# ── The request ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said, wish, minutes", [
    ("take over this chat", "", None), ("Take over the conversation.", "", None), ("answer him for me", "", None),
    ("please take over my WhatsApp chat for 20 minutes", "", 20), ("take this conversation over for me", "", None),
    ("reply to her for me and tell her I\u2019m in a meeting", "tell her I'm in a meeting", None),
    ("take over this chat for half an hour, keep it short", "keep it short", 30), ("take over this chat, please", "", None),
    ("can you handle this chat for an hour but don't promise anything", "don't promise anything", 60),
])
def test_requests_that_start_it(said, wish, minutes):
    assert chat_takeover.match(said, running=False) == {"action": "start", "wish": wish, "minutes": minutes}


@pytest.mark.parametrize("said", ["stop replying", "stop answering him", "give me the chat back", "stop the chat takeover",
                                  "take back the conversation", "take the conversation back"])
def test_requests_that_stop_it_at_any_time(said):
    assert chat_takeover.match(said, running=False) == {"action": "stop"} == chat_takeover.match(said, running=True)


@pytest.mark.parametrize("said", ["I'll take it from here", "take back", "OK I\u2019ll take over now", "take it back"])
def test_vague_words_stop_it_only_while_it_runs(said):
    assert chat_takeover.match(said, running=True) == {"action": "stop"}
    assert chat_takeover.match(said, running=False) is None


@pytest.mark.parametrize("said", [
    "take over the world", "answer him", "text her for me and say I'm late", "reply to comment 2 with thanks", "stop talking",
    "what is a chat takeover", "summarise this chat", "stop the music", "how do I take over this chat", ""])
def test_other_requests_are_left_alone(said):
    assert chat_takeover.match(said, running=True) is None


# ── The model's answer ───────────────────────────────────────────────────────

def test_spoken_answers():
    assert [parse_spoken(t).state for t in ("NOCHAT", "Nothing new.", " ASK USER ")] == [NO_CHAT, NOTHING_NEW, ASK_USER]
    reading = parse_spoken("CHATNAME Ravi Kumar THEYSAID bro, will you send msg later? "
                           "SENDMSG haha yes, sure. NEXTMSG when, 3,5 or 4? NEXT MSG ok...")
    assert reading == Reading(REPLY, "Ravi Kumar", "bro, will you send msg later?",
                              ["haha yes sure", "when 3,5 or 4?", "ok..."])


@pytest.mark.parametrize("said", [
    "", "Sure, I can help with that.", "haha yes", "CHATNAME Ravi THEYSAID hi SENDMSG", "CHATNAME Ravi THEYSAID SENDMSG hey",
    "CHATNAME R THEYSAID hi SENDMSG yo NOTHINGNEW", "CHATNAME R THEYSAID hi SENDMSG " + "la " * 200])
def test_anything_else_the_model_says_is_never_a_message(said):
    with pytest.raises(Unreadable):
        parse_spoken(said)


def test_json_answers():
    good = {"state": "reply", "chat": "Asha", "incoming": "hi", "messages": ["hey.", "", "a", "b", "c"]}
    assert parse_json(json.dumps(good)) == Reading(REPLY, "Asha", "hi", ["hey", "a", "b"])
    assert parse_json('{"state": "nothing_new"}').state == NOTHING_NEW
    for bad in (None, "hello", "[]", "{}", '{"state": "maybe"}', '{"state": "reply"}',
                '{"state": "reply", "incoming": "hi", "messages": "hey"}'):
        with pytest.raises(Unreadable):
            parse_json(bad)


# ── Already answered ─────────────────────────────────────────────────────────

def test_a_message_is_answered_once():
    answered = chat_takeover.Answered()
    assert not answered.has("ok")
    answered.add("Are you coming tonight?", ["yes"])
    answered.add("ok", ["cool"])
    assert answered.has("OK!") and answered.has("are you coming tonight")
    answered.add("\U0001F602", ["haha"])
    assert answered.has("\U0001F602") and not answered.has("\U0001F62D")
    assert not answered.has("ok")                                   # short words do come twice
    assert not answered.has("are you coming tomorrow?")


def test_names_read_a_little_differently_are_the_same_chat():
    assert chat_takeover.same_person("Ravi Kumar", "Ravi Kumar (online)") and chat_takeover.same_person("Ravi", "")
    assert chat_takeover.same_person("Raví K.", "Ravi K") and not chat_takeover.same_person("Ravi", "Amma")


# ── Watching and answering ───────────────────────────────────────────────────

def picture(bubbles=0):
    image = Image.new("RGB", (400, 300), "white")
    for n in range(bubbles):
        ImageDraw.Draw(image).rectangle((10, 10 + 30 * n, 150, 30 + 30 * n), fill="gray")
    return image


def test_only_real_changes_count():
    cursor = picture(1)
    ImageDraw.Draw(cursor).line((200, 280, 200, 292), fill="black")
    assert not chat_takeover.changed(picture(1), cursor) and chat_takeover.changed(picture(1), picture(2))
    assert chat_takeover.changed(None, picture())


class Act(NS):
    def __bool__(self):
        return self.ok


class FakeDesk:
    def __init__(self):
        self.window, self.bubbles, self.done, self.corner, self.before_enter = 7, 1, [], False, None

    def front(self):
        return {"id": self.window} if self.window else {}

    def picture(self, window):
        return picture(self.bubbles)

    def paste(self, text):
        self.done.append(text)
        if self.before_enter:
            self.before_enter()
        return Act(ok=True)

    def enter(self):
        self.done.append("<enter>")
        return Act(ok=True)

    def in_corner(self):
        return self.corner


class Script:
    """A reader that gives the prepared answers, then says that nothing is new."""

    def __init__(self, name, answers):
        self.name, self.answers, self.reminders, self.closed = name, list(answers), [], False

    def __call__(self, wish):
        self.wish = wish
        return self

    def read(self, jpeg, answered):
        assert jpeg[:2] == b"\xff\xd8"
        self.reminders.append(list(answered))
        answer = self.answers.pop(0) if self.answers else Reading(NOTHING_NEW)
        answer = answer() if callable(answer) else answer
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        self.closed = True


def reply(incoming, *messages, chat="Ravi"):
    return Reading(REPLY, chat, incoming, list(messages))


@pytest.fixture()
def control(monkeypatch):
    monkeypatch.setattr(chat_takeover, "_BURST_GAP_S", 0)
    monkeypatch.setattr(chat_takeover.telemetry, "log_failure", lambda *a, **k: None)
    mouse_control.set_enabled(True)
    yield
    mouse_control.set_enabled(False)


def takeover(*live, rest=(), minutes=10):
    desk, readers = FakeDesk(), {"live": Script("live", live), "rest": Script("rest", rest)}
    t = chat_takeover.Takeover("be nice", minutes, "live", 0, desk=desk, readers=readers, log=lambda text: t.log.append(text),
                               tell=lambda text: t.told.append(text), show=lambda *a: t.shown.append(a))
    t.log, t.told, t.shown, t.desk, t.readers = [], [], [], desk, readers
    return t


def test_an_answer_is_pasted_and_sent_message_by_message(control):
    t = takeover(reply("hi", "hey", "whats up"))
    assert not t._look()
    assert t.desk.done == ["hey", "<enter>", "whats up", "<enter>"] and t.sent == 2 and t.readers["live"].wish == "be nice"
    t._look()
    assert t.readers["live"].reminders == [[], [("hi", "hey / whats up")]]


def test_an_unchanged_chat_is_not_read_again(control):
    t = takeover(Reading(NOTHING_NEW))
    t._look(), t._look()
    assert len(t.readers["live"].reminders) == 1
    t.desk.bubbles = 2
    t._look()
    assert len(t.readers["live"].reminders) == 2


def test_no_second_answer_when_the_app_does_not_show_the_first(control):
    t = takeover(reply("how are you?", "good"), reply("How are you", "im fine"), reply("really?", "yes"))
    for t.desk.bubbles in (1, 2, 3):
        t._look()
    assert t.desk.done == ["good", "<enter>", "yes", "<enter>"]


def test_answers_wait_while_another_window_is_in_front(control):
    t = takeover(reply("hi", "hey"), reply("you there?", "yes"))
    t._look()
    t.desk.window = 8
    t._look(), t._look()
    assert len(t.readers["live"].reminders) == 1 and t.desk.done == ["hey", "<enter>"]      # the other window isn't even read
    assert len([line for line in t.log if "Another window" in line]) == 1
    t.desk.window = 7
    t._look()
    assert t.desk.done[2:] == ["yes", "<enter>"]


def test_the_window_can_change_while_the_answer_is_written(control):
    t = takeover()
    t.readers["live"].answers = [lambda: (setattr(t.desk, "window", 8), reply("hi", "hey"))[1], reply("hi", "hey")]
    t._look()
    assert t.desk.done == [] and t.sent == 0
    t.desk.window = 7
    t._look()
    assert t.desk.done == ["hey", "<enter>"]


def test_enter_is_not_pressed_in_another_window(control):
    t = takeover(reply("hi", "hey", "whats up"), reply("hi", "hey"))
    t.desk.before_enter = lambda: setattr(t.desk, "window", 8)
    t._look()
    assert t.desk.done == ["hey"] and t.sent == 0 and "couldn't send it" in t.log[0]
    t.desk.window, t.desk.before_enter = 7, None
    t._look()
    assert t.desk.done == ["hey"]                                   # not typed a second time


def test_another_person_in_the_same_window_gets_no_answer(control):
    t = takeover(reply("hi", "hey"), reply("dinner is ready", "coming", chat="Amma"), reply("ok", "cool"))
    for t.desk.bubbles in (1, 2, 3):
        t._look()
    assert t.desk.done == ["hey", "<enter>", "cool", "<enter>"] and any("different chat" in line for line in t.log)


def test_a_message_that_arrives_meanwhile_is_read_too(control):
    t = takeover()
    t.readers["live"].answers = [lambda: (setattr(t.desk, "bubbles", 2), reply("hi", "hey"))[1], reply("free today?", "yes")]
    assert t._look() is True and t.desk.done == []
    t._look()
    assert t.desk.done == ["yes", "<enter>"]


def test_auron_itself_and_an_open_question_are_left_alone(control, monkeypatch):
    t = takeover(reply("hi", "hey"))
    t.desk.window = None
    t._look()
    t.desk.window = 7
    monkeypatch.setattr(confirm, "pending_title", lambda: "Delete?")
    t._look()
    assert t.readers["live"].reminders == [] and "message box" in t.log[0]


def test_delicate_questions_go_to_the_user_once(control):
    t = takeover(Reading(ASK_USER), Reading(ASK_USER))
    for t.desk.bubbles in (1, 2):
        t._look()
    assert len(t.told) == 1 and t.desk.done == []


def test_live_gives_way_to_rest_and_rest_gives_up(control):
    broken = ConnectionError("no")
    t = takeover(broken, Unreadable("x"), rest=[reply("hi", "hey"), *[broken] * 5])
    t._look(), t._look()
    assert t.readers["live"].closed and "slower" in t.log[0]
    t._look()
    assert t.desk.done == ["hey", "<enter>"]
    t._run()
    assert "several times" in t.told[0] and "one message" in t.told[0] and t.readers["rest"].closed
    assert t.shown == [("Chat takeover", "Them: hi\nYou: hey")]


def test_a_chat_that_was_never_there_is_waited_for_and_one_that_goes_ends_it(control):
    t = takeover(*[Reading(NO_CHAT)] * 6, Reading(NOTHING_NEW), *[Reading(NO_CHAT)] * 4)
    for n in range(7):
        t.desk.bubbles = n
        t._look()
    assert not t._over()
    t.desk.bubbles = 9
    t._run()
    assert "can't see the conversation" in t.told[0]


@pytest.mark.parametrize("end, why", [
    (lambda t: setattr(t.desk, "corner", True), "corner"), (lambda t: mouse_control.set_enabled(False), "switched off"),
    (lambda t: setattr(t, "_until", 0), "10 minutes are up")])
def test_ways_to_end_it(control, end, why):
    t = takeover()
    t.readers["live"].answers = [lambda: (end(t), reply("hi", "hey"))[1]]
    t._run()
    assert why in t.told[0] and t.desk.done == [] and t.readers["live"].closed
    assert mouse_control.is_enabled() == ("up" in why)


def test_nothing_is_sent_after_stop(control):
    t = takeover()
    t.readers["live"].answers = [lambda: (t.stop(), reply("hi", "hey"))[1]]
    t._run()
    assert t.desk.done == [] and t.told == [] and not t.running


# ── Start, stop, status ──────────────────────────────────────────────────────

@pytest.fixture()
def ready(control, monkeypatch):
    monkeypatch.setattr("core.platform_support.input_problem", lambda: "")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr("core.settings_store.load_chat_takeover", lambda: {"engine": "rest", "poll_seconds": 5, "minutes": 10})
    monkeypatch.setattr(chat_takeover, "_current", None)
    monkeypatch.setattr(chat_takeover, "_listeners", [])
    monkeypatch.setattr(chat_takeover, "Desk", FakeDesk)
    script = Script("rest", [])
    monkeypatch.setattr(chat_reader, "READERS", {"rest": script})
    yield script
    if chat_takeover.is_running():
        chat_takeover.stop()


def test_start_status_and_stop(ready, wait_for):
    seen = []
    chat_takeover.add_listener(seen.append)
    assert "not answering" in chat_takeover.stop() and "not answering" in chat_takeover.status()
    assert "10 minutes" in chat_takeover.start("be brief") and ready.wish == "be brief"
    assert "already" in chat_takeover.start() and "10 more minutes" in chat_takeover.status()
    assert chat_takeover.match("take back") == {"action": "stop"}
    assert chat_takeover.stop() == "The chat is yours again. I sent nothing."
    wait_for(lambda: ready.closed)
    assert seen[0] is True and seen[-1] is False
    assert "1 minute." in chat_takeover.start(minutes=0.2)


def test_what_is_missing_is_said_first(ready, monkeypatch):
    mouse_control.set_enabled(False)
    assert "Computer control is off" in chat_takeover.start()
    mouse_control.set_enabled(True)
    monkeypatch.setattr("core.settings_store.load_providers", lambda: {"gemini_api_key": ""})
    assert "Gemini key" in chat_takeover.start()
    monkeypatch.setattr("core.platform_support.input_problem", lambda: "No desktop.")
    assert "No desktop." in chat_takeover.start() and not chat_takeover.is_running()


def test_the_ai_cannot_begin_one_by_itself(ready):
    from actions.chat_takeover import chat_takeover as run
    assert "Only the user" in run({"action": "start"}) and "not answering" in run({"action": "stop"})
    assert "not answering" in run() and not chat_takeover.is_running()
    chat_takeover.start()
    assert "more minutes" in run({"action": "start"})


def test_the_desk_reads_only_the_window_in_front(monkeypatch):
    from core import screenact, screenview
    areas, typed = [], []
    monkeypatch.setattr(screenview, "front_window", lambda: {"handle": 5, "pid": 9, "title": "", "rect": (-8, -8, 1016, 816)})
    monkeypatch.setattr(screenview, "is_own_pid", lambda pid: pid == 1)
    monkeypatch.setattr(screenview, "virtual_rect", lambda: {"left": 0, "top": 0, "width": 1000, "height": 800})
    monkeypatch.setattr(screenview, "capture", lambda area: (areas.append(area), (Image.new("RGB", (3200, 1600)), area, 1))[1])
    monkeypatch.setattr(screenact, "type_text", lambda text, paste: typed.append((text, paste)))
    desk = chat_takeover.Desk()
    assert desk.front()["id"] == 5 and desk.picture(desk.front()).size == (1600, 800)
    assert areas == [{"left": 0, "top": 0, "width": 1000, "height": 800}]
    with pytest.raises(RuntimeError):
        desk.picture({"rect": (5000, 0, 500, 500)})
    desk.paste("hey")
    assert typed == [("hey", True)]
    monkeypatch.setattr(screenview, "front_window", lambda: {"handle": 5, "pid": 1})
    assert desk.front() == {}


def test_the_corner_is_noticed_between_actions(monkeypatch):
    class FailSafeException(Exception):
        pass

    def check():
        raise FailSafeException
    monkeypatch.setattr(mouse_control, "_backend", NS(failSafeCheck=check))
    assert mouse_control.in_failsafe_corner()
    monkeypatch.setattr(mouse_control, "_backend", NS(failSafeCheck=lambda: None))
    assert not mouse_control.in_failsafe_corner()


# ── Gemini ───────────────────────────────────────────────────────────────────

class LiveSession:
    """Answers each picture with the next transcript, the last piece a little after the turn."""

    def __init__(self, server):
        self.server, self.late = server, []

    async def send_client_content(self, turns, turn_complete):
        self.server.asked.append(turns.parts[1].text)
        answer = self.server.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        self.now, self.late = [answer[:-3]], [answer[-3:]]

    async def receive(self):
        pieces, self.now = self.now, self.late
        self.late = None
        for piece in pieces or []:
            yield NS(server_content=NS(output_transcription=NS(text=piece)))
        if self.late is None and self.now is None:
            await asyncio.sleep(30)
        yield NS(server_content=NS(output_transcription=None))


def test_live_keeps_one_session_and_opens_a_new_one_when_it_ends(monkeypatch):
    from google import genai
    server = NS(asked=[], answers=["NOTHINGNEW", ConnectionError("closed"), "CHATNAME Ravi THEYSAID hi SENDMSG hey"], models=[],
                closed=0)

    class Connection:
        def __init__(self, model):
            self.model = model

        async def __aenter__(self):
            server.models.append(self.model)
            if self.model == chat_reader.LIVE_MODELS[0]:
                raise RuntimeError("404 not found")
            return LiveSession(server)

        async def __aexit__(self, *_):
            server.closed += 1
    options = []
    monkeypatch.setattr(genai, "Client", lambda api_key, http_options: options.append(http_options.api_version) or NS(
        aio=NS(live=NS(connect=lambda model, config: Connection(model)))))
    monkeypatch.setattr(chat_reader, "_api_key", lambda: "k")
    monkeypatch.setattr(chat_reader, "_live_models", lambda: list(chat_reader.LIVE_MODELS))
    monkeypatch.setattr(chat_reader, "_LATE_WORDS_S", 0.05)
    reader = chat_reader.LiveReader("be brief")
    try:
        assert '"be brief"' in reader._system
        assert reader.read(b"\xff\xd8", []).state == NOTHING_NEW
        assert reader.read(b"\xff\xd8", [("yo", "hey")]) == reply("hi", "hey")
    finally:
        reader.close()
    assert server.models == list(chat_reader.LIVE_MODELS) * 2 and server.closed == 2 and options == ["v1beta"] * 2
    assert "'yo'" in server.asked[-1] and not reader._thread.is_alive()
    reader.close()


def test_rest_asks_for_strict_json(monkeypatch):
    from google import genai
    asked = []

    def generate(model, contents, config):
        asked.append((model, contents, config))
        return NS(text='{"state": "reply", "chat": "R", "incoming": "hi", "messages": ["hey"]}')
    monkeypatch.setattr(genai, "Client", lambda api_key, http_options: NS(models=NS(generate_content=generate)))
    monkeypatch.setattr(chat_reader, "_api_key", lambda: "k")
    reader = chat_reader.RestReader()
    assert reader.read(b"\xff\xd8", [("a", "b")]) == reply("hi", "hey", chat="R")
    model, contents, config = asked[0]
    assert model == "gemini-2.5-flash" and "'a'" in contents[1]
    assert config.response_mime_type == "application/json" and config.response_json_schema["required"] == ["state"]
    reader.close()


def test_the_users_own_live_model_comes_first(monkeypatch):
    own = {}
    monkeypatch.setattr("core.settings_store.read_json", lambda path: own)
    assert chat_reader._live_models() == list(chat_reader.LIVE_MODELS)
    own["gemini_live_model"] = "models/gemini-x-live"
    assert chat_reader._live_models()[0] == "gemini-x-live"
    own["gemini_live_model"] = "gemini-3.5-transcribe-live"
    assert chat_reader._live_models() == list(chat_reader.LIVE_MODELS)


# ── In the app ───────────────────────────────────────────────────────────────

def test_settings_are_kept_and_repaired(private_files):
    from core import settings_store as store
    private_files(store)
    assert store.load_chat_takeover() == store.CHAT_TAKEOVER_DEFAULTS
    assert store.save_chat_takeover({"engine": "rest", "poll_seconds": 1, "minutes": 999})["saved"]
    assert store.load_chat_takeover() == {"engine": "rest", "poll_seconds": 3, "minutes": 120}
    assert store.save_chat_takeover({})["saved"] == []
    store.update_json(store.API_FILE, {"chat_takeover": {"engine": "x", "poll_seconds": None}})
    assert store.load_chat_takeover() == store.CHAT_TAKEOVER_DEFAULTS


def test_the_users_words_start_it_and_the_ai_has_to_ask(monkeypatch, private_files):
    import assistant_kit
    from core.assistant import live_tools
    live = assistant_kit.make(monkeypatch, private_files)
    calls = []
    monkeypatch.setattr(chat_takeover, "start", lambda wish, minutes, log, tell, show: calls.append((wish, minutes)) or "Started.")
    monkeypatch.setattr(chat_takeover, "stop", lambda: "Stopped.")
    monkeypatch.setattr(chat_takeover, "problem", lambda: "")
    assert asyncio.run(live._dispatch_open_command("Auron, take over this chat for 5 minutes and be nice")) == "Started."
    assert asyncio.run(live._dispatch_open_command("stop replying")) == "Stopped." and calls == [("be nice", 5)]

    asked = []
    live._request_user_confirmation = lambda key, title, detail, run: asked.append((detail, run)) or "Waiting."
    handler = live_tools.HANDLERS["chat_takeover"]
    assert handler(live, {"action": "start", "instructions": "be brief"}) == "Waiting." and len(calls) == 1
    assert "be brief" in asked[0][0] and asked[0][1]() == "Started." and calls[-1] == ("be brief", None)
    assert handler(live, {"action": "stop"}) == "Stopped." and "not answering" in handler(live, {"action": "status"})
