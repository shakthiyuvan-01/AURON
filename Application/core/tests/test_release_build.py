"""Release tooling in packaging/: when a build becomes the latest release, when a
missing Mac build is started again, checksums, the lock file, and Mac signing order."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packaging.requirements import Requirement

PACKAGING = Path(__file__).resolve().parents[3] / "packaging"


def _load(rel):
    spec = importlib.util.spec_from_file_location(Path(rel).stem + "_tool", PACKAGING / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


release = _load("release/release.py")
sign_app = _load("macos/sign_app.py")

WINDOWS = ["AURON-Setup.exe", "AURON-portable.zip", "SHA256SUMS.txt", "version.json"]
COMPLETE = WINDOWS + ["AURON.dmg"]
NO_MACHINE = {"status": "completed", "conclusion": "failure", "had_machine": False}
BROKEN = {"status": "completed", "conclusion": "failure", "had_machine": True}
RUNNING = {"status": "in_progress", "conclusion": None, "had_machine": False}


def _rel(n, names):
    return {"tag_name": f"build-{n}", "id": n, "draft": False, "assets": [{"name": x} for x in names]}


class PromotionTests(unittest.TestCase):
    def test_release_without_the_mac_app_is_held_back(self):
        self.assertEqual(release.pick_promotion([_rel(84, WINDOWS), _rel(83, COMPLETE)], "build-83"), "")

    def test_newest_complete_release_wins(self):
        rels = [_rel(100, WINDOWS), _rel(99, COMPLETE), _rel(98, COMPLETE)]
        self.assertEqual(release.pick_promotion(rels, "build-97"), "build-99")

    def test_half_uploaded_dmg_does_not_count(self):
        rel = _rel(84, WINDOWS)
        rel["assets"].append({"name": "AURON.dmg", "state": "starter"})
        self.assertEqual(release.missing(rel), {"AURON.dmg"})

    def _promote(self, rel, latest, **kw):
        calls = []

        def api(path, *args):
            calls.append((path, *args))
            return rel
        with mock.patch.object(release, "api", api), \
             mock.patch.object(release, "get_latest", return_value=latest):
            release.promote(rel["tag_name"], **kw)
        return [c for c in calls if "PATCH" in c]

    def test_late_mac_build_never_moves_latest_backwards(self):
        self.assertEqual(self._promote(_rel(83, COMPLETE), "build-84"), [])
        self.assertEqual(len(self._promote(_rel(85, COMPLETE), "build-84")), 1)

    def test_incomplete_release_needs_the_explicit_switch(self):
        with self.assertRaises(SystemExit):
            self._promote(_rel(85, WINDOWS), "build-84")
        self.assertEqual(len(self._promote(_rel(85, WINDOWS), "build-84", without_mac=True)), 1)


class MacRetryTests(unittest.TestCase):
    def test_only_the_newest_release_is_rebuilt(self):
        self.assertEqual(release.pick_mac_retry([_rel(83, WINDOWS), _rel(84, WINDOWS)]), "build-84")
        self.assertEqual(release.pick_mac_retry([_rel(83, WINDOWS), _rel(84, COMPLETE)]), "")
        self.assertEqual(release.pick_mac_retry([]), "")

    def test_no_free_machine_is_retried_for_as_long_as_it_takes(self):
        self.assertEqual(release.mac_action([]), "start")
        self.assertEqual(release.mac_action([NO_MACHINE] * 40), "start")

    def test_waits_for_a_running_build(self):
        self.assertEqual(release.mac_action([NO_MACHINE, RUNNING]), "wait")

    def test_real_failures_stop(self):
        self.assertEqual(release.mac_action([BROKEN, NO_MACHINE, BROKEN]), "start")
        self.assertEqual(release.mac_action([BROKEN] * 3), "give up")

    def test_runs_are_matched_by_the_workflow_run_name(self):
        workflow = (PACKAGING.parent / ".github/workflows/build-macos.yml").read_text(encoding="utf-8")
        self.assertIn("run-name: Build macOS app (${{ inputs.tag ||", workflow)
        runs = {"workflow_runs": [
            {"id": 1, "display_title": "Build macOS app (build-84)", "status": "completed", "conclusion": "failure"},
            {"id": 2, "display_title": "Build macOS app (build-8)", "status": "queued", "conclusion": None},
            {"id": 3, "display_title": "Build macOS app (build-84)", "status": "completed", "conclusion": "skipped"}]}
        jobs = {"jobs": [{"runner_name": ""}]}
        with mock.patch.object(release, "api", lambda path: jobs if path.endswith("/jobs") else runs):
            self.assertEqual(release.mac_runs("build-84"), [NO_MACHINE])


class ChecksumTests(unittest.TestCase):
    def test_mac_checksum_is_added_once(self):
        sums = "aa  AURON-Setup.exe\r\nbb  AURON-portable.zip\r\n"
        once = release.add_checksum(sums, "AURON.dmg", "cc")
        self.assertEqual(once, "aa  AURON-Setup.exe\nbb  AURON-portable.zip\ncc  AURON.dmg\n")
        self.assertEqual(release.add_checksum(once, "AURON.dmg", "dd"), once.replace("cc", "dd"))

    def test_version_json_keeps_the_windows_hashes(self):
        meta = release.add_version_hash({"version": "1.0.84", "sha256": {"AURON-Setup.exe": "aa"}}, "AURON.dmg", "cc")
        self.assertEqual(meta["sha256"], {"AURON-Setup.exe": "aa", "AURON.dmg": "cc"})
        self.assertEqual(release.add_version_hash({}, "AURON.dmg", "cc")["sha256"], {"AURON.dmg": "cc"})

    def test_dmg_is_uploaded_after_its_checksums(self):
        uploads = []

        def gh(*args):
            if args[1] == "download":
                folder = Path(args[args.index("--dir") + 1])
                (folder / "version.json").write_text("{}", encoding="utf-8-sig")
                (folder / "SHA256SUMS.txt").write_text("aa  AURON-Setup.exe\n", encoding="ascii")
            else:
                uploads.append(Path(args[3]).name)
            return ""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(release, "gh", gh), \
             mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r"}):
            dmg = Path(tmp, "AURON.dmg")
            dmg.write_bytes(b"x")
            release.attach_mac("build-84", dmg)
        self.assertEqual(uploads[-1], "AURON.dmg")
        self.assertEqual(sorted(uploads), ["AURON.dmg", "SHA256SUMS.txt", "version.json"])


class LockFileTests(unittest.TestCase):
    def test_lock_file_matches_the_requirements(self):
        """Fails when a requirements file changed but the lock was not regenerated."""
        pins = {}
        for line in (PACKAGING / "requirements.lock").read_text(encoding="utf-8").splitlines():
            if line and not line.startswith((" ", "#")):
                req = Requirement(line.rstrip("\\ "))
                pins.setdefault(_canon(req.name), []).append(next(iter(req.specifier)).version)
        for rel in ("../Application/requirements.txt", "windows/requirements-build.txt", "requirements-test.txt"):
            for line in (PACKAGING / rel).read_text(encoding="utf-8").splitlines():
                line = line.split("#")[0].strip()
                if not line:
                    continue
                req = Requirement(line)
                versions = pins.get(_canon(req.name), [])
                self.assertTrue(versions and all(req.specifier.contains(v, prereleases=True) for v in versions),
                                f"{line!r} is not in packaging/requirements.lock: run python packaging/update_lock.py")


def _canon(name):
    return name.lower().replace("_", "-").replace(".", "-")


class SigningOrderTests(unittest.TestCase):
    def test_inner_code_is_signed_before_what_contains_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp, "AURON.app")
            framework = app / "Contents/Frameworks/Web.framework"
            helper = framework / "Helpers/Process.app/Contents/MacOS/Process"
            for p, head in ((helper, "cffaedfe"), (app / "Contents/MacOS/AURON", "cffaedfe"),
                            (app / "Contents/Frameworks/fat.so", "cafebabe"),
                            (app / "Contents/Resources/Main.class", "cafebabe"),
                            (app / "Contents/Resources/readme.txt", "41424344")):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(bytes.fromhex(head) + b"rest")
            files, bundles = sign_app.signing_order(app)
        self.assertEqual(files[0].name, "Process")
        self.assertEqual({f.name for f in files}, {"Process", "AURON", "fat.so"})
        self.assertEqual([b.name for b in bundles], ["Process.app", "Web.framework"])


if __name__ == "__main__":
    unittest.main()
