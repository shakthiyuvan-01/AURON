"""Signs AURON.app from the inside out.

    python packaging/macos/sign_app.py dist/AURON.app "Developer ID Application: Name (TEAMID)"
    python packaging/macos/sign_app.py dist/AURON.app -        (ad-hoc, no certificate)

Apple's notary service rejects an app if any program or library inside it lacks
a Developer ID signature, the hardened runtime or a secure timestamp.
``codesign --deep`` skips files outside the standard folders, so this signs every
Mach-O file itself, then the nested bundles, then the app.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ENTITLEMENTS = Path(__file__).resolve().parent / "entitlements.plist"
# Thin and universal Mach-O headers, both byte orders.
MAGICS = {bytes.fromhex(m) for m in
          ("feedface", "feedfacf", "cefaedfe", "cffaedfe", "cafebabe", "cafebabf")}
BATCH = 50


def is_macho(path: Path) -> bool:
    if path.is_symlink() or not path.is_file() or path.suffix == ".class":   # Java shares cafebabe
        return False
    with open(path, "rb") as f:
        return f.read(4) in MAGICS


def signing_order(app: Path) -> tuple[list[Path], list[Path]]:
    """(Mach-O files, nested bundles), each deepest first."""
    def deepest_first(paths):
        return sorted(paths, key=lambda p: (-len(p.parts), str(p)))
    everything = list(app.rglob("*"))
    bundles = [p for p in everything
               if p.suffix in (".app", ".framework", ".xpc") and p.is_dir() and not p.is_symlink()]
    return deepest_first(p for p in everything if is_macho(p)), deepest_first(bundles)


def codesign(paths: list[Path], identity: str) -> None:
    # Apple's timestamp server is needed for notarization, and is flaky enough to retry.
    timestamp = "--timestamp=none" if identity == "-" else "--timestamp"
    cmd = ["codesign", "--force", "--options", "runtime", timestamp,
           "--entitlements", str(ENTITLEMENTS), "--sign", identity, *map(str, paths)]
    for attempt in range(1, 5):
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode == 0:
            return
        print(f"codesign failed (attempt {attempt}):\n{done.stderr.strip()[-2000:]}", flush=True)
        if identity == "-":
            break
        time.sleep(attempt * 10)
    raise SystemExit("codesign failed")


def main() -> None:
    app, identity = Path(sys.argv[1]), sys.argv[2]
    files, bundles = signing_order(app)
    print(f"Signing {len(files)} files and {len(bundles)} nested bundles in {app.name}", flush=True)
    for i in range(0, len(files), BATCH):
        codesign(files[i:i + BATCH], identity)
    for bundle in bundles:
        codesign([bundle], identity)
    codesign([app], identity)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)


if __name__ == "__main__":
    main()
