"""Face-lock storage tests (no camera or model download needed)."""
import json

import numpy as np
import pytest

from core import face_lock as fl


@pytest.fixture(autouse=True)
def _tmp_store(tmp_path, monkeypatch):
    monkeypatch.setenv("AURON_FACE_LOCK_DIR", str(tmp_path))


def test_no_password_works_until_the_owner_sets_one():
    assert not fl.password_is_set() and fl.lock_mode() == "off"
    assert not fl.check_password("") and not fl.check_password("anything")


def test_built_in_password_of_earlier_versions_no_longer_counts():
    fl._password_file().write_text(json.dumps(
        {"salt": fl._RETIRED_SALT, "hash": "00" * 32, "iterations": 1}))
    assert not fl.password_is_set()


def test_password_is_stored_as_a_hash():
    fl.set_password("new-secret")
    assert "new-secret" not in fl._password_file().read_text()
    assert fl.check_password("new-secret")
    assert not fl.check_password("new-secret ")


def test_lock_needs_a_password_and_the_current_one_to_change():
    for bad in (("password",), ("face", "short", "short"), ("password", "secret-1", "secret-2")):
        with pytest.raises(ValueError):
            fl.set_lock(*bad)
        assert fl.lock_mode() == "off"
    fl.set_lock("password", "secret-1", "secret-1")
    assert fl.lock_mode() == "password"
    for current in ("", "wrong"):
        with pytest.raises(ValueError):
            fl.set_lock("off", current=current)
        with pytest.raises(ValueError):
            fl.set_lock("password", "stranger", "stranger", current=current)
    fl.set_lock("face", current="secret-1")
    assert fl.lock_mode() == "face" and fl.check_password("secret-1")
    fl.set_lock("off", current="secret-1")
    assert fl.lock_mode() == "off"


def _qt():
    pytest.importorskip("PyQt6.QtWidgets")
    pytest.importorskip("PyQt6.QtWebEngineWidgets")   # must load before any QApplication
    from PyQt6.QtWidgets import QApplication
    global _app            # Qt crashes if its application object is collected
    _app = QApplication.instance() or QApplication([])
    return _app


def test_lock_screen_opens_only_with_the_password(monkeypatch):
    app = _qt()
    from core.face_lock_ui import FaceLockOverlay
    fl.set_lock("password", "secret-1", "secret-1")
    ov, opened = FaceLockOverlay(None, "password"), []
    monkeypatch.setattr(ov, "_start_worker", lambda: pytest.fail("password lock used the camera"))
    ov.unlocked.connect(opened.append)
    ov.start()
    ov._pw.setText("wrong")
    ov._submit_password()
    assert not ov._finished
    ov._pw.setText("secret-1")
    ov._submit_password()
    assert ov._finished
    from PyQt6.QtTest import QTest
    QTest.qWait(600)
    assert opened == ["password"]
    app.processEvents()


def test_a_stranger_cannot_record_their_face_first(monkeypatch):
    _qt()
    from core.face_lock_ui import FaceLockOverlay
    fl.set_lock("face", "secret-1", "secret-1")
    ov, scans = FaceLockOverlay(None, "face"), []
    monkeypatch.setattr(ov, "_start_worker", lambda: scans.append(1))
    ov.start()
    assert not scans
    ov._pw.setText("secret-1")
    ov._submit_password()
    assert scans == [1] and not ov._finished


def test_enrollment_round_trip_and_reset():
    assert not fl.is_enrolled()
    samples = [np.random.rand(128).astype(np.float32) for _ in range(3)]
    fl.save_enrollment(samples)
    loaded = fl.load_enrollment()
    assert loaded.shape == (3, 128)
    assert fl.reset_face() and not fl.is_enrolled()


def test_similarity_prefers_enrolled_face():
    rng = np.random.default_rng(0)
    me = rng.normal(size=128).astype(np.float32)
    enrolled = np.stack([me + rng.normal(scale=0.1, size=128) for _ in range(4)]).astype(np.float32)
    stranger = rng.normal(size=128).astype(np.float32)
    assert fl.similarity(me, enrolled) > fl.MATCH_THRESHOLD
    assert fl.similarity(stranger, enrolled) < fl.MATCH_THRESHOLD


def test_one_odd_sample_cannot_let_a_stranger_in():
    rng = np.random.default_rng(1)
    me = rng.normal(size=128).astype(np.float32)
    stranger = rng.normal(size=128).astype(np.float32)
    enrolled = np.stack([me] * 9 + [stranger])     # one bad sample slipped in
    assert fl.similarity(stranger, enrolled) < fl.MATCH_THRESHOLD


def test_unreadable_enrollment_fails_closed():
    fl._face_file().write_bytes(b"not a numpy file")
    assert fl.is_enrolled()
    assert fl.load_enrollment() is None   # the lock screen then refuses face unlock


def test_old_enrollment_is_never_trusted():
    fl._legacy_face_file().write_bytes(b"v1")
    assert not fl.is_enrolled()


def test_inconsistent_enrollment_is_rejected():
    rng = np.random.default_rng(2)
    a, b = rng.normal(size=128), rng.normal(size=128)
    assert fl.enrollment_is_consistent([a + rng.normal(scale=0.1, size=128) for _ in range(6)])
    assert not fl.enrollment_is_consistent([a, b, a, b, a, b])
