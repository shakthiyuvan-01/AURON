"""The phone remote against a client that isn't a paired phone, or sends nonsense."""
import asyncio
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from dashboard import server as srv  # noqa: E402


@pytest.fixture
def remote(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "_devices_file", lambda: tmp_path / "remote_devices.json")
    monkeypatch.setattr(srv, "UPLOADS_DIR", tmp_path / "uploads")
    (tmp_path / "uploads").mkdir()
    server = srv.DashboardServer()
    yield server
    if server._sock:
        server._sock.close()


@pytest.fixture
def client(remote):
    return TestClient(remote.app)


@pytest.fixture
def signed_in(remote, client):
    r = client.post("/login", json={"pin": remote.new_key()}).json()
    client.headers["Authorization"] = f"Bearer {r['token']}"
    return client


def _call(app, path, headers, chunks):
    """Send a request body piece by piece. Returns (status, pieces the server took)."""
    taken, status = [], []

    async def receive():
        if len(taken) < len(chunks):
            taken.append(1)
            return {"type": "http.request", "body": chunks[len(taken) - 1], "more_body": len(taken) < len(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "https", "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
             "headers": headers, "client": ("192.168.1.9", 5000), "server": ("192.168.1.2", 8000)}
    asyncio.run(app(scope, receive, send))
    return status[0], len(taken)


FORM = [(b"content-type", b"multipart/form-data; boundary=b")]


def test_upload_without_a_sign_in_is_refused_before_it_is_read(remote):
    status, taken = _call(remote.app, "/api/upload", FORM, [b"x" * 1024] * 50)
    assert (status, taken) == (401, 0)
    assert not list(remote._uploads_dir.iterdir())


def test_oversized_requests_are_refused_by_their_length(remote):
    status, taken = _call(remote.app, "/login", [(b"content-length", b"999999999")], [b"x"])
    assert (status, taken) == (413, 0)


def test_oversized_requests_without_a_length_stop_being_read(remote):
    status, taken = _call(remote.app, "/login", [], [b"x" * (256 * 1024)] * 100)
    assert status in (401, 413)
    assert taken <= srv.MAX_BODY_BYTES // (256 * 1024) + 1


def test_upload_over_the_limit_leaves_nothing_behind(remote, signed_in, monkeypatch):
    monkeypatch.setattr(srv, "MAX_UPLOAD_MB", 0)
    r = signed_in.post("/api/upload", files={"file": ("a.txt", b"hello")})
    assert r.status_code == 400
    r = signed_in.post("/api/upload", files={"file": ("a.txt", b"x" * (srv.MAX_BODY_BYTES + 1))})
    assert r.status_code == 413
    assert not list(remote._uploads_dir.iterdir())


def test_same_name_twice_keeps_both_files(remote, signed_in):
    names = [signed_in.post("/api/upload", files={"file": ("a.txt", b"hi")}).json()["name"] for _ in range(2)]
    assert names == ["a.txt", "a (1).txt"]


@pytest.mark.parametrize("body", ["[1, 2]", '"text"', "5", "null", "not json", ""])
def test_nonsense_bodies_get_an_answer_not_a_crash(signed_in, body):
    assert signed_in.post("/login", content=body).status_code == 401
    assert signed_in.post("/api/device-login", content=body).status_code == 401
    assert signed_in.post("/api/command", content=body).status_code == 200


@pytest.mark.parametrize("body, status", [({"text": 5}, 200), ({"text": ["a"]}, 200), ({"enc": 5}, 400),
                                          ({"enc": "AAAA"}, 400)])
def test_wrong_types_in_a_command(signed_in, body, status):
    assert signed_in.post("/api/command", json=body).status_code == status


def test_websocket_survives_nonsense(remote, signed_in):
    token = signed_in.headers["Authorization"].removeprefix("Bearer ")
    with signed_in.websocket_connect(f"/ws?token={token}") as ws:
        for message in ([1], {"type": "command", "text": 5}, {"type": "command", "enc": 7}, {"type": "ping"}):
            ws.send_text(json.dumps(message))
        while ws.receive_json()["type"] != "pong":
            pass
    assert remote._command_queue.get_nowait() == "5"


@pytest.mark.parametrize("path", ["/api/events", "/uploads/a.txt"])
def test_reading_needs_a_sign_in(client, path):
    assert client.get(path).status_code == 401


def test_wake_needs_a_sign_in(remote, client):
    woken = []
    remote.set_wake_callback(lambda: woken.append(1))
    assert client.post("/api/wake").status_code == 401
    assert woken == []


def test_wake_from_a_paired_phone(remote, signed_in):
    woken = []
    remote.set_wake_callback(lambda: woken.append(1))
    assert signed_in.post("/api/wake").json() == {"ok": True}
    assert woken == [1]


@pytest.mark.parametrize("name", ["..%2F..%2Fremote_devices.json", "%2e%2e", "missing.txt"])
def test_downloads_stay_in_the_uploads_folder(signed_in, name):
    assert signed_in.get(f"/uploads/{name}").status_code == 404


def test_public_pages_load_and_cannot_be_framed(client):
    for path in ("/health", "/login", "/auto-login", "/", "/trust", "/auron-remote.crt", "/favicon.ico",
                 "/static/crypto.js"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["x-frame-options"] == "DENY" and r.headers["referrer-policy"] == "no-referrer"


def test_expired_key_does_not_sign_in(remote, client):
    key = remote.new_key(expiry_secs=-1)
    assert client.post("/login", json={"pin": key}).status_code == 401


def test_a_callback_that_fails_does_not_block_pairing(remote, client):
    def broken():
        raise RuntimeError("window closed")
    remote.set_connect_callback(broken)
    remote.set_wake_callback(broken)
    r = client.post("/login", json={"pin": remote.new_key()}).json()
    head = {"Authorization": f"Bearer {r['token']}"}
    assert client.post("/api/command", json={"text": "hi"}, headers=head).status_code == 200


def test_history_is_bounded(remote):
    async def fill():
        for i in range(400):
            await remote.broadcast({"type": "sys", "text": str(i)})
    asyncio.run(fill())
    assert len(remote._history) == 300 and remote._event_count == 400


def test_status_text(remote):
    remote.error, remote._ip = None, "127.0.0.1"
    assert "Wi-Fi" in remote.status_text()
    remote._ip = "192.168.1.2"
    assert "same Wi-Fi" in remote.status_text()
    remote.error = "broken"
    assert remote.status_text() == "broken"
    assert remote.get_trust_url().endswith("/trust")


def test_no_free_port_is_explained(remote, monkeypatch):
    monkeypatch.setattr(srv, "_bind_socket", lambda: None)
    remote.new_key()
    assert "all in use" in remote.error


class Netsh:
    """Windows' firewall command: the rule exists after the admin prompt is accepted."""

    def __init__(self, exists=False, accept=True):
        self.exists, self.accept, self.scripts = exists, accept, []

    def __call__(self, argv, **_):
        if argv[0] == "powershell":
            self.scripts.append(argv[-1])
            self.exists = self.accept
        found = argv[0] == "netsh" and self.exists
        return type("R", (), {"returncode": 0 if found else 1, "stdout": srv.FIREWALL_RULE if found else ""})


@pytest.mark.parametrize("netsh, result, prompts", [
    (Netsh(exists=True), "ok", 0), (Netsh(), "added", 1), (Netsh(accept=False), "declined", 1)])
def test_firewall_rule_is_for_the_local_network_only(monkeypatch, netsh, result, prompts):
    monkeypatch.setattr(srv.sys, "platform", "win32")
    monkeypatch.setattr(srv.subprocess, "run", netsh)
    assert srv.ensure_firewall_rule() == result
    assert len(netsh.scripts) == prompts
    assert all("remoteip=localsubnet" in s for s in netsh.scripts)


def test_firewall_problems_are_returned_not_raised(monkeypatch):
    monkeypatch.setattr(srv.sys, "platform", "win32")

    def fail(*_a, **_k):
        raise OSError("no netsh")
    monkeypatch.setattr(srv.subprocess, "run", fail)
    assert srv.ensure_firewall_rule() == "error: no netsh"
    monkeypatch.setattr(srv.sys, "platform", "linux")
    assert srv.ensure_firewall_rule() == "skipped"
