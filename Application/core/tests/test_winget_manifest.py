"""packaging/winget: the manifest offered to Microsoft matches the release."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("make_manifest", ROOT / "packaging/winget/make_manifest.py")
make_manifest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(make_manifest)

RELEASE = {"tag_name": "build-137", "published_at": "2026-12-30T14:31:20Z"}
META = {"version": "1.0.137", "sha256": {"AURON-Setup.exe": "ab" * 32}}


def test_every_placeholder_is_filled(tmp_path):
    make_manifest.write(RELEASE, META, tmp_path)
    files = {p.name: p.read_text(encoding="utf-8") for p in tmp_path.iterdir()}
    assert set(files) == {"Yuvan.AURON.yaml", "Yuvan.AURON.installer.yaml", "Yuvan.AURON.locale.en-US.yaml"}
    for text in files.values():
        assert not re.search(r"@[A-Z0-9]+@", text)
        assert 'PackageVersion: "1.0.137"' in text
    installer = files["Yuvan.AURON.installer.yaml"]
    assert "/releases/download/build-137/AURON-Setup.exe" in installer
    assert "AB" * 32 in installer
    assert 'ReleaseDate: "2026-12-30"' in installer


def test_product_code_matches_the_installer():
    app_id = re.search(r"^AppId=\{(\{[0-9A-F-]+\})", (ROOT / "packaging/windows/auron.iss").read_text(encoding="utf-8"), re.M)[1]
    manifest = (ROOT / "packaging/winget/templates/Yuvan.AURON.installer.yaml").read_text(encoding="utf-8")
    assert f'ProductCode: "{app_id}_is1"' in manifest


def test_odd_release_data_is_refused(tmp_path):
    with pytest.raises(ValueError):
        make_manifest.write({**RELEASE, "tag_name": 'x"\nInstallerUrl: evil'}, META, tmp_path)
