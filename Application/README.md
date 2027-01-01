# AURON for developers

AURON stands for **Autonomous Unified Reasoning Operating Network**. This page has its settings, tools and features in detail. For what AURON is and how to install it, start at the
[main README](../README.md). For how the code fits together, read [Architecture](../docs/ARCHITECTURE.md).
To run it from source, follow [Contributing](../CONTRIBUTING.md#set-up).

## Contents

- [Settings](#settings)
- [Local AI with Ollama](#local-ai-with-ollama)
- [Tools](#tools)
- [3D Studio](#3d-studio-design-by-voice)
- [Iris protocol](#iris-protocol-self-check-and-self-repair)
- [Giving AURON a folder](#giving-auron-a-folder)
- [Memory](#memory)
- [Background work and routines](#background-work-and-routines)
- [Phone remote](#phone-remote)
- [Self-improvement](#self-improvement)
- [User profile and first-run onboarding](#user-profile-and-first-run-onboarding)
- [Performance notes](#performance-notes)

## Settings

Most settings are in AURON's Settings window. The rest are in `.env`; [.env.example](.env.example) explains
every one. Keys are encrypted on disk by `core/secret_store.py`, so read `api_keys.json` with
`core.safe_store.read_json`, never with `json.loads`.

| Setting | What it does |
|---|---|
| `AI_PROVIDER_ORDER` | Which AI is tried first, second and so on: `gemini`, `aimlapi`, `xkiro`, `openrouter`, `ollama`, `local_gguf` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Google Gemini (default `gemini-2.5-flash`). It also turns speech into text. [Get a key](https://aistudio.google.com/apikey) |
| `XKIRO_API_KEY`, `XKIRO_MODEL` | Xkiro (default `cohere/command-a`) |
| `AIMLAPI_API_KEY`, `AIMLAPI_MODEL` | AI/ML API |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | OpenRouter. Name a chat model; there is no default |
| `OLLAMA_MODEL`, `OLLAMA_URL` | Ollama on this computer (default `qwen3:4b-instruct` at `http://127.0.0.1:11434`) |
| `HF_GGUF_MODEL`, `LLAMA_SERVER_PATH` | A GGUF model file served by llama.cpp |
| `VISION_PROVIDER_ORDER` | Which service looks at the screen and photos |
| `NASA_API_KEY` | Picture-of-the-day wallpaper. Works without one at a low limit |

## Local AI with Ollama

AURON can answer and run its tools fully offline through [Ollama](https://ollama.com).

1. Install Ollama, then pull a model once: `ollama pull qwen3:4b-instruct`
   (2.5 GB; `qwen3:8b` is smarter but slower on a CPU-only PC).
2. In `.env`, set `OLLAMA_MODEL` and put `ollama` where you want it in
   `AI_PROVIDER_ORDER`. First means local answers by default, with the cloud
   providers as fallback; last means Ollama is only used when the cloud is unavailable.
3. Start AURON. It launches `ollama serve` if needed. The activity log shows
   `Answered by ollama (model)` so you always know which provider replied.

To keep a small local model fast and accurate, AURON sends it only the tools most
relevant to each request (`OLLAMA_MAX_TOOLS`, default 8). Short commands such as
"volume up", "play lo-fi on YouTube" or "open Notepad and type hello" skip the
model entirely and run instantly.

## Tools

A tool is something the AI can ask AURON to do. They are declared in `core/assistant/tool_declarations.py`,
and [Architecture](../docs/ARCHITECTURE.md#adding-things) shows how to add one.

| Area | Tools |
|---|---|
| **Computer** | `open_app`, `app_control`, `computer_control`, `computer_settings`, `desktop_control`, `screen_agent`, `run_command`, `clipboard`, `workspace_snapshot` |
| **PC health** | `system_status`, `system_diagnostics`, `auron_performance` |
| **Screen and camera** | `screen_process`, `food_nutrition` |
| **Web** | `web_search`, `browser_control`, `scrape_web`, `collect_rss`, `flight_finder`, `weather_report`, `live_info` |
| **Files** | `file_controller`, `file_processor`, `analyze_folder`, `folder_organizer` |
| **Documents** | `word_document`, `create_pdf`, `create_presentation`, `create_spreadsheet`, `write_content`, `draft_content` |
| **Messages and accounts** | `send_message`, `whatsapp_call`, `read_gmail`, `read_emails`, `telegram_send`, `slack_send`, `discord_send`, `chat_takeover`, `youtube_account`, `instagram_account`, `composio` |
| **Planning** | `reminder`, `scheduler`, `routines`, `task_manager`, `track_expenses`, `meeting_assistant` |
| **Memory** | `neural_memory`, `memory`, `session_search`, `quick_notes`, `learned_rules`, `knowledge_galaxy` |
| **Media** | `spotify_controller`, `youtube_video`, `video_player`, `generate_images`, `nasa_wallpaper` |
| **3D** | `globe_view`, `design_3d` |
| **Code** | `project_review`, `project_check`, `code_project`, `build_project`, `website_builder`, `gemini_code` |
| **Home and games** | `smart_home` (TP-Link Kasa and Atomberg), `game_updater` (Steam and Epic) |
| **Longer work** | `background_tasks`, `agent_execute` |
| **AURON itself** | `iris_protocol`, `feature_ingest`, `self_improve`, `pronunciation`, `provider_status` |

Short commands for volume, brightness, YouTube and Notepad skip the AI and run at once.

## 3D Studio (design by voice)

Say **"Auron, open 3D studio"** (or "design with Auron"). A separate window opens; the orb
stays as it is. Then talk to it:

| Say | What happens |
|---|---|
| "add a red cube", "add three spheres", "add a light" | Adds shapes: cube, sphere, cylinder, cone, plane, torus, light |
| "make it blue", "make the torus gold", "make it metallic" / "matte" | Colour and finish |
| "move it up 2", "move the cube left", "rotate it 45 degrees", "make it bigger" | Position, rotation, size |
| "duplicate it", "delete the sphere", "undo", "redo", "clear the scene" | Editing |
| "top view", "front view", "reset the camera" | Camera |
| "save the scene as robot", "export as GLB called robot", "export as OBJ" | Files go to `Application/Data/3D Studio` |

"It" means the selected (or last added) object. Simple commands run instantly; anything
more complex ("group the spheres as eyes", "rename cube1 to body") goes through the AI.
With the mouse: drag to orbit, scroll to zoom, click to select, **Del** to delete,
**Ctrl+Z** to undo, **Ctrl+D** to duplicate.

## Iris protocol (self-check and self-repair)

Say **"do Iris protocol"** or press **CHECK** on the dashboard. AURON checks its config,
AI providers, every action module, tool wiring, globe assets, memory, voice engines,
dashboard, internet and unit tests. For failures in its own code it proposes a minimal
fix (searching the web when the first attempt fails) and saves the diff. Say
**"apply Iris protocol fixes"** and confirm on screen to apply them: each patch keeps a
backup and is rolled back if the re-check still fails. Config, memory, tests and user
data are never edited, nothing is committed, and the audit log (secrets redacted) is
in `Runtime/logs/iris_protocol`.

## Giving AURON a folder

Say **"Auron, I am giving you a folder"** (with a path, or with the path on your clipboard) or
**"see the folder C:\path and add its features"**. AURON reads the Python files without
running them and reports new features, ones it already has, risky ones that need your
review, and ones blocked by missing packages, plus the folder's license. Say
**"add those features"** (or "add calorie counter feature") and confirm on screen; they
are copied into `actions/ingested` and become tools immediately. Packages are never
installed automatically.

## Memory

- **Long-term memory** (`core/neural_memory/`) keeps facts, preferences and past conversations, and finds them by meaning.
- **Conversation search** (`core/memory/session_search.py`) finds words in everything that was said.
- **Notes** the AI writes for itself are in `core/memory/memory_tool.py`.

## Background work and routines

- **Background tasks**: ask AURON to do longer work while the conversation continues. Tasks are
  checkpointed to local storage, can be listed, stopped, redirected, or resumed after an app restart.
- **Phone notifications**: add "and notify me when it's done" to a request and `core/phone_notify.py`
  sends the result to the free ntfy app. Set it up in Settings → Notifications.
- **Deep research**: choose the `researcher` agent for multi-source research. It reads pages in full,
  checks quoted evidence against fetched page text, reviews for gaps, and saves a cited report in
  `reports/`.
- **Agent team**: choose the `team` agent (complex multi-step requests use it by themselves). A lead
  splits the task into steps and gives each to the `analyst`, `coder`, `general` or `researcher` agent. Code
  checks each result, then a separate checker opens the files and works the figures out again. A pass
  counts only with a quote found in what the checker opened. Failed steps are sent back, then
  replanned; what cannot be completed is reported as not finished. It asks the AI more often than a
  single agent. See [the agent team guide](../docs/AGENT-TEAM.md).
- **Limits for background agents**: every tool call goes through `core/tool_registry.py`, which checks
  the arguments, applies a timeout and logs the call. These agents cannot control the computer, send
  messages, or touch files outside the task's own folder.
- **Editable agents**: Markdown profiles in `agents/` define the agents and their tools.
- **Routines and quiet hours**: schedule a spoken reminder, a prompt, or a background task for a
  time, interval, startup, or quiet period. Set quiet hours by voice; routine state stays local.
- **Startup greeting**: AURON says good morning, afternoon or evening by name. When a major festival is
  within three days it asks about it, and it offers to continue the last conversation. Festival dates
  are in `core/festivals.py`; the user is never asked about religion. While AURON stays open it looks
  for a festival again each new day. Say "turn off the startup greeting" to stop it at startup.
- **Task and routine panels**: task status, results, agent profiles, and routines display in AURON's
  content panel as well as returning to the conversation.

Background tasks use the tool-capable providers in `AI_PROVIDER_ORDER`. To prefer the local GGUF
server for these jobs, set `AI_PROVIDER_ORDER=local_gguf,gemini,aimlapi,xkiro,openrouter` in `.env`
and start llama-server on the configured local endpoint first. Function calling on llama.cpp
requires `--jinja` and a chat template compatible with the model's tool format.

## Phone remote

`dashboard/server.py` is a FastAPI server that uses HTTPS on port 8000, or the next free port up to 8010.
Pair a phone by scanning the QR code in AURON. The [user guide](../docs/USER-GUIDE.md#step-8-pair-your-phone-remote-control)
has the steps.

## Self-improvement

| Part | What it does |
|---|---|
| `core/self_improve/` | Proposes a change to AURON's own code and shows it to you before anything is applied |
| `core/services/eval_harness.py` | Scores answers to a fixed set of prompts |
| `core/services/self_optimize.py` | Tries one change to its own instructions and keeps it only if the score goes up |

## User profile and first-run onboarding

Who AURON is talking to lives in `core/persona/user_profile.json` (git-ignored; `user_profile.example.json` shows the format). It is loaded by `core/user_profile.py`, which feeds the system prompt (`prompt_block()`: name, location, hobbies, news interests and the chosen personality), spoken greetings and the HUD. `personalize()` swaps the original owner's name in tool descriptions and canned replies for the current user's name.

When that file is missing (a fresh clone), `core/ui/` shows `core/onboarding_ui.py` after face unlock: API keys → Ollama → about you → personality → security → phone notifications → summary. The saving logic is in `core/onboarding.py` (Gemini key → `core/config/api_keys.json`; other keys and `HOME_CITY` → `.env`). Settings → Profile → **Reset onboarding** moves the profile to `user_profile.backup.json` and runs it again with answers prefilled. Set `AURON_SKIP_ONBOARDING=1` to bypass it. Tests: `core/tests/test_onboarding.py`.

## Performance notes

- **Knowledge Galaxy**: note linking no longer runs one giant regex per note; titles are pre-filtered by their words and each note's lowercase text, word set and wikilinks are cached. Scanning 2,000 notes went from ~16 s to ~2.8 s, adding a note ("remember that…") from ~160 ms to ~18 ms, and ranking uses an inverted index. The notes index is built in the background after AURON starts, and the window now loads while the index is built.
- **Galaxy rendering**: rendering pauses when the window is hidden, the layout settles sooner, node meshes use half the triangles and pixel ratio is capped at 1.5.
- **3D Studio**: renders only when the camera or scene changes (idle CPU dropped from ~100% of a core to ~1%), primitive geometry is built once and shared, and pixel ratio is capped at 1.5.

## Code from other projects

AURON's borrowed code has been replaced. [THIRD-PARTY-CODE.md](THIRD-PARTY-CODE.md) says how that was checked and what it
does not cover.
