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
