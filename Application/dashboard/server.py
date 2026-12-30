"""
dashboard/server.py — AURON phone remote (local HTTPS dashboard)

HTTPS on the local network (port 8000, or the next free port up to 8010). The port
only opens once a phone is paired or being paired, and answers private addresses only.
On top of that: one-time 6-character keys with an attempt limit per phone,
bearer tokens, and AES-256-CBC for commands with a session-key-derived key.

Flow:
  1. Settings → Remote → OPEN REMOTE CONTROL makes a one-time key and a QR.
  2. The QR opens  https://<pc-ip>:<port>/auto-login?key=XXXXXX  on the phone.
     That page logs in with JavaScript (so link previewers can't burn the key),
     remembers the phone, and opens the remote.
  3. The phone stays paired: next time, https://<pc-ip>:<port> reconnects on its
     own, even after AURON restarts, until it goes unused for DEVICE_IDLE_DAYS or
     Settings → Remote → FORGET PAIRED PHONES is pressed.

No public authority can vouch for an address inside a home, so this install has
its own: a private certificate authority that signs the HTTPS certificate. A
phone that installs it from /trust checks the connection like any other site;
one that doesn't shows a warning the first time. The authority is limited to
private network addresses, so it can never vouch for a real website.
"""

import asyncio
import base64
import datetime
import hashlib
import ipaddress
import json
import math
import os
import re
import secrets
import socket
import string
import subprocess
import sys
import threading
import time
from pathlib import Path

_DEPS_OK = False
try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse, Response
    import uvicorn
    _DEPS_OK = True
except ImportError:
    pass

# python-multipart is needed for file uploads — optional dependency
_UPLOAD_OK = False
try:
    import python_multipart  # noqa: F401
    _UPLOAD_OK = True
except Exception:
    try:
        import multipart  # noqa: F401  (older python-multipart)
        _UPLOAD_OK = True
    except Exception:
        pass

BASE_DIR      = Path(__file__).resolve().parent.parent
STATIC_DIR    = Path(__file__).parent / "static"
PORT          = 8000                  # first port tried
PORT_RANGE    = range(8000, 8011)     # fallbacks when 8000 is taken
MAX_UPLOAD_MB = 500
MAX_BODY_BYTES = 1024 * 1024         # any other request; a command is a few hundred bytes
FIREWALL_RULE = "AURON Phone Remote (local network)"
OLD_FIREWALL_RULE = "AURON Phone Remote"    # let any address in; replaced

LOGIN_MAX_FAILURES = 5                # wrong keys allowed per phone (IP address)...
LOGIN_WINDOW_SECS  = 60               # ...within this many seconds

DEVICE_IDLE_DAYS = 30                 # a paired phone unused this long must pair again

CA_DAYS         = 3650
CERT_DAYS       = 820                 # iPhones reject certificates over 825 days
CERT_RENEW_DAYS = 30                  # replace it when this close to expiring


def _make_uploads_dir() -> Path:
    """Return (and create) the cross-platform uploads folder."""
    for candidate in [
        Path.home() / "Downloads" / "AURON Uploads",
        Path.home() / "Documents" / "AURON Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()


def _devices_file() -> Path:
    """Where paired phones are remembered, so they reconnect after a restart."""
    try:
        from core.user_paths import get_user_data_dir
        return get_user_data_dir() / "remote_devices.json"
    except Exception:
        return BASE_DIR / "core" / "config" / "remote_devices.json"


def _cert_file() -> Path:
    """The remote's private key and certificate, in one PEM file."""
    return _devices_file().with_name("remote_tls.pem")


def _ca_file() -> Path:
    """This install's certificate authority (encrypted, see core/secret_store.py)."""
    return _devices_file().with_name("remote_ca.json")


_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

# ── AES-256-CBC ───────────────────────────────────────────────────────────────
_AES_SALT = b'AURON-DASHBOARD-v1'   # app.html uses the same salt


def _derive_key(session_key: str) -> bytes:
    """SHA-256(sessionKey‖salt) → 32-byte AES-256 key."""
    return hashlib.sha256(session_key.encode('utf-8') + _AES_SALT).digest()


def _decrypt_cbc(aes_key: bytes, enc_b64: str) -> str:
    """Decrypt base64(IV[16] ‖ ciphertext) with AES-256-CBC + PKCS7."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding as sym_pad
    raw      = base64.b64decode(enc_b64)
    iv, ct   = raw[:16], raw[16:]
    dec      = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()  # inside HTTPS, which checks it wasn't changed  # nosemgrep: crypto-mode-without-authentication
    padded   = dec.update(ct) + dec.finalize()
    unpadder = sym_pad.PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode('utf-8')


# ── CryptoJS (shipped in static/, CDN only as a last resort) ─────────────────
_CRYPTOJS_CDN  = ("https://cdnjs.cloudflare.com/ajax/libs/"
                  "crypto-js/4.2.0/crypto-js.min.js")
_CRYPTOJS_FILE = STATIC_DIR / "crypto-js.min.js"


# ── network helpers ───────────────────────────────────────────────────────────

_PRIVATE_NETS = [ipaddress.ip_network(n) for n in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")]


def _is_lan(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    # The certificate authority below is limited to exactly these ranges.
    return a.version == 4 and not a.is_loopback and any(a in net for net in _PRIVATE_NETS)


def _lan_rank(ip: str) -> int:
    """Lower is better: home Wi-Fi ranges first, VM/Docker-style ranges last."""
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    if ip.startswith("172."):
        return 2
    return 3


def _candidate_ips() -> list[str]:
    ips: list[str] = []
    # The address used for the default route — normally the Wi-Fi/Ethernet one.
    # UDP connect sends no packets, so this works offline too.
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1", "10.255.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if _is_lan(ip) and ip not in ips:
                ips.append(ip)
                break
        except Exception:
            pass
    # Ask the network adapters, not DNS: looking up this computer's own name can
    # hang for over a minute on a Mac.
    try:
        import psutil
        up = {name for name, st in psutil.net_if_stats().items() if st.isup}
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if (name in up and a.family == socket.AF_INET
                        and _is_lan(a.address) and a.address not in ips):
                    ips.append(a.address)
    except Exception:
        pass
    return ips


def _local_ip() -> str:
    """Best LAN-facing IPv4 address for the phone to reach, no internet required."""
    ips = _candidate_ips()
    if not ips:
        return "127.0.0.1"
    first = ips[0]
    # Keep the default-route address unless it looks like a virtual adapter
    # (e.g. 172.x from WSL/Hyper-V) and a home-network address exists.
    best = min(ips, key=_lan_rank)
    return best if _lan_rank(best) < _lan_rank(first) else first


# ── HTTPS certificate ─────────────────────────────────────────────────────────

def _new_cert(subject: str, issuer, public_key, days: int):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)])
    now  = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer or name)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=days - 1))
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False))


def _expires_soon(cert) -> bool:
    renew_at = cert.not_valid_after_utc - datetime.timedelta(days=CERT_RENEW_DAYS)
    return datetime.datetime.now(datetime.timezone.utc) >= renew_at


def _key_pem(key) -> bytes:
    from cryptography.hazmat.primitives import serialization
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def ensure_ca() -> tuple:
    """(private key, certificate) of this install's authority, created on first run."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from core.secret_store import load_secret_json, save_secret_json

    path = _ca_file()
    try:
        saved = load_secret_json(path)
        key   = serialization.load_pem_private_key(saved["key"].encode(), password=None)
        cert  = x509.load_pem_x509_certificate(saved["cert"].encode())
        if key.public_key() == cert.public_key() and not _expires_soon(cert):
            return key, cert
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[Dashboard] The remote's certificate authority is replaced: {e}")

    key = ec.generate_private_key(ec.SECP256R1())  # P-256, which every phone supports  # nosemgrep: insufficient-ec-key-size
    # Different per install, so a phone paired with two computers can tell them apart.
    subject = f"AURON Phone Remote {secrets.token_hex(3).upper()}"
    allowed = [x509.IPAddress(net) for net in _PRIVATE_NETS]
    cert = (_new_cert(subject, None, key.public_key(), CA_DAYS)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(
                digital_signature=False, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                encipher_only=False, decipher_only=False), critical=True)
            # Not critical: a phone that can't check this must still accept the rest.
            .add_extension(x509.NameConstraints(
                permitted_subtrees=allowed + [x509.DNSName("localhost")],
                excluded_subtrees=None), critical=False)
            .sign(key, hashes.SHA256()))
    save_secret_json(path, {"key": _key_pem(key).decode(),
                            "cert": cert.public_bytes(serialization.Encoding.PEM).decode()})
    return key, cert


def _cert_ips(cert) -> list[str]:
    from cryptography import x509
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return [str(ip) for ip in names.get_values_for_type(x509.IPAddress)]


def _load_cert(path: Path, ca_cert):
    """The saved certificate, or None if it is broken, expiring or not from this authority."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    try:
        pem  = path.read_bytes()
        cert = x509.load_pem_x509_certificate(pem)
        key  = load_pem_private_key(pem, password=None)
        cert.verify_directly_issued_by(ca_cert)
        _cert_ips(cert)
    except Exception:
        return None
    return cert if key.public_key() == cert.public_key() and not _expires_soon(cert) else None


def ensure_cert() -> Path:
    """Return the remote's certificate file, signed by this install's authority.

    It is kept until it expires or the computer gets an address it doesn't list.
    Earlier addresses stay listed, so going back to a known Wi-Fi changes nothing.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID
    from core.secret_store import write_private

    path = _cert_file()
    ca_key, ca_cert = ensure_ca()
    current = ["127.0.0.1"] + _candidate_ips()
    known   = _load_cert(path, ca_cert)
    listed  = _cert_ips(known) if known else []
    if known and set(current) <= set(listed):
        return path

    ips = list(dict.fromkeys(current + listed))[:12]
    key = ec.generate_private_key(ec.SECP256R1())  # P-256, which every phone supports  # nosemgrep: insufficient-ec-key-size
    cert = (_new_cert("AURON Phone Remote", ca_cert.subject, key.public_key(), CERT_DAYS)
            .add_extension(x509.SubjectAlternativeName(
                [x509.DNSName("localhost")]
                + [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    # The web server can only load the key from a plain file, so it is owner-only.
    write_private(path, _key_pem(key) + cert.public_bytes(serialization.Encoding.PEM))
    return path


def fingerprint(cert) -> str:
    from cryptography.hazmat.primitives import hashes
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


# ── local network only ───────────────────────────────────────────────────────

def _is_local_peer(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback or _is_lan(host)
    except ValueError:
        return False


class LocalNetworkOnly:
    """Drops requests from outside the local network before any page or login runs.

    The firewall rule says the same on Windows; this also holds on a Mac, with
    the firewall off, or when a router forwards the port to this computer.
    """

    def __init__(self, app):
        self._app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            host = (scope.get("client") or ("",))[0]
            if not _is_local_peer(host):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await send({"type": "http.response.start", "status": 403, "headers": []})
                    await send({"type": "http.response.body", "body": b""})
                return
        await self._app(scope, receive, send)


async def _json_body(req) -> dict:
    """The request's JSON object; anything else a client sends counts as empty."""
    try:
        body = await req.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


class _BodyTooBig(Exception):
    pass


class RequestGuard:
    """Stops oversized requests, and uploads without a sign-in, before reading them.

    FastAPI reads a whole form before the page's own code runs, so a check inside
    the upload page is too late: any device on the Wi-Fi could fill the disk.
    Also adds the headers that keep the remote out of other sites' frames.
    """

    _HEADERS = [(b"x-frame-options", b"DENY"), (b"x-content-type-options", b"nosniff"),
                (b"referrer-policy", b"no-referrer")]

    def __init__(self, app, signed_in):
        self._app, self._signed_in = app, signed_in

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started, seen, limit = False, 0, MAX_BODY_BYTES

        async def guarded_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message = {**message, "headers": [*message.get("headers", []), *self._HEADERS]}
            await send(message)

        async def guarded_receive():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise _BodyTooBig
            return message

        async def refuse(status: int, error: str):
            await JSONResponse({"error": error}, status_code=status)(scope, receive, guarded_send)

        if scope["path"].rstrip("/") == "/api/upload":
            if not self._signed_in(Request(scope)):
                await refuse(401, "Unauthorized")
                return
            limit += MAX_UPLOAD_MB * 1024 * 1024
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            await refuse(413, "Too big")
            return
        try:
            await self._app(scope, guarded_receive, guarded_send)
        except _BodyTooBig:
            if not started:
                await refuse(413, "Too big")


def _bind_socket() -> "socket.socket | None":
    """Bind the first free port in PORT_RANGE on all interfaces."""
    for port in PORT_RANGE:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # nosemgrep: avoid-bind-to-all-interfaces
        try:
            if sys.platform != "win32":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", port))  # LocalNetworkOnly refuses every other network  # nosec B104
            s.listen(64)
            s.setblocking(False)
            return s
        except OSError:
            s.close()
    return None


def ensure_firewall_rule() -> str:
    """Windows: allow phones on the Wi-Fi to reach AURON's remote port.

    Windows Firewall silently blocks incoming connections when its first-run
    prompt was dismissed or the Wi-Fi is marked "Public". This adds one inbound
    rule for the remote ports, open to devices on the same network only (one
    admin prompt, only once), and removes the wider rule of older versions.
    Returns a short
    status: "ok", "added", "declined", "skipped" or an error text.
    """
    if sys.platform != "win32":
        return "skipped"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
            capture_output=True, text=True, timeout=10, creationflags=flags,
        )
        if r.returncode == 0 and FIREWALL_RULE in (r.stdout or ""):
            return "ok"
        ports = f"{PORT_RANGE.start}-{PORT_RANGE.stop - 1}"
        args = (f'/c netsh advfirewall firewall delete rule name="{OLD_FIREWALL_RULE}" & '
                f'netsh advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in '
                f'action=allow protocol=TCP localport={ports} remoteip=localsubnet profile=any')
        ps = ("Start-Process -FilePath cmd.exe -Verb RunAs -WindowStyle Hidden -Wait "
              f"-ArgumentList '{args}'")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, timeout=120, creationflags=flags)
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
            capture_output=True, text=True, timeout=10, creationflags=flags,
        )
        return "added" if (r.returncode == 0 and FIREWALL_RULE in (r.stdout or "")) else "declined"
    except Exception as e:
        return f"error: {e}"


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


_SAFE_NAME = re.compile(r'[^A-Za-z0-9._ ()\-]+')


def _safe_filename(name: str) -> str:
    name = Path(name or "file").name
    name = _SAFE_NAME.sub("_", name).strip(" .") or "file"
    return name[:150]


# ── login attempt limit ───────────────────────────────────────────────────────

class LoginLimiter:
    """Counts wrong keys per IP address over a sliding window."""

    def __init__(self, max_failures: int = LOGIN_MAX_FAILURES,
                 window_secs: float = LOGIN_WINDOW_SECS, clock=time.monotonic):
        self._max    = max_failures
        self._window = window_secs
        self._clock  = clock
        self._failures: dict[str, list[float]] = {}

    def retry_after(self, ip: str) -> int:
        """Seconds until this address may try again, or 0 if it may try now."""
        now = self._clock()
        self._failures = {
            addr: recent for addr, times in self._failures.items()
            if (recent := [t for t in times if now - t < self._window])}
        times = self._failures.get(ip, [])
        if len(times) < self._max:
            return 0
        return max(1, math.ceil(times[-self._max] + self._window - now))

    def record_failure(self, ip: str) -> None:
        self._failures.setdefault(ip, []).append(self._clock())

    def reset(self, ip: str) -> None:
        self._failures.pop(ip, None)


# ── DashboardServer ───────────────────────────────────────────────────────────

class DashboardServer:

    def __init__(self):
        if not _DEPS_OK:
            raise RuntimeError(
                'Phone remote needs: pip install fastapi "uvicorn[standard]" cryptography'
            )
        self._ip                          = _local_ip()
        self._sock: socket.socket | None  = None
        self._loop                        = None
        self.port                         = PORT
        self.running                      = False
        self.error: str | None            = None
        self._cert_path: Path | None      = None
        self._ca_cert                     = None
        try:
            self._cert_path               = ensure_cert()
            self._ca_cert                 = ensure_ca()[1]
        except Exception as e:
            # Stay off rather than fall back to an unencrypted connection.
            self.error = f"Could not create the HTTPS certificate: {e}"
        self._login_limiter               = LoginLimiter()
        self._tokens: set[str]            = set()
        self._token_keys: dict[str, str]  = {}   # auth_token → session_key
        self._aes_cache:  dict[str, bytes]= {}   # session_key → AES bytes
        self._clients: set = set()
        self._history: list[dict]         = []
        self._event_count                 = 0    # events ever added to _history
        self._command_queue               = asyncio.Queue()
        self._wake_callback               = None
        self._connect_callback            = None
        self._pending_keys: dict[str, float] = {}
        self._devices_path                = _devices_file()
        self._device_sessions: dict[str, dict] = self._load_devices()
        self._uploads_dir                 = UPLOADS_DIR
        self._login_html                  = _read("login.html")
        self._app_html                    = _read("app.html")
        self._auto_html                   = _read("auto-login.html")
        self.app                          = self._build_app()
        if self._device_sessions:
            self._open_port()

    def _open_port(self) -> None:
        """Bind the port, once. Until a phone needs it, nothing listens."""
        if self._sock or not self._cert_path:
            return
        self._sock = _bind_socket()
        if self._sock:
            self.port, self.error = self._sock.getsockname()[1], None
        else:
            self.error = f"Ports {PORT_RANGE.start}-{PORT_RANGE.stop - 1} are all in use."

    # ── paired phones ─────────────────────────────────────────────────────

    # On disk: {"version": 2, "phones": {sha256(device token): {key, paired, seen}}}.
    # The token itself is only on the phone, and the session key is encrypted.

    @staticmethod
    def _device_id(device_token: str) -> str:
        return hashlib.sha256(device_token.encode("utf-8")).hexdigest()

    def _load_devices(self) -> dict:
        from core.secret_store import unseal
        try:
            data = json.loads(self._devices_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        now, phones, upgrade = time.time(), {}, data.get("version") != 2
        for dev, saved in (data if upgrade else data.get("phones") or {}).items():
            try:
                phone = {"key": unseal(saved["key"], "remote_device"),
                         "paired": float(saved.get("paired") or now),
                         "seen": float(saved.get("seen") or now)}
            except Exception:
                continue            # damaged, or copied from another computer: pair again
            if phone["key"] and not self._idle(phone, now):
                phones[self._device_id(dev) if upgrade else dev] = phone
        if upgrade and phones:
            self._save_devices(phones)
        return phones

    @staticmethod
    def _idle(phone: dict, now: float) -> bool:
        return now - phone["seen"] > DEVICE_IDLE_DAYS * 86400

    def _save_devices(self, phones: dict | None = None) -> None:
        from core.secret_store import seal, write_private
        phones = self._device_sessions if phones is None else phones
        try:
            out = {dev: {**p, "key": seal(p["key"], "remote_device")} for dev, p in phones.items()}
            write_private(self._devices_path,
                          json.dumps({"version": 2, "phones": out}).encode("utf-8"))
        except Exception as e:
            print(f"[Dashboard] Could not save paired phones: {e}")

    @property
    def paired_count(self) -> int:
        return len(self._device_sessions)

    def forget_devices(self) -> None:
        """Unpair every phone and end the sessions that are open right now."""
        self._device_sessions.clear()
        self._pending_keys.clear()
        self._tokens.clear()
        self._token_keys.clear()
        self._aes_cache.clear()
        self._save_devices()
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._drop_clients(), self._loop)

    async def _drop_clients(self) -> None:
        for ws in list(self._clients):
            try:
                await ws.close(code=4001)
            except Exception:
                pass

    def _issue_token(self, session_key: str) -> str:
        tok = secrets.token_urlsafe(32)
        self._tokens.add(tok)
        self._token_keys[tok] = session_key
        self._aes_key(session_key)
        return tok

    # ── one-time key management ───────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(6))
        self._pending_keys[key] = now + expiry_secs
        # Wi-Fi may have changed since AURON started.
        ip = _local_ip()
        if ip != "127.0.0.1":
            self._ip = ip
        self._open_port()
        return key

    def get_trust_url(self) -> str:
        return f"{self.get_url()}/trust"

    def get_fingerprint(self) -> str:
        """What the phone must show for the certificate it is about to trust."""
        return fingerprint(self._ca_cert) if self._ca_cert else ""

    def get_url(self) -> str:
        return f"https://{self._ip}:{self.port}"

    def get_manual_url(self) -> str:
        return self.get_url()

    def get_auto_login_url(self, key: str) -> str:
        return f"{self.get_url()}/auto-login?key={key}"

    def status_text(self) -> str:
        """One line for the desktop: what the phone needs, or what's wrong."""
        if self.error:
            return self.error
        if self._ip == "127.0.0.1":
            return "No Wi-Fi network found. Connect this PC to Wi-Fi first."
        return ("Phone must be on the same Wi-Fi as this PC. The first time, it warns "
                "about the certificate: tap Advanced (or Show Details) and continue, "
                "or press STOP THE WARNING below.")

    def _aes_key(self, session_key: str) -> bytes:
        if session_key not in self._aes_cache:
            self._aes_cache[session_key] = _derive_key(session_key)
        return self._aes_cache[session_key]

    def _decrypt(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            return _decrypt_cbc(self._aes_key(sk), enc_b64)
        except Exception:
            return None

    # ── callbacks ────────────────────────────────────────────────────────

    def set_wake_callback(self, fn) -> None:
        self._wake_callback = fn

    def set_connect_callback(self, fn) -> None:
        self._connect_callback = fn

    def _connected(self) -> None:
        if self._connect_callback:
            try:
                self._connect_callback()
            except Exception as e:
                print(f"[Dashboard] connect callback failed: {e}")

    # ── broadcast ────────────────────────────────────────────────────────

    async def broadcast(self, msg: dict) -> None:
        self._history.append(msg)
        self._event_count += 1
        if len(self._history) > 300:
            self._history = self._history[-300:]
        dead = set()
        for ws in list(self._clients):
            try:
                await ws.send_json(msg)
            except Exception:
                dead.add(ws)
        self._clients -= dead

    async def _queue_command(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        await self._command_queue.put(text)
        if self._wake_callback:
            try:
                self._wake_callback()
            except Exception:
                pass

    # ── FastAPI app ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        def _token_of(req: Request) -> str:
            tok = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            return tok or req.query_params.get("token", "").strip()

        def _auth(req: Request) -> bool:
            tok = _token_of(req)
            return bool(tok) and tok in self._tokens

        app.add_middleware(RequestGuard, signed_in=_auth)

        no_store = {"Cache-Control": "no-store"}

        @app.get("/static/crypto.js")
        async def serve_crypto():
            if _CRYPTOJS_FILE.exists():
                return FileResponse(str(_CRYPTOJS_FILE), media_type="application/javascript")
            return RedirectResponse(_CRYPTOJS_CDN)

        @app.get("/health")
        async def health():
            return JSONResponse({"ok": True, "app": "AURON"}, headers=no_store)

        @app.get("/favicon.ico")
        async def favicon():
            icon = STATIC_DIR / "favicon.svg"
            if icon.exists():
                return FileResponse(str(icon), media_type="image/svg+xml")
            return JSONResponse({}, status_code=404)

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return HTMLResponse(self._login_html, headers=no_store)

        @app.get("/auto-login", response_class=HTMLResponse)
        async def auto_login_page():
            # The key is read by the page's JavaScript and posted to /login, so
            # a QR app or chat app that previews the link can't use it up.
            return HTMLResponse(self._auto_html, headers=no_store)

        @app.get("/", response_class=HTMLResponse)
        async def index():
            html = (self._app_html
                    .replace("__IP__", self._ip)
                    .replace("__PORT__", str(self.port)))
            return HTMLResponse(html, headers=no_store)

        @app.get("/trust", response_class=HTMLResponse)
        async def trust_page():
            return HTMLResponse(_read("trust.html"), headers=no_store)

        @app.get("/auron-remote.crt")
        async def ca_certificate():
            from cryptography.hazmat.primitives.serialization import Encoding
            if not self._ca_cert:
                return JSONResponse({"error": "Not found"}, status_code=404)
            return Response(self._ca_cert.public_bytes(Encoding.DER),
                            media_type="application/x-x509-ca-cert", headers=no_store)

        @app.post("/login")
        async def login(req: Request):
            body = await _json_body(req)
            # No awaits from here on, so parallel guesses can't slip past the limit.
            ip   = req.client.host if req.client else "unknown"
            wait = self._login_limiter.retry_after(ip)
            if wait:
                return JSONResponse(
                    {"ok": False, "error": f"Too many wrong keys. Try again in {wait} seconds.",
                     "retry_after": wait},
                    status_code=429, headers={**no_store, "Retry-After": str(wait)})
            entered = str(body.get("pin", "")).strip().upper()
            now     = time.time()
            if entered in self._pending_keys and self._pending_keys[entered] > now:
                del self._pending_keys[entered]          # one-time use
                self._login_limiter.reset(ip)
                tok = self._issue_token(entered)
                device_token = secrets.token_urlsafe(32)
                self._device_sessions[self._device_id(device_token)] = {
                    "key": entered, "paired": now, "seen": now}
                self._save_devices()
                self._connected()
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Remote connection established."}
                ))
                return JSONResponse({"ok": True, "token": tok, "key": entered,
                                     "device_token": device_token}, headers=no_store)
            self._login_limiter.record_failure(ip)
            return JSONResponse({"ok": False, "error": "Invalid or expired key"},
                                status_code=401, headers=no_store)

        @app.post("/api/device-login")
        async def device_login(req: Request):
            body = await _json_body(req)
            dev = str(body.get("device_token", "")).strip()
            now  = time.time()
            sess = self._device_sessions.get(self._device_id(dev)) if dev else None
            if sess and self._idle(sess, now):
                del self._device_sessions[self._device_id(dev)]
                self._save_devices()
                sess = None
            if not sess:
                return JSONResponse({"ok": False, "error": "Phone not paired"},
                                    status_code=401, headers=no_store)
            sess["seen"] = now
            self._save_devices()
            tok = self._issue_token(sess["key"])
            self._connected()
            return JSONResponse({"ok": True, "token": tok, "key": sess["key"]},
                                headers=no_store)

        @app.post("/api/command")
        async def command(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await _json_body(req)
            enc = body.get("enc", "")
            if enc:
                text = self._decrypt(_token_of(req), str(enc))
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            else:
                text = str(body.get("text") or "").strip()
            await self._queue_command(text)
            return JSONResponse({"ok": True})

        @app.get("/api/events")
        async def events(req: Request, after: int = -1):
            """The /ws feed for phones that can't open it.

            Safari may refuse WebSockets to a self-signed certificate even after
            the user accepts the page itself. Without `after`, returns the same
            recent history that /ws starts with.
            """
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            unseen = 50 if after < 0 else max(0, self._event_count - after)
            return JSONResponse({"events": self._history[-unseen:] if unseen else [],
                                 "next": self._event_count}, headers=no_store)

        @app.post("/api/wake")
        async def wake(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if self._wake_callback:
                try:
                    self._wake_callback()
                except Exception:
                    pass
            await self.broadcast({"type": "status", "state": "active"})
            return JSONResponse({"ok": True})

        if _UPLOAD_OK:
            from fastapi import UploadFile, File as FastAPIFile

            @app.post("/api/upload")
            async def upload(req: Request, file: UploadFile = FastAPIFile(...)):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)
                name = _safe_filename(file.filename)
                dest = self._uploads_dir / name
                stem, suffix, n = dest.stem, dest.suffix, 1
                while dest.exists():
                    dest = self._uploads_dir / f"{stem} ({n}){suffix}"
                    n += 1
                size, limit = 0, MAX_UPLOAD_MB * 1024 * 1024
                try:
                    with open(dest, "wb") as f:
                        while chunk := await file.read(1024 * 1024):
                            size += len(chunk)
                            if size > limit:
                                raise ValueError(f"File is over {MAX_UPLOAD_MB} MB")
                            f.write(chunk)
                except Exception as e:
                    dest.unlink(missing_ok=True)
                    return JSONResponse({"error": str(e)}, status_code=400)
                await self.broadcast({"type": "file_received", "name": dest.name, "size": size})
                await self._queue_command(
                    f"[FILE_UPLOADED] path={dest} | name={dest.name} | size={size} bytes | "
                    f"Briefly tell the user the file '{dest.name}' arrived from their phone "
                    f"and ask what they'd like to do with it."
                )
                return JSONResponse({"ok": True, "name": dest.name, "size": size})
        else:
            @app.post("/api/upload")
            async def upload_unavailable():
                return JSONResponse({"error": "Uploads need: pip install python-multipart"},
                                    status_code=501)

        @app.get("/uploads/{name}")
        async def download(name: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            path = (self._uploads_dir / _safe_filename(name)).resolve()
            if path.parent != self._uploads_dir.resolve() or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(path), filename=path.name)

        @app.websocket("/ws")
        async def ws_ep(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            await websocket.accept()
            if not tok or tok not in self._tokens:
                # Accept first so the phone sees code 4001 and signs in again.
                await websocket.close(code=4001)
                return
            self._clients.add(websocket)
            for entry in self._history[-50:]:
                try:
                    await websocket.send_json(entry)
                except Exception:
                    break
            try:
                while True:
                    data = await websocket.receive_json()
                    if tok not in self._tokens:      # unpaired meanwhile
                        await websocket.close(code=4001)
                        break
                    if not isinstance(data, dict):
                        continue
                    if data.get("type") == "command":
                        enc = data.get("enc", "")
                        t   = self._decrypt(tok, str(enc)) if enc else str(data.get("text") or "")
                        await self._queue_command(t or "")
                    elif data.get("type") == "ping":
                        await websocket.send_json({"type": "pong"})
            except (WebSocketDisconnect, RuntimeError):
                pass
            except Exception:
                pass
            finally:
                self._clients.discard(websocket)

        return app

    async def serve(self) -> None:
        if not self._cert_path:
            print(f"[Dashboard] {self.error}")
            return
        self._loop = asyncio.get_running_loop()
        while not self._sock:                # no phone paired yet: keep the port closed
            await asyncio.sleep(0.25)
        # proxy_headers off: a header must never decide where a request came from.
        cfg = uvicorn.Config(LocalNetworkOnly(self.app), log_level="warning", ws="auto",
                             proxy_headers=False, ssl_certfile=str(self._cert_path))
        server = uvicorn.Server(cfg)
        # Uvicorn's own signal handlers would steal Ctrl+C from AURON.
        server.install_signal_handlers = lambda: None
        print(f"[Dashboard] Phone remote at {self.get_url()}")
        self.running = True
        try:
            await server.serve(sockets=[self._sock])
        except Exception as e:
            self.error = f"Phone remote stopped: {e}"
            print(f"[Dashboard] {self.error}")
        finally:
            self.running = False


def ensure_firewall_rule_async(on_done=None) -> None:
    """Run ensure_firewall_rule() off the UI thread."""
    def _work():
        result = ensure_firewall_rule()
        if on_done:
            try:
                on_done(result)
            except Exception:
                pass
    threading.Thread(target=_work, daemon=True, name="AURON-Firewall").start()
