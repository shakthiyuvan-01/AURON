<p align="center"><img src="Application/assets/logo/auron-logo.png" alt="AURON logo" width="160"/></p>

<h1 align="center">AURON</h1>

<p align="center"><b>Autonomous Unified Reasoning Operating Network</b></p>

<p align="center">A personal AI assistant for Windows that you talk to. It answers out loud, works with your apps and files, and asks before it does anything you can't take back.</p>

<p align="center">
<a href="https://github.com/shakthiyuvan01-create/AURON/actions/workflows/tests.yml"><img src="https://github.com/shakthiyuvan01-create/AURON/actions/workflows/tests.yml/badge.svg?branch=main" alt="Test status"/></a>
<a href="https://github.com/shakthiyuvan01-create/AURON/actions/workflows/security.yml"><img src="https://github.com/shakthiyuvan01-create/AURON/actions/workflows/security.yml/badge.svg?branch=main" alt="Security scan status"/></a>
<a href="https://github.com/shakthiyuvan01-create/AURON/actions/workflows/build-windows.yml"><img src="https://github.com/shakthiyuvan01-create/AURON/actions/workflows/build-windows.yml/badge.svg?branch=main" alt="Windows build status"/></a>
<a href="https://github.com/shakthiyuvan01-create/AURON/releases/latest"><img src="https://img.shields.io/github/v/release/shakthiyuvan01-create/AURON?label=release" alt="Latest release"/></a>
<a href="packaging/check_coverage.py"><img src="https://img.shields.io/badge/coverage-over%2070%25-brightgreen" alt="Test coverage: over 70%, checked on every change"/></a>
<img src="https://img.shields.io/badge/python-3.11-blue" alt="Python 3.11"/>
<a href="LICENSE"><img src="https://img.shields.io/badge/licence-Apache%202.0-blue" alt="Licence: Apache 2.0"/></a>
</p>

> **AURON is a desktop app. It runs on your Windows PC, not in the cloud.**
> The [website](https://auron.shakthiyuvan01.workers.dev), also at [auron-07vg.onrender.com](https://auron-07vg.onrender.com), is only the installation guide: static pages with the steps and download links. It does not run the AI, and there is no online version of AURON.
> The app on your PC contacts the online AI services you choose, such as Gemini, or uses Ollama on the PC itself.

![AURON's main window with a sample conversation](docs/images/auron-main.png)

## What it does

| | |
|---|---|
| **Talks with you** | Live speech in, spoken answers out. Talk over it and it stops to listen. It ignores its own voice coming back through the speakers. |
| **Works on your PC** | Opens apps, finds and tidies files, fills in web pages, and carries out a list of steps on screen. Changes to files can be undone. |
| **Remembers** | Keeps facts, preferences and past conversations on your computer and finds them by meaning, not only by exact words. |
| **Plans bigger jobs** | A team of agents splits a task into steps, does them, and has a separate checker redo the figures before calling it done. |
| **Works in the background** | Reminders, routines, and longer research that carries on after a restart and ends in a report with sources. |
| **Sees when asked** | Answers questions about your screen, a photo or the webcam. |
| **Runs offline** | With [Ollama](https://ollama.com) and the built-in Kokoro voice it can answer without any online AI service. Speech recognition still needs the internet, so you type. |
| **Goes with you** | Pair your phone with a QR code and use AURON from it over HTTPS on your own Wi-Fi. Say "notify me when it's done" and the result reaches your phone anywhere. |

It also has a 3D globe with routes and live data, a 3D design studio you control by voice or hand, and a map of your notes. The [user guide](docs/USER-GUIDE.md#1-what-you-can-ask) lists what you can say.

## Install

You need Windows 10 or 11, a microphone and speakers. Choose one:

- **Installer:** download `AURON-Setup.exe` from the [latest release](https://github.com/shakthiyuvan01-create/AURON/releases/latest). It isn't signed yet, so Windows may warn you or block it.
- **One line in PowerShell**, which also works with Smart App Control:

  ```powershell
  irm https://raw.githubusercontent.com/shakthiyuvan01-create/AURON/main/Install-AURON.ps1 | iex
  ```

The first start walks you through a free Gemini key, or Ollama if you prefer to stay offline. Every step, with pictures, is on the [installation website](https://auron.shakthiyuvan01.workers.dev) and in the [user guide](docs/USER-GUIDE.md), and so is [troubleshooting](docs/USER-GUIDE.md#8-troubleshooting).

## How it works

Everything below runs on your PC, except the online AI providers and accounts you connect.

```mermaid
flowchart LR
    You((You)) -->|voice| Listening
    You -->|typing, phone| Chat
    Listening --> Chat
    Chat -->|short commands| Tools
    Chat <-->|question, tool calls| AI["AI providers, tried in your order"]
    Chat <--> Memory[(Memory, on your PC)]
    Chat --> Tools
    Tools -->|risky action| Confirm{You press CONFIRM}
    Confirm --> PC[Your apps, files and accounts]
    Tools --> PC
    Chat --> Speech -->|voice| You
```

If one AI provider is down or out of quota, AURON tries the next one. If one voice fails, another speaks. If the microphone is unplugged or a background job stops, it starts again by itself. [Architecture](docs/ARCHITECTURE.md) explains each part and why it is built that way.

### The agent team

A lead plans, specialists work, and a checker that did none of the work opens the files and calculates again. Code decides what counts as done, so an unfinished task is reported as unfinished. Below is a replay of a real run on a small offline model: the first attempt is sent back because no file was saved, and the second passes.

![Replay of a real agent team run, with a failed first attempt and a checked second one](docs/images/agent-team/real-run.gif)

[How the team works, and how to try it](docs/AGENT-TEAM.md)

## Safety and privacy

- **You approve risky actions.** Commands, messages and posts wait for a CONFIRM button that the AI cannot press. The exception is a chat you hand over with "take over this chat": AURON answers it without asking each time, until you take it back.
- **Your data stays with you.** Memory, history and logs are files on your PC. What you ask goes to the AI provider you chose. With Ollama, nothing has to leave the computer. A phone notification you ask for passes through ntfy.sh.
- **Keys are encrypted** with AES-256-GCM, and the key that opens them is kept in Windows Credential Manager.
- **Nothing listens on the network** until you pair a phone.
- **The last five screen and camera answers** are saved on your computer as text, never as pictures, and go to the AI service you use with your next messages. Say "forget what you saw" to delete them.

[SECURITY.md](SECURITY.md) lists each risk, what stops it, what these measures do not protect against, and how to report a problem.

## Quality you can check

- The [tests](Application/core/tests) run on Windows for every pull request, with the exact package versions that ship. The run fails if [coverage of the safety parts](packaging/check_coverage.py) drops.
- The agent team is [measured on 18 real tasks](evals/README.md) with a small offline model. Code checks the results, and you can run it yourself without an API key.
- Packages and code are [scanned for known holes and risky patterns](.github/workflows/security.yml) on every pull request and every Monday.
- Every package and GitHub Action is [pinned](packaging/requirements.lock), packages by SHA-256.
- Each release has checksums, and [GitHub can prove](docs/RELEASING.md#check-a-download) which commit built it.
- Start-up time, reply time and memory are measured while AURON runs. Ask "how is AURON performing?".

## Known limits

- Windows is the only supported system. The code also runs on macOS from source, with [a few features missing](Application/core/platform_support.py).
- Tests use stand-ins for microphones, cameras and online services, so those are checked by hand.
- A few files are still long. [What is still too big](docs/ARCHITECTURE.md#what-is-still-too-big) says what comes next.

## For developers

| Read | For |
|---|---|
| [Contributing](CONTRIBUTING.md) | Setting up, running the tests, sending a change |
| [Architecture](docs/ARCHITECTURE.md) | How the parts fit together and where to add things |
| [Application/README](Application/README.md) | Settings, tools and features in detail |
| [Agent team](docs/AGENT-TEAM.md) | How tasks are planned, done and checked |
| [Adding a tool](docs/ADDING-TOOLS.md) | Giving the AI something new to do |
| [Plugins](Application/plugins/README.md) | Adding a tool in one file |
| [Releasing](docs/RELEASING.md) | How a merge becomes a release |

## Credits and licence

AURON was created by **Yuvan** ([shakthiyuvan01-create](https://github.com/shakthiyuvan01-create)), a software and AI developer from Kothagudem, Telangana.

AURON's code is licensed under [Apache 2.0](LICENSE): free to use, change and share, also commercially, as long as the licence and credits stay with it. The window uses PyQt6, which is GPL-3.0, so [the installed app follows the GPL as a whole](NOTICE.md#the-installed-app). AURON grew from projects by FatihMakes and titechprabhasolutions, whose code has since been replaced. [NOTICE.md](NOTICE.md) credits everyone.
