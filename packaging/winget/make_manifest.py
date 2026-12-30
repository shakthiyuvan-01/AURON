"""Fill in the winget manifest templates for one AURON release.

    python packaging/winget/make_manifest.py release.json version.json OUT_DIR

release.json is GitHub's API answer for the release, version.json the file the
release carries. Writes the three files that microsoft/winget-pkgs expects.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

TEMPLATES = Path(__file__).with_name("templates")


def values(release: dict, meta: dict) -> dict[str, str]:
    found = {
        "VERSION": str(meta["version"]),
        "SHA256": str(meta["sha256"]["AURON-Setup.exe"]).upper(),
        "TAG": str(release["tag_name"]),
        "DATE": str(release["published_at"])[:10],
    }
    rules = {"VERSION": r"\d+(\.\d+)+", "SHA256": r"[0-9A-F]{64}",
             "TAG": r"build-\d+", "DATE": r"\d{4}-\d\d-\d\d"}
    for name, rule in rules.items():
        if not re.fullmatch(rule, found[name]):
            raise ValueError(f"unexpected {name}: {found[name]!r}")
    return found


def write(release: dict, meta: dict, out: Path) -> None:
    filled = values(release, meta)
    out.mkdir(parents=True, exist_ok=True)
    for template in sorted(TEMPLATES.glob("*.yaml")):
        text = template.read_text(encoding="utf-8")
        for name, value in filled.items():
            text = text.replace(f"@{name}@", value)
        (out / template.name).write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    release_file, meta_file, out_dir = sys.argv[1:]
    write(json.loads(Path(release_file).read_text(encoding="utf-8-sig")),
          json.loads(Path(meta_file).read_text(encoding="utf-8-sig")),
          Path(out_dir))
