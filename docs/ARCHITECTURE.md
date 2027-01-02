# Architecture

How AURON (Autonomous Unified Reasoning Operating Network) is put together, for someone about to change it. Paths are relative to `Application/`.

## Where it runs

AURON is a desktop program on the user's Windows PC. It has no server of its own in the cloud. From that PC it calls the AI providers in `AI_PROVIDER_ORDER`, or a local model, and any accounts the user connects.

[`render.yaml`](../render.yaml) and [`install-site/`](../install-site) are unrelated to the running app: they publish the installation guide as static pages. A live [website](https://auron-07vg.onrender.com) shows that the guide is up, not that the AI is.

## The path of one request

1. **Listening** (`core/assistant/listening.py`) streams the microphone to Gemini and gets text back. `core/local_hearing.py` does the same on this computer, without the internet, when the user chose that or while Gemini cannot be reached. It drops AURON's own voice and, with English-only listening on, speech in other languages. Typed text and the phone remote skip this step.
2. **Short commands** such as "volume up" are recognised by `core/fast_intents.py` and its siblings (`core/*_intents.py`) and run at once, without an AI.
3. **Chat** (`core/assistant/chat.py`) builds the prompt: who AURON is, rules you taught it, the window in front, and memories that relate to the question.
4. **The provider chain** asks each AI in `AI_PROVIDER_ORDER` until one answers. A provider that hits a limit is left alone for a while.
5. **Tools.** The AI may ask for tools, declared in `core/assistant/tool_declarations.py`. `core/tool_registry.py` checks the arguments and runs the tool's entry in `core/assistant/live_tools.py`, and the result goes back to the AI, for at most six rounds.
6. **Speech** (`core/assistant/speech.py`) starts talking while the answer is still being written. Every provider hands its words over as they come (`core/providers/streaming.py`). One that cannot is asked for the whole answer. When an answer breaks off halfway, the next AI's answer is spoken from its beginning.

## The parts

| Folder or file | Job |
|---|---|
| `core/main.py` | Starts the app and joins the parts into one assistant |
| `core/assistant/` | The assistant's parts: `speech`, `listening`, `chat`, `background`, `context`, `tool_declarations`, and `live_tools` with one function per tool |
| `core/ui/` | The desktop window (PyQt6): `window/`, `settings/` and `hud/`, plus the theme, icons and dialogs they share |
| `core/providers/` | One file per AI service, and the chain that tries them in order |
| `core/tts.py`, `core/audio_devices.py` | Voices, playback and microphones |
| `core/neural_memory/`, `core/memory/` | Long-term memory found by meaning; notes, chat log and its search |
| `core/companion/` | Tone, mood and when to speak first |
| `core/tasks/` | Background tasks that are saved after every round and resume after a restart, and the [agent team](AGENT-TEAM.md) |
| `core/tool_registry.py` | Checks, times and logs every tool call, from the live assistant and the background agents |
| `core/tool_arguments.py` | Fits what the AI sends to the types a tool declares, or refuses it |
| `core/routines/` | Things that happen at a time or an event |
| `core/task_agent.py`, `core/screenact.py` | Doing a list of steps on screen: look, act, look again |
| `core/screen_check.py` | Whether such a task is really finished: a separate question about a fresh look at the screen |
| `core/screen_sight.py`, `core/vision.py` | "What is on my screen?": the picture, what is known about the front window, and the vision models tried in order |
| `core/self_improve/`, `core/services/` | Proposing changes to AURON's own code, and periodic self-checks |
| `core/whatsapp/` | WhatsApp calls: one order of steps, and a driver each for the Windows app, the Mac app and WhatsApp Web |
| `core/confirm.py` | The approval the AI cannot give itself |
| `core/permissions.py` | What the user switched off in Settings (screen, camera, microphone, files, messages), and what each tool needs. Asked before every tool call, and again where the picture is taken or the device is opened |
| `core/phone_notify.py` | "Notify me when it's done": finds the wish in a request and sends the result to the ntfy app |
| `core/chat_takeover.py`, `core/chat_reader.py` | Answering the chat on screen for the user: where an answer may go, and reading the chat with Gemini |
| `core/safe_store.py`, `core/secret_store.py` | Files that survive a crash; encrypted keys |
| `core/lifecycle.py`, `core/supervisor.py`, `core/telemetry.py` | One copy at a time, restarting what fails, measuring |
| `core/updater.py`, `core/update_apply.py` | Downloading, checking and installing updates |
| `actions/` | What AURON can do, one file per topic |
| `smart_home/` | Lights, plugs and fans |
| `dashboard/` | The phone remote (FastAPI over HTTPS) |
| `plugins/` | Your own tools, one file each |

## Decisions worth knowing

**The AI never approves its own actions.** An early version let the model send `confirmed=yes`. Nothing stopped it from sending that on the first call. Now a risky action hands `core/confirm.py` a function to run, and only a press of CONFIRM in the window runs it.

**The assistant is one object made of parts.** `JarvisLive` inherits from `Speech`, `Listening`, `Chat` and `Background`. They share state, because interrupting AURON involves the microphone, the voice and the answer at the same time. The cost is that a part could quietly depend on everything. So each part lists the methods it borrows under "Needs", and `core/tests/test_assistant_parts.py` fails when that list is wrong or when one part imports another.

**The window is built the same way.** `MainWindow`, `SettingsOverlay` and `HudCanvas` in `core/ui/` are each joined from parts with a "Needs" list. `core/tests/test_ui_parts.py` checks the lists and fails when a module passes 450 lines. Other modules import only from `core.ui` itself.

**Storage assumes the power can go at any moment.** `core/safe_store.py` writes a copy first, then the file, each with a rename. An unreadable file is moved aside, never overwritten.

## When something fails

| What fails | What AURON does |
|---|---|
| An AI provider | Tries the next one, and leaves the failed one alone for a while |
| The microphone | Notices within about 5 seconds, looks for devices again, reconnects |
| A voice | Speaks with the next one: Edge, then the voice built into the system. Kokoro is loaded afresh after three failures |
| A background job | `core/supervisor.py` starts it again, waits longer each time, and tells you once |
| A settings file or database | Restores the last good copy where there is one, and keeps the damaged file |
| The browser | Opens a new one |
| An update | Goes back to the previous version |

## Finding out what happened

- `Runtime/auron_events.jsonl` has failures, freezes, start-up times and a health line every 15 minutes, one JSON object per line. Keys are removed. Use `telemetry.log_failure("area", error)` to add to it. Never log what the user said, file contents or tool arguments.
- `Runtime/auron_crash.log` has crashes of Python and of the libraries underneath.
- Asking "how is AURON performing?" runs the `auron_performance` tool, which reads the same timings. It also says how long AURON pauses before the first word, and how much of that is hearing (your last word until the text arrives), thinking (until the answer begins) and voice (until the first sound).

A freeze is logged with the line that caused it. The usual cause is slow work on the assistant's event loop. Put it in `asyncio.to_thread`.

## Adding things

**A tool, the short way:** one file in `plugins/`. See [plugins/README](../Application/plugins/README.md).

**A built-in tool:** one file in `actions/` with a `TOOL` description, added to one list. [Adding a tool](ADDING-TOOLS.md) has an example and the rules.

**An AI provider:** a class in `core/providers/` based on `Provider` from `base.py`, added to `_ALL` in `manager.py`.

**A background job:** start it in `JarvisLive.run` with `keep_running("What it does", job, tell)`.

## What is still too big

- `core/task_agent.py`, `dashboard/server.py` and `core/assistant/tool_declarations.py` are about 1,000 lines each. The first two would gain from a split. The third is a list.
- `core/main.py` is about 1,200 lines. Most of it recognises short commands and starts the app.
