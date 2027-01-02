# Security

AURON (Autonomous Unified Reasoning Operating Network) can type, open programs, run commands and read your files, so what it may do without asking matters.

## Report a problem

Please don't put the details in a public issue. Use **Security → Report a vulnerability** on GitHub. If that button isn't there, open an issue that only says you have a security report, and the owner will arrange a private way to send it.

Say what you did, what happened, and which version you used. Only the newest release gets fixes.

## What AURON does to stay safe

| Risk | What stops it | Where |
|---|---|---|
| The AI runs a harmful command | Every command is shown to you word for word and waits for your yes | `Application/actions/command_runner.py`, `core/confirm.py` |
| The AI types or clicks by itself | Mouse and keyboard work only while Computer control is on | `core/mouse_control.py` |
| AURON looks, listens or reads where you don't want it to | You can switch off the screen, the camera, the microphone, your files and your messages one by one. AURON has no tool to switch them back on | `core/permissions.py` |
| A chat takeover writes in the wrong place, or without you wanting it | Only your own words or your CONFIRM start it, and Computer control must be on. It answers only in the window and to the person it began with, never clicks, and stops after a set time | `core/chat_takeover.py` |
| A stranger on your Wi-Fi uses the phone remote | Devices sign in first, only your own network gets an answer, and uploads without a sign-in are refused before they are read | `Application/dashboard/server.py` |
| Someone copies your settings file | API keys are kept in the system's own key store or encrypted | `core/secret_store.py` |
| A program AURON starts reads your keys | Keys are removed from what that program can see | `environment_without_secrets()` |
| A generated project writes outside its folder | Every path is checked against the project's folder | `core/safe_paths.py` |
| The AI sends a tool nonsense | Values are converted to the declared type or refused with a reason | `core/tool_arguments.py` |

## What is checked automatically

[security.yml](.github/workflows/security.yml) runs on every pull request, on every change to `main`, and every Monday:

- **pip-audit** compares every locked package with the public list of known holes.
- **bandit** and **semgrep** look for risky code. A reviewed exception carries its reason on the same line.

[tests.yml](.github/workflows/tests.yml) fails when test coverage of the parts above drops under its floor, which is listed in [check_coverage.py](packaging/check_coverage.py).

Release packages are installed by exact version and SHA-256 from [requirements.lock](packaging/requirements.lock).

## Known limits

- These are automatic scans and the project's own review. No outside company has audited AURON.
- Pillow has an open report, CVE-2026-137940, with no fixed version yet. It is in ImageMath, which AURON doesn't use.
- Your voice goes to Google Gemini to be turned into text. Choose **Settings → Audio → Only this computer** to keep the sound on your PC. The text still goes to the AI that answers.
- What you ask an online AI is sent to that provider. Use the offline brain to keep it on your PC.
- The switches in **Settings → Permissions** are AURON's own, not the system's. A skill you added yourself can get around them, and with files off AURON can still click in an open app while Computer control is on.
- A chat takeover sends messages without asking about each one, and pictures of the chat go to Google Gemini. The other person's words are treated as conversation, but a model can be talked into a bad answer, so stay nearby.
- A phone notification you ask for passes through ntfy.sh, which can read its title and the beginning of the result. Anyone who knows your private ntfy name can read it too, so the name is random and stored encrypted.
- The phone remote uses a certificate made on your PC, so the phone's browser warns about it the first time.
