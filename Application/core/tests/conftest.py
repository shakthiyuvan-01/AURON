"""Tests never touch this computer's real credential store, keys or lock."""
import pytest


@pytest.fixture(autouse=True)
def _private_secrets(tmp_path_factory, monkeypatch):
    from core import secret_store
    folder = tmp_path_factory.mktemp("secrets")
    monkeypatch.setattr(secret_store, "_vaults",
                        lambda: [secret_store.FileVault(folder / "secret.key")])
    monkeypatch.setenv("AURON_FACE_LOCK_DIR", str(folder / "face_lock"))
    secret_store.forget_cached_keys()
    yield
    secret_store.forget_cached_keys()


@pytest.fixture(autouse=True)
def _no_background_readings():
    """Stops the window's CPU, graphics and battery sampler.

    It starts programs every few seconds, and a test that records started programs would see that.
    """
    import sys
    metrics = sys.modules.get("core.ui.metrics")
    if metrics is not None:
        metrics.sampler.stop()


@pytest.fixture(autouse=True)
def _private_permissions(tmp_path_factory, monkeypatch):
    """What the user switched off on this computer doesn't change a test, and a test doesn't change it."""
    from core import permissions
    path = tmp_path_factory.mktemp("permissions") / "permissions.json"
    monkeypatch.setattr(permissions, "path", lambda: path)
    monkeypatch.setattr(permissions, "_off", None)


@pytest.fixture(autouse=True)
def _private_looks(tmp_path_factory, monkeypatch):
    """What a test makes AURON see is not saved on this computer."""
    from core.memory import recent_looks
    path = tmp_path_factory.mktemp("looks") / "recent_looks.json"
    monkeypatch.setattr(recent_looks, "_path", lambda: path)


# ── Shared helpers for tests that touch AURON's own files, windows or the network ──

@pytest.fixture()
def private_files(tmp_path, monkeypatch):
    """Returns ``move(*modules)``: points every data path a module holds at a temp folder.

    The home folder and the per-user data folder are moved too, so a test can save
    settings, notes or a profile without touching the ones on this computer.
    """
    import os
    import sys
    from pathlib import Path

    app = Path(__file__).resolve().parents[2]
    environment = dict(os.environ)
    home = tmp_path / "home"
    home.mkdir()
    real_home = Path.home()
    for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(name, str(home))

    def move(*modules):
        for module in modules:
            for name, value in list(vars(module).items()):
                if not isinstance(value, Path) or "assets" in value.parts:
                    continue
                if value.is_relative_to(app):
                    monkeypatch.setattr(module, name, tmp_path / "app" / value.relative_to(app))
                elif value.is_relative_to(app.parent):
                    monkeypatch.setattr(module, name, tmp_path / value.relative_to(app.parent))
                elif value.is_relative_to(real_home):
                    monkeypatch.setattr(module, name, home / value.relative_to(real_home))
        profile = sys.modules.get("core.user_profile")
        if profile is not None:
            profile._load_cached.cache_clear()
        return tmp_path / "app"

    yield move
    os.environ.clear()          # saving settings also sets environment variables
    os.environ.update(environment)
    profile = sys.modules.get("core.user_profile")
    if profile is not None:
        profile._load_cached.cache_clear()


@pytest.fixture(scope="session")
def qapp():
    """The one QApplication every window test shares."""
    import os
    import sys
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6 import QtWebEngineWidgets  # noqa: F401  (Qt wants it before the application exists)
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture()
def wait_for(qapp):
    """Returns ``wait(check)``: runs Qt's events until ``check()`` is true, and fails if it never is."""
    import time

    def wait(check, seconds=5.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            qapp.processEvents()
            if check():
                return
            time.sleep(0.005)
        pytest.fail("the window never got there")
    return wait


@pytest.fixture()
def content_db(tmp_path, monkeypatch):
    """The shared content database (tasks, articles, expenses, mail), empty and in a temp folder."""
    from core.data import database
    db = database.Database(tmp_path / "content.db")
    db.init_schema()
    monkeypatch.setattr(database, "_db_instance", db)
    yield db
    db.close()
