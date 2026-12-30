"""Publishes AURON releases, and keeps the Mac download from ever going missing.

Every push to main builds Windows first and creates the release "build-N"
WITHOUT marking it as the latest one. A release only becomes "latest" (what the
install site and the auto-updater download) once it is complete: Windows
installer, portable zip, AURON.dmg, checksums and version.json. Until then
everybody keeps getting the previous complete build.

    release.py attach-mac build-84 dist/AURON.dmg   upload the Mac app, update the checksums
    release.py promote build-84                     make it "latest" if it is complete and newer
    release.py promote build-84 --without-mac       same, but accept a missing Mac app
    release.py keep                                 promote what is ready, restart a missing Mac build

GitHub drops a Mac job after about 15 minutes when it has no free Mac machine.
"keep" (.github/workflows/release-keeper.yml) starts it again until it lands.
A Mac build that ran and failed is a real error, so it is only tried
MAX_REAL_FAILURES times.

Needs the gh command line tool, GH_TOKEN and GITHUB_REPOSITORY. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MAC_WORKFLOW = "build-macos.yml"
MAC_ASSET = "AURON.dmg"
WINDOWS_ASSETS = {"AURON-Setup.exe", "AURON-portable.zip", "SHA256SUMS.txt", "version.json"}
MAX_REAL_FAILURES = 3
TAG = re.compile(r"^build-(\d+)$")


# ── Decisions (no network, see core/tests/test_release_build.py) ─────────────

def number(tag: str) -> int:
    """84 for "build-84", 0 for anything else."""
    m = TAG.match(tag or "")
    return int(m.group(1)) if m else 0


def missing(release: dict) -> set[str]:
    """Files a release still needs. A half-finished upload does not count."""
    have = {a["name"] for a in release.get("assets", []) if a.get("state", "uploaded") == "uploaded"}
    return (WINDOWS_ASSETS | {MAC_ASSET}) - have


def pick_promotion(releases: list[dict], latest: str) -> str:
    """The newest complete release that is newer than ``latest``, or ""."""
    ready = [r["tag_name"] for r in releases
             if number(r["tag_name"]) > number(latest) and not missing(r)]
    return max(ready, key=number, default="")


def pick_mac_retry(releases: list[dict]) -> str:
    """The newest release, when all it needs is the Mac app, or ""."""
    newest = max(releases, key=lambda r: number(r["tag_name"]), default=None)
    if newest and number(newest["tag_name"]) and missing(newest) == {MAC_ASSET}:
        return newest["tag_name"]
    return ""


def mac_action(runs: list[dict]) -> str:
    """"wait", "start" or "give up", from this release's Mac runs.

    Each run is {"status", "conclusion", "had_machine"}.
    """
    if any(r["status"] != "completed" for r in runs):
        return "wait"
    real = [r for r in runs if r["conclusion"] in ("failure", "timed_out") and r["had_machine"]]
    return "give up" if len(real) >= MAX_REAL_FAILURES else "start"


def add_checksum(sums: str, name: str, digest: str) -> str:
    """SHA256SUMS.txt text with ``name`` added or replaced."""
    lines = [ln.strip() for ln in sums.splitlines() if ln.strip()]
    lines = [ln for ln in lines if ln.split()[-1].lstrip("*") != name]
    return "\n".join(lines + [f"{digest}  {name}"]) + "\n"


def add_version_hash(meta: dict, name: str, digest: str) -> dict:
    hashes = meta.get("sha256")
    return {**meta, "sha256": {**(hashes if isinstance(hashes, dict) else {}), name: digest}}


# ── GitHub ───────────────────────────────────────────────────────────────────

def repo() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def gh(*args: str) -> str:
    done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {done.stderr.strip()}")
    return done.stdout


def api(path: str, *args: str) -> dict:
    out = gh("api", f"repos/{repo()}/{path}", *args)
    return json.loads(out) if out.strip() else {}


def get_releases() -> list[dict]:
    return [r for r in api("releases?per_page=50") if number(r["tag_name"]) and not r["draft"]]


def get_latest() -> str:
    try:
        return api("releases/latest")["tag_name"]
    except RuntimeError as e:
        if "404" in str(e):          # no release yet
            return ""
        raise


def mac_runs(tag: str) -> list[dict]:
    """Mac runs for ``tag``, found by the run-name set in build-macos.yml."""
    found = []
    for run in api(f"actions/workflows/{MAC_WORKFLOW}/runs?per_page=100")["workflow_runs"]:
        if run["display_title"] != f"Build macOS app ({tag})" or run["conclusion"] == "skipped":
            continue
        had_machine = False
        if run["status"] == "completed" and run["conclusion"] != "success":
            jobs = api(f"actions/runs/{run['id']}/jobs")["jobs"]
            had_machine = any(j.get("runner_name") for j in jobs)
        found.append({"status": run["status"], "conclusion": run["conclusion"],
                      "had_machine": had_machine})
    return found


# ── Commands ─────────────────────────────────────────────────────────────────

def attach_mac(tag: str, dmg: Path) -> None:
    h = hashlib.sha256()
    with open(dmg, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    print(f"{MAC_ASSET} sha256: {digest}")
    with tempfile.TemporaryDirectory() as tmp:
        gh("release", "download", tag, "--repo", repo(), "--dir", tmp,
           "--pattern", "version.json", "--pattern", "SHA256SUMS.txt")
        sums, version = Path(tmp, "SHA256SUMS.txt"), Path(tmp, "version.json")
        sums.write_text(add_checksum(sums.read_text(encoding="utf-8-sig"), MAC_ASSET, digest),
                        encoding="utf-8", newline="\n")
        meta = json.loads(version.read_text(encoding="utf-8-sig"))
        version.write_text(json.dumps(add_version_hash(meta, MAC_ASSET, digest), indent=2) + "\n",
                           encoding="utf-8", newline="\n")
        # The dmg goes last: a release counts as complete once it has one, so
        # the checksums must already be there.
        for path in (sums, version, dmg):
            gh("release", "upload", tag, str(path), "--clobber", "--repo", repo())


def promote(tag: str, without_mac: bool = False) -> None:
    release = api(f"releases/tags/{tag}")
    gaps = missing(release) - ({MAC_ASSET} if without_mac else set())
    if gaps:
        raise SystemExit(f"{tag} is not complete, missing: {', '.join(sorted(gaps))}")
    latest = get_latest()
    if number(tag) <= number(latest):
        print(f"{latest} is already the latest release; {tag} stays as it is.")
        return
    api(f"releases/{release['id']}", "-X", "PATCH", "-f", "make_latest=true")
    print(f"{tag} is now the latest release (was {latest or 'none'}).")


def keep() -> int:
    releases = get_releases()
    ready = pick_promotion(releases, get_latest())
    if ready:
        promote(ready)
    tag = pick_mac_retry(releases)
    if not tag:
        print("The newest release needs no Mac build.")
        return 0
    action = mac_action(mac_runs(tag))
    if action == "start":
        gh("workflow", "run", MAC_WORKFLOW, "--repo", repo(), "--ref", "main", "-f", f"tag={tag}")
        print(f"{tag} has no {MAC_ASSET}: started a new Mac build.")
    elif action == "wait":
        print(f"{tag}: a Mac build is already queued or running.")
    else:
        print(f"::error::{tag}: the Mac build failed {MAX_REAL_FAILURES} times on a real machine. "
              "It needs a fix; the previous release stays the latest one until then.")
        # Red once, when the last build fails, instead of on every scheduled check.
        return 0 if os.environ.get("GITHUB_EVENT_NAME") == "schedule" else 1
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Publish AURON releases.")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("attach-mac")
    a.add_argument("tag")
    a.add_argument("dmg", type=Path)
    a = sub.add_parser("promote")
    a.add_argument("tag")
    a.add_argument("--without-mac", action="store_true")
    sub.add_parser("keep")
    args = p.parse_args()
    if args.cmd == "keep":
        return keep()
    if not number(args.tag):
        p.error(f"not a build tag: {args.tag!r}")
    if args.cmd == "attach-mac":
        attach_mac(args.tag, args.dmg)
    else:
        promote(args.tag, args.without_mac)
    return 0


if __name__ == "__main__":
    sys.exit(main())
