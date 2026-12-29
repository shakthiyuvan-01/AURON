"""API keys and tokens are encrypted on disk, and are never lost because of it."""
import json
import os
import secrets
import sys

import pytest

from core import secret_store as ss
from core.safe_store import backup_path, read_json, update_json, write_json

KEY = "AQ.test-key-1234567890"


@pytest.fixture
def api_file(tmp_path):
    return tmp_path / "api_keys.json"


def _other_computer(monkeypatch, tmp_path):
    monkeypatch.setattr(ss, "_vaults", lambda: [ss.FileVault(tmp_path / "other.key")])
    ss.forget_cached_keys()


def test_keys_are_sealed_on_disk_and_open_in_the_app(api_file):
    data = {"gemini_api_key": KEY, "gemini_backup_keys": [KEY + "b", KEY + "c"],
            "tts_engine": "kokoro", "plugin_config": {"hue": {"bridge": KEY + "d", "port": 80}}}
    write_json(api_file, data)
    for path in (api_file, backup_path(api_file)):
        text = path.read_text(encoding="utf-8")
        assert KEY not in text
        assert '"tts_engine": "kokoro"' in text
        if os.name == "posix":
            assert path.stat().st_mode & 0o777 == 0o600
    assert read_json(api_file) == data


def test_removed_key_is_gone_from_both_files(api_file):
    write_json(api_file, {"slack_bot_token": KEY, "a": 1})
    update_json(api_file, lambda d: d.pop("slack_bot_token"))
    assert "slack" not in api_file.read_text() + backup_path(api_file).read_text()


def test_sealed_value_only_opens_under_its_own_name():
    sealed = ss.seal(KEY, "gemini_api_key")
    assert ss.unseal(sealed, "gemini_api_key") == KEY
    with pytest.raises(ss.SecretUnavailable):
        ss.unseal(sealed, "slack_bot_token")


def test_keys_from_another_computer_are_kept_until_replaced(api_file, tmp_path, monkeypatch):
    write_json(api_file, {"gemini_api_key": KEY, "gemini_backup_keys": [KEY + "b"]})
    before = json.loads(api_file.read_text())
    _other_computer(monkeypatch, tmp_path)
    assert read_json(api_file) == {"gemini_backup_keys": []}    # never handed out sealed
    update_json(api_file, {"tts_engine": "gemini"})
    after = json.loads(api_file.read_text())
    assert after["gemini_api_key"] == before["gemini_api_key"]
    assert after["gemini_backup_keys"] == before["gemini_backup_keys"]
    update_json(api_file, {"gemini_api_key": "new-key"})
    assert read_json(api_file)["gemini_api_key"] == "new-key"


def test_damaged_file_is_restored_with_its_keys(api_file):
    write_json(api_file, {"gemini_api_key": KEY})
    api_file.write_text('{"gemini_api')
    assert read_json(api_file) == {"gemini_api_key": KEY}
    assert KEY not in api_file.read_text()


def test_plain_keys_from_earlier_versions_are_encrypted_at_start(tmp_path, api_file):
    api_file.write_text(json.dumps({"gemini_api_key": KEY, "os_system": "windows"}))
    backup_path(api_file).write_text(api_file.read_text())
    (tmp_path / "youtube_token.json").write_text(json.dumps({"refresh_token": KEY}))
    env = tmp_path / ".env"
    env.write_text(f'# my keys\nXKIRO_API_KEY="{KEY}"\r\n\nGROQ_API_KEY=\nXKIRO_MODEL=a/b  # note\n'
                   f"export GITHUB_TOKEN={KEY}\n", newline="")
    ss.protect_saved_keys(tmp_path, env)
    for path in tmp_path.iterdir():
        assert KEY not in path.read_text(), path.name
    assert read_json(api_file) == {"gemini_api_key": KEY, "os_system": "windows"}
    assert ss.load_secret_json(tmp_path / "youtube_token.json") == {"refresh_token": KEY}
    text = env.read_bytes().decode()
    assert text.startswith("# my keys\nXKIRO_API_KEY=enc:") and "XKIRO_MODEL=a/b  # note\n" in text
    ss.protect_saved_keys(tmp_path, env)
    assert env.read_bytes().decode() == text


def test_env_round_trip(tmp_path, monkeypatch):
    from dotenv import load_dotenv
    from core import onboarding, settings_store
    env = tmp_path / ".env"
    monkeypatch.setattr(onboarding, "ENV_FILE", env)
    monkeypatch.setattr(settings_store, "ENV_FILE", env)
    for name in ("XKIRO_API_KEY", "GROQ_API_KEY", "HOME_CITY"):
        monkeypatch.setenv(name, "")
    onboarding._set_env("XKIRO_API_KEY", KEY)
    onboarding._set_env("HOME_CITY", "Chennai")
    settings_store._set_env_file("GROQ_API_KEY", KEY + "g")
    assert KEY not in env.read_text() and "HOME_CITY=Chennai" in env.read_text()
    load_dotenv(env, override=True)
    ss.open_environment()
    assert os.environ["XKIRO_API_KEY"] == KEY
    assert os.environ["GROQ_API_KEY"] == KEY + "g"


def test_saving_works_without_any_place_for_the_key(api_file, monkeypatch):
    class Broken:
        name = "broken"

        def get(self):
            raise OSError("locked")
    monkeypatch.setattr(ss, "_vaults", lambda: [Broken()])
    ss.forget_cached_keys()
    write_json(api_file, {"gemini_api_key": KEY})
    assert read_json(api_file) == {"gemini_api_key": KEY}


def test_broken_vault_falls_back_and_older_values_still_open(api_file, tmp_path, monkeypatch):
    first, second = ss.FileVault(tmp_path / "1.key"), ss.FileVault(tmp_path / "2.key")
    monkeypatch.setattr(ss, "_vaults", lambda: [first, second])
    ss.forget_cached_keys()
    write_json(api_file, {"a_token": KEY})
    monkeypatch.setattr(ss, "_vaults", lambda: [second])
    ss.forget_cached_keys()
    update_json(api_file, {"b_token": KEY})         # sealed with the second key
    monkeypatch.setattr(ss, "_vaults", lambda: [first, second])
    ss.forget_cached_keys()
    assert read_json(api_file) == {"a_token": KEY, "b_token": KEY}


def test_key_file_is_useless_on_another_computer(tmp_path, monkeypatch):
    vault = ss.FileVault(tmp_path / "k")
    vault.set(b"k" * 32)
    assert vault.get() == b"k" * 32
    monkeypatch.setattr(ss, "_machine_id", lambda: "another")
    with pytest.raises(OSError):
        vault.get()


def test_only_credentials_are_sealed():
    for name in ("gemini_api_key", "gemini_backup_keys", "discord_bot_token", "gmail_app_password",
                 "google_client_secret", "COMPOSIO_API_KEY", "HF_TOKEN"):
        assert ss.is_secret_name(name), name
    for name in ("google_client_id", "gemini_model", "OLLAMA_URL", "speech_speed", "MAX_TOKENS",
                 "instagram_token_saved_at"):
        assert not ss.is_secret_name(name), name


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="no system credential store")
def test_real_system_credential_store():
    name = f"AURON-test-{secrets.token_hex(4)}"
    vault = ss.WindowsVault(name) if sys.platform == "win32" else ss.MacVault(name)
    assert vault.get() is None
    try:
        for key in (os.urandom(32), b"\0" * 31 + b"\n"):
            vault.set(key)
            assert vault.get() == key
    finally:
        vault.delete()
    assert vault.get() is None
