"""core/lifecycle.py — one AURON at a time, and nothing left running after it.

Closing AURON ends the process with os._exit(), so atexit handlers never run.
Programs AURON started (a local model server, a website preview, a coding job)
would stay behind, holding memory and ports. Each one is registered with
``track`` and ended by ``stop_helpers`` on the way out.
"""
from __future__ import annotations

import getpass
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

_children: list = []
_children_lock = threading.Lock()
_stopping = threading.Event()


# ── Programs AURON started ───────────────────────────────────────────────────

def track(proc):
    """Remember a child process that must not outlive AURON. Returns it."""
    with _children_lock:
        _children[:] = [p for p in _children if p.poll() is None]
        _children.append(proc)
    return proc


def is_stopping() -> bool:
    """True once AURON is closing: a program that ended must not be started again."""
    return _stopping.is_set()


def stop_process_tree(proc) -> None:
    """Stop a program AURON launched, with the programs it started itself."""
    if proc is None or proc.poll() is not None:
        return
    try:
        import psutil
        children = psutil.Process(proc.pid).children(recursive=True)
    except Exception:
        children = []
    for child in children:
        try:
            child.terminate()
        except Exception:
            pass
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def stop_helpers(timeout: float = 6.0) -> None:
    """End everything AURON started. Never raises and never takes longer than timeout."""
    _stopping.set()

    def loaded(name: str):
        return sys.modules.get(name)      # never import anything while closing

    with _children_lock:
        children = list(_children)
    jobs = [lambda p=p: stop_process_tree(p) for p in children]
    for module, cls in (("core.providers.ollama", "OllamaProvider"),
                        ("core.providers.local_gguf", "LocalGGUFProvider")):
        provider = getattr(loaded(module), cls, None)
        if provider is not None:
            jobs.append(lambda p=provider: stop_process_tree(getattr(p, "_process", None)))
    if loaded("actions.browser_control"):
        jobs.append(lambda: loaded("actions.browser_control").browsers.close_all(timeout=4))
    tasks = loaded("core.tasks.desktop")
    if tasks is not None and tasks.engine() is not None:
        jobs.append(lambda: tasks.engine().shutdown(wait=1.0))

    def run(job):
        try:
            job()
        except Exception as e:
            print(f"[Shutdown] {type(e).__name__}: {e}")

    threads = [threading.Thread(target=run, args=(job,), daemon=True) for job in jobs]
    for t in threads:
        t.start()
    deadline = time.monotonic() + timeout
    for t in threads:
        t.join(max(0.0, deadline - time.monotonic()))


# ── One AURON at a time ──────────────────────────────────────────────────────

class SingleInstance:
    """A lock the system releases by itself when AURON ends, even after a crash.

    Two copies would both listen to the microphone, answer twice and write the
    same files. Starting AURON again shows the window of the running one.
    """

    def __init__(self, name: str | None = None):
        if name is None:
            try:
                user = getpass.getuser()
            except Exception:
                user = "user"
            name = "auron-" + "".join(c if c.isalnum() else "_" for c in user)
        self.name = name
        self.path = Path(tempfile.gettempdir()) / f"{name}.lock"
        self._file = None
        self._server = None

    def _try_lock(self) -> bool:
        try:
            file = open(self.path, "a+")
        except OSError as e:
            print(f"[Start] cannot check for another AURON: {e}")
            return True                   # never keep AURON from starting over this
        try:
            if os.name == "nt":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            return False
        self._file = file
        return True

    def acquire(self, wait: float = 20.0) -> bool:
        """False when another AURON is running and has shown its window.

        One that is closing (a restart or an update) is waited for. One that
        neither answers nor ends is stuck, and must not block a new start.
        """
        if os.environ.get("AURON_ALLOW_MULTIPLE") == "1":
            return True
        deadline = time.monotonic() + wait
        while not self._try_lock():
            if self._show_running():
                return False
            if time.monotonic() > deadline:
                print("[Start] another AURON is stuck in the background; starting anyway.")
                return True
            time.sleep(0.25)
        return True

    def _show_running(self) -> bool:
        from PyQt6.QtNetwork import QLocalSocket
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        found = socket.waitForConnected(500)
        socket.abort()
        return found

    def listen(self, show) -> None:
        """Call show() on the Qt thread whenever AURON is started again."""
        if self._file is None:
            return
        from PyQt6.QtNetwork import QLocalServer
        QLocalServer.removeServer(self.name)       # left behind by a crash
        self._server = QLocalServer()
        self._server.newConnection.connect(
            lambda: (self._server.nextPendingConnection().deleteLater(), show()))
        if not self._server.listen(self.name):
            print(f"[Start] {self._server.errorString()}")

    def closing(self) -> None:
        """AURON is on its way out: a new start should wait for it, not call it."""
        if self._server is not None:
            self._server.close()
            self._server = None
