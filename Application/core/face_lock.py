"""Start-up lock: a password, or the owner's face with that password as the way in
when the camera can't be used. Off until the owner turns it on.

Engine only (no Qt). The lock screen lives in core/face_lock_ui.py.

How it works
  * Detection:   OpenCV YuNet   (cv2.FaceDetectorYN)
  * Recognition: OpenCV SFace   (cv2.FaceRecognizerSF), 128-d embeddings,
                 compared with cosine similarity.
  Both ship with plain `opencv-python` (>= 4.8); only the two small ONNX model
  files are fetched once from the official OpenCV model zoo and cached locally.

Everything is stored on this machine only, in the AURON app-data folder:
  Windows : %APPDATA%\\AURON\\face_lock\\
  macOS   : ~/Library/Application Support/AURON/face_lock/
  Linux   : ~/.config/AURON/face_lock/

  face_v2.npz    enrolled face embeddings (numbers, not a photo)
  password.json  PBKDF2-SHA256 hash + salt of the password
  lock.json      which lock is on: off, password or face
  models/        the two ONNX model files

Maintenance from a terminal (run from the AURON folder):
  python -m core.face_lock --reset-face      forget the enrolled face (re-enroll next launch)
  python -m core.face_lock --set-password    change the password
  python -m core.face_lock --where           print the data folder

The lock keeps other people at this computer out of AURON. It does not stop
someone who can already open this user's files: deleting password.json turns it
off, which is also how a forgotten password is reset.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import sys
import urllib.request
from pathlib import Path

try:
    import cv2
    import numpy as np
    _CV2 = True
except Exception:  # pragma: no cover - AURON always ships opencv, but stay importable
    cv2 = None  # type: ignore[assignment]
    np = None   # type: ignore[assignment]
    _CV2 = False


# ── Locations ────────────────────────────────────────────────────────────────

def data_dir() -> Path:
    override = os.environ.get("AURON_FACE_LOCK_DIR")
    if override:
        base = Path(override)
    else:
        system = platform.system()
        if system == "Windows":
            base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "AURON"
        elif system == "Darwin":
            base = Path.home() / "Library" / "Application Support" / "AURON"
        else:
            base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "AURON"
        from core.legacy_name import adopt_legacy_dir
        base = adopt_legacy_dir(base) / "face_lock"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _password_file() -> Path:
    return data_dir() / "password.json"


def _models_dir() -> Path:
    d = data_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ── Password (hashed, never stored in plain text) ───────────────────────────

_PBKDF2_ITERS = 600_000
MIN_PASSWORD = 6
# Earlier versions wrote the same built-in password on every computer. Its hash
# was public, so a record with this salt counts as "no password set".
_RETIRED_SALT = "3eba6ab74683ba292024bf19e2460808"


def _load_password_record() -> dict:
    from core.safe_store import read_json
    rec = read_json(_password_file())
    if rec.get("salt") and rec.get("hash") and rec["salt"] != _RETIRED_SALT:
        return rec
    return {}


def password_is_set() -> bool:
    return bool(_load_password_record())


def check_password(password: str) -> bool:
    rec = _load_password_record()
    if not rec or not password:
        return False
    try:
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(rec["salt"]),
            int(rec.get("iterations", _PBKDF2_ITERS)),
        )
        return hmac.compare_digest(digest.hex(), rec["hash"])
    except (TypeError, ValueError):
        return False


def set_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS)
    rec = {"algo": "pbkdf2_sha256", "iterations": _PBKDF2_ITERS,
           "salt": salt.hex(), "hash": digest.hex()}
    from core.safe_store import write_json
    write_json(_password_file(), rec)


# ── Start-up lock setting ───────────────────────────────────────────────────

LOCK_MODES = ("off", "password", "face")


def _lock_file() -> Path:
    return data_dir() / "lock.json"


def lock_mode() -> str:
    """"off" (default), "password", or "face" (the password always works too)."""
    from core.safe_store import read_json
    mode = read_json(_lock_file()).get("mode")
    return mode if mode in LOCK_MODES and password_is_set() else "off"


def set_lock(mode: str, new_password: str = "", repeat: str = "", current: str = "") -> None:
    """Change the start-up lock. Raises ValueError with a message for the user.

    Once a lock is on, changing or removing it takes the current password, so
    someone at an unlocked AURON can't replace it with their own.
    """
    if mode not in LOCK_MODES:
        raise ValueError("Unknown lock setting.")
    if lock_mode() != "off" and not check_password(current):
        raise ValueError("The current password is not right.")
    if new_password or repeat:
        if new_password != repeat:
            raise ValueError("The two new passwords don't match.")
        set_password(new_password)
    elif mode != "off" and lock_mode() == "off":
        raise ValueError("Choose a password first.")
    from core.safe_store import write_json
    write_json(_lock_file(), {"mode": mode})


# ── Enrolled face ────────────────────────────────────────────────────────────
#
# face_v2.npz replaces the first version's face.npz. A v1 file is never trusted
# for unlocking. Recording a face always takes the password first, so a stranger
# can't take over the enrollment.

_FORMAT = 2


def _legacy_face_file() -> Path:
    return data_dir() / "face.npz"


def _face_file() -> Path:
    return data_dir() / "face_v2.npz"


def is_enrolled() -> bool:
    return _face_file().exists()


def save_enrollment(embeddings: list) -> None:
    arr = np.asarray(embeddings, dtype=np.float32).reshape(len(embeddings), -1)
    tmp = _face_file().with_suffix(".tmp")
    with open(tmp, "wb") as fh:
        np.savez(fh, embeddings=arr, version=np.int32(_FORMAT))
    tmp.replace(_face_file())
    # Read it back so a broken save is caught now, not on the next launch.
    back = load_enrollment()
    if back is None or back.shape != arr.shape:
        raise RuntimeError("Saving the enrolled face failed.")
    print(f"[FaceLock] Enrolled {len(arr)} samples -> {_face_file()}")


def load_enrollment():
    """Enrolled embeddings, or None if missing or unreadable (callers fail closed)."""
    if not is_enrolled():
        return None
    try:
        with np.load(_face_file()) as data:
            emb = data["embeddings"].astype(np.float32)
        if emb.ndim != 2 or emb.shape[0] < 1 or not np.all(np.isfinite(emb)):
            return None
        return emb
    except Exception as e:
        print(f"[FaceLock] Could not read enrolled face: {e}")
        return None


def reset_face() -> bool:
    removed = False
    for f in (_face_file(), _legacy_face_file()):
        if f.exists():
            f.unlink()
            removed = True
    return removed


# ── Models ───────────────────────────────────────────────────────────────────

_ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
MODELS = {
    "detector": {
        "file": "face_detection_yunet_2023mar.onnx",
        "url": f"{_ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    },
    "recognizer": {
        "file": "face_recognition_sface_2021dec.onnx",
        "url": f"{_ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    },
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_models(progress=None) -> dict:
    """Return {"detector": Path, "recognizer": Path}, downloading once if missing.

    Raises RuntimeError with a short, speakable message if they can't be fetched.
    """
    out = {}
    for key, spec in MODELS.items():
        path = _models_dir() / spec["file"]
        if not path.exists() or _sha256(path) != spec["sha256"]:
            if progress:
                progress(f"Downloading face model ({key})…")
            tmp = path.with_suffix(".part")
            try:
                req = urllib.request.Request(spec["url"], headers={"User-Agent": "AURON-face-lock"})
                with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as fh:  # fixed address, checked by SHA-256  # nosec B310  # nosemgrep: dynamic-urllib-use-detected
                    while True:
                        chunk = resp.read(1 << 16)
                        if not chunk:
                            break
                        fh.write(chunk)
                if _sha256(tmp) != spec["sha256"]:
                    raise RuntimeError("checksum mismatch")
                tmp.replace(path)
            except Exception as e:
                try:
                    tmp.unlink()
                except Exception:
                    pass
                raise RuntimeError(f"Couldn't download the face model ({e}). Use the blue dot for password.")
        out[key] = path
    return out


# ── Engine ───────────────────────────────────────────────────────────────────

# SFace's published same-person cosine threshold is 0.363 (LFW). We sit well
# above it, compare against every enrolled sample, and need several frames in a
# row, so look-alikes and strangers stay out. The owner's own scores are
# usually 0.6-0.8.
MATCH_THRESHOLD = 0.50
ENROLL_SAMPLES = 10
# Enrollment samples must agree with each other, or the capture is retried
# (guards against enrolling a blur, a half face or two different people).
ENROLL_CONSISTENCY = 0.50


def enrollment_is_consistent(samples) -> bool:
    e = np.asarray(samples, dtype=np.float32)
    e = e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-9)
    sims = e @ e.T
    n = len(e)
    if n < 2:
        return False
    off = sims[~np.eye(n, dtype=bool)]
    return float(np.median(off)) >= ENROLL_CONSISTENCY


class FaceEngine:
    """Detect the single largest face in a BGR frame and embed / match it."""

    def __init__(self, model_paths: dict):
        if not _CV2 or not hasattr(cv2, "FaceDetectorYN"):
            raise RuntimeError("OpenCV 4.8+ is needed for face lock. Run: pip install -U opencv-python")
        self._det = cv2.FaceDetectorYN.create(str(model_paths["detector"]), "", (320, 320), 0.85, 0.3, 5000)
        self._rec = cv2.FaceRecognizerSF.create(str(model_paths["recognizer"]), "")
        self._size = (0, 0)

    def detect(self, frame):
        """Return (face_row | None, face_count). face_row is YuNet's 15-float row."""
        h, w = frame.shape[:2]
        if (w, h) != self._size:
            self._det.setInputSize((w, h))
            self._size = (w, h)
        _, faces = self._det.detect(frame)
        if faces is None or len(faces) == 0:
            return None, 0
        best = max(faces, key=lambda f: f[2] * f[3])
        return best, len(faces)

    def embed(self, frame, face_row):
        aligned = self._rec.alignCrop(frame, face_row)
        feat = self._rec.feature(aligned)
        return feat.reshape(-1).astype(np.float32)

    def similarity(self, feat, enrolled) -> float:
        """Match score: the median cosine similarity against the enrolled samples.

        Median (not max) so a single odd sample can't let a stranger through.
        """
        return similarity(feat, enrolled)


def similarity(feat, enrolled) -> float:
    f = np.asarray(feat, dtype=np.float32).reshape(-1)
    f = f / (np.linalg.norm(f) + 1e-9)
    e = np.asarray(enrolled, dtype=np.float32)
    e = e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-9)
    return float(np.median(e @ f))


def camera_source():
    """(index, backend) — reuses the camera AURON already detected for vision."""
    index, backend = 0, 0
    try:
        from actions.screen_processor import _get_camera_index, _cv2_backend
        index, backend = _get_camera_index(), _cv2_backend()
    except Exception:
        if _CV2:
            backend = {"Windows": cv2.CAP_DSHOW, "Darwin": cv2.CAP_AVFOUNDATION}.get(
                platform.system(), cv2.CAP_ANY)
    return index, backend


# ── CLI ──────────────────────────────────────────────────────────────────────

def _cli(argv: list[str]) -> int:
    if "--where" in argv:
        print(data_dir())
        return 0
    if "--reset-face" in argv:
        print("Enrolled face removed. AURON will enroll again next launch." if reset_face()
              else "No face was enrolled.")
        return 0
    if "--set-password" in argv:
        import getpass
        p1 = getpass.getpass("New AURON password: ")
        p2 = getpass.getpass("Repeat: ")
        if p1 != p2:
            print("Passwords didn't match. Nothing changed.")
            return 1
        try:
            set_password(p1)
        except ValueError as e:
            print(f"{e} Nothing changed.")
            return 1
        print("Password updated.")
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
