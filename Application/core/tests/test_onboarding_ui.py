"""The welcome setup shown on the first start, step by step."""
from types import SimpleNamespace

import pytest
from PyQt6.QtWidgets import QLineEdit

import window_kit
from core.providers import manager
from core.ui import third_api_overlay
from core import kokoro_setup, onboarding as ob, onboarding_ui as page, third_api, user_profile as up


@pytest.fixture()
def app(private_files, monkeypatch, qapp):
    folder = window_kit.isolate(private_files, monkeypatch)
    window_kit.threads(monkeypatch, page)
    monkeypatch.setattr(page.QTimer, "singleShot", lambda *a: None)
    calls = SimpleNamespace(folder=folder, error=None, keys=[])

    def check(key):
        calls.keys.append(key)
        if calls.error:
            raise calls.error
    window_kit.threads(monkeypatch, third_api_overlay)
    monkeypatch.delenv("SANDBASE_API_KEY", raising=False)
    monkeypatch.setattr(manager, "get_provider", lambda name: SimpleNamespace(check=check))
    return calls


@pytest.fixture()
def setup(app, qapp):
    w = page.OnboardingOverlay()
    w.done = []
    w.finished.connect(w.done.append)
    yield w
    w.hide()
    w.deleteLater()
    qapp.processEvents()


def test_the_whole_setup_saves_what_was_entered(setup, app):
    from core.safe_store import read_json
    w = setup
    w._k_gem.setText("AIza" + "x" * 35)
    w._k_xk.setText("xk-1")
    w._on_next()                          # keys -> third API
    w._on_next()                          # -> about you
    w._on_next()
    assert w._stack.currentIndex() == 2 and "enter your name" in w._status.text()
    w._f_name.setText("Asha Rao")
    w._f_city.setText("Hyderabad")
    w._f_hobbies.setPlainText("chess, tea")
    w._news_boxes[0].setChecked(True)
    w._f_news_other.setText("Space")
    w._on_next()
    w._c_chat.click()
    assert w._c_chat.isChecked() and not w._c_smart.isChecked()
    w._on_next()
    w._on_next()                          # lock stays off -> phone
    assert "ntfy" in " ".join(t.text() for t in w._stack.currentWidget().findChildren(page.QLabel))
    w._on_next()                          # phone stays off -> summary
    assert "off" in w._sum_rows[5].text()
    assert w._next.text() == "ENTER AURON" and "Asha Rao" in w._sum_rows[2].text()
    assert "Hyderabad" in w._sum_rows[2].text() and "✓ added" in w._sum_rows[0].text()
    w._on_next()
    assert w.done and not ob.needs_onboarding()
    assert not third_api.should_ask()     # skipped here, so the dialog for older installs stays away
    saved = up.load_profile()
    assert saved["name"] == "Asha Rao" and up.personality() == "conversational" and up.hobbies() == ["chess", "tea"]
    assert "Space" in up.news_interests() and read_json(ob.API_FILE)["gemini_api_key"].startswith("AIza")


def test_missing_keys_warn_once(setup):
    setup._on_next()
    assert setup._stack.currentIndex() == 0 and "Press NEXT again" in setup._status.text()
    setup._on_next()
    assert setup._stack.currentIndex() == 1
    setup._go(0)
    assert setup._back.isHidden()


def test_show_keys_and_the_optional_provider(setup):
    setup._toggle_show_keys(True)
    assert setup._k_gem.echoMode() == QLineEdit.EchoMode.Normal
    setup._toggle_show_keys(False)
    assert setup._k_other.echoMode() == QLineEdit.EchoMode.Password
    setup._on_other_changed(len(ob.OTHER_PROVIDERS) - 1)
    assert ob.OTHER_PROVIDERS[-1]["url"] in setup._other_link.text()


def test_a_third_api_key_is_tried_before_it_is_kept(setup, app):
    setup._go(1)
    setup._on_next()                          # no key: the step can be skipped
    assert setup._stack.currentIndex() == 2 and app.keys == []
    setup._go(1)
    app.error = OSError("offline")
    setup._api._key.setText("sb-1")
    setup._on_next()
    assert setup._stack.currentIndex() == 1 and "did not answer" in setup._api._note.text()
    assert not third_api.has_key()
    app.error = None
    setup._api._button.click()
    assert third_api.DONE in setup._api._note.text() and app.keys == ["sb-1", "sb-1"]
    assert third_api.has_key() and third_api.take_news()
    setup._on_next()
    assert setup._stack.currentIndex() == 2
    setup._refresh_summary()
    assert "<br>connected" in setup._sum_rows[1].text()


@pytest.mark.parametrize("ready, installable, state", [(True, True, "ready"), (False, False, "unavailable")])
def test_voice_needs_no_download(setup, monkeypatch, ready, installable, state):
    monkeypatch.setattr(kokoro_setup, "can_install", lambda: installable)
    monkeypatch.setattr(kokoro_setup, "is_ready", lambda: ready)
    setup._start_voice()
    assert setup._voice_state == state and setup._voice_strip.isHidden()


def test_voice_download_progress_failure_and_retry(setup, monkeypatch):
    monkeypatch.setattr(kokoro_setup, "can_install", lambda: True)
    monkeypatch.setattr(kokoro_setup, "is_ready", lambda: False)
    result = {"ok": False}

    def download(report):
        report(SimpleNamespace(total_bytes=100, fraction=0.5, text=lambda: "half way", stage="No internet."))
        assert setup._voice_bar.value() == 500 and setup._voice_text.text() == "half way"
        return result["ok"]
    monkeypatch.setattr(kokoro_setup, "download", download)
    setup._start_voice()
    assert setup._voice_state == "failed" and setup._voice_text.text().startswith("No internet. AURON will use its online")
    setup._go(6)
    assert "not downloaded" in setup._sum_voice.text() and not setup._sum_voice_retry.isHidden()
    result["ok"] = True
    setup._voice_state = "failed"
    setup._sum_voice_retry.click()
    assert setup._voice_state == "ready" and "offline voice ready" in setup._sum_voice.text()
    setup._on_voice_progress(SimpleNamespace())       # late news after it finished is ignored


def test_a_lock_needs_two_equal_passwords(setup, app):
    from core import face_lock
    w = setup
    w._f_name.setText("Asha")
    w._go(4)
    w._lock_combo.setCurrentIndex(w._lock_combo.findData("password"))
    w._on_next()
    assert "characters or more" in w._status.text()
    w._lock_pw.setText("correct horse")
    w._on_next()
    assert "don't match" in w._status.text()
    w._lock_pw2.setText("correct horse")
    w._on_next()                          # -> phone
    w._on_next()                          # -> summary
    w._on_next()
    assert w.done and face_lock.lock_mode() == "password" and face_lock.check_password("correct horse")
    again = page.OnboardingOverlay()
    assert not again._lock_combo.isEnabled() and again._lock_problem() == ""
    again.deleteLater()


def test_a_failed_save_keeps_the_setup_open(setup, monkeypatch):
    def full(*a):
        raise OSError("disk is full")
    monkeypatch.setattr(ob, "save_keys", full)
    setup._f_name.setText("Asha")
    setup._finish()
    assert setup._status.text() == "Could not save: disk is full" and setup.done == []


def test_answers_are_filled_in_again_after_a_reset(app, qapp):
    up.save_profile({"name": "Asha", "location": {"city": "Pune"}, "hobbies": ["tea"], "news_interests": ["Space"],
                     "personality": "conversational"})
    up.reset_profile()
    w = page.OnboardingOverlay()
    assert (w._f_name.text(), w._f_city.text(), w._f_hobbies.toPlainText()) == ("Asha", "Pune", "tea")
    assert w._personality == "conversational" and "Space" in w._news()
    w.deleteLater()
