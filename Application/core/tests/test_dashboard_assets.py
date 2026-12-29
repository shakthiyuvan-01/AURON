"""Every file in dashboard/static/assets must be used by a dashboard page.

The Forge UI is a prebuilt Vite bundle. Each rebuild writes new hashed files
(index-<hash>.js, AiVisualizerCanvas-<hash>.js, ...) next to the old ones, and
the old ones used to pile up in git (147 unused files, ~89 MB). When you rebuild,
delete everything in assets/ first so only the new bundle remains.
"""
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "dashboard" / "static"
ASSETS = STATIC / "assets"
HASHED = re.compile(r"[A-Za-z0-9_]+-[A-Za-z0-9_-]{8}\.(?:js|css|woff2?|ttf|svg|png|jpe?g|webp|wasm)")


def used_assets() -> set[str]:
    todo = []
    for page in STATIC.glob("*.html"):
        todo += re.findall(r"/?static/assets/([^\"'?#\s]+)", page.read_text(encoding="utf-8"))
    seen: set[str] = set()
    while todo:
        name = todo.pop()
        path = ASSETS / name
        if name in seen or not path.is_file():
            continue
        seen.add(name)
        if path.suffix in (".js", ".css"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            todo += [m for m in set(HASHED.findall(text)) if (ASSETS / m).is_file()]
    return seen


class DashboardAssetsTests(unittest.TestCase):
    def test_pages_reference_existing_assets(self):
        for page in STATIC.glob("*.html"):
            for name in re.findall(r"/?static/assets/([^\"'?#\s]+)", page.read_text(encoding="utf-8")):
                self.assertTrue((ASSETS / name).is_file(), f"{page.name} needs missing assets/{name}")

    def test_no_leftover_build_files(self):
        if not ASSETS.is_dir():
            self.skipTest("no dashboard assets")
        unused = sorted(p.name for p in ASSETS.iterdir() if p.is_file() and p.name not in used_assets())
        self.assertEqual(unused, [], "old build files left in dashboard/static/assets; delete them")


if __name__ == "__main__":
    unittest.main()
