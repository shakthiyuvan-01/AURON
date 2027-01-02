"""core/safe_store.py — keep AURON's settings and databases readable.

Two things used to destroy a user's data:

* a settings file that could not be parsed (half-written after a power cut, or
  saved by an editor that adds a byte-order mark) was read as "empty", and the
  next save then replaced the whole file, API keys included;
* a damaged SQLite file made its feature fail on every start, forever.

JSON: ``write_json`` writes the ``.bak`` copy first and the file second, each
through a temporary file and a rename, so at most one of them can ever be bad.
``read_json`` falls back to that copy and moves the unreadable file aside as
``<name>.corrupt``. The copy always matches the latest save, so a key or a
memory the user removes does not live on in it.

SQLite: ``ensure_healthy_db`` checks a database before it is first used,
moves a damaged one aside and restores the last good copy when there is one.

Standard library only: this is imported very early.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

_lock = threading.RLock()
_SQLITE_CORRUPT, _SQLITE_NOTADB = 11, 26
_BACKUP_EVERY_S = 24 * 3600
_checked: set[str] = set()


def backup_path(path: Path | str) -> Path:
    path = Path(path)
    return path.with_name(path.name + ".bak")


def _corrupt_path(path: Path) -> Path:
    return path.with_name(path.name + ".corrupt")


def _replace(src: Path, dst: Path) -> None:
    """os.replace, patient with a virus scanner holding the target on Windows."""
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


# ── JSON ─────────────────────────────────────────────────────────────────────

def _write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    mode = 0o600 if _holds_secrets(path) else 0o666
    tmp.unlink(missing_ok=True)       # left by a crash: its access mode may differ
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())      # the rename must never land before the data
        _replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path: Path | str, data: Any, indent: int = 2) -> None:
    """Save ``data``; a crash at any moment leaves a readable copy. Raises OSError.
    API keys are encrypted on the way out and decrypted by ``load_json``."""
    path = Path(path)
    with _lock:
        if _holds_secrets(path) and isinstance(data, dict):
            data = _sealed(path, data)
        _write_both(path, data, indent)


def _write_both(path: Path, data: Any, indent: int = 2) -> None:
    text = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_text(backup_path(path), text)
        _write_text(path, text)


# ── API keys inside a JSON file (see core/secret_store.py) ───────────────────

def _holds_secrets(path: Path) -> bool:
    return path.name.startswith("api_keys.json")


def _sealed(path: Path, data: dict) -> dict:
    from core import secret_store
    try:
        locked = secret_store.open_settings(_parse(path, dict))[1]
    except (OSError, ValueError):
        locked = {}
    try:
        data = secret_store.seal_settings(data)
    except Exception as e:            # losing the user's keys would be worse
        print(f"[Secrets] {path.name} is saved without encryption: {e}")
    return secret_store.keep_locked(data, locked)


def _opened(path: Path, data: Any) -> Any:
    if not (_holds_secrets(path) and isinstance(data, dict)):
        return data
    from core import secret_store
    return secret_store.open_settings(data)[0]


def _read_bytes(path: Path) -> bytes:
    for attempt in range(4):
        try:
            return path.read_bytes()
        except PermissionError:       # held for a moment by another program
            if attempt == 3:
                raise
            time.sleep(0.05 * (attempt + 1))
    raise AssertionError("unreachable")


def _parse(path: Path, kind) -> Any:
    data = json.loads(_read_bytes(path).decode("utf-8-sig"))   # Notepad may add a BOM
    if not isinstance(data, kind):
        raise ValueError(f"unexpected {type(data).__name__}")
    return data


def _refresh_copy(path: Path) -> None:
    """Make the copy for a file saved before copies existed, or edited by hand."""
    copy = backup_path(path)
    try:
        if not copy.exists() or path.stat().st_mtime > copy.stat().st_mtime + 2:
            _write_text(copy, path.read_text(encoding="utf-8-sig"))
    except OSError as e:
        print(f"[Storage] Could not refresh {copy.name}: {e}")


def load_json(path: Path | str, kind: type | tuple[type, ...] = dict) -> Any:
    """The saved value, or an empty ``kind`` when nothing was saved yet.
    ``kind`` may be a tuple of accepted types; the first one is the default.

    Unreadable content is recovered from the copy, or moved aside. Raises
    OSError when the file exists but cannot be opened: treating that as empty
    is how settings get wiped by the save that follows.
    """
    path = Path(path)
    empty = kind[0] if isinstance(kind, tuple) else kind
    with _lock:
        try:
            data = _parse(path, kind)
            _refresh_copy(path)
            return _opened(path, data)
        except FileNotFoundError:
            return empty()
        except ValueError as e:       # JSONDecodeError and UnicodeDecodeError too
            reason = e
        try:
            data = _parse(backup_path(path), kind)
        except (OSError, ValueError):
            data = None
        kept = _corrupt_path(path)
        _replace(path, kept)
        if data is None:
            print(f"[Storage] {path.name} was unreadable ({reason}) and had no good copy. "
                  f"It is kept as {kept.name}; starting with defaults.")
            return empty()
        _write_both(path, data)
        print(f"[Storage] {path.name} was unreadable ({reason}); restored the last good copy. "
              f"The damaged file is kept as {kept.name}.")
        return _opened(path, data)


def read_json(path: Path | str, kind: type | tuple[type, ...] = dict) -> Any:
    """load_json for display and defaults: never raises."""
    try:
        return load_json(path, kind)
    except OSError as e:
        print(f"[Storage] Could not read {Path(path).name}: {e}")
        return (kind[0] if isinstance(kind, tuple) else kind)()


def update_json(path: Path | str, change: dict | Callable[[dict], Any]) -> dict:
    """Read, change and save a JSON object in one step, so two settings saved at
    the same moment both survive. Raises OSError instead of saving over a file
    that could not be read."""
    with _lock:
        data = load_json(path)
        change(data) if callable(change) else data.update(change)
        write_json(path, data)
        return data


# ── SQLite ───────────────────────────────────────────────────────────────────

def is_corruption(error: BaseException) -> bool:
    """True for a damaged file; False for a locked database, a full disk and so on."""
    if not isinstance(error, sqlite3.DatabaseError):
        return False
    code = getattr(error, "sqlite_errorcode", None)
    if code is not None:
        return (code & 0xFF) in (_SQLITE_CORRUPT, _SQLITE_NOTADB)
    text = str(error).lower()
    return "malformed" in text or "not a database" in text


def _healthy(path: Path) -> bool:
    with closing(sqlite3.connect(str(path), timeout=10)) as conn:
        try:
            return conn.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
        except sqlite3.DatabaseError as e:
            if is_corruption(e):
                return False
            raise


def _set_aside(path: Path) -> Path:
    kept = _corrupt_path(path)
    # The -wal and -shm files belong to the damaged database: replayed into the
    # restored one they would damage it again.
    _replace(path, kept)
    for suffix in ("-wal", "-shm", "-journal"):
        side = path.with_name(path.name + suffix)
        if side.exists():
            _replace(side, kept.with_name(kept.name + suffix))
    return kept


def _copy_db(src: Path, dst: Path) -> None:
    tmp = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(str(src), timeout=10)) as a, closing(sqlite3.connect(str(tmp))) as b:
            a.backup(b)
            b.execute("PRAGMA journal_mode=DELETE")     # one self-contained file
        _replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def ensure_healthy_db(path: Path | str, keep_copy: bool = False) -> str:
    """Check a database once per run, before it is opened.

    Returns "ok", "new", "restored" (from the copy) or "reset" (started empty).
    ``keep_copy`` also keeps a copy, refreshed at most once a day; the owner
    must call ``drop_copy`` when the user deletes something for good.
    """
    path = Path(path)
    key = os.path.abspath(path)
    with _lock:
        if key in _checked:
            return "ok"
        copy = backup_path(path)
        if not path.exists():
            _checked.add(key)
            return "new"
        # A power cut can leave a zero-byte file, which SQLite takes for a new one.
        emptied = path.stat().st_size == 0 and copy.exists()
        if not emptied and _healthy(path):
            if keep_copy:
                try:
                    if not copy.exists() or time.time() - copy.stat().st_mtime > _BACKUP_EVERY_S:
                        _copy_db(path, copy)
                except (OSError, sqlite3.Error) as e:
                    print(f"[Storage] Could not refresh {copy.name}: {e}")
            _checked.add(key)
            return "ok"
        kept = _set_aside(path)
        result = "reset"
        try:
            if copy.exists() and copy.stat().st_size and _healthy(copy):
                _copy_db(copy, path)
                result = "restored"
        except (OSError, sqlite3.Error) as e:
            print(f"[Storage] Could not restore {copy.name}: {e}")
        print(f"[Storage] {path.name} was damaged; "
              + ("restored the last good copy." if result == "restored" else "started a new one.")
              + f" The damaged file is kept as {kept.name}.")
        _checked.add(key)
        return result


def drop_copy(path: Path | str) -> None:
    """Forget the copy: something in the database was deleted for good."""
    backup_path(path).unlink(missing_ok=True)
