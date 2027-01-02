"""
dashboard/server.py: AURON's phone remote, a small web app on the home Wi-Fi.

HTTPS on the local network (port 8000, or the next free port up to 8010). The port
only opens once a phone is paired or being paired, and answers private addresses only.
On top of that: one-time 6-character keys with an attempt limit per phone, bearer
tokens, and AES-256-CBC for commands with a key derived from the pairing key.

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
import re
import secrets
import socket
import string
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import uvicorn
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
    _DEPS_OK = True
except ImportError:
    _DEPS_OK = False

try:                                  # needed only for uploads from the phone
    import python_multipart  # noqa: F401
    _UPLOAD_OK = True
except Exception:
    try:
        import multipart  # noqa: F401  (older python-multipart)
        _UPLOAD_OK = True
    except Exception:
        _UPLOAD_OK = False

BASE_DIR      = Path(__file__).resolve().parent.parent
STATIC_DIR    = Path(__file__).parent / "static"
PORT          = 8000                  # first port tried
PORT_RANGE    = range(8000, 8011)     # fallbacks when 8000 is taken
MAX_UPLOAD_MB = 500
MAX_BODY_BYTES = 1024 * 1024         # any other request; a command is a few hundred bytes
FIREWALL_RULE = "AURON Phone Remote (local network)"
OLD_FIREWALL_RULE = "AURON Phone Remote"    # let any address in; replaced
KEY_LIFETIME_S = 600                  # how long a pairing key can be used
HISTORY_MAX    = 300                  # events kept for phones that connect later
HISTORY_SENT   = 50                   # ...and how many of them a phone gets

LOGIN_MAX_FAILURES = 5                # wrong keys allowed per phone (IP address)...
LOGIN_WINDOW_SECS  = 60               # ...within this many seconds

DEVICE_IDLE_DAYS = 30                 # a paired phone unused this long must pair again

CA_DAYS         = 3650
CERT_DAYS       = 820                 # iPhones reject certificates over 825 days
CERT_RENEW_DAYS = 30                  # replace it when this close to expiring

_AES_SALT     = b"AURON-DASHBOARD-v1"     # app.html uses the same text
# No letters or digits that are easily mixed up when the key is typed by hand.
_KEY_ALPHABET = "".join(c for c in string.ascii_uppercase + string.digits if c not in "OIL01")


def _devices_file() -> Path:
    """Where paired phones are remembered, so they reconnect after a restart."""
    try:
        from core.user_paths import get_user_data_dir
        return get_user_data_dir() / "remote_devices.json"
    except Exception:
        return BASE_DIR / "core" / "config" / "remote_devices.json"


def _uploads_dir() -> Path:
    """The first folder that can be written to; files from the phone land there."""
    fallback = _devices_file().with_name("uploads")
    for folder in (Path.home() / "Downloads" / "AURON Uploads",
                   Path.home() / "Documents" / "AURON Uploads", fallback):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        except OSError:
            continue
    return fallback


UPLOADS_DIR = _uploads_dir()


def _cert_file() -> Path:
    """The remote's private key and certificate, in one PEM file."""
    return _devices_file().with_name("remote_tls.pem")


def _ca_file() -> Path:
    """This install's certificate authority (encrypted, see core/secret_store.py)."""
    return _devices_file().with_name("remote_ca.json")


_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]


# ── command encryption ────────────────────────────────────────────────────────

def _derive_key(pairing_key: str) -> bytes:
    return hashlib.sha256(pairing_key.encode("utf-8") + _AES_SALT).digest()


def _decrypt(key: bytes, blob_b64: str) -> str:
    """Undo app.html's encryption: base64 of a 16-byte IV followed by the ciphertext."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    blob = base64.b64decode(blob_b64)
    decryptor = Cipher(algorithms.AES(key), modes.CBC(blob[:16])).decryptor()  # inside HTTPS, which checks it wasn't changed  # nosemgrep: crypto-mode-without-authentication
    padded = decryptor.update(blob[16:]) + decryptor.finalize()
    unpad = padding.PKCS7(128).unpadder()
    return (unpad.update(padded) + unpad.finalize()).decode("utf-8")


# ── network ───────────────────────────────────────────────────────────────────

_PRIVATE_NETS = [ipaddress.ip_network(n) for n in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")]


def _is_lan(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    # The certificate authority below is limited to exactly these ranges.
    return addr.version == 4 and not addr.is_loopback and any(addr in net for net in _PRIVATE_NETS)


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
    # The address of the default route is normally the Wi-Fi or Ethernet one. Connecting
    # a UDP socket sends nothing, and 192.0.2.1 is reserved for examples.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            ip = probe.getsockname()[0]
        if _is_lan(ip):
            ips.append(ip)
    except OSError:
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


# ── the server ────────────────────────────────────────────────────────────────

class DashboardServer:
    """The phone remote. AURON creates one, then awaits serve()."""

    def __init__(self):
        if not _DEPS_OK:
            raise RuntimeError(
                'Phone remote needs: pip install fastapi "uvicorn[standard]" cryptography'
            )
        self._ip = _local_ip()
        self.port = PORT
        self.running = False
        self.error: str | None = None
        self._sock: socket.socket | None = None
        self._loop = None

        self._cert_path: Path | None = None
        self._ca_cert = None
        try:
            self._cert_path = ensure_cert()
            self._ca_cert = ensure_ca()[1]
        except Exception as e:
            # Stay off rather than fall back to an unencrypted connection.
            self.error = f"Could not create the HTTPS certificate: {e}"

        self._login_limiter = LoginLimiter()
        self._pending_keys: dict[str, float] = {}      # one-time key: when it expires
        self._sessions: dict[str, bytes] = {}          # bearer token: its AES key
        self._devices_path = _devices_file()
        self._device_sessions: dict[str, dict] = self._load_devices()

        self._command_queue: asyncio.Queue = asyncio.Queue()
        self._clients: set = set()
        self._history: list[dict] = []
        self._event_count = 0                          # events ever added to _history
        self._on_wake = None
        self._on_connect = None

        self._uploads_dir = UPLOADS_DIR
        self._pages = {name: (STATIC_DIR / f"{name}.html").read_text(encoding="utf-8")
                       for name in ("app", "login", "auto-login", "trust")}
        self.app = self._routes()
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
        for known in (self._device_sessions, self._pending_keys, self._sessions):
            known.clear()
        self._save_devices()
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._drop_clients(), self._loop)

    async def _drop_clients(self) -> None:
        for ws in list(self._clients):
            try:
                await ws.close(code=4001)
            except Exception:
                pass

    # ── signing in ────────────────────────────────────────────────────────

    def new_key(self, expiry_secs: int = KEY_LIFETIME_S) -> str:
        """A one-time pairing key for the desktop to show."""
        now = time.time()
        self._pending_keys = {k: ends for k, ends in self._pending_keys.items() if ends > now}
        key = "".join(secrets.choice(_KEY_ALPHABET) for _ in range(6))
        self._pending_keys[key] = now + expiry_secs
        ip = _local_ip()                 # the Wi-Fi may have changed since AURON started
        if ip != "127.0.0.1":
            self._ip = ip
        self._open_port()
        return key

    def _start_session(self, pairing_key: str) -> str:
        token = secrets.token_urlsafe(32)
        self._sessions[token] = _derive_key(pairing_key)
        return token

    def _pair(self, key: str) -> dict | None:
        """Use up a one-time key. None if it is unknown or too old."""
        now = time.time()
        if self._pending_keys.pop(key, 0) <= now:
            return None
        device = secrets.token_urlsafe(32)
        self._device_sessions[self._device_id(device)] = {"key": key, "paired": now, "seen": now}
        self._save_devices()
        return {"token": self._start_session(key), "key": key, "device_token": device}

    def _reconnect(self, device: str) -> dict | None:
        """Sign a paired phone back in, unless it was unused for too long."""
        dev = self._device_id(device)
        phone = self._device_sessions.get(dev)
        if phone is None:
            return None
        now = time.time()
        if self._idle(phone, now):
            del self._device_sessions[dev]
            self._save_devices()
            return None
        phone["seen"] = now
        self._save_devices()
        return {"token": self._start_session(phone["key"]), "key": phone["key"]}

    def _command_text(self, token: str, message: dict) -> str | None:
        """The command in a phone's message. None if it can't be decrypted."""
        if not message.get("enc"):
            return str(message.get("text") or "")
        try:
            return _decrypt(self._sessions[token], str(message["enc"]))
        except Exception:
            return None

    # ── for the desktop ───────────────────────────────────────────────────

    def get_url(self) -> str:
        return f"https://{self._ip}:{self.port}"

    def get_manual_url(self) -> str:
        return self.get_url()

    def get_trust_url(self) -> str:
        return f"{self.get_url()}/trust"

    def get_fingerprint(self) -> str:
        """What the phone must show for the certificate it is about to trust."""
        return fingerprint(self._ca_cert) if self._ca_cert else ""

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

    def set_wake_callback(self, fn) -> None:
        self._on_wake = fn

    def set_connect_callback(self, fn) -> None:
        self._on_connect = fn

    @staticmethod
    def _notify(callback) -> None:
        if callback:
            try:
                callback()
            except Exception as e:
                print(f"[Dashboard] callback failed: {e}")

    async def broadcast(self, msg: dict) -> None:
        """Send an event to every connected phone, and keep it for later ones."""
        self._history = [*self._history, msg][-HISTORY_MAX:]
        self._event_count += 1
        for ws in list(self._clients):
            try:
                await ws.send_json(msg)
            except Exception:
                self._clients.discard(ws)

    async def _queue_command(self, text: str) -> None:
        text = (text or "").strip()
        if text:
            await self._command_queue.put(text)
            self._notify(self._on_wake)

    # ── for the phone ─────────────────────────────────────────────────────

    def _routes(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        no_store = {"Cache-Control": "no-store"}

        def token_of(req: Request) -> str:
            scheme, _, token = req.headers.get("authorization", "").partition(" ")
            token = token.strip() if scheme.lower() == "bearer" else ""
            return token or req.query_params.get("token", "").strip()

        def signed_in(req: Request) -> bool:
            return token_of(req) in self._sessions

        def reply(status: int = 200, **content) -> JSONResponse:
            return JSONResponse(content, status_code=status, headers=no_store)

        def page(name: str) -> HTMLResponse:
            return HTMLResponse(self._pages[name], headers=no_store)

        app.add_middleware(RequestGuard, signed_in=signed_in)

        # Pages and files

        @app.get("/")
        async def home():
            html = self._pages["app"].replace("__IP__", self._ip).replace("__PORT__", str(self.port))
            return HTMLResponse(html, headers=no_store)

        @app.get("/login")
        async def login_page():
            return page("login")

        @app.get("/auto-login")
        async def auto_login_page():
            # The key is read by the page's JavaScript and posted to /login, so
            # a QR app or chat app that previews the link can't use it up.
            return page("auto-login")

        @app.get("/trust")
        async def trust_page():
            return page("trust")

        @app.get("/health")
        async def health():
            return reply(ok=True, app="AURON")

        @app.get("/static/crypto.js")
        async def crypto_js():
            return FileResponse(str(STATIC_DIR / "crypto-js.min.js"), media_type="application/javascript")

        @app.get("/favicon.ico")
        async def favicon():
            return FileResponse(str(STATIC_DIR / "favicon.svg"), media_type="image/svg+xml")

        @app.get("/auron-remote.crt")
        async def ca_certificate():
            from cryptography.hazmat.primitives.serialization import Encoding
            if not self._ca_cert:
                return JSONResponse({"error": "Not found"}, status_code=404)
            return Response(self._ca_cert.public_bytes(Encoding.DER),
                            media_type="application/x-x509-ca-cert", headers=no_store)

        # Signing in

        @app.post("/login")
        async def login(req: Request):
            body = await _json_body(req)
            # No awaits until the key is used up, so parallel guesses can't slip past the limit.
            ip = req.client.host if req.client else "unknown"
            wait = self._login_limiter.retry_after(ip)
            if wait:
                refused = reply(429, ok=False, retry_after=wait,
                                error=f"Too many wrong keys. Try again in {wait} seconds.")
                refused.headers["Retry-After"] = str(wait)
                return refused
            session = self._pair(str(body.get("pin", "")).strip().upper())
            if session is None:
                self._login_limiter.record_failure(ip)
                return reply(401, ok=False, error="Invalid or expired key")
            self._login_limiter.reset(ip)
            self._notify(self._on_connect)
            await self.broadcast({"type": "sys", "text": "Remote connection established."})
            return reply(ok=True, **session)

        @app.post("/api/device-login")
        async def device_login(req: Request):
            device = str((await _json_body(req)).get("device_token", "")).strip()
            session = self._reconnect(device) if device else None
            if session is None:
                return reply(401, ok=False, error="Phone not paired")
            self._notify(self._on_connect)
            return reply(ok=True, **session)

        # Everything below needs a signed-in phone

        @app.post("/api/command")
        async def command(req: Request):
            if not signed_in(req):
                return reply(401, error="Unauthorized")
            text = self._command_text(token_of(req), await _json_body(req))
            if text is None:
                return reply(400, error="Decryption failed")
            await self._queue_command(text)
            return reply(ok=True)

        @app.post("/api/wake")
        async def wake(req: Request):
            if not signed_in(req):
                return reply(401, error="Unauthorized")
            self._notify(self._on_wake)
            await self.broadcast({"type": "status", "state": "active"})
            return reply(ok=True)

        @app.get("/api/events")
        async def events(req: Request, after: int = -1):
            """The /ws feed for phones that can't open it.

            Safari may refuse WebSockets to a self-signed certificate even after
            the user accepts the page itself. Without `after`, returns the same
            recent history that /ws starts with.
            """
            if not signed_in(req):
                return reply(401, error="Unauthorized")
            unseen = HISTORY_SENT if after < 0 else max(0, self._event_count - after)
            return reply(events=self._history[-unseen:] if unseen else [], next=self._event_count)

        if _UPLOAD_OK:
            from fastapi import UploadFile, File as FastAPIFile

            @app.post("/api/upload")
            async def upload(req: Request, file: UploadFile = FastAPIFile(...)):
                if not signed_in(req):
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
            if not signed_in(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            path = (self._uploads_dir / _safe_filename(name)).resolve()
            if path.parent != self._uploads_dir.resolve() or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(path), filename=path.name)

        @app.websocket("/ws")
        async def live(websocket: WebSocket, token: str = ""):
            await websocket.accept()
            token = token.strip()
            if token not in self._sessions:
                # Accept first so the phone sees code 4001 and signs in again.
                await websocket.close(code=4001)
                return
            self._clients.add(websocket)
            try:
                for event in self._history[-HISTORY_SENT:]:
                    await websocket.send_json(event)
                while True:
                    data = await websocket.receive_json()
                    if token not in self._sessions:      # unpaired meanwhile
                        await websocket.close(code=4001)
                        break
                    if not isinstance(data, dict):
                        continue
                    if data.get("type") == "ping":
                        await websocket.send_json({"type": "pong"})
                    elif data.get("type") == "command":
                        await self._queue_command(self._command_text(token, data) or "")
            except (WebSocketDisconnect, RuntimeError):
                pass
            except Exception as e:
                print(f"[Dashboard] A phone's connection ended: {e}")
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
