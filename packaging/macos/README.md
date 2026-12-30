# AURON for macOS: AURON.app and AURON.dmg

Users install AURON with **AURON.dmg** (drag to Applications, no Python needed), or with the one-line Terminal installer `install-mac.sh` at the repository root (source install into `~/AURON`, also works on Intel Macs).

Download: https://github.com/shakthiyuvan01-create/AURON/releases/latest/download/AURON.dmg

## How it's built

| File | What it does |
|---|---|
| `auron_mac_launcher.py` | Entry point of AURON.app. Copies AURON's own files out of the bundle to `~/Library/Application Support/AURON/app` (once per version, never touching the user's keys, settings or memory), sets `AURON_APP_DIR` to that folder, then hands over to `../windows/auron_launcher.py` for everything else (`--selftest`, `--version`, `--setup-voice`, acting like `python` for helper processes). |
| `auron.spec` | PyInstaller `.app` build. Uses the same file and package lists as Windows (`../shared/auron_bundle.py`). AURON's own modules are left out of the frozen archive and imported from the writable copy, because AURON writes next to its code and a signed app bundle must stay unchanged. Info.plist carries the microphone, camera and automation prompts. |
| `sign_app.py` | Signs every library and program inside AURON.app from the inside out, which Apple's notary service requires. |
| `entitlements.plist` | Hardened-runtime exceptions Python, PyTorch and Qt WebEngine need (JIT, unsigned memory, library validation), plus microphone, camera and Apple Events. |
| `build_dmg.sh` | Signs the app (ad-hoc, or with a Developer ID when `MACOS_SIGN_IDENTITY` is set), builds `dist/AURON.dmg` with an Applications shortcut, and notarizes it when the notary secrets are set. |
| `../../.github/workflows/build-macos.yml` | Runs on `macos-15` (Apple Silicon) after each Windows release build from `main`, self-tests the app, and attaches `AURON.dmg` to the same `build-N` release, then marks that release latest, so `releases/latest/download/AURON.dmg` always exists and matches `version.json`. `release-keeper.yml` starts it again when GitHub had no free Mac machine. Pull requests that touch Mac packaging build and self-test without publishing. |

The Mac auto-updater (`core/updater.py`) downloads `AURON.dmg` from the latest release, and after AURON quits, swaps the app bundle with `ditto` and reopens it. If that fails, it opens the dmg in Finder.

## Build it on your own Mac

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r packaging/requirements.lock
pyinstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/macos/auron.spec
dist/AURON.app/Contents/MacOS/AURON --selftest /tmp/auron-selftest.txt; cat /tmp/auron-selftest.txt
packaging/macos/build_dmg.sh
```

## Signing and notarization

Unsigned (ad-hoc) builds work, but macOS shows "can't be opened" the first time: System Settings → Privacy & Security → **Open Anyway**. To remove that, join the Apple Developer Program ($99 a year) and add the `MACOS_*` secrets described in [docs/RELEASING.md](../../docs/RELEASING.md).
