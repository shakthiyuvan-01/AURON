"""Notifications on the phone: when they are asked for, what they say, and who reports the end. Nothing reaches ntfy.sh."""
import asyncio
from types import SimpleNamespace as NS

import pytest
import requests

import assistant_kit
import window_kit
from core import confirm, phone_notify as pn, settings_store, task_agent
from core.assistant import live_tools
from core.tasks import desktop


@pytest.fixture()
def posts(monkeypatch):
    """Every notification as (title, message); ``posts.answers`` holds what ntfy says, 200 when empty."""
    class Posts(list):
        answers = []
    made = Posts()
    made.answers = []

    def post(url, json, timeout):
        assert url == "https://ntfy.sh"
        answer = made.answers.pop(0) if made.answers else 200
        if isinstance(answer, Exception):
            raise answer
        made.append((json["title"], json["message"]))
        made.topic = json["topic"]
        return NS(ok=answer < 400, status_code=answer)
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(pn, "threading", NS(Thread=window_kit.SameThread))
    return made


@pytest.fixture()
def phone(posts, monkeypatch):
    monkeypatch.setattr(pn, "topic", lambda: "auron-test-name")
    return posts


# ── the request ──

@pytest.mark.parametrize("said, left", [
    ("Write a report about solar power and notify me when it's done", "Write a report about solar power"),
    ("write a poem and notify me after it completed to my phone", "write a poem"),
    ("Research laptops, then send me a notification on my phone once you're finished.", "Research laptops."),
    ("notify me when it\u2019s done: summarise my notes", "summarise my notes"),
    ("write a poem and send a notification to my phone", "write a poem"),
    ("write a poem, then send a push notification when it's ready", "write a poem"),
    ("write a poem and when it's done send a notification", "write a poem"),
    ("when it's done notify me", ""),
    ("ok auron, notify me when the task is complete", ""),
    ("make a plan and let me know on my phone", "make a plan"),
])
def test_the_wish_is_taken_out_of_the_request(said, left):
    asked, request = pn.split(said)
    assert asked and request.strip(" :") == left


@pytest.mark.parametrize("said", [
    "write a report about solar power", "notify me when Ravi writes", "tell me when it's done",
    "write it but don't notify me when it's done", "what is a push notification", "how do I send a notification?", "", None,
])
def test_other_requests_stay_as_they_are(said):
    assert pn.split(said) == (False, said or "")


# ── the name and the text ──

def test_names():
    assert pn.new_topic() != pn.new_topic() and pn.clean_topic(pn.new_topic())
    assert pn.clean_topic(" https://ntfy.sh/auron-abcd ") == "auron-abcd"
    for bad in ("", "short", "has space in it", "x" * 65):
        with pytest.raises(ValueError):
            pn.clean_topic(bad)
    assert pn.phone_link("auron-abcd") == pn.PHONE_PAGE + "#auron-abcd"


def test_the_name_is_saved_encrypted(private_files):
    private_files(settings_store)
    assert pn.topic() == ""
    settings_store.save_phone_topic("auron-secret-name")
    assert pn.topic() == "auron-secret-name"
    assert "auron-secret-name" not in settings_store.API_FILE.read_text()
    settings_store.save_phone_topic("")
    assert pn.topic() == ""


def test_a_summary_is_short_plain_text():
    assert pn.summary("# Done\n**Paris** is [here](https://x.y).\n```py\nprint(1)\n```") == "Done Paris is here."
    assert pn.summary("One two three. " * 60).endswith("three.") and len(pn.summary("One two three. " * 60)) <= 400
    assert pn.summary("word " * 200).endswith("word…")


# ── sending ──

def test_sending_tries_again_only_when_that_can_help(phone):
    waits = []
    phone.answers = [requests.ConnectionError("proxy secret"), 503, 200]
    assert pn.push("T", "text", wait=waits.append) == "" and waits == [3, 15] and phone.topic == "auron-test-name"
    phone.answers = [429]
    assert "Try again later" in pn.push("T", "x", wait=waits.append)
    phone.answers = [403]
    assert "HTTP 403" in pn.push("T", "x", wait=waits.append) and len(waits) == 2
    phone.answers = [requests.ConnectionError("proxy secret")] * 3
    problem = pn.push("T", "x", wait=waits.append)
    assert "could not be reached" in problem and "secret" not in problem


def test_the_log_says_how_it_went(phone):
    log = []
    pn.send("T", "x", log.append)
    phone.answers = [403]
    pn.send("T", "x", log.append)
    assert log[0] == "SYS: Notification sent to your phone." and log[1].startswith("ERR: No notification")


def test_nothing_is_sent_without_a_name(posts, monkeypatch):
    monkeypatch.setattr(pn, "topic", lambda: "")
    assert pn.push("T", "x") == pn.NOT_SET_UP and posts == []


# ── a request in the chat ──

@pytest.fixture()
def live(monkeypatch, private_files):
    live = assistant_kit.make(monkeypatch, private_files)
    live.asked = []

    async def answer(text):
        live.asked.append(text)
        return "replied", "Solar power is cheap."
    live._answer = answer
    return live


def say(live, text):
    asyncio.run(live._process_text_chat(text))


def test_the_reply_goes_to_the_phone_only_when_asked(live, phone):
    say(live, "write about solar power")
    assert phone == []
    say(live, "write about solar power and notify me when it's done")
    assert live.asked == ["write about solar power"] * 2
    assert phone == [("write about solar power", "Solar power is cheap.")] and pn.current() is None


def test_a_failure_is_reported_as_one(live, phone):
    async def answer(text):
        return "failed", "no internet"
    live._answer = answer
    say(live, "write a poem and notify me when it's done")
    assert phone == [("Not finished: write a poem", "no internet")]


def test_work_that_goes_on_reports_by_itself(live, phone):
    async def answer(text):
        pn.hand_over()
        return "replied", "Started."
    live._answer = answer
    say(live, "research laptops and notify me when it's done")
    assert phone == []


def test_without_a_phone_the_work_is_still_done(live, posts, monkeypatch):
    monkeypatch.setattr(pn, "topic", lambda: "")
    say(live, "write a poem and notify me when it's done")
    assert live.asked == ["write a poem"] and live.spoken == [pn.NOT_SET_UP] and posts == []


def test_asking_afterwards_marks_the_running_task(live, phone, monkeypatch):
    running = [{"title": "Research laptops"}]
    monkeypatch.setattr(desktop, "engine", lambda: NS(notify_phone=lambda: running[0] if running else None))
    say(live, "notify me when it's done")
    assert "Research laptops" in live.spoken[-1] and live.asked == []
    running.clear()
    say(live, "notify me when it's done")
    assert "Nothing is running" in live.spoken[-1]


def test_a_tool_knows_about_the_wish(phone, monkeypatch):
    """Tools run in another thread, where the wish must arrive with them."""
    monkeypatch.setitem(live_tools.HANDLERS, "probe", lambda app, args: "yes" if pn.hand_over() else "no")
    tools = live_tools.LiveTools(NS())

    async def run():
        with pn.following(pn.Notice("x")) as notice:
            inside = await tools.call("probe", {})
        return inside, notice.handed_over, await tools.call("probe", {})
    inside, handed_over, outside = asyncio.run(run())
    assert "yes" in str(inside) and handed_over and "no" in str(outside)


# ── work that goes on after the reply ──

def test_background_tasks_report_their_end(phone, monkeypatch):
    monkeypatch.setattr(desktop, "_call", lambda *a, **k: None)
    task = {"id": "1", "title": "Laptops", "deliver": "silent", "result": "Buy the X1.", "report": "", "error": ""}
    desktop._notify("done", task, "")
    assert phone == []
    desktop._notify("done", {**task, "phone": True}, "")
    desktop._notify("failed", {**task, "phone": True, "error": "No quota."}, "")
    assert phone == [("Done: Laptops", "Buy the X1."), ("Not finished: Laptops", "No quota. Some parts were completed.")]


def test_a_question_on_screen_is_sent_and_then_its_result(phone, monkeypatch):
    monkeypatch.setattr(confirm, "threading", NS(Thread=window_kit.SameThread))
    confirm.bind(lambda *a: None, lambda: None)
    try:
        for run, end in ((lambda: "Sent.", ("mail Ravi", "Sent.")),
                         (lambda: 1 / 0, ("Not finished: mail Ravi", "Send mail? division by zero"))):
            phone.clear()
            with pn.following(pn.Notice("mail Ravi")) as notice:
                confirm.request("mail", "Send mail?", "To Ravi", run)
            assert notice.handed_over and phone[0][0] == "AURON needs you: mail Ravi" and "90 seconds" in phone[0][1]
            confirm.resolve(True)
            assert phone[1:] == [end]
        phone.clear()
        confirm.request("mail", "Send mail?", "To Ravi", lambda: "Sent.")
        confirm.resolve(True)
        assert phone == []
    finally:
        confirm.bind(None, None)


@pytest.mark.parametrize("status, title", [("done", "Done: x"), ("asked", "AURON needs you: x"),
                                          ("failed", "Not finished: x"), ("stopped", None)])
def test_screen_tasks_report_their_end(phone, monkeypatch, status, title):
    from core import mouse_control
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: True)
    monkeypatch.setattr(task_agent, "is_running", lambda: False)
    monkeypatch.setattr(task_agent, "_current", {})
    monkeypatch.setattr(task_agent, "_status", lambda text: None)
    monkeypatch.setattr(task_agent, "TaskAgent", lambda *a, **k: NS(run=lambda: task_agent.TaskResult(status, "The end.")))
    monkeypatch.setattr(task_agent, "threading", NS(Thread=window_kit.SameThread))
    with pn.following(pn.Notice("x")):
        task_agent.start("x", log=lambda line: None)
    assert phone == ([(title, "The end.")] if title else [])


# ── the settings widget ──

def test_connecting_and_turning_off(private_files, monkeypatch, qapp, posts):
    from core.ui import phone_alerts
    window_kit.isolate(private_files, monkeypatch)
    private_files(settings_store)
    window_kit.threads(monkeypatch, phone_alerts)
    w = phone_alerts.PhoneAlerts()
    changes = []
    w.changed.connect(lambda: changes.append(w.is_on))
    assert not w.is_on and w._off.isHidden() and "off" in w._note.text()
    w._name.setText("bad")
    w._test.click()
    assert "8 characters" in w._note.text() and posts == []
    w._name.setText("auron-my-phone")
    posts.answers = [403]
    w._test.click()
    assert "HTTP 403" in w._note.text() and not w.is_on
    w._test.click()
    assert w.is_on and posts.topic == "auron-my-phone" and "Sent" in w._note.text()
    again = phone_alerts.PhoneAlerts()
    assert again._name.text() == "auron-my-phone" and "are on" in again._note.text()
    w._off.click()
    assert not w.is_on and changes == [True, False]
    w.deleteLater()
    again.deleteLater()
