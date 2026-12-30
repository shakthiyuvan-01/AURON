"""Where the master key lives, and what happens when that place misbehaves."""
import base64
import json
import os
import subprocess
import sys

import pytest

from core import secret_store as ss


class Keychain:
    """Answers like /usr/bin/security."""

    def __init__(self):
        self.saved, self.commands, self.code = None, [], 0

    def __call__(self, argv, input="", **_):
        self.commands.append(argv)
        out, code = "", self.code
        if not code and argv[1] == "find-generic-password":
            out, code = (self.saved or ""), (0 if self.saved else 44)
        elif not code and argv[1] == "-i":
            self.saved = input.split('-w "')[1].split('"')[0]
        elif not code and argv[1] == "delete-generic-password":
            self.saved = None
        return subprocess.CompletedProcess(argv, code, out, "User interaction is not allowed.")


@pytest.fixture
def keychain(monkeypatch):
    fake = Keychain()
    monkeypatch.setattr(ss.subprocess, "run", fake)
    return fake


def test_keychain_round_trip_never_puts_the_key_on_the_command_line(keychain):
    vault, key = ss.MacVault(), os.urandom(32)
    assert vault.get() is None
    vault.set(key)
    assert vault.get() == key
    text = base64.b64encode(key).decode()
    assert not any(text in part for argv in keychain.commands for part in argv)
    vault.delete()
    assert vault.get() is None


def test_keychain_refusals_are_errors_not_missing_keys(keychain):
    keychain.code = 36
    with pytest.raises(OSError, match="read failed"):
        ss.MacVault().get()
    with pytest.raises(OSError, match="write failed"):
        ss.MacVault().set(b"k" * 32)
    keychain.code, keychain.saved = 0, "not base64!"
    with pytest.raises(OSError, match="not a valid key"):
        ss.MacVault().get()


def test_keychain_that_never_answers(monkeypatch):
    def hang(*_a, **_k):
        raise subprocess.TimeoutExpired("security", 30)
    monkeypatch.setattr(ss.subprocess, "run", hang)
    with pytest.raises(OSError, match="did not answer"):
        ss.MacVault().get()


def test_each_system_has_a_vault_and_the_file_comes_last(monkeypatch):
    monkeypatch.setattr(ss.sys, "platform", "darwin")
    assert [type(v) for v in ss._system_vaults()] == [ss.MacVault, ss.FileVault]
    monkeypatch.setattr(ss.sys, "platform", "win32")
    monkeypatch.setattr(ss, "WindowsVault", lambda: (_ for _ in ()).throw(OSError("no advapi32")))
    assert [type(v) for v in ss._system_vaults()] == [ss.FileVault]


def test_mac_machine_id(monkeypatch):
    monkeypatch.setattr(ss.sys, "platform", "darwin")
    monkeypatch.setattr(ss.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 0, '  "IOPlatformUUID" = "ABC-123"\n', ""))
    assert ss._machine_id() == "ABC-123"
    monkeypatch.setattr(ss.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    assert ss._machine_id() == ""


@pytest.mark.parametrize("content, why", [(b"abc", "damaged"), (base64.b64encode(b"x" * 80), "another computer")])
def test_broken_key_file_is_reported_and_kept(tmp_path, content, why):
    path = tmp_path / "secret.key"
    path.write_bytes(content)
    with pytest.raises(OSError, match=why):
        ss.FileVault(path).get()
    assert path.read_bytes() == content
    ss.FileVault(path).delete()
    assert not path.exists()


def test_a_vault_that_loses_the_key_is_not_trusted(tmp_path, monkeypatch):
    class Forgetful:
        name = "forgetful"

        def get(self):
            return None

        def set(self, key):
            pass
    good = ss.FileVault(tmp_path / "good.key")
    monkeypatch.setattr(ss, "_vaults", lambda: [Forgetful(), good])
    ss.forget_cached_keys()
    sealed = ss.seal("value", "api_key")
    assert ss.unseal(sealed, "api_key") == "value"
    assert good.get() is not None


@pytest.mark.parametrize("change", [lambda s: s[:-6] + "AAAAAA", lambda s: ss.PREFIX + "::"])
def test_tampered_values_do_not_open(change):
    with pytest.raises(ss.SecretUnavailable):
        ss.unseal(change(ss.seal("value", "api_key")), "api_key")


def test_unlocked_values_survive_odd_settings_files():
    locked = {("a", "api_key"): ["enc:v1:x"], ("list", "keys"): ["enc:v1:y"], ("text", "api_key"): ["enc:v1:z"]}
    data = ss.keep_locked({"list": {"keys": ["new"]}, "text": "not a section"}, locked)
    assert data["a"]["api_key"] == "enc:v1:x"
    assert data["list"]["keys"] == ["new", "enc:v1:y"]
    assert data["text"] == "not a section"


def test_whole_file_is_encrypted_and_older_plain_ones_are_upgraded(tmp_path):
    path = tmp_path / "gmail_token.json"
    path.write_text('{"refresh_token": "r-123"}', encoding="utf-8")
    assert ss.load_secret_json(path) == {"refresh_token": "r-123"}
    assert "r-123" not in path.read_text(encoding="utf-8")
    assert ss.load_secret_json(path) == {"refresh_token": "r-123"}


@pytest.fixture
def no_vault(monkeypatch):
    monkeypatch.setattr(ss, "_vaults", lambda: [])
    ss.forget_cached_keys()


def test_nothing_is_lost_when_no_key_can_be_kept(tmp_path, no_vault, capsys):
    path = tmp_path / "token.json"
    ss.save_secret_json(path, {"t": 1})
    assert ss.load_secret_json(path) == {"t": 1}
    assert ss.env_value("GEMINI_API_KEY", "k") == "k"
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=k\n", encoding="utf-8")
    assert ss.protect_env_file(env) == 0
    assert env.read_text(encoding="utf-8") == "GEMINI_API_KEY=k\n"
    assert "without encryption" in capsys.readouterr().out


def test_a_key_that_cannot_be_opened_is_removed_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", ss.seal("k", "GEMINI_API_KEY"))
    monkeypatch.setattr(ss, "_vaults", lambda: [ss.FileVault(tmp_path / "other.key")])
    ss.forget_cached_keys()
    ss.open_environment()
    assert "GEMINI_API_KEY" not in os.environ


def test_start_up_never_fails_on_broken_files(tmp_path, capsys):
    (tmp_path / "api_keys.json").write_text("{broken", encoding="utf-8")
    (tmp_path / "gmail_token.json").write_text("{broken", encoding="utf-8")
    (tmp_path / ".env").mkdir()
    ss.protect_saved_keys(tmp_path, tmp_path / ".env")
    ss.protect_saved_keys(tmp_path, None)
    assert "could not be encrypted" in capsys.readouterr().out
    assert (tmp_path / "api_keys.json").read_text(encoding="utf-8") == "{broken"


@pytest.mark.skipif(os.name != "posix", reason="Windows user folders are already private")
def test_private_files_are_owner_only(tmp_path):
    path = tmp_path / "x"
    ss.write_private(path, b"1")
    assert path.stat().st_mode & 0o777 == 0o600


def test_children_do_not_get_the_keys(monkeypatch):
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY_3", "SLACK_BOT_TOKEN", "SMTP_PASSWORD"):
        monkeypatch.setenv(name, "secret")
    out = subprocess.run([sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"],
                         env=ss.environment_without_secrets(EXTRA="1"), capture_output=True, text=True, check=True)
    env = json.loads(out.stdout)
    assert "secret" not in env.values()
    assert env["EXTRA"] == "1" and "PATH" in {k.upper() for k in env}
