"""core/secret_store.py — keep API keys and tokens encrypted on disk.

Values are sealed one by one with AES-256-GCM, so settings files stay readable:

    "gemini_api_key": "enc:v1:<key id>:<nonce + ciphertext>"

The 32-byte master key never sits next to the data. It lives in

  * Windows: Credential Manager (target "AURON/master-key")
  * macOS:   the login Keychain (service "AURON", account "master-key")
  * anywhere that is not possible: ``secret.key`` in AURON's user data folder,
    readable only by this user and wrapped with this computer's machine id.

What this protects: keys in a copied, synced, zipped or shared AURON folder, in
a backup, or read by another account on this computer. What it cannot protect
against: a program already running as this user, which can ask the same vault.

A sealed value that cannot be opened (the folder was moved to another computer)
is never thrown away: core/safe_store.py keeps it in the file until the user
enters a new one.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

PREFIX = "enc:v1:"
SERVICE, ACCOUNT = "AURON", "master-key"

# Settings that hold a credential, in api_keys.json and in .env.
_SECRET_NAME = re.compile(
    r"(?:^|_)(?:api_?keys?|backup_keys|keys?|token|secrets?|passwords?|passwd|credentials?)$",
    re.IGNORECASE)
# Everything a plugin stores is treated as private: its field names are its own.
_PRIVATE_SECTIONS = {"plugin_config"}

_lock = threading.RLock()
_keys: dict[str, bytes] = {}       # key id -> master key
_active: str | None = None         # id of the key that seals new values
_warned: set[str] = set()


class SecretUnavailable(RuntimeError):
    """A sealed value cannot be opened on this computer."""


def _warn(text: str) -> None:
    if text not in _warned:
        _warned.add(text)
        print(f"[Secrets] {text}")


def is_secret_name(name: str) -> bool:
    return bool(_SECRET_NAME.search(name or ""))


def is_sealed(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


# ── Where the master key lives ───────────────────────────────────────────────

class WindowsVault:
    """Windows Credential Manager through advapi32 (no extra package)."""
    name = "Windows Credential Manager"
    _GENERIC, _LOCAL_MACHINE, _NOT_FOUND = 1, 2, 1168

    def __init__(self, target: str = f"{SERVICE}/{ACCOUNT}"):
        import ctypes
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("BlobSize", wintypes.DWORD),
                ("Blob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
            ]

        self._ct, self._cred, self._target = ctypes, Credential, target
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(Credential))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        self._api = api

    def _error(self, what: str) -> OSError:
        return OSError(f"Credential Manager {what} failed (error {self._ct.get_last_error()})")

    def get(self) -> bytes | None:
        ptr = self._ct.POINTER(self._cred)()
        if not self._api.CredReadW(self._target, self._GENERIC, 0, self._ct.byref(ptr)):
            if self._ct.get_last_error() == self._NOT_FOUND:
                return None
            raise self._error("read")
        try:
            return self._ct.string_at(ptr.contents.Blob, ptr.contents.BlobSize)
        finally:
            self._api.CredFree(ptr)

    def set(self, key: bytes) -> None:
        blob = (self._ct.c_ubyte * len(key)).from_buffer_copy(key)
        cred = self._cred(Type=self._GENERIC, TargetName=self._target, BlobSize=len(key),
                          Blob=self._ct.cast(blob, self._ct.POINTER(self._ct.c_ubyte)),
                          Persist=self._LOCAL_MACHINE, UserName=SERVICE,
                          Comment="Unlocks the API keys saved by AURON")
        if not self._api.CredWriteW(self._ct.byref(cred), 0):
            raise self._error("write")

    def delete(self) -> None:
        self._api.CredDeleteW(self._target, self._GENERIC, 0)


class MacVault:
    """The login Keychain through /usr/bin/security.

    The key goes in on standard input: as an argument it would show in `ps`.
    """
    name = "macOS Keychain"
    _NOT_FOUND = 44

    def __init__(self, service: str = SERVICE):
        self._service = service

    def _run(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        try:
            return subprocess.run(["/usr/bin/security", *args], input=stdin, text=True,
                                  capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise OSError("the Keychain did not answer") from None

    def get(self) -> bytes | None:
        r = self._run("find-generic-password", "-s", self._service, "-a", ACCOUNT, "-w")
        if r.returncode == self._NOT_FOUND:
            return None
        if r.returncode:
            raise OSError(f"Keychain read failed: {r.stderr.strip()[:120]}")
        try:
            return base64.b64decode(r.stdout.strip(), validate=True)
        except ValueError:
            raise OSError("the Keychain entry is not a valid key") from None

    def set(self, key: bytes) -> None:
        text = base64.b64encode(key).decode("ascii")
        r = self._run("-i", stdin=f'add-generic-password -U -s "{self._service}" -a "{ACCOUNT}" '
                                  f'-l "{self._service}" -w "{text}"\n')
        if r.returncode:
            raise OSError(f"Keychain write failed: {r.stderr.strip()[:120]}")

    def delete(self) -> None:
        self._run("delete-generic-password", "-s", self._service, "-a", ACCOUNT)


def _machine_id() -> str:
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                return str(winreg.QueryValueEx(k, "MachineGuid")[0])
        if sys.platform == "darwin":
            out = subprocess.run(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                                 capture_output=True, text=True, timeout=10).stdout
            return re.search(r'"IOPlatformUUID" = "([^"]+)"', out).group(1)
        return Path("/etc/machine-id").read_text(encoding="ascii").strip()
    except Exception:
        return ""


class FileVault:
    """Fallback: an owner-only file that is useless on another computer."""
    name = "encrypted key file"

    def __init__(self, path: Path | None = None):
        self._path = path

    def _file(self) -> Path:
        if self._path is None:
            from core.user_paths import get_user_data_dir
            self._path = get_user_data_dir() / "secret.key"
        return self._path

    @staticmethod
    def _wrap_key(salt: bytes) -> bytes:
        return hashlib.scrypt(("AURON|" + _machine_id()).encode(), salt=salt,
                              n=2 ** 14, r=8, p=1, dklen=32)

    def get(self) -> bytes | None:
        try:
            raw = base64.b64decode(self._file().read_bytes())
        except FileNotFoundError:
            return None
        except ValueError:
            raise OSError("the key file is damaged") from None
        try:
            return _aes(self._wrap_key(raw[:16])).decrypt(raw[16:28], raw[28:], b"master")
        except Exception:
            raise OSError("the key file belongs to another computer or is damaged") from None

    def set(self, key: bytes) -> None:
        salt, nonce = os.urandom(16), os.urandom(12)
        data = base64.b64encode(salt + nonce + _aes(self._wrap_key(salt)).encrypt(nonce, key, b"master"))
        write_private(self._file(), data)

    def delete(self) -> None:
        self._file().unlink(missing_ok=True)


def _system_vaults() -> list:
    vaults: list = []
    try:
        if sys.platform == "win32":
            vaults.append(WindowsVault())
        elif sys.platform == "darwin":
            vaults.append(MacVault())
    except Exception as e:
        _warn(f"System credential store unavailable: {e}")
    return vaults + [FileVault()]


_vaults = _system_vaults          # replaced in tests


# ── Master key ───────────────────────────────────────────────────────────────

def _aes(key: bytes):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(key)


def _key_id(key: bytes) -> str:
    return hashlib.sha256(b"AURON key id" + key).hexdigest()[:8]


def _remember(key: bytes) -> str:
    kid = _key_id(key)
    _keys[kid] = key
    return kid


def _load_keys() -> None:
    """Read the keys every vault already holds."""
    for vault in _vaults():
        try:
            key = vault.get()
        except Exception as e:
            _warn(f"{vault.name}: {e}")
            continue
        if key and len(key) == 32:
            _remember(key)


def _sealing_key() -> tuple[str, bytes]:
    """The key for new values, created in the best vault that works."""
    global _active
    with _lock:
        if _active:
            return _active, _keys[_active]
        for vault in _vaults():
            try:
                key = vault.get()
                if key is None:
                    vault.set(os.urandom(32))
                    key = vault.get()      # trust only what can be read back
                if not key or len(key) != 32:
                    raise OSError("it did not keep the key")
            except Exception as e:
                _warn(f"{vault.name} not used: {e}")
                continue
            _active = _remember(key)
            return _active, key
        raise SecretUnavailable("no place to keep the encryption key")


def forget_cached_keys() -> None:
    """For tests: read the vaults again."""
    global _active
    with _lock:
        _active = None
        _keys.clear()
        _warned.clear()


# ── One value ────────────────────────────────────────────────────────────────

def seal(value: str, name: str) -> str:
    """Encrypt ``value``. ``name`` must be given again to open it."""
    if not value or is_sealed(value):
        return value
    kid, key = _sealing_key()
    nonce = os.urandom(12)
    data = nonce + _aes(key).encrypt(nonce, value.encode("utf-8"), name.encode("utf-8"))
    return f"{PREFIX}{kid}:{base64.urlsafe_b64encode(data).decode('ascii')}"


def unseal(value: str, name: str) -> str:
    """The plain value; values that were never sealed are returned as they are."""
    if not is_sealed(value):
        return value
    kid, _, blob = value[len(PREFIX):].partition(":")
    with _lock:
        if kid not in _keys:
            _load_keys()
        key = _keys.get(kid)
    if key is None:
        raise SecretUnavailable(f"{name} was saved on another computer or account")
    try:
        data = base64.urlsafe_b64decode(blob)
        return _aes(key).decrypt(data[:12], data[12:], name.encode("utf-8")).decode("utf-8")
    except Exception:
        raise SecretUnavailable(f"{name} is damaged") from None


# ── A settings object (api_keys.json) ────────────────────────────────────────

def _walk(node: Any, path: tuple, private: bool, change) -> Any:
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            new = _walk(v, path + (str(k),), private or is_secret_name(str(k))
                        or (not path and k in _PRIVATE_SECTIONS), change)
            if new is not None or v is None:
                out[k] = new
        return out
    if isinstance(node, list):
        items = [_walk(v, path, private, change) for v in node]
        return [new for new, old in zip(items, node) if new is not None or old is None]
    return change(node, path) if private and isinstance(node, str) else node


def seal_settings(data: dict) -> dict:
    """A copy with every credential encrypted. Raises SecretUnavailable."""
    return _walk(data, (), False, lambda v, path: seal(v, ".".join(path)))


def open_settings(data: dict) -> tuple[dict, dict]:
    """(readable copy, {path: [sealed values]}) — the second part could not be opened."""
    locked: dict[tuple, list[str]] = {}

    def change(value: str, path: tuple):
        try:
            return unseal(value, ".".join(path))
        except SecretUnavailable as e:
            _warn(f"{e}. Enter it again in Settings.")
            locked.setdefault(path, []).append(value)
            return None

    return _walk(data, (), False, change), locked


def has_plain_secrets(data: dict) -> bool:
    found = []
    _walk(data, (), False, lambda v, path: found.append(1) if v and not is_sealed(v) else v)
    return bool(found)


def keep_locked(data: dict, locked: dict) -> dict:
    """Put values that could not be opened back, unless the user replaced them."""
    for path, values in locked.items():
        node = data
        for part in path[:-1]:
            node = node.setdefault(part, {}) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            continue
        current = node.get(path[-1])
        if isinstance(current, list):
            node[path[-1]] = current + [v for v in values if v not in current]
        elif not current:
            node[path[-1]] = values[0]
    return data


# ── Private files ────────────────────────────────────────────────────────────

def restrict(path: Path | str) -> None:
    """Owner-only access. On Windows the user's own folders already are."""
    if os.name == "posix":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def write_private(path: Path | str, data: bytes) -> None:
    """Replace a file in one step; it is never readable by other accounts."""
    from core.safe_store import _replace
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save_secret_json(path: Path | str, data: Any) -> None:
    """Save a whole credential file (an OAuth token, a client secret) encrypted."""
    path = Path(path)
    text = json.dumps(data)
    try:
        text = json.dumps({"sealed": seal(text, path.name)})
    except Exception as e:
        _warn(f"{path.name} is saved without encryption: {e}")
    write_private(path, text.encode("utf-8"))


def load_secret_json(path: Path | str) -> Any:
    """Read a file from save_secret_json, or an older plain one (which is then encrypted)."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict) and is_sealed(data.get("sealed")):
        return json.loads(unseal(data["sealed"], path.name))
    try:
        save_secret_json(path, data)
    except OSError as e:
        _warn(f"{path.name} could not be encrypted: {e}")
    return data


# ── .env ─────────────────────────────────────────────────────────────────────

def env_value(name: str, value: str) -> str:
    """What to write in .env for this setting."""
    if not is_secret_name(name):
        return value
    try:
        return seal(value, name)
    except Exception as e:
        _warn(f"{name} is saved without encryption: {e}")
        return value


def open_environment() -> None:
    """After load_dotenv(): replace sealed values with the real ones."""
    for name, value in list(os.environ.items()):
        if is_sealed(value):
            try:
                os.environ[name] = unseal(value, name)
            except SecretUnavailable as e:
                _warn(f"{e}. Enter it again in Settings.")
                del os.environ[name]


def environment_without_secrets(**extra: str) -> dict[str, str]:
    """This process's environment for a child that runs commands or generated code.

    AURON's own API keys are loaded there; a script has no business reading them.
    """
    env = {name: value for name, value in os.environ.items()
           if not is_secret_name(re.sub(r"_\d+$", "", name))}
    return {**env, **extra}


def protect_env_file(path: Path | str) -> int:
    """Encrypt the keys a person typed into .env. Every other line stays as it is."""
    path = Path(path)
    if not path.is_file():
        return 0
    from dotenv.parser import parse_stream
    with open(path, encoding="utf-8", newline="") as f:
        bindings = list(parse_stream(f))
    out, changed = [], 0
    for b in bindings:
        text = b.original.string
        if (b.key and b.value and not b.error and is_secret_name(b.key)
                and not is_sealed(b.value) and "${" not in b.value):
            sealed = env_value(b.key, b.value)
            if is_sealed(sealed):
                body = text.lstrip("\r\n")
                ending = body[len(body.rstrip("\r\n")):]
                text = text[:len(text) - len(body)] + f"{b.key}={sealed}{ending}"
                changed += 1
        out.append(text)
    if changed:
        write_private(path, "".join(out).encode("utf-8"))
    else:
        restrict(path)
    return changed


# ── Start-up ─────────────────────────────────────────────────────────────────

def protect_saved_keys(config_dir: Path | str, env_file: Path | str | None) -> None:
    """Encrypt keys saved by earlier versions or typed in by hand. Never raises."""
    from core.safe_store import load_json, write_json
    config_dir = Path(config_dir)
    try:
        api_file = config_dir / "api_keys.json"
        if api_file.exists():
            raw = json.loads(api_file.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict) and has_plain_secrets(raw):
                write_json(api_file, load_json(api_file))
                print("[Secrets] Encrypted the keys in api_keys.json.")
        for leftover in config_dir.glob("api_keys.json*"):
            restrict(leftover)
    except Exception as e:
        _warn(f"api_keys.json could not be encrypted: {e}")
    for name in ("gmail_token.json", "youtube_token.json", "youtube_client_secret.json"):
        try:
            if (config_dir / name).exists():
                load_secret_json(config_dir / name)
        except Exception as e:
            _warn(f"{name}: {e}")
    try:
        if env_file and protect_env_file(env_file):
            print("[Secrets] Encrypted the keys in .env.")
    except Exception as e:
        _warn(f".env could not be encrypted: {e}")
