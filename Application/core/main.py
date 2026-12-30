import asyncio
import re
import threading
import json
import sys
import traceback
import concurrent.futures
from datetime import datetime
import time
from pathlib import Path

# ── Make the project root importable (main.py now lives in core/) ──────────
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
# macOS: fill in os.startfile (and friends) so actions written for Windows work.
if sys.platform == "darwin":
    from core import mac_support as _mac_support
    _mac_support.install_shims()
# ─────────────────────────────────────────────────────────────────────────────

# google-genai 3.x talks to Gemini API "v1" by default, where the Live API
# (microphone transcription) does not exist: a fresh install then failed with
# "server rejected WebSocket connection: HTTP 404". AURON is built on v1beta.
import os as _genai_os
_genai_os.environ.setdefault("GOOGLE_GENAI_API_VERSION", "v1beta")

# ── Load .env for multi-provider support ──────────────────────────────────
from dotenv import find_dotenv, load_dotenv
_env_path = find_dotenv()
load_dotenv(_env_path)
# Keys are encrypted on disk: open them for this run, and encrypt any that an
# earlier version saved, or a person typed in, as plain text.
from core import secret_store as _secret_store
_secret_store.open_environment()
_secret_store.protect_saved_keys(Path(__file__).resolve().parent / "config", _env_path)
# Also merge existing api_keys.json values into os.environ
try:
    _api_config = Path(__file__).resolve().parent / "config" / "api_keys.json"
    if _api_config.exists():
        import os as _os
        from core.safe_store import read_json as _read_json
        _cfg_data = _read_json(_api_config)
        for _k, _v in _cfg_data.items():
            if isinstance(_v, str) and _v and not _os.environ.get(_k.upper()):
                _os.environ[_k.upper()] = _v
except Exception:
    pass

# ── Make console output crash-proof ──────────────────────────────────────────
# The app prints emoji (🎤 👂 🔊). On Windows the console/redirect encoding is
# often cp1252, which cannot encode those characters and raises
# UnicodeEncodeError — this previously killed the audio tasks when launched
# from the desktop shortcut. Force UTF-8 (and never crash on an odd character).
import io as _io
import os as _os


def _safe_stream(stream):
    if stream is None:                      # pythonw.exe has no console
        return open(_os.devnull, "w", encoding="utf-8", errors="replace")
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
        return stream
    except Exception:
        try:
            return _io.TextIOWrapper(stream.buffer, encoding="utf-8", errors="replace")
        except Exception:
            return stream


sys.stdout = _safe_stream(sys.stdout)
sys.stderr = _safe_stream(sys.stderr)
# ─────────────────────────────────────────────────────────────────────────────

from google.genai import types
from core.ui import JarvisUI
from core.memory.memory_manager import append_chat
from core.memory.memory_tool import memory_tool as new_memory_tool, session_search_tool

from actions.file_processor import file_processor
from actions.flight_finder     import flight_finder
from actions.open_app          import open_app
from actions.weather_report    import weather_action
from actions.send_message      import send_message
from actions.reminder          import reminder
from actions.computer_settings import computer_settings
from core import push_to_talk
from actions.youtube_video     import youtube_video
from actions.desktop           import desktop_control
from actions.browser_control   import browser_control
from actions.file_controller   import file_controller
from actions.web_search        import web_search as web_search_action
from actions.computer_control  import computer_control
from actions.game_updater      import game_updater
from actions.system_monitor    import SystemMonitor, get_system_status
from actions.folder_analyzer     import analyze_folder
from actions.project_review      import review_project
from actions.ppt_builder         import create_presentation
from actions.clipboard_manager   import clipboard, start_clipboard_watch
from actions.command_runner      import run_command
from actions.discord_control     import discord_send, start_discord_bot
from actions.telegram_control    import telegram_send, start_telegram_bot
from actions.scheduler           import scheduler, start_scheduler
from actions.slack_control       import slack_send, start_slack_bot
from actions.image_generator    import image_generator
from actions.content_writer     import content_writer
from actions.rss_collector     import rss_collector
from actions.web_scraper       import web_scraper
from actions.content_drafter   import content_drafter
from actions.expense_tracker   import expense_tracker
from actions.task_manager      import task_manager
from core.self_repair         import auto_heal
from core import telemetry
from core.supervisor import keep_running

# ── Self-improvement system ──────────────────────────────────────────────
from core.services.background_tasks import BackgroundTaskManager
from actions.proactive import ProactiveEngine

# ── Light AURON imports (used at module init) ────────────────────────
from actions.daily_briefing      import compile_daily_briefing
from actions.music_control       import music_control as _music_control
from actions.pc_health           import system_diagnostics as _system_diagnostics

# ── The assistant's own parts (see core/assistant/__init__.py) ───────────────
from core.assistant.background import Background
from core.assistant.chat import Chat
from core.assistant.context import API_CONFIG_PATH, BASE_DIR, _personalize, _user_name
from core.assistant.listening import Listening
from core.assistant.speech import Speech
from core.assistant.tool_declarations import (
    TOOL_DECLARATIONS, _GLOBE_TOOL, _HANDLER_TOOLS, _LEARNED_RULES_TOOL, _LIVE_INFO_TOOL,
    _NASA_WALLPAPER_TOOL, _WORKSPACE_SNAPSHOT_TOOL, _load_ingested_tools,
)

try:
    # HTTPS that also trusts certifi's roots, so a Windows certificate store that
    # is missing a root no longer breaks web tools.
    from core import tls as _tls
    _tls.install()
except Exception as _tls_error:
    print(f"[tls] not installed: {_tls_error}")

try:
    # Gemini-only text features fall back to the provider chain on quota/overload.
    from core import gemini_fallback as _gemini_fallback
    _gemini_fallback.install()
except Exception as _fallback_error:
    print(f"[Gemini fallback] not installed: {_fallback_error}")


# --- Plugin system ---


class JarvisLive(Speech, Listening, Chat, Background):
    """The running assistant: its parts, plus commands, tools and start-up."""

    def __init__(self, ui: JarvisUI):
        # Built-in tool descriptions mention the original owner by name; after
        # onboarding they should name whoever is using this copy of AURON.
        try:
            from core.user_profile import personalize_in_place
            personalize_in_place(TOOL_DECLARATIONS)
        except Exception:
            pass
        self.ui             = ui
        self.session        = None
        self._loop          = None
        self._is_speaking   = False
        self._gemini_tool_quota_until = 0.0
        self._speaking_lock = threading.Lock()
        self._tts_lock      = threading.Lock()
        self._tts_engine_lock = threading.Lock()
        self._configured_tts_player = None
        self._configured_tts_signature = None
        self._speech_generation = 0
        self._sapi_stop_event = threading.Event()
        self._active_chat_futures: set[concurrent.futures.Future] = set()
        self._active_chat_lock = threading.Lock()
        self._mic_stream    = None
        self._closing       = False   # set once by shutdown(); no new speech after it
        # Barge-in: AURON holds its voice while the user talks, and drops the
        # rest of the reply if they keep talking (a new request).
        self._barge_in_enabled = True
        self._barge_cut_s      = 1.1   # talk this long over AURON to cancel the reply
        # Talk this long over AURON before she pauses. Her own echo comes in short
        # bursts; pausing on every burst chopped her sentences up.
        self._barge_pause_s    = 0.35
        # Once the mic is shown to hear AURON herself, stop pausing for it this
        # long. Two minutes was too short: every new reply got chopped again.
        self._barge_echo_hold_s = 900.0
        try:
            from core.safe_store import read_json
            _voice_cfg = read_json(API_CONFIG_PATH)
            self._barge_in_enabled = bool(_voice_cfg.get("barge_in", True))
            self._barge_cut_s = float(_voice_cfg.get("barge_in_cut_seconds", 1.1))
            self._barge_pause_s = float(_voice_cfg.get("barge_in_pause_seconds", 0.35))
            self._barge_echo_hold_s = float(_voice_cfg.get("barge_in_echo_hold_seconds", 900))
        except Exception:
            pass
        self._barge_paused     = False
        self._stt_language_hint = False  # Gemini Developer API rejects language_codes; the transcript filter does the work
        try:
            from core import tts as _tts_levels
            _tts_levels.set_level_hook(self.ui.set_output_level)  # orb follows AURON's voice
        except Exception as _level_error:
            print(f"[Orb] voice level hook not set: {_level_error}")
        self.ui.on_text_command  = self._on_text_command
        try:
            # Knowledge Galaxy: its input bar and mic button go through AURON's own voice pipeline.
            from actions import knowledge_galaxy as _galaxy

            def _galaxy_listen():
                if self.ui.muted:
                    self.ui.muted = False
            _galaxy.HOST.update(submit=self._on_text_command, speak=self.speak, listen=_galaxy_listen)
            _galaxy.prewarm()  # index notes in the background so the galaxy opens instantly
        except Exception as galaxy_error:
            print(f"[Galaxy] host hooks skipped: {galaxy_error}")
        self.ui.on_remote_clicked = self._make_remote_key
        self.ui.on_forget_phones = self._forget_phones
        self.ui.on_screen_captured = self._on_screen_captured
        self.ui.on_interrupt       = self.interrupt
        self.ui.on_live_screen     = self._on_live_screen_captured
        try:
            start_clipboard_watch()   # background clipboard-history recorder
        except Exception as _e:
            print(f"[Clipboard] watcher not started: {_e}")
        try:
            start_discord_bot(self._on_text_command)  # optional inbound Discord control
        except Exception as _e:
            print(f"[Discord] bot not started: {_e}")
        try:
            start_telegram_bot(self._on_text_command)  # optional inbound Telegram control
        except Exception as _e:
            print(f"[Telegram] bot not started: {_e}")
        try:
            start_scheduler(self._on_text_command)  # scheduled automations runner
        except Exception as _e:
            print(f"[Scheduler] not started: {_e}")
        try:
            start_slack_bot(self._on_text_command)  # optional inbound Slack control
        except Exception as _e:
            print(f"[Slack] bot not started: {_e}")
        self._stop_requested = False          # signal for _play_audio to abort
        self._dashboard     = None
        self._routine_ready = False
        self._sys_monitor   = SystemMonitor()  # persistent cooldown state
        self._bg_tasks      = BackgroundTaskManager(jarvis=self, ui=self.ui)
        self._proactive     = ProactiveEngine()  # proactive check-in engine
        self._last_user_speech = time.monotonic()  # for proactive silence gate

        # ── New AURON services (lazy — initialised on first use) ──
        self._smart_home       = None
        self._workspace_store  = None
        self._meeting_assistant = None

        # ── Hand gesture control ──────────────────────────────────────────
        self._gesture_service = None
        self.ui.on_hand_gesture = self._on_toggle_gesture
        # 3D Studio's gesture mode needs the webcam: free it from media gestures first.
        try:
            from core.studio_window import StudioWindow as _StudioWindow
            _StudioWindow.before_gesture_start = self._stop_media_gestures
        except Exception as e:
            print(f"[Studio] gesture hook unavailable: {e}")

        # Load and warm the local neural voice in the background at startup.
        # This keeps model loading out of the time between a reply appearing
        # in the terminal and the first spoken audio.
        threading.Thread(
            target=self._prewarm_configured_tts,
            daemon=True,
            name="AURON-TTS-Warmup",
        ).start()
        threading.Thread(
            target=self._prewarm_local_model,
            daemon=True,
            name="AURON-Ollama-Warmup",
        ).start()

    def _make_remote_key(self):
        """Called from Qt main thread when user presses Remote Control.

        Returns (url, key, auto_login_url, manual_url, status, trust_url,
        certificate fingerprint) or None.
        """
        if self._dashboard is None:
            reason = getattr(self, "_dashboard_error", "") or (
                'Run: pip install fastapi "uvicorn[standard]" cryptography')
            self.ui.write_log(f"SYS: Phone remote unavailable. {reason}")
            return None
        key = self._dashboard.new_key()      # also opens the port, the first time
        if self._dashboard.error:
            self.ui.write_log(f"SYS: Phone remote unavailable. {self._dashboard.error}")
            return None
        if not getattr(self, "_firewall_checked", False):
            # Windows blocks phones on "Public" Wi-Fi until AURON's port is allowed.
            self._firewall_checked = True
            from dashboard.server import ensure_firewall_rule_async

            def _report(result: str) -> None:
                if result == "added":
                    self.ui.write_log("SYS: Windows Firewall now lets your phone reach AURON.")
                elif result == "declined":
                    self._firewall_checked = False
                    self.ui.write_log(
                        "SYS: Windows Firewall may block your phone. Open Remote Control "
                        "again and click Yes on the Windows prompt.")
                elif result.startswith("error"):
                    print(f"[Dashboard] firewall check: {result}")
            ensure_firewall_rule_async(_report)
        url    = self._dashboard.get_url()
        auto   = self._dashboard.get_auto_login_url(key)
        manual = self._dashboard.get_manual_url()
        return (url, key, auto, manual, self._dashboard.status_text(),
                self._dashboard.get_trust_url(), self._dashboard.get_fingerprint())

    def _forget_phones(self) -> int:
        """Settings → Remote: unpair every phone. Returns how many there were."""
        if self._dashboard is None:
            return 0
        count = self._dashboard.paired_count
        self._dashboard.forget_devices()
        return count


    def _on_text_command(self, text: str):
        """Text input from the UI chat box — dispatches to asyncio loop in runner thread."""
        if not text or not text.strip():
            return
        text = text.strip()
        print(f"[AURON] User: {text}")
        self.ui.write_log(f"You: {text}")
        append_chat(_user_name(), text)
        try:
            from core.memory.session_search import index_message
            index_message(datetime.now().isoformat(), "user", text)
        except Exception:
            pass

        # Schedule _process_text_chat on the asyncio event loop running in the runner thread
        loop = getattr(self, "_loop", None)
        with self._speaking_lock:
            self._stop_requested = False
        self._sapi_stop_event.clear()
        if loop and self._loop:
            future = asyncio.run_coroutine_threadsafe(
                self._process_text_chat(text),
                self._loop
            )
            with self._active_chat_lock:
                self._active_chat_futures.add(future)
            future.add_done_callback(self._discard_chat_future)
        else:
            # Fallback: schedule via Qt's event loop
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(0, lambda: asyncio.create_task(self._process_text_chat(text)))

    # Small thread-safe surface used by background tasks and routines.
    def write_log(self, text: str) -> None:
        self.ui.write_log(text)

    def show_content(self, title: str, text: str) -> None:
        self.ui.show_content(title, text)

    def request_say(self, text: str) -> None:
        text = str(text or "")
        if text.startswith("[BACKGROUND TASK FAILED]"):
            try:
                from core.companion import get_companion
                get_companion().observe_background_failure(text[25:145], "")
            except Exception as exc:
                print(f"[Companion] background failure skipped: {exc}")
        if text.startswith(("[BACKGROUND TASK FINISHED]", "[BACKGROUND TASK FAILED]")):
            loop = self._loop
            if loop and not loop.is_closed():
                asyncio.run_coroutine_threadsafe(self._announce_background_task(text), loop)
            else:
                self.speak("A background task finished. Check the activity panel for details.")
            return
        self._on_text_command(text)


    def _discard_chat_future(self, future) -> None:
        with self._active_chat_lock:
            self._active_chat_futures.discard(future)

    def _on_screen_captured(self, image_bytes: bytes, mime_type: str):
        """Screen capture — analyzes via vision provider."""
        try:
            import base64
            b64 = base64.b64encode(image_bytes).decode("ascii")
            from core import vision
            answer = vision.describe(
                "Describe what you see in this screen capture briefly.",
                b64,
                mime_type,
            )
            self.ui.write_log(f"SYS: Vision answered by {vision.last_provider}.")
            if answer:
                self.speak(answer)
                self.ui.write_log(f"AURON: {answer}")
                append_chat("AURON", answer)
            self.ui.write_log(f"SYS: Screen captured ({len(image_bytes):,} bytes)")
        except Exception as e:
            print(f"[AURON] Screen capture error: {e}")
            self.ui.write_log(f"ERR: Screen vision failed: {e}")


    def _log_seen(self, angle: str, question: str, answer: str) -> None:
        """Persist what AURON saw (screen/camera) to memory so it can refer back.

        JARVIS remembers observations: errors on screen, who is at the camera,
        an unfinished task. Stored in the 'memory' file as a dated observation.
        """
        try:
            from core.memory.memory_engine import create_memory_store
            store = create_memory_store(target="memory")
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime())
            src = "camera" if angle == "camera" else "screen"
            line = f"[{ts}] Saw via {src}: Q='{question}' → {answer}"
            store.add("memory", line)
        except Exception as e:
            print(f"[JARVIS] ⚠️  _log_seen failed: {e}")


    async def _run_iris_protocol(self, apply: bool = False) -> str:
        """Health check and self-repair. Applying fixes waits for on-screen confirmation."""
        from core import confirm, iris_protocol

        names = [d["name"] for d in TOOL_DECLARATIONS]
        progress = lambda msg: self.ui.write_log(f"SYS: {msg}")
        if apply:
            if confirm.pending_title():
                return "A confirmation is already waiting on screen. Answer that one first."

            def _apply_job() -> str:
                summary = iris_protocol.iris_protocol({"apply": True}, names, progress)
                self._announce(summary)
                return "Iris protocol finished."

            return confirm.request(
                key="iris_protocol_apply", title="Apply Iris protocol fixes",
                detail=("AURON will check every feature, patch failing parts of its own code "
                        "(backups kept, rolled back if the re-check fails) and log every change. "
                        "Nothing is committed."),
                run=_apply_job,
            )
        self.ui.write_log("SYS: Iris protocol started (dry run: fixes are proposed, not applied).")
        return await asyncio.to_thread(iris_protocol.iris_protocol, {}, names, progress)

    async def _run_feature_ingest(self, args: dict) -> str:
        """Scan a folder read-only, or add its features after on-screen confirmation."""
        from core import confirm, feature_ingest

        action = str(args.get("action") or "scan").lower()
        if action == "scan":
            path = (args.get("path") or "").strip().strip('"')
            source_note = ""
            if not path or not Path(path).is_dir():
                spoken_path = path
                path = feature_ingest.find_folder_path(path)
                if path and not spoken_path:
                    source_note = f"I used the folder path on your clipboard: {path}. "
            if not path:
                self._awaiting_folder = True
                return ("Which folder should I look at? Paste or type its full path, "
                        "for example C:\\Users\\you\\Downloads\\my-project.")
            self._awaiting_folder = False
            self.ui.write_log(f"SYS: Reading {path} (nothing in it will be run)...")
            result = await asyncio.to_thread(feature_ingest.scan, path)
            report = source_note + feature_ingest.describe_scan(result)
            if hasattr(self.ui, "show_content") and result.get("ok"):
                try:
                    self.ui.show_content("FOLDER FEATURES", report)
                except Exception:
                    pass
            return report

        if confirm.pending_title():
            return "A confirmation is already waiting on screen. Answer that one first."
        names = [n for n in str(args.get("names") or "").split(",") if n.strip()]

        def _add_job() -> str:
            result = feature_ingest.add(names or None, include_review=bool(names))
            from actions import ingested as _ingested
            _ingested.registry(refresh=True)
            loaded = _load_ingested_tools()
            message = feature_ingest.describe_add(result)
            if _ingested.errors:
                message += " Could not load: " + ", ".join(_ingested.errors) + "."
            self._announce(message)
            return f"{len(loaded)} tools loaded."

        return confirm.request(
            key="feature_ingest_add", title="Add features from the scanned folder",
            detail=("AURON will copy the selected features into actions/ingested and load them as tools. "
                    "Their code runs when you use them. No packages are installed."),
            run=_add_job,
        )

    async def _run_fast_intent(self, command: str) -> str | None:
        """Run short, unambiguous commands directly through AURON's tools."""
        from types import SimpleNamespace
        from core import fast_intents

        steps = fast_intents.match(command)
        if not steps:
            return None
        self.ui.write_log("SYS: Fast action: " + ", ".join(name for name, _ in steps))
        results = []
        for index, (name, args) in enumerate(steps):
            response = await self._execute_tool(
                SimpleNamespace(id=f"fast-{index}", name=name, args=dict(args))
            )
            payload = dict(getattr(response, "response", {}) or {})
            results.append(str(payload.get("result", "Done.")))
            if name == "open_app" and index + 1 < len(steps):
                await asyncio.sleep(1.2)  # let the window take focus before typing
        return " ".join(r for r in results if r).strip() or "Done."

    async def _dispatch_open_command(self, text: str) -> str | None:
        """Run reliable direct routes for common app and project open commands."""
        command = re.sub(
            r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:the\s+(?:auron|aaron|aron|arun)|(?:auron|aaron|aron|arun))\s*[,;:]?\s*",
            "", text, flags=re.IGNORECASE,
        )
        project_match = re.match(
            r"^(?:please\s+)?(?:open|launch|start)\s+"
            r"(?:(?:my|the)\s+)?project(?:\s+(?:named|called))?\s+(.+?)\s*[.!?]*$",
            command, flags=re.IGNORECASE,
        )
        if project_match:
            project = project_match.group(1).strip().strip('"\'')
            project = re.sub(
                r"\s+and\s+(?:review|analy[sz]e)(?:\s+all)?\s+(?:the\s+)?files\s*$",
                "", project, flags=re.IGNORECASE,
            ).strip()
            if not project:
                return "Please say the project folder name or its full path."
            loop = asyncio.get_running_loop()
            report = await loop.run_in_executor(
                None, lambda: review_project(
                    parameters={"project": project}, player=self.ui
                ),
            )
            if "Project:" in report and hasattr(self.ui, "show_content"):
                self.ui.show_content("PROJECT REVIEW", report)
            if "Gemini reviewed" in report:
                lines = report.splitlines()
                spoken = " ".join(lines[:2])
                if "Gemini review could not run:" in report:
                    spoken += " Gemini's detailed review did not complete; the folder and file inventory are available on screen."
                else:
                    spoken += " The detailed findings are on screen."
                return spoken
            return report

        # Instagram / YouTube: "read my YouTube comments", "read my Instagram DMs",
        # "upload this video to YouTube", "reply to comment 2 with thanks". Writes
        # still wait for the on-screen confirmation inside the tool.
        try:
            from core import social_intents
            social_command = social_intents.match(command)
            if social_command:
                tool, social_args = social_command
                self.ui.write_log(f"SYS: {tool.split('_')[0].title()}: {social_args['action']}")
                return await self._run_social_tool(tool, social_args)
        except Exception as social_error:
            print(f"[Social] fast command skipped: {social_error}")

        # Phone calls: "call Raju", "call Raju on WhatsApp". Placed directly through
        # Phone Link / WhatsApp; hands over to the task agent only if that gets stuck.
        try:
            from core import call_intents
            call_command = call_intents.match(command)
            if call_command:
                from core import task_agent as _ta

                def _call_task_finished(result, _self=self):
                    _self.ui.write_log(f"AURON: {result.message}")
                    append_chat("AURON", result.message)
                    _self.speak(result.message)

                def _start_call_task(task_text):
                    return _ta.start(task_text, log=self.ui.write_log, finished=_call_task_finished)

                self.ui.write_log(f"SYS: Call: {call_command['who']} ({call_command['app']})")
                loop = asyncio.get_running_loop()
                return await loop.run_in_executor(
                    None, lambda: call_intents.handle(call_command, log=self.ui.write_log,
                                                      start_task=_start_call_task))
        except Exception as call_error:
            print(f"[Call] fast command skipped: {call_error}")

        # Task agent: "do this task: 1. open Arduino IDE ... 2. ..." (or a pasted numbered
        # list of steps) runs in the background, one look-and-act step at a time.
        try:
            from core import task_agent
            if task_agent.is_stop_command(command):
                return "Stopping the task." if task_agent.stop_current() else "No task is running."
            task_text = task_agent.match_task(text)
            if task_text:
                def _task_finished(result, _self=self):
                    _self.ui.write_log(f"AURON: {result.message}")
                    append_chat("AURON", result.message)
                    _self.speak(result.message)
                return task_agent.start(task_text, log=self.ui.write_log, finished=_task_finished)
        except Exception as task_error:
            print(f"[TaskAgent] skipped: {task_error}")

        # Browser tasks: "open Chrome and search for Reddit" shows the results, then opens
        # reddit.com. Must run before the "open chrome/youtube" shortcut at the end of this
        # method, which would otherwise just open Chrome and drop the search.
        try:
            from core import web_tasks
            web_commands = web_tasks.match_all(command)
            if web_commands:
                loop = asyncio.get_running_loop()
                replies = []
                for web_command in web_commands:
                    self.ui.write_log(f"SYS: Browser task: {web_command['action']} "
                                      f"{web_command.get('query') or web_command.get('site', '')}")
                    replies.append(await loop.run_in_executor(None, web_tasks.handle, web_command))
                return " ".join(replies)
        except Exception as web_error:
            print(f"[WebTasks] fast command skipped: {web_error}")

        # Mouse control: "move the mouse to the center", "right click", "scroll down",
        # "drag to the top right", "mouse control on/off". Refused while the switch is off.
        try:
            from core import mouse_intents
            mouse_command = mouse_intents.match(command)
            if mouse_command:
                self.ui.write_log(f"SYS: Mouse: {mouse_command['action']}")
                loop = asyncio.get_running_loop()
                return await loop.run_in_executor(None, mouse_intents.handle, mouse_command)
        except Exception as mouse_error:
            print(f"[Mouse] fast command skipped: {mouse_error}")

        # Quick notes: "remember this ...", "what did I ask you to remember?", "what's my note
        # about X?", "forget my note about X". Saved with a timestamp in AURON's data folder and
        # listed in Settings > Notes. While the Knowledge Galaxy is open (or its mic is focused),
        # "remember that ..." stays a galaxy capture.
        try:
            from core import galaxy_intents, quick_notes
            from core.galaxy_window import GalaxyWindow
            galaxy_busy = GalaxyWindow.is_open() or galaxy_intents.has_focus()
            notes_command = quick_notes.match(command, pending=quick_notes.take_pending())
            if notes_command and galaxy_busy and notes_command["action"] == "save" \
                    and re.match(r"^\W*(?:\w+\W+)?remember\s+that\b", command, re.IGNORECASE):
                notes_command = None
            if notes_command:
                self.ui.write_log(f"SYS: Notes: {notes_command['action']}")
                loop = asyncio.get_running_loop()
                reply = await loop.run_in_executor(None, quick_notes.handle, notes_command)
                try:
                    self.ui.notes_changed()
                except Exception:
                    pass
                return reply
        except Exception as notes_error:
            print(f"[Notes] fast command skipped: {notes_error}")

        # Knowledge Galaxy: "open knowledge galaxy", "ask my notes ...", "butler mode on" always;
        # "remember that ..." while it is open; the next sentence after its mic button.
        try:
            from types import SimpleNamespace
            from core import galaxy_intents
            from core.galaxy_window import GalaxyWindow
            galaxy_command = galaxy_intents.match(
                command, galaxy_open=GalaxyWindow.is_open(), focused=galaxy_intents.take_focus()
            )
            if galaxy_command:
                self.ui.write_log(f"SYS: Knowledge Galaxy: {galaxy_command['action']}")
                result = await self._execute_tool(
                    SimpleNamespace(id="galaxy", name="knowledge_galaxy", args=galaxy_command)
                )
                return str(dict(getattr(result, "response", {}) or {}).get("result", "Done."))
        except Exception as galaxy_error:
            print(f"[Galaxy] fast command skipped: {galaxy_error}")

        # 3D Studio: "open 3D studio" always; simple design commands while it is open.
        try:
            from core import studio_intents
            studio_command = None
            if studio_intents.is_open_command(command):
                studio_command = {"action": "open"}
            elif studio_intents.gesture_command(command):
                # "gesture mode on" opens the studio if needed and starts hand control.
                studio_command = studio_intents.gesture_command(command)
            else:
                from core.studio_window import StudioWindow
                if StudioWindow.is_open():
                    studio_command = studio_intents.match(command)
            if studio_command:
                self.ui.write_log(f"SYS: 3D Studio: {studio_command['action']}")
                result = await self._execute_tool(
                    SimpleNamespace(id="studio", name="design_3d", args=studio_command)
                )
                return str(dict(getattr(result, "response", {}) or {}).get("result", "Done."))
        except Exception as studio_error:
            print(f"[Studio] fast command skipped: {studio_error}")

        # Live webcam vision: "what are you seeing through my camera", "look at me",
        # "what am I wearing", "and now?" (fresh frame), "keep watching" / "stop watching".
        try:
            from actions import camera_vision
            if camera_vision.match(command):
                self.ui.write_log("SYS: Looking through the webcam...")
                loop = asyncio.get_running_loop()
                answer = await loop.run_in_executor(
                    None, lambda: camera_vision.handle(command, speak=self.speak)
                )
                if answer:
                    try:
                        from core import vision
                        if vision.last_provider:
                            self.ui.set_ai_provider(vision.last_provider)
                    except Exception:
                        pass
                    try:
                        self._log_seen("camera", command, answer)
                    except Exception:
                        pass
                    return answer
        except Exception as camera_error:
            print(f"[CameraVision] fast command skipped: {camera_error}")

        # After "I'm giving you a folder", the next message may be just the path.
        if getattr(self, "_awaiting_folder", False):
            from core.feature_ingest import find_folder_path
            folder = find_folder_path(command)
            if folder:
                return await self._run_feature_ingest({"action": "scan", "path": folder})

        fast_result = await self._run_fast_intent(command)
        if fast_result is not None:
            return fast_result

        if not re.match(r"^(?:please\s+)?(?:open|launch|start|visit|go\s+to)\b",
                        command, flags=re.IGNORECASE):
            return None

        targets = [m.group(1).strip() for m in re.finditer(
            r"\b(google\s+chrome|chrome|youtube(?:\.com)?)\b",
            command, flags=re.IGNORECASE,
        )]
        if not targets:
            return None

        results = []
        loop = asyncio.get_running_loop()
        for target in targets:
            result = await loop.run_in_executor(
                None,
                lambda app=target: open_app(
                    parameters={"app_name": app}, response=None, player=self.ui
                ),
            )
            results.append(result)
        return " ".join(results)


    def interrupt(self):
        """STOP: cancel the current answer and its speech at once, leaving AURON open."""
        with self._speaking_lock:
            self._stop_requested = True
            self._sapi_stop_event.set()
        self._silence()
        with self._active_chat_lock:
            futures = tuple(self._active_chat_futures)
            self._active_chat_futures.clear()
        for future in futures:
            future.cancel()
        self.set_speaking(False)
        self.ui.set_output_level(0.0)
        self.ui.set_state("LISTENING")
        self.ui.write_log("SYS: Response and speech stopped. AURON remains active.")

    def shutdown(self) -> None:
        """Called once when the window closes: no voice may outlive AURON."""
        if self._closing:
            return
        self._closing = True
        with self._speaking_lock:
            self._stop_requested = True
        try:
            self._silence()
            from core import tts as _tts
            _tts.shutdown(timeout=1.5)
        except Exception as e:
            print(f"[Shutdown] audio stop failed: {e}")
        mic = self._mic_stream
        if mic is not None:
            try:
                mic.stop()
            except Exception:
                pass
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass

    def _quit_after_goodbye(self) -> None:
        """Close AURON the way its window does, once the goodbye has been said."""
        from PyQt6.QtCore import QMetaObject, Qt
        started = time.monotonic()
        spoke = False
        while time.monotonic() - started < 12:
            time.sleep(0.2)
            spoke = spoke or self._is_speaking
            if (spoke and not self._is_speaking) or (not spoke and time.monotonic() - started > 4):
                break
        QMetaObject.invokeMethod(self.ui._app, "quit", Qt.ConnectionType.QueuedConnection)
        time.sleep(12)                # main() ends the process long before this
        from core import lifecycle
        lifecycle.stop_helpers()
        _os._exit(0)

    def _on_live_screen_captured(self, image_bytes: bytes, mime_type: str):
        """Handle a live screen capture — uses vision provider."""
        try:
            import base64
            b64 = base64.b64encode(image_bytes).decode("ascii")
            from core import vision
            answer = vision.describe(
                "Describe what you see in this screen capture briefly.",
                b64,
                mime_type,
            )
            self.ui.write_log(f"SYS: Vision answered by {vision.last_provider}.")
            if answer:
                self.speak(answer)
                self.ui.write_log(f"AURON: {answer}")
                append_chat("AURON", answer)
            self.ui.write_log(f"SYS: Screen captured ({len(image_bytes):,} bytes)")
        except Exception as e:
            print(f"[AURON] Live screen error: {e}")
            self.ui.write_log(f"ERR: Live screen vision failed: {e}")


    def _stop_media_gestures(self):
        """Release the webcam held by media hand gestures (used by 3D Studio)."""
        if self._gesture_service and self._gesture_service.is_running:
            self._gesture_service.stop()
            self._gesture_service = None
            self.ui.write_log("SYS: Media hand gestures paused for 3D Studio gesture mode")

    def _on_toggle_gesture(self):
        """Toggle hand gesture recognition on/off."""
        if self._gesture_service and self._gesture_service.is_running:
            self._gesture_service.stop()
            self._gesture_service = None
            self.ui.write_log("SYS: Hand gesture service stopped")
        else:
            def on_gesture(description: str):
                self.ui.write_log(f"GESTURE: {description}")

            # Imported on first use: mediapipe is missing on some Python versions,
            # and that must not stop AURON from starting.
            from actions.hand_gesture_control import HandGestureService
            self._gesture_service = HandGestureService(
                on_gesture=on_gesture,
                camera_id=0,
            )
            self._gesture_service.start()
            self.ui.write_log("SYS: Hand gesture service started — show palm to play/pause")


    def _request_user_confirmation(self, key: str, title: str, detail: str, run) -> str:
        """Park a sensitive tool operation behind the HUD's human-only gate."""
        from core import confirm as _confirm
        waiting = _confirm.pending_title()
        if waiting:
            return (f"A confirmation for '{waiting}' is already waiting on screen. "
                    "Nothing else was done; ask the user to answer that dialog first.")
        return _confirm.request(key=key, title=title, detail=detail, run=run)

    async def _run_social_tool(self, name: str, args: dict) -> str:
        """Instagram / YouTube. Reads run at once; posting, uploading and replying
        are parked behind the on-screen confirmation (core/confirm.py)."""
        from actions import social_instagram, social_youtube
        from core import social_intents

        mod = social_youtube if name == "youtube_account" else social_instagram
        label = "YouTube" if mod is social_youtube else "Instagram"
        args = dict(args or {})
        action = str(args.get("action") or "").lower()
        loop = asyncio.get_running_loop()

        if not mod.is_write(args):
            social_intents.note_platform(name, action)
            if action == "connect":
                self.ui.write_log("SYS: Opening the browser to sign in to YouTube...")
            fn = social_youtube.youtube_account if mod is social_youtube else social_instagram.instagram_account
            result = await loop.run_in_executor(None, lambda: fn(parameters=args, player=self.ui))
            if "\n" in result and hasattr(self.ui, "show_content"):
                try:
                    self.ui.show_content(label.upper(), result)
                except Exception:
                    pass
            return result

        # "upload this video" / "post this photo": a path or link on the clipboard wins
        # over guessing the newest file.
        if action in ("upload", "post") and not (args.get("path") or args.get("url")):
            try:
                import pyperclip
                clip = (pyperclip.paste() or "").strip().strip('"')
                if clip and "\n" not in clip and (clip.lower().startswith("https://") or Path(clip).is_file()):
                    args["path"] = clip
            except Exception:
                pass

        try:
            title, detail = await loop.run_in_executor(None, lambda: mod.describe_write(args))
        except (ValueError, FileNotFoundError, mod.NotConnected) as e:
            return str(e)
        except Exception as e:
            return f"{label} {action} failed: {e}"

        progress = lambda msg: self.ui.write_log(f"SYS: {msg}")

        def _job(a=dict(args)) -> str:
            message = mod.run_write(a, progress=progress)
            self._announce(message)
            return message

        return self._request_user_confirmation(f"{name}_{action}", title, detail[:4000], run=_job)

    @telemetry.timed_tool
    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        from core.tool_arguments import fit_call
        try:
            args = fit_call(TOOL_DECLARATIONS, name, dict(fc.args or {}))
        except ValueError as e:
            print(f"[JARVIS] 🔧 {name} refused: {e}")
            return types.FunctionResponse(id=fc.id, name=name, response={"result": str(e)})

        # Names only: the values can be messages, file contents or an API key.
        print(f"[JARVIS] 🔧 {name}  ({', '.join(args)})")
        self.ui.set_state("THINKING")

        if name == "save_memory":
            # Legacy compatibility — delegate to new memory tool
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and value:
                target = "user" if category in ("identity", "preferences", "relationships") else "memory"
                new_memory_tool(action="add", target=target, content=f"{key}: {value}")
                print(f"[Memory] 💾 save_memory → {target}/{key} = {value}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True}
            )

        if name == "memory":
            result_json = new_memory_tool(**args)
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response=json.loads(result_json)
            )

        if name == "session_search":
            result_json = session_search_tool(
                query=args.get("query", ""),
                limit=args.get("limit", 10),
            )
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response=json.loads(result_json)
            )

        if name == "neural_memory":
            from core.neural_memory import get_memory
            from core.neural_memory.tool import run as run_neural_memory

            def _open_memory_window():
                from core.neural_memory.window import MemoryWindow
                MemoryWindow.open()

            response = await asyncio.to_thread(
                run_neural_memory, get_memory(), dict(args), _open_memory_window)
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(id=fc.id, name=name, response=response)

        loop   = asyncio.get_event_loop()
        result = "Done."

        try:
            if name == "open_app":
                r = await loop.run_in_executor(None, lambda: open_app(parameters=args, response=None, player=self.ui))
                result = r or f"Opened {args.get('app_name')}."

            elif name == "weather_report":
                r = await loop.run_in_executor(None, lambda: weather_action(parameters=args, player=self.ui))
                result = r or "Weather delivered."
                if result.startswith("Showing the weather"):
                    # The tool opens a forecast page; no figures come back. Saying so
                    # keeps smaller models from inventing a temperature.
                    result += (" The forecast is open on screen. No temperature or "
                               "conditions were returned, so do not state any.")

            elif name == "browser_control":
                r = await loop.run_in_executor(None, lambda: browser_control(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "file_controller":
                action = (args.get("action") or "").strip().lower()
                if action == "delete":
                    target = str(args.get("name") or args.get("path") or "the selected item")
                    result = self._request_user_confirmation(
                        "Move this item to the Trash?" if sys.platform == "darwin"
                        else "Move this item to the Recycle Bin?",
                        "Delete file or folder",
                        target,
                        run=lambda a=dict(args): file_controller(parameters=a, player=self.ui),
                    )
                elif action == "organize_desktop":
                    result = self._request_user_confirmation(
                        "Organize the desktop files?",
                        "This will move desktop files into type-based folders. Existing folders and shortcuts stay in place.",
                        "You can undo the file moves from AURON's Undo panel.",
                        run=lambda a=dict(args): file_controller(parameters=a, player=self.ui),
                    )
                else:
                    r = await loop.run_in_executor(None, lambda: file_controller(parameters=args, player=self.ui))
                    result = r or "Done."

            elif name == "project_review":
                r = await loop.run_in_executor(
                    None,
                    lambda: review_project(parameters=args, player=self.ui),
                )
                result = r or "Project review completed."
                if r and "Project:" in r and hasattr(self.ui, "show_content"):
                    self.ui.show_content("PROJECT REVIEW", r)

            elif name == "code_project":
                from actions.code_project import code_project as _code_project
                result = await loop.run_in_executor(
                    None,
                    lambda: _code_project(parameters=args, player=self.ui, speak=self.speak),
                )

            elif name == "build_project":
                from actions.dev_agent import dev_agent as _dev_agent
                detail = str(args.get("description") or args.get("task") or "Build project")[:4000]
                result = self._request_user_confirmation(
                    "Build and run this project?", "Build project", detail,
                    run=lambda a=dict(args): _dev_agent(
                        parameters=a, player=self.ui, speak=self.speak
                    ) or "Done.",
                )

            elif name == "send_message":
                detail = (
                    f"Platform: {args.get('platform', 'WhatsApp')}\n"
                    f"Recipient: {args.get('receiver', '')}\n\n"
                    f"Message:\n{args.get('message_text', '')}"
                )
                result = self._request_user_confirmation(
                    "Send this message?", "Send message", detail,
                    run=lambda a=dict(args): send_message(
                        parameters=a, response=None, player=self.ui, session_memory=None
                    ),
                )

            elif name == "reminder":
                r = await loop.run_in_executor(None, lambda: reminder(parameters=args, response=None, player=self.ui))
                result = r or "Reminder set."

            elif name == "youtube_video":
                r = await loop.run_in_executor(None, lambda: youtube_video(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name in ("youtube_account", "instagram_account"):
                result = await self._run_social_tool(name, args)

            elif name == "generate_images":
                r = await loop.run_in_executor(None, lambda: image_generator(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "write_content":
                r = await loop.run_in_executor(None, lambda: content_writer(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "collect_rss":
                r = await loop.run_in_executor(None, lambda: rss_collector(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "scrape_web":
                r = await loop.run_in_executor(None, lambda: web_scraper(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "draft_content":
                r = await loop.run_in_executor(None, lambda: content_drafter(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "read_gmail":
                from core.composio_integration import read_recent_gmail
                r = await loop.run_in_executor(
                    None, lambda: read_recent_gmail(args.get("count", 5))
                )
                result = r or "Done."

            elif name == "track_expenses":
                r = await loop.run_in_executor(None, lambda: expense_tracker(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "task_manager":
                r = await loop.run_in_executor(None, lambda: task_manager(parameters=args, response=None, player=self.ui, speak=self.speak))
                result = r or "Done."

            elif name == "auto_heal":
                action = args.get("action", "heal")
                r = await loop.run_in_executor(
                    None,
                    lambda: auto_heal(parameters=args, player=self.ui, speak=self.speak)
                )
                result = r or f"Self-repair {action} finished."

            elif name == "screen_process":
                # JARVIS-style vision: capture screen/camera, analyze through the
                # MAIN brain, SPEAK the answer and remember what was seen.
                q_text = (args.get("text") or args.get("user_text") or
                          "What do you see? Describe it briefly.").strip()
                ang = (args.get("angle") or "screen").lower().strip()
                try:
                    from actions.screen_processor import vision_text
                    captured = vision_text(angle=ang, question=q_text, speak=self.speak)
                    # Remember what AURON saw (JARVIS memory).
                    try:
                        self._log_seen(ang, q_text, captured)
                    except Exception:
                        pass
                    result = captured or "I looked but couldn't interpret what I saw."
                except Exception as e:
                    result = f"Vision error: {e}"
                    self.ui.write_log(f"ERR: Screen vision failed: {e}")

            elif name == "slack_send":
                result = self._request_user_confirmation(
                    "Send this Slack message?", "Send message",
                    str(args.get("message", ""))[:4000],
                    run=lambda a=dict(args): slack_send(parameters=a, response=None, player=self.ui),
                )

            elif name == "scheduler":
                r = await loop.run_in_executor(None, lambda: scheduler(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name == "telegram_send":
                result = self._request_user_confirmation(
                    "Send this Telegram message?", "Send message",
                    str(args.get("message") or args.get("text") or "")[:4000],
                    run=lambda a=dict(args): telegram_send(parameters=a, response=None, player=self.ui),
                )

            elif name == "discord_send":
                result = self._request_user_confirmation(
                    "Send this Discord message?", "Send message",
                    str(args.get("message", ""))[:4000],
                    run=lambda a=dict(args): discord_send(parameters=a, response=None, player=self.ui),
                )

            elif name == "run_command":
                result = run_command(parameters=args)      # asks on screen before it runs

            elif name == "clipboard":
                r = await loop.run_in_executor(None, lambda: clipboard(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name == "create_presentation":
                r = await loop.run_in_executor(None, lambda: create_presentation(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name == "analyze_folder":
                r = await loop.run_in_executor(None, lambda: analyze_folder(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name == "read_emails":
                from core.composio_integration import read_recent_gmail
                r = await loop.run_in_executor(
                    None, lambda: read_recent_gmail(args.get("count", 5))
                )
                result = r or "Done."

            elif name == "computer_settings":
                r = await loop.run_in_executor(None, lambda: computer_settings(parameters=args, response=None, player=self.ui))
                result = r or "Done."

            elif name == "desktop_control":
                action = (args.get("action") or "").strip().lower()
                # Free-form tasks ask for confirmation inside desktop_control,
                # once the exact steps are known.
                if action in {"organize", "clean"}:
                    title = {
                        "organize": "Organize desktop files?",
                        "clean": "Move desktop files into an archive?",
                    }[action]
                    approved_args = dict(args)
                    if action == "organize":
                        from actions.desktop import (
                            describe_desktop_plan, plan_desktop_organization,
                        )
                        plan = plan_desktop_organization(args.get("mode", "by_type"))
                        if not plan:
                            result = "There are no desktop files to organize."
                            plan = None
                        else:
                            detail = describe_desktop_plan(plan)
                            approved_args["_approval_plan"] = plan
                    else:
                        from actions.desktop import plan_desktop_clean
                        archive_dir, files = plan_desktop_clean()
                        if not files:
                            result = f"There are no files to archive from {archive_dir.parent}."
                            files = None
                        else:
                            detail = (
                                f"{len(files)} files into 1 folder:\n{archive_dir.name}\n\n"
                                + "\n".join(source.name for source, _folder in files[:12])
                            )
                            if len(files) > 12:
                                detail += f"\n…and {len(files) - 12} more files."
                            approved_args["_approval_clean_plan"] = (archive_dir, files)
                    if (action == "organize" and plan) or (action == "clean" and files):
                        result = self._request_user_confirmation(
                            title, "Desktop action", detail,
                            run=lambda a=approved_args: desktop_control(parameters=a, player=self.ui),
                        )
                else:
                    r = await loop.run_in_executor(None, lambda: desktop_control(parameters=args, player=self.ui))
                    result = r or "Done."

            elif name == "web_search":
                r = await loop.run_in_executor(None, lambda: web_search_action(parameters=args, player=self.ui))
                result = r or "Done."
                # Mirror substantial results to the on-screen content panel
                if r and len(r) > 120:
                    mode  = args.get("mode", "search").upper()
                    query = args.get("query") or ", ".join(args.get("items", []))
                    label = f"{mode} — {query[:38]}" if query else mode
                    self.ui.show_content(label, r)
            elif name == "file_processor":
                if not args.get("file_path") and self.ui.current_file:
                    args["file_path"] = self.ui.current_file
                r = await loop.run_in_executor(
                    None,
                    lambda: file_processor(parameters=args, player=self.ui, speak=self.speak)
                )
                result = r or "Done."

            elif name == "computer_control":
                r = await loop.run_in_executor(None, lambda: computer_control(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "game_updater":
                def _update_games(a=dict(args)):
                    return game_updater(parameters=a, player=self.ui, speak=self.speak) or "Done."
                if str(args.get("shutdown_when_done", "")).strip().lower() == "true":
                    result = self._request_user_confirmation(
                        "Shut down this computer after the update?", "Update games, then shut down",
                        f"Game: {args.get('game_name') or 'all games'}\n"
                        "The computer turns off when the download ends. Unsaved work will be lost.",
                        run=_update_games,
                    )
                else:
                    result = await loop.run_in_executor(None, _update_games)

            elif name == "flight_finder":
                r = await loop.run_in_executor(None, lambda: flight_finder(parameters=args, player=self.ui))
                result = r or "Done."

            elif name == "system_status":
                r = await loop.run_in_executor(None, get_system_status)
                result = str(r)

            elif name == "shutdown_assistant":
                def _shutdown_after_approval():
                    self.ui.write_log("SYS: Shutdown requested.")
                    self.speak("Goodbye, Yuvan.")
                    threading.Thread(target=self._quit_after_goodbye, daemon=True).start()
                    return "AURON is shutting down."
                result = self._request_user_confirmation(
                    "Shut down AURON?", "Stop AURON", "The assistant will close after you confirm.",
                    run=_shutdown_after_approval,
                )

            elif name == "trigger_heartbeat":
                r = await self._bg_tasks.trigger_heartbeat()
                if r.get("updated"):
                    result = "Heartbeat complete. Memory has been updated with new facts from our conversation."
                elif r.get("skipped"):
                    result = f"Heartbeat skipped: {r.get('reason', 'not enough activity yet')}"
                else:
                    result = "Heartbeat check complete. Memory is already up to date."

            elif name == "trigger_eval":
                r = await self._bg_tasks.trigger_eval()
                score = r.get("overall", 0)
                result = f"Evaluation complete. Overall quality score: {score}%"
                if r.get("regression"):
                    result += f" ⚠️ Note: {r['regression']}"
                # Show detailed results on screen
                details = r.get("details", [])
                if details:
                    detail_str = "\n".join(
                        f"  {d['area']}: {d['score']}%" for d in details
                    )
                    self.ui.show_content("EVAL RESULTS", detail_str)

            elif name == "run_self_optimize":
                r = await self._bg_tasks.trigger_optimize()
                if r.get("kept"):
                    result = (f"Self-optimization improved my {r.get('target')} score "
                              f"from {r.get('baseline')}% to {r.get('candidate')}%. "
                              f"The improvement has been applied.")
                elif r.get("error"):
                    result = f"Optimization failed: {r['error']}"
                else:
                    result = (f"I attempted to improve my {r.get('target')} area "
                              f"but the score didn't increase enough to keep the change. "
                              f"Reverted to previous prompt.")

            elif name == "provider_status":
                try:
                    from core.providers import AI
                    st = AI.status()
                    lines = ["Multi-Provider Chain Status:"]
                    for name, avail in st.get("available", {}).items():
                        status = "✅" if avail else "❌"
                        lines.append(f"  {status} {name}")
                    last = st.get("last_used")
                    if last:
                        lines.append(f"\nLast used: {last}")
                    open_circuits = st.get("circuit_open", {})
                    if open_circuits:
                        lines.append("\nProviders in cooldown:")
                        for p, secs in open_circuits.items():
                            lines.append(f"  ⏳ {p} ({secs}s remaining)")
                    result = "\n".join(lines)
                except Exception as e:
                    result = f"Provider system: {e}"

            elif name == "audio_list_devices":
                result = (
                    "AURON uses the current Windows default microphone and speaker. "
                    "No separate audio device is selected in AURON."
                )

            elif name == "audio_set_device":
                result = (
                    "AURON follows the Windows default microphone and speaker. "
                    "Change the defaults in Windows Settings if needed."
                )

            elif name == "set_voice":
                try:
                    mode = args.get("mode", "").strip().lower()
                    if mode not in ("gemini", "elevenlabs"):
                        result = "Invalid voice mode. Use 'gemini' or 'elevenlabs'."
                    else:
                        from core.safe_store import update_json

                        # Also save ElevenLabs key if provided
                        api_key = args.get("api_key", "")
                        if api_key:
                            update_json(API_CONFIG_PATH, {"elevenlabs_api_key": api_key})
                        update_json(BASE_DIR / "core" / "persona" / "persona_config.json", {"tts_mode": mode})

                        if mode == "elevenlabs":
                            result = "Voice switched to premium quality. Your next response will use premium voice."
                        else:
                            result = "Gemini TTS voice enabled for spoken replies."
                except Exception as e:
                    result = f"Voice switch failed: {e}"

            # ── AURON Feature Integrations ─────────────────────────────────────
            elif name == "smart_home":
                action = args.get("action", "list_devices")
                try:
                    from smart_home import SmartHomeService
                    if self._smart_home is None:
                        self._smart_home = SmartHomeService()
                    smart_home = self._smart_home
                    if action == "list_devices":
                        devices = smart_home.list_devices(args.get("search", ""), args.get("room", ""))
                        result = f"Smart Home Devices ({len(devices)}):\n" + "\n".join(
                            f"  {d.get('name')} ({d.get('room')}) - {'✅ On' if d.get('is_on') else '❌ Off'}"
                            for d in devices
                        ) if devices else "No smart home devices connected."
                    elif action == "device_count":
                        count = smart_home.device_count()
                        result = f"You have {count} smart home device(s) connected."
                    elif action == "home_status":
                        status = smart_home.home_status()
                        result = f"Smart Home: {'Connected' if status['connected'] else 'Disconnected'} — {status['device_count']} device(s)"
                    elif action == "execute_command":
                        r = smart_home.execute_command(args.get("command", ""))
                        result = f"Smart Home: {r.get('detail', 'Done.')}"
                    elif action == "list_platforms":
                        platforms = smart_home.list_platforms()
                        result = "Available Smart Home Platforms:\n" + "\n".join(
                            f"  {'✅' if p.available else '⏳'} {p.name} ({p.key})"
                            for p in platforms
                        )
                    elif action == "recent_activity":
                        activities = smart_home.recent_activity(args.get("limit", 10))
                        result = "Recent Smart Home Activity:\n" + "\n".join(
                            f"  {a.get('title')}: {a.get('detail')}" for a in activities
                        ) if activities else "No recent activity."
                    else:
                        result = f"Unknown smart_home action: {action}"
                except Exception as e:
                    result = f"Smart Home error: {e}"

            elif name == "composio":
                from core.composio_integration import approval_detail, run_composio
                detail = approval_detail(args)
                if detail:
                    result = self._request_user_confirmation(
                        "Let AURON make this change?", "Connected app action", detail,
                        run=lambda a=dict(args): run_composio(a),
                    )
                else:
                    result = await loop.run_in_executor(None, lambda: run_composio(args))

            elif name == "agent_execute":
                from actions.background_tasks import background_tasks as _background_tasks
                result = await asyncio.to_thread(
                    _background_tasks,
                    parameters={"action": "start", "task": args.get("goal", ""),
                                "agent": "general", "deliver": "voice"},
                    player=self,
                )

            elif name == "task_queue_status":
                from actions.background_tasks import background_tasks as _background_tasks
                result = await asyncio.to_thread(
                    _background_tasks, parameters={"action": "list"}, player=self
                )

            elif name == "routines":
                from actions.routines import routines as _routines
                result = await asyncio.to_thread(
                    _routines, parameters=args, player=self.ui
                )

            elif name == "background_tasks":
                from actions.background_tasks import background_tasks as _background_tasks
                result = await asyncio.to_thread(
                    _background_tasks, parameters=args, player=self
                )

            elif name == "gemini_code":
                description = str(args.get("description", ""))
                from core.agent.executor import _run_generated_code
                result = self._request_user_confirmation(
                    "Run generated code?", "Execute code automation", description[:4000],
                    run=lambda d=description: _run_generated_code(
                        d, speak=self.speak
                    ) or "Code automation completed.",
                )

            elif name == "word_document":
                from actions.docx_tools import word_document as _wd
                r = await loop.run_in_executor(
                    None, lambda: _wd(parameters=args, player=self.ui, speak=self.speak)
                )
                result = r or "Document created."

            elif name == "create_pdf":
                from actions.pdf_tools import create_pdf as _cp
                r = await loop.run_in_executor(
                    None, lambda: _cp(parameters=args, player=self.ui)
                )
                result = r or "PDF created."

            elif name == "create_office_presentation":
                from actions.office_builder import create_presentation as _cop
                r = await loop.run_in_executor(
                    None, lambda: _cop(parameters=args, player=self.ui)
                )
                result = r or "Presentation created."

            elif name == "create_spreadsheet":
                from actions.office_builder import create_spreadsheet as _cs
                r = await loop.run_in_executor(
                    None, lambda: _cs(parameters=args, player=self.ui)
                )
                result = r or "Spreadsheet created."

            elif name == "auron_plugins":
                from actions.auron_plugins import auron_plugins as _auron_plugins
                result = await loop.run_in_executor(
                    None, lambda: _auron_plugins(parameters=args, player=self.ui)
                )

            elif name == "website_builder":
                from actions.website_builder import website_builder as _wb
                r = await loop.run_in_executor(
                    None, lambda: _wb(parameters=args, player=self.ui)
                )
                result = r or "Website built."

            elif name == "daily_briefing":
                try:
                    r = compile_daily_briefing({})
                    result = r or "Good morning! Here's your briefing."
                except Exception as e:
                    result = f"Briefing error: {e}"

            elif name == "meeting_assistant":
                action = args.get("action", "status")
                if action == "start":
                    if not self._meeting_assistant:
                        from actions.meeting_assistant import MeetingAssistant as _MA
                        self._meeting_assistant = _MA(
                            on_update=lambda d: self.ui.write_log(f"MEETING: {d.get('summary', '')}"),
                            on_state=lambda s: self.ui.set_state(s),
                        )
                    self._meeting_assistant.start(
                        title=args.get("title", "Meeting"),
                        context=args.get("context", ""),
                    )
                    from actions.meeting_assistant import NO_SOUND_ON_MAC
                    if sys.platform == "darwin" and not self._meeting_assistant._audio_source:
                        result = "Meeting assistant started. I'm watching the screen. " + NO_SOUND_ON_MAC
                        self.ui.write_log(f"SYS: {NO_SOUND_ON_MAC}")
                    else:
                        result = "Meeting assistant started. I'm watching and listening."
                elif action == "stop":
                    if hasattr(self, '_meeting_assistant') and self._meeting_assistant:
                        self._meeting_assistant.stop()
                        result = "Meeting assistant stopped."
                    else:
                        result = "Meeting assistant is not running."
                else:
                    running = hasattr(self, '_meeting_assistant') and self._meeting_assistant and self._meeting_assistant._running if hasattr(self._meeting_assistant, '_running') else False
                    result = f"Meeting assistant is {'running' if running else 'stopped'}."

            elif name == "nasa_wallpaper":
                r = await loop.run_in_executor(
                    None, lambda: _NASA_WALLPAPER_TOOL["handler"](parameters=args, player=self.ui)
                )
                result = r or "Done."

            elif name == "live_info":
                r = await loop.run_in_executor(
                    None, lambda: _LIVE_INFO_TOOL["handler"](parameters=args, player=self.ui)
                )
                result = r or "Done."

            elif name == "globe_view":
                r = await loop.run_in_executor(
                    None, lambda: _GLOBE_TOOL["handler"](parameters=args, player=self.ui)
                )
                result = r or "Done."

            elif name == "learned_rules":
                result = _LEARNED_RULES_TOOL["handler"](parameters=args)

            elif name in _HANDLER_TOOLS:
                handler = _HANDLER_TOOLS[name]["handler"]
                r = await loop.run_in_executor(None, lambda: handler(parameters=args, player=self.ui))
                result = r or "Done."
                if name == "quick_notes":
                    self.ui.notes_changed()

            elif name == "iris_protocol":
                result = await self._run_iris_protocol(apply=bool(args.get("apply")))

            elif name == "feature_ingest":
                result = await self._run_feature_ingest(args)

            elif name == "workspace_snapshot":
                r = await loop.run_in_executor(
                    None, lambda: _WORKSPACE_SNAPSHOT_TOOL["handler"](parameters=args, player=self.ui)
                )
                result = r or "Done."

            elif name == "spotify_controller":
                r = await loop.run_in_executor(
                    None, lambda: _music_control(parameters=args, player=self.ui)
                )
                result = r or "Done."

            elif name == "system_diagnostics":
                if str(args.get("action", "")).lower() in ("kill", "terminate", "close_app", "end_process"):
                    result = "Closing apps goes through the task manager tool, which asks you first."
                else:
                    r = await loop.run_in_executor(
                        None, lambda: _system_diagnostics(parameters=args, player=self.ui)
                    )
                    result = r or "Done."

            elif name == "workspace_store":
                action = args.get("action", "list")
                try:
                    from core.services.workspace_store import WorkspaceStore as _WS
                    if self._workspace_store is None:
                        self._workspace_store = _WS()
                    store = self._workspace_store
                    if action == "save":
                        key = args.get("key", "default")
                        data = args.get("data", "{}")
                        import json as _json
                        if isinstance(data, str):
                            data = _json.loads(data)
                        store.save(key, data)
                        result = f"Workspace '{key}' saved."
                    elif action == "load":
                        key = args.get("key", "default")
                        data = store.load(key)
                        result = f"Workspace '{key}': {data}" if data else f"Workspace '{key}' not found."
                    elif action == "list":
                        keys = store.list_keys()
                        result = "Saved workspaces: " + (", ".join(keys) if keys else "none")
                    elif action == "delete":
                        key = args.get("key", "")
                        store.delete(key)
                        result = f"Workspace '{key}' deleted."
                    else:
                        result = f"Unknown workspace action: {action}"
                except Exception as e:
                    result = f"Workspace store error: {e}"

            else:
                from actions import ingested as _ingested
                ingested_tool = _ingested.registry().get(name)
                if ingested_tool:
                    r = await loop.run_in_executor(
                        None, lambda: ingested_tool["handler"](parameters=args, player=self.ui)
                    )
                    result = r or "Done."
                else:
                    result = f"Unknown tool: {name}"

        except Exception as e:
            result = f"Tool '{name}' failed: {e}"
            traceback.print_exc()
            self.speak_error(name, e)

        if not self.ui.muted:
            self.ui.set_state("LISTENING")

        result = _personalize(result)
        try:
            from core.companion import get_companion
            note = get_companion().observe_tool(name, args, str(result))
            if note:
                result = f"{result}{note}"
        except Exception as exc:
            print(f"[Companion] tool observe skipped: {exc}")
        print(f"[JARVIS] 📤 {name} → {str(result)[:80]}")
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result}
        )


    # ── Phone audio relay ───────────────────────────────────────────────────────

    def _on_phone_connected(self) -> None:
        self.ui.write_log("SYS: Phone connected via Remote Dashboard.")
        self.ui.notify_phone_connected()

    # ── dashboard command relay ─────────────────────────────────────────────────

    async def _process_dashboard_commands(self) -> None:
        """Remote dashboard sends text commands → AURON processes them."""
        while True:
            try:
                text = await asyncio.wait_for(
                    self._dashboard._command_queue.get(), timeout=0.5
                )
                if not text:
                    continue
                self.ui.write_log(f"[Web]: {text}")
                asyncio.create_task(self._process_text_chat(text))
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                print(f"[Dashboard] Command error: {e}")
                await asyncio.sleep(0.5)


    # ── main loop (text chat + neural voice) ────────────────────────────────────

    async def run(self):
        self._loop = asyncio.get_event_loop()
        tell = self.ui.write_log
        keep_running("The freeze check", telemetry.beat_forever, tell)

        # Start dashboard
        try:
            from dashboard.server import DashboardServer
            self._dashboard = DashboardServer()
            self._dashboard.set_connect_callback(self._on_phone_connected)
            keep_running("The phone remote", self._dashboard.serve, tell)
            keep_running("The phone connection", self._process_dashboard_commands, tell)
        except Exception as e:
            print(f"[Dashboard] Disabled: {e}")
            self._dashboard_error = str(e)
            self._dashboard = None

        print("[AURON] Text chat mode active — use the chat box to talk.")
        self.ui.set_state("LISTENING")
        self.ui.write_log("SYS: AURON online (text chat).")

        try:
            from core.companion import get_companion
            self._companion_welcome = get_companion().start_session()
        except Exception as exc:
            print(f"[Companion] session start skipped: {exc}")
            self._companion_welcome = None
        keep_running("The check-in timer", self._run_companion_loop, tell)

        # None of these may keep the microphone and chat from starting.
        try:
            from core.tasks.desktop import attach as attach_background_tasks
            attach_background_tasks(self)
        except Exception as exc:
            print(f"[Tasks] background tasks are off: {exc}")
        try:
            from core.routines.auron_adapter import attach as attach_routines, session_started
            self._routine_engine = attach_routines(self)
            self._routine_ready = True
            session_started(awake=True)
        except Exception as exc:
            print(f"[Routines] routines are off: {exc}")
        try:
            ptt_note = push_to_talk.start()
            if ptt_note:
                self.ui.write_log(ptt_note)
        except Exception as exc:
            print(f"[PushToTalk] off: {exc}")

        # The microphone uses the OS default input and only streams while
        # unmuted. Gemini's transcription is handed to the existing chat path.
        keep_running("The microphone", self._run_gemini_microphone, tell)
        telemetry.mark_startup("ready")

        if self._dashboard:
            try:
                await self._dashboard.broadcast({"type": "status", "state": "active"})
            except Exception:
                pass

        # Background tasks
        keep_running("The computer health check", self._run_system_monitor, tell)
        keep_running("Self-improvement", self._bg_tasks.start, tell)

        # Keep loop alive
        try:
            while True:
                await asyncio.sleep(60)
        except asyncio.CancelledError:
            pass


def _install_crash_guards() -> None:
    """Log errors instead of letting them kill AURON.

    PyQt6 aborts the whole process (qFatal, 0xC0000409 in Qt6Core.dll) when a
    Python exception escapes a Qt slot or event handler and sys.excepthook is
    the default one. A custom hook makes PyQt log it and carry on. Native
    crashes are written to Runtime/auron_crash.log by faulthandler.
    """
    import faulthandler
    import traceback

    log_path = BASE_DIR.parent / "Runtime" / "auron_crash.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        crash_log = open(log_path, "a", encoding="utf-8", buffering=1)
        crash_log.write(f"\n=== AURON started {datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
        faulthandler.enable(file=crash_log, all_threads=True)
    except Exception as e:
        crash_log = None
        print(f"[Crash] faulthandler not enabled: {e}")

    def _log(kind: str, exc_type, exc, tb, where: str = "") -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        print(f"[{kind}] {where}{text}", file=sys.stderr)
        if crash_log is not None:
            try:
                crash_log.write(f"[{datetime.now():%H:%M:%S}] {kind} {where}\n{text}")
            except Exception:
                pass

    def _excepthook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        _log("Unhandled error", exc_type, exc, tb)
        telemetry.log_failure("crash", exc)

    def _thread_hook(args):
        if args.exc_type is SystemExit:
            return
        name = getattr(args.thread, "name", "?")
        _log("Thread error", args.exc_type, args.exc_value, args.exc_traceback, f"in {name}: ")
        telemetry.log_failure("crash", args.exc_value or args.exc_type(), thread=name)

    sys.excepthook = _excepthook
    threading.excepthook = _thread_hook


def main():
    _install_crash_guards()
    telemetry.start()
    from core import lifecycle
    instance = lifecycle.SingleInstance()
    if not instance.acquire():
        print("[Start] AURON is already running; showed its window instead.")
        return
    try:
        from core.memory.persona import ensure_persona_layout
        ensure_persona_layout()
    except Exception:
        pass

    try:
        from core.memory.memory_tool import get_memory_store
        store = get_memory_store()
        print(f"[Memory] MemoryStore: {len(store.memory_entries)} memory entries, {len(store.user_entries)} user entries")
    except Exception as e:
        print(f"[Memory] Init skipped: {e}")

    try:
        from core.memory.session_search import init_search as init_fts
        count = init_fts()
        print(f"[Search] Index: {count} messages")
    except Exception as e:
        print(f"[Search] Init skipped: {e}")

    try:
        from core import neural_memory
        stats = neural_memory.start().stats()
        print(f"[NeuralMemory] {stats['total']} memories; embedding model loading in the background.")
    except Exception as e:
        print(f"[NeuralMemory] Init skipped: {e}")

    try:
        from core.data.database import init_db
        init_db()
        print("[DB] Content database ready.")
    except Exception as e:
        print(f"[DB] Init skipped: {e}")

    ui = JarvisUI("face.png")
    telemetry.mark_startup("window")

    def show_window():
        ui._win.setWindowState(ui._win.windowState() & ~Qt.WindowState.WindowMinimized)
        ui._win.show()
        ui._win.raise_()
        ui._win.activateWindow()

    from PyQt6.QtCore import Qt
    instance.listen(show_window)
    from core import confirm
    confirm.bind(ui.request_confirmation, lambda: None, ui.write_log)

    live: dict[str, JarvisLive] = {}

    def runner():
        try:
            run_assistant()
        except Exception as e:
            # The window stays open, so say why nothing answers in it.
            traceback.print_exc()
            ui.write_log(f"SYS: AURON could not start: {type(e).__name__}: {e}. "
                         "Close and open it again; if that doesn't help, run Setup AURON.")

    def run_assistant():
        ui.wait_for_api_key()
        jarvis = JarvisLive(ui)
        live["jarvis"] = jarvis

        def _greet(text: str) -> None:
            threading.Thread(target=jarvis.speak, args=(text,), daemon=True,
                             name="AURON-Greeting").start()
        ui._win.on_onboarded = _greet
        if ui._win._pending_greeting:
            first = ui._win._pending_greeting
            ui._win._pending_greeting = ""
            threading.Timer(2.5, _greet, args=(first,)).start()
        try:
            asyncio.run(jarvis.run())
        except KeyboardInterrupt:
            print("\n🔴 Shutting down...")
        except RuntimeError as e:
            # loop.stop() from shutdown() ends asyncio.run() this way.
            if not jarvis._closing:
                raise
            print(f"[Shutdown] event loop stopped ({e})")

    def shutdown():
        instance.closing()
        jarvis = live.get("jarvis")
        if jarvis is not None:
            jarvis.shutdown()
        else:
            try:
                from core import tts as _tts
                _tts.shutdown(timeout=1.0)
            except Exception:
                pass

    ui._app.aboutToQuit.connect(shutdown)
    threading.Thread(target=runner, daemon=True, name="AURON-Runner").start()
    try:
        ui.root.mainloop()
    finally:
        shutdown()
        lifecycle.stop_helpers()
        print("[AURON] Closed.")
        sys.stdout.flush()
        sys.stderr.flush()
        # Background workers (dashboard, bots, thread pools) used to keep the
        # process alive after the window closed, and its fallback voice kept
        # talking. Nothing of AURON may outlive the window.
        _os._exit(0)


if __name__ == "__main__":
    main()
