"""Phone remote: the QR link must open, log in, and carry commands to AURON."""

import asyncio
import base64
import os
import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding
    DEPS = True
except Exception:
    DEPS = False


@unittest.skipUnless(DEPS, "fastapi / cryptography not installed")
class PhoneRemoteTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from dashboard import server as srv
        self.srv = srv
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["LOCALAPPDATA"] = self.tmp.name
        srv._devices_file = lambda: Path(self.tmp.name) / "remote_devices.json"
        srv.UPLOADS_DIR = Path(self.tmp.name)
        self.server = srv.DashboardServer()
        self.server._uploads_dir = Path(self.tmp.name)
        self.client = TestClient(self.server.app)

    def tearDown(self):
        if self.server._sock:
            self.server._sock.close()
        self.tmp.cleanup()

    def _login_with_qr(self):
        key = self.server.new_key()
        auto = self.server.get_auto_login_url(key)
        self.assertIn(f"/auto-login?key={key}", auto)
        page = self.client.get("/auto-login", params={"key": key})
        self.assertEqual(page.status_code, 200)
        self.assertIn("fetch('/login'", page.text)
        # Opening the page must not use the key up; only the page's POST does.
        self.assertIn(key, self.server._pending_keys)
        r = self.client.post("/login", json={"pin": key}).json()
        self.assertTrue(r["ok"])
        return key, r

    def test_remote_key_api_used_by_settings_button(self):
        # Settings → OPEN REMOTE CONTROL calls these; get_manual_url was missing.
        self.server.new_key()
        self.assertTrue(self.server.get_url().startswith("https://"))
        self.assertEqual(self.server.get_manual_url(), self.server.get_url())
        self.assertIn(str(self.server.port), self.server.get_url())

    def test_qr_link_logs_in_and_key_is_one_time(self):
        key, r = self._login_with_qr()
        self.assertTrue(r["device_token"])
        again = self.client.post("/login", json={"pin": key})
        self.assertEqual(again.status_code, 401)

    def _guess(self, key="WRONG1"):
        return self.client.post("/login", json={"pin": key})

    def test_login_blocks_after_too_many_wrong_keys(self):
        now = [1000.0]
        self.server._login_limiter._clock = lambda: now[0]
        key = self.server.new_key()
        for _ in range(self.srv.LOGIN_MAX_FAILURES):
            self.assertEqual(self._guess().status_code, 401)
        blocked = self._guess(key)      # even the right key has to wait
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.headers["Retry-After"], str(self.srv.LOGIN_WINDOW_SECS))
        self.assertEqual(blocked.json()["retry_after"], self.srv.LOGIN_WINDOW_SECS)
        self.assertIn(key, self.server._pending_keys)
        now[0] += self.srv.LOGIN_WINDOW_SECS
        self.assertEqual(self._guess(key).status_code, 200)

    def test_login_limit_is_per_phone_and_cleared_by_success(self):
        limiter = self.srv.LoginLimiter(max_failures=2)
        limiter.record_failure("192.168.1.5")
        limiter.record_failure("192.168.1.5")
        self.assertGreater(limiter.retry_after("192.168.1.5"), 0)
        self.assertEqual(limiter.retry_after("192.168.1.6"), 0)
        self._guess()
        self._login_with_qr()
        self.assertEqual(self.server._login_limiter._failures, {})

    def test_served_over_https_only(self):
        import threading
        import requests
        server = self.server
        server.new_key()                # the port stays closed until a phone is wanted
        thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
        thread.start()
        base = f"127.0.0.1:{server.port}"
        from cryptography.hazmat.primitives.serialization import Encoding
        cert = str(Path(self.tmp.name) / "ca.pem")       # what a phone installs from /trust
        Path(cert).write_bytes(server._ca_cert.public_bytes(Encoding.PEM))
        with requests.Session() as http:
            http.trust_env = False
            self.assertTrue(http.get(f"https://{base}/health", verify=cert, timeout=10).json()["ok"])
            with self.assertRaises(requests.exceptions.ConnectionError):
                http.get(f"http://{base}/health", timeout=10)

    def test_certificate_is_reused_private_and_replaced_when_broken(self):
        path = self.server._cert_path
        first = path.read_bytes()
        self.assertEqual(self.srv.ensure_cert().read_bytes(), first)
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_text("broken")
        self.assertIn(b"BEGIN CERTIFICATE", self.srv.ensure_cert().read_bytes())

    def test_port_opens_only_when_a_phone_needs_it(self):
        self.assertIsNone(self.server._sock)
        self.server.new_key()
        self.assertIsNotNone(self.server._sock)
        self._login_with_qr()
        self.server._sock.close()
        restarted = self.srv.DashboardServer()       # a paired phone may come back
        self.assertIsNotNone(restarted._sock)
        restarted._sock.close()

    def test_certificate_is_signed_by_an_authority_limited_to_private_addresses(self):
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.x509 import verification as v
        ca_key, ca = self.srv.ensure_ca()
        self.assertEqual(self.srv.ensure_ca()[1], ca)
        got = self.client.get("/auron-remote.crt")
        self.assertEqual(x509.load_der_x509_certificate(got.content), ca)
        self.assertNotIn(b"PRIVATE", got.content)
        self.assertNotIn("PRIVATE", self.srv._ca_file().read_text())
        self.assertEqual(self.server.get_fingerprint().count(":"), 31)
        self.assertEqual(self.client.get("/trust").status_code, 200)

        verifier = lambda subject: (v.PolicyBuilder().store(v.Store([ca])).build_server_verifier(subject))
        leaf = x509.load_pem_x509_certificate(self.server._cert_path.read_bytes())
        verifier(x509.IPAddress(ipaddress.ip_address("127.0.0.1"))).verify(leaf, [])
        # The same authority must not be able to vouch for a real website.
        from cryptography.hazmat.primitives import hashes
        fake = (self.srv._new_cert("x", ca.subject, leaf.public_key(), 30)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("google.com")]), False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
                .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), False)
                .sign(ca_key, hashes.SHA256()))
        with self.assertRaises(v.VerificationError):
            verifier(x509.DNSName("google.com")).verify(fake, [])

    def test_certificate_follows_the_address_and_keeps_known_ones(self):
        from unittest import mock
        from cryptography import x509
        def ips(at):
            with mock.patch.object(self.srv, "_candidate_ips", return_value=[at]):
                return self.srv._cert_ips(x509.load_pem_x509_certificate(self.srv.ensure_cert().read_bytes()))
        self.assertIn("192.168.1.5", ips("192.168.1.5"))
        self.assertLessEqual({"10.0.0.9", "192.168.1.5"}, set(ips("10.0.0.9")))
        before = self.server._cert_path.read_bytes()
        ips("192.168.1.5")
        self.assertEqual(self.server._cert_path.read_bytes(), before)

    def test_only_the_local_network_gets_an_answer(self):
        def status(host):
            c = TestClient(self.srv.LocalNetworkOnly(self.server.app), client=(host, 5000))
            return c.get("/health", headers={"X-Forwarded-For": "192.168.1.5"}).status_code
        for host in ("192.168.1.5", "10.0.0.2", "127.0.0.1"):
            self.assertEqual(status(host), 200, host)
        for host in ("8.8.8.8", "100.64.0.1", "169.254.1.1", ""):
            self.assertEqual(status(host), 403, host)
        from starlette.websockets import WebSocketDisconnect
        c = TestClient(self.srv.LocalNetworkOnly(self.server.app), client=("8.8.8.8", 5000))
        with self.assertRaises(WebSocketDisconnect):
            with c.websocket_connect("/ws"):
                pass

    def test_forgetting_phones_signs_them_out_now(self):
        _, r = self._login_with_qr()
        hdr = {"Authorization": f"Bearer {r['token']}"}
        self.assertEqual(self.client.get("/api/events", headers=hdr).status_code, 200)
        self.assertEqual(self.server.paired_count, 1)
        self.server.forget_devices()
        self.assertEqual(self.client.get("/api/events", headers=hdr).status_code, 401)
        self.assertEqual(self._device_login(r).status_code, 401)

    def _device_login(self, r):
        return self.client.post("/api/device-login", json={"device_token": r["device_token"]})

    def test_unused_phone_has_to_pair_again(self):
        _, r = self._login_with_qr()
        phone = next(iter(self.server._device_sessions.values()))
        phone["seen"] -= (self.srv.DEVICE_IDLE_DAYS - 1) * 86400
        self.assertEqual(self._device_login(r).status_code, 200)     # and is fresh again
        self.assertEqual(self._device_login(r).status_code, 200)
        phone["seen"] -= (self.srv.DEVICE_IDLE_DAYS + 1) * 86400
        self.assertEqual(self._device_login(r).status_code, 401)

    def test_saved_phones_cannot_be_used_by_whoever_reads_the_file(self):
        key, r = self._login_with_qr()
        text = self.srv._devices_file().read_text()
        self.assertNotIn(r["device_token"], text)
        self.assertNotIn(f'"{key}"', text)

    def test_phones_paired_with_an_earlier_version_stay_paired(self):
        import json
        self.srv._devices_file().write_text(json.dumps({"old-token": {"key": "ABC234", "paired": 1.0}}))
        server = self.srv.DashboardServer()
        server._sock.close()
        d = TestClient(server.app).post("/api/device-login", json={"device_token": "old-token"}).json()
        self.assertEqual(d["key"], "ABC234")
        self.assertNotIn("old-token", self.srv._devices_file().read_text())

    def test_no_plain_http_fallback_without_certificate(self):
        from unittest import mock
        with mock.patch.object(self.srv, "ensure_cert", side_effect=OSError("disk full")):
            server = self.srv.DashboardServer()
        try:
            self.assertIn("disk full", server.error)
            asyncio.run(server.serve())
            self.assertFalse(server.running)
        finally:
            if server._sock:
                server._sock.close()

    def test_events_can_be_polled_without_websocket(self):
        self.assertEqual(self.client.get("/api/events").status_code, 401)
        _, r = self._login_with_qr()
        hdr = {"Authorization": f"Bearer {r['token']}"}
        asyncio.run(self.server.broadcast({"type": "sys", "text": "one"}))
        first = self.client.get("/api/events", headers=hdr).json()
        self.assertEqual(first["events"][-1]["text"], "one")
        after = {"after": first["next"]}
        self.assertEqual(self.client.get("/api/events", headers=hdr, params=after).json()["events"], [])
        asyncio.run(self.server.broadcast({"type": "sys", "text": "two"}))
        new = self.client.get("/api/events", headers=hdr, params=after).json()["events"]
        self.assertEqual([e["text"] for e in new], ["two"])

    def test_paired_phone_reconnects_after_restart(self):
        _, r = self._login_with_qr()
        if self.server._sock:
            self.server._sock.close()
        restarted = self.srv.DashboardServer()
        try:
            c = TestClient(restarted.app)
            d = c.post("/api/device-login", json={"device_token": r["device_token"]}).json()
            self.assertTrue(d["ok"])
            self.assertTrue(d["token"])
        finally:
            if restarted._sock:
                restarted._sock.close()

    def test_encrypted_command_reaches_queue(self):
        key, r = self._login_with_qr()
        aes = self.srv._derive_key(key)
        iv = os.urandom(16)
        padder = padding.PKCS7(128).padder()
        data = padder.update(b"open notepad") + padder.finalize()
        enc = Cipher(algorithms.AES(aes), modes.CBC(iv)).encryptor()
        blob = base64.b64encode(iv + enc.update(data) + enc.finalize()).decode()
        res = self.client.post("/api/command", json={"enc": blob},
                               headers={"Authorization": f"Bearer {r['token']}"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.server._command_queue.get_nowait(), "open notepad")

    def test_app_page_uses_same_salt_as_server(self):
        html = (Path(self.srv.STATIC_DIR) / "app.html").read_text(encoding="utf-8")
        self.assertIn(self.srv._AES_SALT.decode(), html)

    def test_websocket_connects_and_rejects_bad_token(self):
        _, r = self._login_with_qr()
        with self.client.websocket_connect(f"/ws?token={r['token']}") as ws:
            ws.send_json({"type": "command", "text": "hello"})
            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json()["type"] in ("sys", "pong"), True)
        self.assertEqual(self.server._command_queue.get_nowait(), "hello")
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect) as cm:
            with self.client.websocket_connect("/ws?token=nope") as ws:
                ws.receive_json()
        self.assertEqual(cm.exception.code, 4001)

    def test_unauthorized_command_rejected(self):
        res = self.client.post("/api/command", json={"text": "x"})
        self.assertEqual(res.status_code, 401)

    def test_upload_from_phone(self):
        if not self.srv._UPLOAD_OK:
            self.skipTest("python-multipart not installed")
        _, r = self._login_with_qr()
        hdr = {"Authorization": f"Bearer {r['token']}"}
        res = self.client.post("/api/upload", headers=hdr,
                               files={"file": ("../evil name.txt", b"hi")})
        self.assertEqual(res.status_code, 200)
        name = res.json()["name"]
        self.assertNotIn("/", name)
        dl = self.client.get(f"/uploads/{name}", params={"token": r["token"]})
        self.assertEqual(dl.content, b"hi")

    def test_lan_ip_prefers_home_wifi(self):
        self.assertTrue(self.srv._is_lan("192.168.1.5"))
        self.assertFalse(self.srv._is_lan("127.0.0.1"))
        self.assertLess(self.srv._lan_rank("192.168.1.5"), self.srv._lan_rank("172.22.0.1"))

    def test_address_lookup_reads_adapters_and_never_uses_dns(self):
        from types import SimpleNamespace as NS
        from unittest import mock
        import psutil
        addrs = {"en0": [NS(family=socket.AF_INET, address="192.168.1.77")],
                 "old": [NS(family=socket.AF_INET, address="192.168.1.88")]}
        stats = {"en0": NS(isup=True), "old": NS(isup=False)}
        with mock.patch.object(psutil, "net_if_addrs", return_value=addrs), \
                mock.patch.object(psutil, "net_if_stats", return_value=stats), \
                mock.patch.object(socket, "gethostbyname_ex", side_effect=AssertionError("DNS lookup")):
            ips = self.srv._candidate_ips()
        self.assertIn("192.168.1.77", ips)
        self.assertNotIn("192.168.1.88", ips)


if __name__ == "__main__":
    unittest.main()
