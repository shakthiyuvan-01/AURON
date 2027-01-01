"""Rewrites packaging/requirements.lock: the exact version and SHA-256 of every
package that goes into the Windows release. It also covers the packages that only
a Mac needs, because the tests run there too.

    python packaging/update_lock.py                 after editing a requirements file
    python packaging/update_lock.py --upgrade       move everything to the newest versions
    python packaging/update_lock.py -P yt-dlp       move one package

Needs uv (pip install uv). Commit the changed lock file with your change.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ["Application/requirements.txt", "packaging/windows/requirements-build.txt",
          "packaging/requirements-test.txt"]
LOCK = "packaging/requirements.lock"
PYTHON = "3.11.9"       # the version the release workflows use

if __name__ == "__main__":
    sys.exit(subprocess.call(
        ["uv", "pip", "compile", "--quiet", "--universal", "--python-version", PYTHON,
         "--generate-hashes", "--custom-compile-command", "python packaging/update_lock.py",
         *INPUTS, "-o", LOCK, *sys.argv[1:]], cwd=ROOT))
