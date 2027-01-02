"""A task on screen is only called done after a separate look at the screen."""
import json
from types import SimpleNamespace as NS

import pytest

from core import mouse_control, screen_check
from core.screen_check import Verdict
from core.task_agent import Observation, TaskAgent

DONE = json.dumps({"action": "done", "summary": "The note is saved"})
ENTER = json.dumps({"action": "press", "keys": "enter"})


@pytest.fixture(autouse=True)
def computer_control(monkeypatch):
    monkeypatch.setattr(mouse_control, "is_enabled", lambda: True)


def run(replies, verdicts, **kw):
    """The result, what the agent was asked each time, and the looks that were checked."""
    replies, verdicts, prompts, checked, looks = list(replies), list(verdicts), [], [], []

    def observe():
        looks.append(Observation(title=f"look {len(looks) + 1}", image_b64="x"))
        return looks[-1]

    def check(task, history, obs):
        checked.append(obs.title)
        return verdicts.pop(0)
    agent = TaskAgent("write a note", observe=observe, check=check, act=NS(press=lambda keys: "press ok"),
                      decide=lambda prompt, _image: prompts.append(prompt) or replies.pop(0),
                      settle=None, pause=0, watch_esc=False, **kw)
    return agent.run(), prompts, checked


def test_done_is_checked_on_a_fresh_look():
    result, _prompts, checked = run([DONE], [Verdict("yes")])
    assert (result.status, result.message) == ("done", "The note is saved") and checked == ["look 2"]


def test_what_is_missing_goes_back_to_the_agent_which_finishes_it():
    result, prompts, checked = run([DONE, ENTER, DONE], [Verdict("no", "The title is empty."), Verdict("yes")])
    assert result.status == "done" and result.steps == 1 and len(checked) == 2
    assert "The title is empty." in prompts[1] and "Never send, submit" in prompts[1]
    assert "The title is empty." not in prompts[0]


def test_the_user_hears_what_the_check_still_misses():
    result, _prompts, checked = run([DONE, DONE], [Verdict("no", "a"), Verdict("no", "The title is empty.")])
    assert result.status == "unsure" and "The title is empty." in result.message and len(checked) == 2


def test_what_the_screen_cannot_show_is_done_but_said():
    result, _prompts, _checked = run([DONE], [Verdict("unknown", "the screen doesn't show it")])
    assert result.status == "done"
    assert result.message == ("The note is saved. I couldn't confirm it on the screen, because the screen doesn't "
                              "show it.")


def test_stopping_during_the_check_stops_the_task():
    import threading
    stop = threading.Event()
    agent = TaskAgent("x", observe=Observation, decide=lambda *_: DONE, act=NS(), settle=None, pause=0,
                      watch_esc=False, stop=stop, check=lambda *_: stop.set() or Verdict("yes"))
    assert agent.run().status == "stopped"


@pytest.mark.parametrize("reply, verdict", [
    ('{"seen":"Saved","finished":"yes","missing":""}', Verdict("yes")),
    ('Sure!\n```json\n{"finished": true}\n```', Verdict("yes")),
    ('{"finished":"No","missing":"The subject\\n is empty"}', Verdict("no", "The subject is empty")),
    ('{"finished":"no","missing":"none."}', Verdict("unknown", "the screen doesn't show it")),
    ('{"finished":"no"}', Verdict("unknown", "the screen doesn't show it")),
    ('{"finished":"unknown"}', Verdict("unknown", "the screen doesn't show it")),
    ("It looks fine to me.", Verdict("unknown", "the check gave no clear answer")),
])
def test_reading_the_answer(reply, verdict):
    assert screen_check.read(reply) == verdict


def test_the_check_sees_the_task_the_record_and_the_screen_but_not_the_claim():
    asked = []
    obs = Observation(title="Notes", app="notepad", image_b64="PIC", elements_text="1: button 'Save {all}'")
    verdict = screen_check.check("write {a} note", ["1. Press enter -> ok"], obs,
                                 lambda prompt, image: asked.append((prompt, image)) or '{"finished":"yes"}')
    prompt, image = asked[0]
    assert verdict == Verdict("yes") and image == "PIC"
    for part in ("write {a} note", "1. Press enter -> ok", "Notes", "'Save {all}'", '{"seen":'):
        assert part in prompt


def test_a_check_that_cannot_be_made_does_not_undo_the_work():
    def broken(*_a):
        raise RuntimeError("quota")
    assert screen_check.check("x", [], Observation(image_b64="PIC"), broken).finished == "unknown"
    assert screen_check.check("x", [], Observation(), broken).why == "I couldn't take a picture of the screen"
