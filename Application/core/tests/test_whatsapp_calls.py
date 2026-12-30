"""WhatsApp calls: who is called, what is pressed, and what is never done without asking."""
import threading
from types import SimpleNamespace as NS

import pytest

from actions import whatsapp_call as action
from core import call_intents, confirm, settings_store
from core.whatsapp import calls, labels, names, screen
from core.whatsapp.driver import Driver, WhatsAppError
from core.whatsapp.names import DIFFERENT, EXACT, PARTIAL
from core.whatsapp.screen import Control


# ── Is it the right person? ─────────────────────────────────────────────────

@pytest.mark.parametrize("asked, shown, fit", [
    ("mum", "Mum ❤️", EXACT), ("Jose", "José", EXACT), ("ışıl şule", "Işıl Şule", EXACT), ("Raju bhai", "Rajubhai", EXACT),
    ("Mum", "\u200eMum\u200f", EXACT), ("Юлия", "юлия", EXACT), ("漢字", "漢字", EXACT), ("❤️", "❤️", EXACT),
    ("Yusuf", "Yusuf Demir", PARTIAL), ("Yusuf Demir", "Yusuf", DIFFERENT), ("Mum", "Dad", DIFFERENT),
    ("Ann", "Anna", DIFFERENT), ("", "Mum", DIFFERENT), ("Mum", "", DIFFERENT),
    ("राजू", "रज", DIFFERENT), ("மணி", "மண", DIFFERENT),        # vowel signs make another name
    ("+91 98765 43210", "+91 98765-43210", EXACT), ("098765 43210", "+91 98765 43210", EXACT),
    ("+91 98765 43210", "+91 98765 43211", DIFFERENT), ("+91 98765 43210", "Raju", DIFFERENT),
])
def test_names_are_compared_the_way_people_mean_them(asked, shown, fit):
    assert names.compare(asked, shown) == fit


# ── Finding things in the window ────────────────────────────────────────────

def button(name, left, **more):
    return Control("button", name, left, 40, 40, 40, **more)


def window(header, title="Yusuf Demir", extra=()):
    """WhatsApp as the system describes it: chats on the left, the conversation on the right."""
    return [Control("text", "WhatsApp", 10, 8, 80, 16), button("Minimize", 1100, window=0), Control("button", "Calls", 0, 200, 40, 40),
            Control("edit", "Search or start a new chat", 60, 50, 300, 30),
            Control("listitem", "Mum yesterday Yusuf says hi", 60, 120, 300, 70), Control("text", "Mum", 120, 130, 60, 18),
            Control("text", title, 460, 42, 200, 20), Control("text", "last seen today", 460, 64, 100, 14),
            Control("button", "Voice call", 500, 500, 200, 40),              # a missed call among the messages
            Control("edit", "Type a message", 460, 760, 600, 40), *header, *extra]


NORMAL = [button("Video call", 900), button("Voice call", 950), button("Search", 1000), button("Menu", 1050)]


def test_the_conversation_and_its_buttons_are_found_by_layout():
    chat = screen.conversation(window(NORMAL))
    assert chat.title == "Yusuf Demir" and [b.left for b in chat.buttons][:4] == [900, 950, 1000, 1050]
    assert screen.call_button(chat, labels.VOICE).control.left == 950
    assert screen.call_button(chat, labels.VIDEO).control.left == 900
    assert screen.search_box(window(NORMAL)).name.startswith("Search")
    assert screen.conversation([]) is None and screen.search_box([]) is None
    assert screen.conversation(window([])[:6]) is None                       # no chat is open


@pytest.mark.parametrize("header", [NORMAL, NORMAL[2:]])
def test_a_missed_call_high_among_the_messages_does_not_hide_the_name(header):
    missed = Control("button", "Voice call", 455, 110, 73, 21)
    chat = screen.conversation(window(header, extra=[missed]))
    assert chat.title == "Yusuf Demir" and missed not in chat.buttons
    assert (screen.call_button(chat, labels.VOICE) is not None) == (header is NORMAL)


@pytest.mark.parametrize("video, voice", [
    ("Görüntülü arama", "Sesli arama"), ("Videollamada", "Llamada de voz"), ("Appel vidéo", "Appel vocal"),
    ("Videoanruf", "Sprachanruf"), ("Видеозвонок", "Аудиозвонок"), ("वीडियो कॉल", "वॉइस कॉल"), ("వీడియో కాల్", "వాయిస్ కాల్"),
    ("வீடியோ அழைப்பு", "குரல் அழைப்பு"), ("视频通话", "语音通话"), ("ビデオ通話", "音声通話"), ("영상 통화", "음성 통화"),
    ("Panggilan video", "Panggilan suara"), ("Cuộc gọi video", "Cuộc gọi thoại"), ("Chamada de vídeo", "Chamada de voz"),
    ("\u200eVideo call", "\u200eVoice call"), ("Start video call", "Start voice call"),
])
def test_call_buttons_are_known_in_many_languages(video, voice):
    assert labels.header_button(video) == labels.VIDEO and labels.header_button(voice) == labels.VOICE


def test_turkish_search_is_not_taken_for_a_call():
    """"Ara" means both "call" and "search"."""
    chat = screen.conversation(window([button("Görüntülü arama", 900), button("Ara", 1000), button("Menü", 1050)]))
    assert screen.call_button(chat, labels.VOICE) is None


def test_an_unknown_language_is_read_by_the_order_of_the_buttons():
    chat = screen.Chat("Mum", tuple(button(name, 900 + i) for i, name in enumerate(("Zed", "Zod", "Zud", "Zad"))))
    voice, video = screen.call_button(chat, labels.VOICE), screen.call_button(chat, labels.VIDEO)
    assert (voice.control.name, video.control.name, voice.by_layout) == ("Zod", "Zed", True)
    one = screen.call_button(screen.Chat("Mum", chat.buttons[:3]), labels.VOICE)
    assert one.kind == labels.CALL and one.control.name == "Zed"
    assert screen.call_button(screen.Chat("Mum", chat.buttons[:2]), labels.VOICE) is None      # only search and menu


def test_a_right_to_left_window_is_read_from_the_other_side():
    names_rtl = {"Video call": "مكالمة فيديو", "Voice call": "مكالمة صوتية", "Search": "بحث", "Menu": "القائمة"}
    mirrored = [Control(c.role, names_rtl.get(c.name, c.name), 1140 - c.right, c.top, c.width, c.height) for c in window(NORMAL)]
    chat = screen.conversation(mirrored)
    assert chat.title == "Yusuf Demir" and screen.call_button(chat, labels.VOICE).control.name == "مكالمة صوتية"


def test_only_one_kind_offered_never_becomes_the_other():
    chat = screen.Chat("Mum", (button("Video call", 900), button("Search", 950), button("Menu", 1000)))
    assert screen.call_button(chat, labels.VOICE) is None


def test_icons_work_without_any_name():
    assert labels.header_button("", "video-call") == labels.VIDEO and labels.header_button("", "search") == labels.OTHER
    assert labels.ends_call("Anruf beenden") and not labels.ends_call("Voice call ended")


# ── The steps, on a pretend WhatsApp ────────────────────────────────────────

class Pretend(Driver):
    """WhatsApp in memory. ``people`` maps a contact to the chat that opens for it."""

    label, key = "Pretend", "desktop"
    people, header, asks, refusal, readable = {}, NORMAL, (), "", True
    by_number = {}

    def __init__(self, settings, log=lambda t: None):
        super().__init__(settings, log)

    problem = classmethod(lambda cls, settings: "")
    allowed = lambda self: type(self).refusal
    running = lambda self: True
    done = []
    state = {}

    def show(self):
        self.done.append("show")

    def read(self):
        s = self.state
        controls = window(self.header, s["title"]) if s.get("title") else window([])[:4]
        found = [n for n in self.people if s.get("typed", "\0").lower() in n.lower()]
        controls += [Control("text", n, 120, 200 + 80 * i, 90, 18) for i, n in enumerate(found)]
        controls += [Control("menuitem" if a != "Start call" else "button", a, 700, 300 + 50 * i, 90, 30)
                     for i, a in enumerate(s.get("question", ()))]
        if s.get("ringing"):
            controls.append(Control("button", "End call", 600, 300, 60, 40, window=1))
        return controls if self.readable else []

    def press(self, control):
        self.done.append(control.name)
        if control.name in self.people:
            self.state["title"] = self.people[control.name]
        elif control.name == "End call":
            self.state["ringing"] = False
        elif self.asks and not self.state.get("question"):
            self.state["question"] = self.asks
        else:
            self.state.update(ringing=type(self).ring, question=())
        return True

    ring = True

    def search(self, box, text):
        assert box.name.startswith("Search")
        self.state["typed"] = text

    def open_first_result(self, box):
        self.done.append("enter")

    def open_number(self, number):
        self.done.append(number)
        self.state["title"] = self.by_number.get(number, self.state.get("title"))


@pytest.fixture
def phone(monkeypatch, private_files):
    """Pretend WhatsApp, with everything AURON says and asks written down."""
    private_files(settings_store, call_intents)
    settings_store.save_whatsapp({"search_wait": 2})
    from core.whatsapp import driver
    clock = NS(now=0.0)
    monkeypatch.setattr(driver, "time", NS(monotonic=lambda: clock.now, sleep=lambda s: setattr(clock, "now", clock.now + s)))
    for name, value in (("people", {"Mum": "Mum", "Yusuf Demir": "Yusuf Demir"}), ("done", []), ("state", {}), ("header", NORMAL),
                        ("asks", ()), ("refusal", ""), ("ring", True), ("by_number", {}), ("readable", True)):
        monkeypatch.setattr(Pretend, name, value)
    monkeypatch.setattr(calls, "drivers", lambda: [Pretend])
    monkeypatch.setattr(calls, "_last_used", "")
    book = {}
    monkeypatch.setattr(call_intents, "_contacts", lambda: book)
    asked = []

    def ask(key, title, detail, run):
        asked.append(NS(title=title, detail=detail, run=run))
        return "[CONFIRMATION_PENDING]"
    monkeypatch.setattr(confirm, "request", ask)
    told = []

    def call(who, kind="voice", **more):
        reply = calls.start(who, kind, say=told.append, log=lambda t: None, **more)
        for thread in threading.enumerate():
            if thread.name.startswith("AURON-WhatsApp"):
                thread.join(10)
        return reply
    return NS(call=call, told=told, asked=asked, done=Pretend.done, state=Pretend.state, book=book)


def test_a_voice_call_is_placed_and_needs_no_comment(phone):
    assert phone.call("mum") == "Opening WhatsApp for a voice call with mum."
    assert phone.done == ["show", "Mum", "Voice call"] and phone.told == phone.asked == []
    assert calls.hang_up() == "I ended the WhatsApp call."
    assert "can't see a WhatsApp call" in calls.hang_up()


def test_video_only_when_asked_for(phone):
    phone.call("Mum", "video")
    assert phone.done[-1] == "Video call"
    phone.state["ringing"] = False
    phone.call("Mum", "whatever the AI sent")
    assert phone.done[-1] == "Voice call"


def test_an_open_chat_is_used_as_it_is(phone):
    phone.state["title"] = "Mum"
    phone.call("Mum")
    assert phone.done == ["show", "Voice call"]


def test_the_phone_rings_after_auron_has_spoken(phone):
    order = []
    phone.call("Mum", wait_until_said=lambda: order.append(list(phone.done)) or threading.Event().wait(0.3) or order.append(list(phone.done)))
    assert "Voice call" not in order[-1] and phone.done[-1] == "Voice call"


def test_a_first_name_is_enough_when_nobody_else_has_it(phone):
    phone.call("Yusuf")
    assert phone.done[-1] == "Voice call" and not phone.asked


def test_two_people_with_that_name_means_asking(phone):
    Pretend.people["Yusuf Kaya"] = "Yusuf Kaya"
    phone.call("Yusuf")
    assert "Voice call" not in phone.done
    assert "Yusuf Demir, Yusuf Kaya" in phone.asked[0].detail and "haven't called" in phone.told[0]
    assert phone.asked[0].run() == "Calling Yusuf Demir." and phone.done[-1] == "Voice call"


def test_a_different_chat_is_never_called_without_asking(phone, monkeypatch):
    Pretend.people["Mum"] = "Mum's Boss"
    Pretend.people["Dad"] = "Uncle"
    phone.call("Dad", "video")
    assert "Video call" not in phone.done and phone.asked[0].title == "Video call Uncle?"
    phone.state["title"] = "Somebody else"                  # the user went to another chat meanwhile
    assert "is not open any more" in phone.asked[0].run() and "Video call" not in phone.done
    settings_store.save_whatsapp({"verify_contact": False})
    phone.call("Dad")
    assert phone.done[-1] == "Voice call"


def test_somebody_elses_mum_is_not_mum(phone):
    Pretend.people.pop("Mum")
    Pretend.people["Ahmed Mum"] = "Ahmed Mum"
    phone.call("Mum")
    assert "Voice call" not in phone.done and "closest chat" in phone.asked[0].detail


def test_nobody_found_or_nothing_offered_is_said(phone):
    phone.call("Zed")
    assert phone.told == ["I didn't call Zed: I couldn't find Zed in your WhatsApp contacts."]
    Pretend.header = NORMAL[2:]
    phone.call("Mum")
    assert "offers no voice call" in phone.told[1] and "Voice call" not in phone.done
    Pretend.readable = False
    phone.call("Mum")
    assert "couldn't find WhatsApp's search box" in phone.told[2]


def test_a_saved_number_opens_the_chat(phone):
    phone.book.update({"Raju": "98765 43210"})
    Pretend.by_number.update({"919876543210": "+91 98765 43210"})
    phone.call("raju")
    assert phone.done == ["show", "919876543210", "Voice call"]


def test_a_number_from_a_similar_name_is_not_trusted(phone):
    phone.book.update({"Rani": "98765 43210"})
    Pretend.by_number.update({"919876543210": "+91 98765 43210"})
    phone.call("Mani")
    assert "Voice call" not in phone.done and len(phone.asked) == 1


def test_a_number_without_whatsapp_is_said(phone):
    phone.state["title"] = "Mum"
    phone.call("+44 7700 900123")
    assert "did not open a chat" in phone.told[0] and "Voice call" not in phone.done


@pytest.mark.parametrize("asks, pressed", [(("Voice call", "Video call"), "Video call"), (("Start call",), "Start call")])
def test_whatsapps_own_question_is_answered(phone, asks, pressed):
    Pretend.header, Pretend.asks = [button("Call", 900), *NORMAL[2:]], asks
    phone.call("Mum", "video")
    assert phone.done[-2:] == ["Call", pressed] and phone.state["ringing"] and phone.told == []


def test_an_unseen_call_is_not_claimed(phone):
    Pretend.ring = False
    phone.call("Mum")
    assert "can't see the call" in phone.told[0]


def test_no_second_call_on_top_of_one(phone):
    phone.state["ringing"] = True
    phone.call("Mum")
    assert "already going on" in phone.told[0]
    with calls._busy:
        assert "still placing" in phone.call("Mum")


def test_computer_control_off_stops_it_before_anything_opens(phone):
    Pretend.refusal = "Computer control is off."
    assert phone.call("Mum") == "Computer control is off." and phone.done == []
    assert calls.hang_up() == "Computer control is off."
    assert phone.call("  ") == "Who should I call on WhatsApp?"


def test_an_unexpected_error_is_reported_and_the_next_call_works(phone, monkeypatch):
    monkeypatch.setattr("core.telemetry.log_failure", lambda *a, **k: None)
    monkeypatch.setattr(Pretend, "show", lambda self: 1 / 0)
    phone.call("Mum")
    assert "ZeroDivisionError" in phone.told[0] and not calls._busy.locked()


# ── Which way, the check, the settings ──────────────────────────────────────

class Web(Pretend):
    label, key = "Pretend Web", "web"


def test_the_way_follows_the_settings(phone, monkeypatch):
    monkeypatch.setattr(calls, "drivers", lambda: [Pretend, Web])
    settings = settings_store.load_whatsapp()
    assert calls.choose(settings) is Pretend and calls.choose({**settings, "transport": "web"}) is Web
    monkeypatch.setattr(Pretend, "problem", classmethod(lambda cls, s: "" if cls is Web else "it isn't installed"))
    assert calls.choose(settings) is Web
    with pytest.raises(WhatsAppError, match="isn't installed"):
        calls.choose({**settings, "transport": "desktop"})
    settings_store.save_whatsapp({"transport": "desktop"})
    assert "isn't installed" in phone.call("Mum")
    ok, report = calls.check(settings)
    assert ok and "✕ It isn't installed" in report and "Calls go through Pretend Web." in report


def test_the_check_calls_nobody(phone):
    phone.state["title"] = "Mum"
    ok, report = calls.check(settings_store.load_whatsapp())
    assert ok and "Voice call button found" in report and phone.done == ["show"]
    Pretend.header = NORMAL[2:]
    ok, report = calls.check(settings_store.load_whatsapp())
    assert not ok and "Buttons beside the chat's name: Search, Menu" in report
    Pretend.refusal = "Computer control is off."
    assert "Computer control is off" in calls.check(settings_store.load_whatsapp())[1]


def test_this_system_has_its_own_drivers_and_the_web():
    assert calls.drivers()[-1].key == "web"
    for driver in calls.drivers():
        assert isinstance(driver.problem(settings_store.WHATSAPP_DEFAULTS), str)


def test_unusable_settings_fall_back(private_files):
    private_files(settings_store)
    assert settings_store.load_whatsapp() == settings_store.WHATSAPP_DEFAULTS
    settings_store.save_whatsapp({"transport": "pigeon", "launch_wait": "soon", "search_wait": 999, "app_name": " ", "verify_contact": "no"})
    assert settings_store.load_whatsapp() == {**settings_store.WHATSAPP_DEFAULTS, "search_wait": 30.0}


# ── The AI's tool ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("contact, request_, yes", [
    ("Mum", "could you ring mum on whatsapp for me", True), ("Yusuf", "video call yusuf please", True),
    ("+91 98765 43210", "call 91 9876543210 on whatsapp", True), ("राजू", "राजू को कॉल करें", True),
    ("Raju", "summarise the page about Raju", False), ("Raju", "call him back", False), ("Raju", "", False), ("", "call", False),
])
def test_only_what_the_user_said_counts_as_asking(contact, request_, yes):
    assert action.asked_for(contact, request_) is yes


def test_the_tool_calls_and_hangs_up(monkeypatch):
    seen = []
    monkeypatch.setattr(calls, "start", lambda contact, kind, **more: seen.append((contact, kind)) or "OPENING")
    monkeypatch.setattr(calls, "hang_up", lambda: "ENDED")
    assert action.whatsapp_call({"contact": "Mum", "call_type": "video"}) == "OPENING" and seen == [("Mum", "video")]
    assert action.whatsapp_call({"action": "hangup"}) == "ENDED"
