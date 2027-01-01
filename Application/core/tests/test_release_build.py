"""packaging/requirements.lock must match the requirements files, or a release
would ship other packages than the ones the code asks for."""
import unittest
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

PACKAGING = Path(__file__).resolve().parents[3] / "packaging"
INPUTS = ("../Application/requirements.txt", "windows/requirements-build.txt", "requirements-test.txt")


class LockFileTests(unittest.TestCase):
    def test_lock_file_matches_the_requirements(self):
        pins = {}
        for line in (PACKAGING / "requirements.lock").read_text(encoding="utf-8").splitlines():
            if line and not line.startswith((" ", "#")):
                req = Requirement(line.rstrip("\\ "))
                pins[canonicalize_name(req.name)] = next(iter(req.specifier)).version
        for rel in INPUTS:
            for line in (PACKAGING / rel).read_text(encoding="utf-8").splitlines():
                line = line.split("#")[0].strip()
                if not line:
                    continue
                req = Requirement(line)
                if req.marker and not any(req.marker.evaluate({"sys_platform": s}) for s in ("win32", "darwin")):
                    continue
                pinned = pins.get(canonicalize_name(req.name))
                self.assertTrue(pinned and req.specifier.contains(pinned, prereleases=True),
                                f"{line!r} is not in packaging/requirements.lock: "
                                "run python packaging/update_lock.py")


if __name__ == "__main__":
    unittest.main()
