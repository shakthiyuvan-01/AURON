# Contributing to AURON

Bug reports, fixes and ideas are welcome. For a larger change, open an issue first so nobody works in vain.

## Set up

You need **Python 3.11**. Windows is the system that counts; most tests also run on Linux and macOS.

```
git clone https://github.com/shakthiyuvan-01/AURON.git
cd AURON
py -3.11 -m venv Runtime\.venv
Runtime\.venv\Scripts\activate
pip install -r Application\requirements.txt -r packaging\requirements-test.txt
python Application\core\main.py
```

The first start asks for a Gemini key. To work without the welcome window, set `AURON_SKIP_ONBOARDING=1`.

## Run the tests

```
cd Application
python -m pytest core/tests
```

Run one file while you work, and all of them before you send a change. No test needs a key, a microphone or the internet. On Linux, set `QT_QPA_PLATFORM=offscreen` and run them under `xvfb-run`.

## Before you change code

- Read [Architecture](docs/ARCHITECTURE.md). It says where things go.
- Interface changes follow the design standard in [Application/AGENTS.md](Application/AGENTS.md).
- Fix the cause. If something can fail, say what happened in words a user understands, and log it with `core/telemetry.py`.
- An action that sends, deletes, buys or runs something must wait for approval through `core/confirm.py`.
- Add a test that fails without your change.
- Never commit keys or personal data. `Runtime/`, `.env` and `core/config/*.json` are ignored for that reason.

## Changing packages

After editing `Application/requirements.txt`, run `python packaging/update_lock.py` (needs `pip install uv`) and commit the lock file. A test fails if you forget.

## Send it

Open a pull request against `main`. Say what was wrong, what you changed, and how you checked it, including what you could not check. The tests run on Windows and macOS by themselves. A merge to `main` publishes a new build that installed copies pick up, unless a test fails on Windows, so `main` must always work.

## Licence of your work

By contributing you agree that your work is shared under the [licence of this repository](LICENSE). If you copy or adapt code from elsewhere, say so in the pull request and add it to [NOTICE.md](NOTICE.md).
