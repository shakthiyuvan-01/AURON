"""core/assistant/chat.py — a message in, an answer out.

Builds the prompt, tries the AI providers in the user's order, lets the model
call tools, and shows and speaks the reply.
"""
from __future__ import annotations

import asyncio
import contextvars
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import os as _os

from google import genai
from google.genai import types

from core import mac_support as _mac_support
from core import phone_notify, telemetry
from core.assistant.context import (BASE_DIR, _gemini_retry_delay_seconds, _get_api_key,
                                    _load_system_prompt, _personalize)
from core.assistant.tool_declarations import TOOL_DECLARATIONS
from core.memory.memory_manager import append_chat, recent_chat_context

# The SpeechFeed of the reply being generated in this asyncio task, if any.
# Streaming chat code feeds text into it so AURON starts talking early.
_REPLY_SPEECH: "contextvars.ContextVar" = contextvars.ContextVar("auron_reply_speech", default=None)


class NotConfigured(RuntimeError):
    """A provider the user has not set up: skipped, not a failure."""


class Chat:
    """The thinking half of JarvisLive.

    Needs: _dispatch_open_command, _execute_tool, _log_seen, _start_reply_speech, speak, speak_error.
    """

    async def _chat_with_gemini_tools(self, messages: list[dict]) -> str:
        """Give transcribed and typed text the same callable tools as live voice."""
        if time.monotonic() < self._gemini_tool_quota_until:
            raise RuntimeError("GEMINI_QUOTA_COOLDOWN_ACTIVE")
        client = genai.Client(api_key=_get_api_key())
        model = _os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        system_parts = [
            str(item.get("content", ""))
            for item in messages if item.get("role") == "system"
        ]
        user_parts = [
            str(item.get("content", ""))
            for item in messages if item.get("role") != "system"
        ]
        contents = [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text="\n\n".join(user_parts))],
            )
        ]
        config = types.GenerateContentConfig(
            system_instruction=_personalize("\n\n".join(system_parts)),
            tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=2000,
            temperature=0.4,
        )

        # Cap tool chains so a model cannot loop or trigger an unbounded series
        # of desktop actions in response to one utterance.
        feed = _REPLY_SPEECH.get()
        for _ in range(6):
            if feed is not None:
                # Stream the reply: AURON starts speaking the first phrase while
                # Gemini is still writing the rest.
                text, calls, model_content = await self._stream_gemini_step(
                    client, model, contents, config, feed
                )
                self.ui.set_ai_provider("gemini")
                if not calls:
                    feed.streamed_final = bool(text.strip())
                    return text.strip()
                if model_content is not None:
                    contents.append(model_content)
                function_parts = []
                for call in calls[:8]:
                    function_parts.append(await self._gemini_function_response(call))
                contents.append(types.Content(role="user", parts=function_parts))
                continue

            response = await client.aio.models.generate_content(
                model=model, contents=contents, config=config,
            )
            self.ui.set_ai_provider("gemini")
            calls = list(getattr(response, "function_calls", None) or [])
            if not calls:
                return (getattr(response, "text", None) or "").strip()

            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None):
                contents.append(candidates[0].content)
            function_parts = []
            for call in calls[:8]:
                function_parts.append(await self._gemini_function_response(call))
            contents.append(types.Content(role="user", parts=function_parts))

        return "I stopped after several tool steps to keep this command bounded. Tell me what you want me to do next."

    async def _gemini_function_response(self, call):
        result = await self._execute_tool(call)
        payload = dict(getattr(result, "response", {}) or {})
        value = str(payload.get("result", "Done."))[:18_000]
        part_args = {
            "name": call.name,
            "response": {"result": value},
        }
        if getattr(call, "id", None):
            part_args["id"] = call.id
        return types.Part.from_function_response(**part_args)

    async def _stream_gemini_step(self, client, model, contents, config, feed):
        """One streamed Gemini turn -> (text, function_calls, model Content).

        Text is passed to the SpeechFeed as it arrives. All parts are kept
        as sent (function calls carry thought signatures that the next turn
        must echo back), so tool chains behave as with generate_content.
        """
        text_parts: list[str] = []
        calls: list = []
        parts: list = []
        role = "model"
        stream = await client.aio.models.generate_content_stream(
            model=model, contents=contents, config=config,
        )
        async for chunk in stream:
            candidates = getattr(chunk, "candidates", None) or []
            content = getattr(candidates[0], "content", None) if candidates else None
            for part in (getattr(content, "parts", None) or []):
                parts.append(part)
                if getattr(part, "function_call", None):
                    calls.append(part.function_call)
                elif getattr(part, "text", None) and not getattr(part, "thought", False):
                    text_parts.append(part.text)
                    feed.feed(part.text)
            if content is not None and getattr(content, "role", None):
                role = content.role
        model_content = types.Content(role=role, parts=parts) if parts else None
        return "".join(text_parts), calls, model_content

    async def _chat_with_compatible_tools(
        self, messages: list[dict], provider, provider_name: str
    ) -> str:
        """Execute function tools through an OpenAI-compatible provider."""
        import json as _json
        from types import SimpleNamespace

        # Off the loop: a local model server may have to be started first, and
        # AURON must keep hearing the user meanwhile.
        if not await asyncio.to_thread(provider.available):
            raise NotConfigured(f"{provider_name} is not configured for chat")

        def lower_schema(value):
            if isinstance(value, list):
                return [lower_schema(item) for item in value]
            if not isinstance(value, dict):
                return value
            normalized = {}
            for key, item in value.items():
                if key == "type" and isinstance(item, str):
                    normalized[key] = item.lower()
                else:
                    normalized[key] = lower_schema(item)
            return normalized

        tools = [{
            "type": "function",
            "function": {
                "name": declaration["name"],
                "description": declaration.get("description", ""),
                "parameters": lower_schema(declaration.get("parameters", {"type": "OBJECT", "properties": {}})),
            },
        } for declaration in TOOL_DECLARATIONS]
        history = [
            {"role": item.get("role", "user"), "content": str(item.get("content", ""))}
            for item in messages
        ]

        for step in range(6):
            message = await asyncio.to_thread(
                provider.chat_with_tools,
                history,
                tools,
                None,
                2000,
                0.4,
            )
            if not isinstance(message, dict):
                raise ValueError(f"{provider_name} returned a malformed chat message")
            self.ui.set_ai_provider(provider_name)
            tool_calls = list(message.get("tool_calls") or [])
            legacy_call = message.get("function_call")
            if legacy_call and not tool_calls:
                tool_calls = [{
                    "id": f"{provider_name}-call-{step}-0",
                    "type": "function",
                    "function": legacy_call,
                }]
            if not tool_calls:
                content = message.get("content")
                if isinstance(content, list):
                    content = "".join(
                        str(part.get("text", "")) for part in content
                        if isinstance(part, dict)
                    )
                return str(content or "").strip()

            assistant_message = dict(message)
            normalized_calls = []
            for index, raw_call in enumerate(tool_calls[:8]):
                call = dict(raw_call)
                call_id = str(call.get("id") or f"{provider_name}-call-{step}-{index}")
                call["id"] = call_id
                normalized_calls.append(call)
            assistant_message["tool_calls"] = normalized_calls
            assistant_message.pop("function_call", None)
            history.append({"role": "assistant", **assistant_message})

            for call in normalized_calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                raw_args = function.get("arguments", {})
                try:
                    args = _json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
                    result = await self._execute_tool(
                        SimpleNamespace(id=call["id"], name=name, args=args)
                    )
                    payload = dict(getattr(result, "response", {}) or {})
                    tool_result = str(payload.get("result", "Done."))[:18_000]
                except Exception as exc:
                    tool_result = f"Tool call failed: {exc}"
                history.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": tool_result,
                })

        return f"I stopped after several {provider_name} tool steps to keep this command bounded. Tell me what you want me to do next."

    async def _chat_with_xkiro_tools(self, messages: list[dict]) -> str:
        """Use Xkiro function calling when Gemini is unavailable or quota-limited."""
        from core.providers.xkiro import XkiroProvider
        return await self._chat_with_compatible_tools(
            messages, XkiroProvider(), "xkiro"
        )

    async def _chat_with_aimlapi_tools(self, messages: list[dict]) -> str:
        """Use AI/ML API as the first OpenAI-compatible tool fallback."""
        from core.providers.aimlapi import AimlapiProvider
        return await self._chat_with_compatible_tools(
            messages, AimlapiProvider(), "aimlapi"
        )

    async def _chat_with_openrouter_tools(self, messages: list[dict]) -> str:
        """Use OpenRouter as the next tool-capable fallback after Xkiro."""
        import os as _os
        from core.providers.openrouter import OpenRouterProvider

        model = _os.getenv("OPENROUTER_MODEL", "").strip()
        if not _os.getenv("OPENROUTER_API_KEY", "").strip():
            raise NotConfigured("OPENROUTER_API_KEY is not configured")
        if not model:
            raise NotConfigured("OPENROUTER_MODEL must be set to a chat-capable model")
        if "embed" in model.lower():
            raise RuntimeError(
                f"{model} is an embedding-only model; OpenRouter chat fallback needs a chat model."
            )
        return await self._chat_with_compatible_tools(
            messages, OpenRouterProvider(), "openrouter"
        )

    async def _chat_with_gemini_or_cooldown(self, messages: list[dict]) -> str:
        """Gemini tool chat that records quota cooldowns before re-raising."""
        try:
            return await self._chat_with_gemini_tools(messages)
        except Exception as error:
            text = str(error)
            if (any(m in text.upper() for m in ("429", "RESOURCE_EXHAUSTED", "QUOTA"))
                    and "GEMINI_QUOTA_COOLDOWN_ACTIVE" not in text):
                # Try each backup key saved in Settings before cooling down.
                from core.settings_store import gemini_keys, rotate_gemini_key
                for _ in range(max(0, len(gemini_keys()) - 1)):
                    if not rotate_gemini_key():
                        break
                    self.ui.write_log("SYS: Gemini key quota reached; switched to a backup key.")
                    try:
                        return await self._chat_with_gemini_tools(messages)
                    except Exception as retry_error:
                        text = str(retry_error)
                        if not any(m in text.upper() for m in ("429", "RESOURCE_EXHAUSTED", "QUOTA")):
                            raise
                delay = _gemini_retry_delay_seconds(text)
                self._gemini_tool_quota_until = time.monotonic() + delay
                try:
                    from core.providers.manager import cooldown_provider
                    cooldown_provider("gemini", delay)
                except Exception:
                    pass
                self.ui.write_log(
                    f"SYS: Gemini quota is exhausted; skipping it for about "
                    f"{int(delay // 3600)}h {int((delay % 3600) // 60)}m."
                )
            raise

    async def _chat_with_provider_chain(self, messages: list[dict]) -> str:
        """Run tool-enabled chat through providers in AI_PROVIDER_ORDER.

        Each provider gets the full tool set; on failure the next one is tried.
        If none can run tools, a plain-text answer is requested with a warning
        that no action may be claimed. The answering provider is logged.
        """
        from core.providers.manager import get_provider, is_cooling_down, provider_order

        order = provider_order() or ["gemini"]
        self.ui.write_log("SYS: Provider order: " + " > ".join(order))
        for name in order:
            if name != "gemini" and is_cooling_down(name):
                continue
            try:
                with telemetry.timed(f"ai.{name}", ignore=NotConfigured):
                    if name == "gemini":
                        answer = await self._chat_with_gemini_or_cooldown(messages)
                    elif name == "openrouter":
                        answer = await self._chat_with_openrouter_tools(messages)
                    else:
                        answer = await self._chat_with_compatible_tools(
                            messages, get_provider(name), name
                        )
            except Exception as error:
                text = str(error)
                if name != "gemini" and any(c in text for c in ("429", "401", "402", "403")):
                    # Rate-limited or unauthorized: skip it for a while instead of
                    # paying for a failed request on every message.
                    from core.providers.manager import cooldown_provider
                    cooldown_provider(name, 300)
                    self.ui.write_log(f"SYS: {name} unavailable ({text[:120]}); skipping it for 5 minutes.")
                else:
                    self.ui.write_log(f"SYS: {name} tool chat unavailable ({text[:160]}).")
                continue
            if answer:
                self._log_answering_provider(name)
                return answer

        self.ui.write_log("SYS: No tool-capable provider answered; using text-only fallback.")
        messages[0]["content"] += (
            "\nIf you cannot perform an action because tools are unavailable, "
            "say that clearly. Never claim an app was opened, a file was changed, "
            "or a message was sent unless the action actually completed."
        )
        from core.providers import AI
        answer = await asyncio.to_thread(
            lambda: AI.chat(messages=messages, max_tokens=2000, temperature=0.4)
        )
        if answer and not answer.startswith("[AI error:"):
            used = (AI.status().get("last_used") or "").strip()
            if used:
                self.ui.set_ai_provider(used)
                self._log_answering_provider(used, AI.last_model)
        return answer

    def _log_answering_provider(self, name: str, model: str | None = None) -> None:
        """Show which provider and model produced the reply."""
        if model is None:
            import os as _os
            from core.providers.manager import get_provider
            provider = get_provider(name)
            model = (getattr(provider, "last_model", "")
                     or (_os.getenv("GEMINI_MODEL", "gemini-2.5-flash") if name == "gemini" else "")
                     or getattr(provider, "default_model", ""))
        label = f"{name} ({model})" if model else name
        self.ui.write_log(f"SYS: Answered by {label}.")

    def _chat_system_prompt(self) -> str:
        """The system prompt for text chat. It changes only when the prompt file
        or learned rules change, so local models can keep it cached."""
        from core import learned_rules, platform_support
        return (
            self._build_system_prompt()
            + "\nWhen asked to write standalone source code, return the complete "
            "source in a single fenced Markdown code block labeled with the "
            "programming language. Do not place source code in ordinary prose."
            + "\nWhen you use a tool, report only facts that appear in its result. "
            "If a tool says it is showing something on screen, tell the user it is "
            "on screen instead of inventing figures."
            + platform_support.prompt_block()
            + learned_rules.prompt_section()
        )

    @staticmethod
    def _openai_tools() -> list[dict]:
        """TOOL_DECLARATIONS in OpenAI function format (lower-case JSON types)."""
        def lower(value):
            if isinstance(value, list):
                return [lower(v) for v in value]
            if not isinstance(value, dict):
                return value
            return {k: (v.lower() if k == "type" and isinstance(v, str) else lower(v))
                    for k, v in value.items()}

        return [{
            "type": "function",
            "function": {
                "name": d["name"],
                "description": d.get("description", ""),
                "parameters": lower(d.get("parameters", {"type": "OBJECT", "properties": {}})),
            },
        } for d in TOOL_DECLARATIONS]

    def _prewarm_local_model(self) -> None:
        """Load the Ollama model and cache AURON's prompt so the first local reply is quick."""
        # Start after the voice has loaded: both are CPU-heavy, and the first
        # local prompt takes a few minutes to read on this kind of PC.
        time.sleep(45)
        try:
            from core.providers.manager import get_provider, provider_order
            from core.providers.ollama import local_model_selected
            if "ollama" not in provider_order() or not local_model_selected():
                # Only warm Ollama when the user picked a local model. As a
                # fallback behind cloud models, loading it here started the
                # Llama server, held GBs of memory and starved the voice of CPU.
                return
            provider = get_provider("ollama")
            if not provider.available():
                return
            started = time.monotonic()
            provider.chat_with_tools(
                [{"role": "system", "content": self._chat_system_prompt()},
                 {"role": "user", "content": "Reply with one word: ready."}],
                self._openai_tools(), None, 8, 0.0,
            )
            print(f"[Ollama] {provider.default_model} loaded and prompt cached in "
                  f"{time.monotonic() - started:.0f}s.")
        except Exception as exc:
            print(f"[Ollama] warmup skipped: {exc}")

    async def _process_text_chat(self, text: str) -> None:
        """Answer one message, and send the result to the user's phone if they asked for that."""
        wanted, request = phone_notify.split(text)
        if not wanted:
            await self._answer(text)
            return
        if not phone_notify.topic():
            self.ui.write_log(f"SYS: {phone_notify.NOT_SET_UP}")
            self.speak(phone_notify.NOT_SET_UP)
        if not request:                  # "notify me when it's done", said while something is running
            from core.tasks import desktop
            engine = desktop.engine()
            task = engine.notify_phone() if engine else None
            reply = (f"I'll notify your phone when \"{task['title']}\" is finished." if task else
                     "Nothing is running in the background. Say it together with the task, for example: "
                     "write a report about solar power and notify me when it's done.")
            self.ui.write_log(f"AURON: {reply}")
            append_chat("AURON", reply)
            if phone_notify.topic() or not task:
                self.speak(reply)
            return
        with phone_notify.following(phone_notify.Notice(request, self.ui.write_log)) as notice:
            state, reply = await self._answer(request)
        # Checked again: it may have been set up while AURON was working.
        if not notice.handed_over and phone_notify.topic():
            notice.tell(state, reply)

    async def _answer(self, text: str) -> tuple[str, str]:
        """
        Routes text input through the AI model, speaks the response via neural
        voice, and logs to chat history. Returns ("replied" or "failed", the reply).
        """
        import time as _time  # for monotonic timing
        self._last_user_speech = _time.monotonic()
        self.last_request = text
        try:
            from core.companion import get_companion
            get_companion().observe_user(text)
        except Exception as exc:
            print(f"[Companion] observe skipped: {exc}")

        self.ui.set_state("THINKING")
        self.ui.write_log("AURON: Thinking...")

        try:
            reply_feed = None
            open_result = await self._dispatch_open_command(text)
            if open_result is not None:
                self.ui.write_log(f"AURON: {open_result}")
                append_chat("AURON", open_result)
                self.speak(open_result)
                return "replied", open_result

            # Build messages list for chat API
            messages = [{"role": "system", "content": self._chat_system_prompt()}]
            # Standing rules the user taught AURON, and which window is in front.
            try:
                from core import learned_rules, window_context
                learned = learned_rules.learn_from_utterance(text)
                if learned:
                    self.ui.write_log(f"SYS: Learned rule: {learned['rule']}")
                active_window = window_context.describe_foreground()
                if active_window:
                    # A separate message keeps the main system prompt identical
                    # between turns, which lets local models reuse their cache.
                    messages.append({"role": "system", "content": active_window})
            except Exception as context_error:
                print(f"[Context] skipped: {context_error}")
            # What AURON remembers of the user's projects, mood and recent work.
            # Its own message, so the main system prompt stays cacheable.
            try:
                from core.companion import get_companion
                companion_context = get_companion().context_message()
                if companion_context:
                    messages.append({"role": "system", "content": companion_context})
            except Exception as exc:
                print(f"[Companion] context skipped: {exc}")
            # Append recent chat context
            try:
                recent = recent_chat_context()
                if recent:
                    messages.append({"role": "system", "content": recent})
            except Exception:
                pass
            # Neural Memory: older exchanges, facts and lessons that relate to
            # this message, found by meaning (core/neural_memory).
            try:
                from core.neural_memory import get_memory
                recalled = await asyncio.to_thread(get_memory().context_message, text)
                if recalled:
                    messages.append({"role": "system", "content": recalled})
            except Exception as exc:
                print(f"[NeuralMemory] recall skipped: {exc}")
            # The last few things seen on the screen or through the camera.
            try:
                from core.memory import recent_looks
                seen = recent_looks.context_message()
                if seen:
                    messages.append({"role": "system", "content": seen})
            except Exception as exc:
                print(f"[Vision] recent looks skipped: {exc}")
            if phone_notify.current():
                messages.append({"role": "system", "content": phone_notify.FOR_THE_MODEL})
            messages.append({"role": "user", "content": text})

            # Check if this is an image question
            is_image = False
            image_b64 = None
            mime_type = "image/jpeg"
            looked_through = ""          # "screen" or "camera" when AURON takes the picture itself

            # 1. Check for image file paths in text
            import re
            img_match = re.search(r'[\'"]?([a-zA-Z]:\\[^\'"\n\r]+\.(?:png|jpg|jpeg|webp))[\'"]?', text, re.IGNORECASE)
            if not img_match:
                img_match = re.search(r'[\'"]?(/[^ \'"\n\r]+\.(?:png|jpg|jpeg|webp))[\'"]?', text, re.IGNORECASE)

            if img_match:
                img_path = Path(img_match.group(1))
                if img_path.exists():
                    import base64
                    image_b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                    ext = img_path.suffix.lower()
                    mime_type = f"image/{'jpeg' if ext in ('.jpg', '.jpeg') else ext.lstrip('.')}"
                    is_image = True

            # 2. Check for explicit screen/camera visual request keywords
            lower_text = text.lower()
            from core import screen_sight
            vision_keywords = [
                "look at my screen", "what's on my screen", "what is on my screen",
                "see my screen", "read my screen", "analyze my screen",
                "look at the camera", "what do you see in the camera", "look at me",
                "describe this image", "analyze this image", "what is this picture"
            ]
            if any(k in lower_text for k in vision_keywords) or screen_sight.is_question(text):
                is_image = True
                if not image_b64:
                    try:
                        if "camera" in lower_text or "look at me" in lower_text:
                            from actions.screen_processor import _capture_camera
                            img_bytes, mime_type = _capture_camera()
                            import base64
                            image_b64 = base64.b64encode(img_bytes).decode("ascii")
                            looked_through = "camera"
                        else:
                            looked_through = "screen"
                    except Exception as e:
                        print(f"[Vision Capture Error] {e}")
                        self.ui.write_log(f"ERR: Could not capture the requested view: {e}")

            if is_image and (image_b64 or looked_through == "screen"):
                # Image questions go to the vision providers, with fallback.
                self.ui.write_log("SYS: Routing image question to a vision model...")
                from core import vision
                if looked_through == "screen":
                    response_text = await asyncio.to_thread(screen_sight.look, text)
                else:
                    response_text = await asyncio.to_thread(vision.describe, text, image_b64, mime_type)
                if response_text:
                    self.ui.set_ai_provider(vision.last_provider)
                    self.ui.write_log(f"SYS: Answered by {vision.last_provider} (vision).")
                    if looked_through:
                        self._log_seen(looked_through, text, response_text)
            else:
                # Tool-enabled chat follows AI_PROVIDER_ORDER, so cloud and
                # local Ollama answers both come from real tool results.
                # A streaming provider speaks through reply_feed while it writes.
                reply_feed = self._start_reply_speech()
                feed_token = _REPLY_SPEECH.set(reply_feed)
                try:
                    asked = _time.monotonic()
                    response_text = await self._chat_with_provider_chain(messages)
                    telemetry.record("reply", _time.monotonic() - asked,
                                     ok=bool(response_text) and not response_text.startswith("[AI error"))
                except BaseException:
                    if reply_feed is not None:
                        reply_feed.cancel()
                    raise
                finally:
                    _REPLY_SPEECH.reset(feed_token)

            if response_text:
                code_note = self._save_and_show_code(response_text)
                visible_response = code_note["message"] if code_note else response_text
                spoken_response = (
                    f"I wrote the code to {code_note['paths'][0].name} and opened it in Visual Studio Code."
                    if code_note else response_text
                )
                # The voice marks AURON as speaking when its audio starts.
                self.ui.write_log(f"AURON: {visible_response}")
                append_chat("AURON", response_text)
                try:
                    from core.memory.session_search import index_message
                    index_message(datetime.now().isoformat(), "assistant", response_text)
                except Exception:
                    pass
                try:
                    from core.neural_memory import get_memory
                    threading.Thread(target=get_memory().observe_exchange, args=(text, response_text),
                                     name="neural-memory-observe", daemon=True).start()
                except Exception as exc:
                    print(f"[NeuralMemory] observe skipped: {exc}")
                if self._dashboard:
                    try:
                        asyncio.create_task(self._dashboard.broadcast({
                            "type": "log", "speaker": "jarvis",
                            "text": visible_response,
                            "ts": datetime.now().isoformat(),
                        }))
                    except Exception:
                        pass
                # Speak response via neural voice. A streamed reply is already
                # being spoken: let it finish (code is never read aloud; the
                # note about it is spoken instead).
                if reply_feed is not None and reply_feed.streamed_final:
                    if code_note:
                        reply_feed.add(spoken_response)
                    reply_feed.close()
                else:
                    if reply_feed is not None:
                        reply_feed.cancel()
                    self.speak(spoken_response)
                return ("failed" if response_text.startswith("[AI error") else "replied"), spoken_response
            if reply_feed is not None:
                reply_feed.cancel()
            self.ui.write_log("AURON: (no response)")
            self.ui.set_state("LISTENING")
            return "failed", "No AI provider gave an answer."

        except Exception as e:
            print(f"[AURON] Chat error: {e}")
            traceback.print_exc()
            if reply_feed is not None:
                reply_feed.cancel()
            self.speak_error("text chat", str(e))
            self.ui.set_state("LISTENING")
            return "failed", str(e)

    def _save_and_show_code(self, response_text: str) -> dict | None:
        """Save fenced source blocks, show them in the code note, and open VS Code."""
        blocks = re.findall(
            r"```([A-Za-z0-9_+#.-]*)\s*\r?\n(.*?)```",
            response_text,
            flags=re.DOTALL,
        )
        if not blocks:
            return None

        extension_by_language = {
            "haskell": ".hs", "hs": ".hs", "python": ".py", "py": ".py",
            "javascript": ".js", "js": ".js", "typescript": ".ts", "ts": ".ts",
            "rust": ".rs", "go": ".go", "java": ".java", "c": ".c",
            "cpp": ".cpp", "c++": ".cpp", "html": ".html", "css": ".css",
            "sql": ".sql", "json": ".json", "bash": ".sh", "sh": ".sh",
            "powershell": ".ps1", "ps1": ".ps1", "ruby": ".rb", "php": ".php",
        }
        output_dir = BASE_DIR / "Data" / "Generated Code"
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        paths: list[Path] = []
        note_parts: list[str] = []
        for index, (language, source) in enumerate(blocks, start=1):
            language = language.strip().lower() or "text"
            extension = extension_by_language.get(language, ".txt")
            suffix = f"_{index}" if len(blocks) > 1 else ""
            path = output_dir / f"AURON_Generated_{stamp}{suffix}{extension}"
            source = source.strip("\r\n")
            path.write_text(source + "\n", encoding="utf-8")
            paths.append(path)
            note_parts.append(f"{language.upper()}\n{source}\n\nSaved to: {path}")

        opened = False
        try:
            import shutil
            import subprocess
            executable = shutil.which("code")
            if executable is None:
                candidates = [
                    Path(_os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe",
                    Path(_os.environ.get("ProgramFiles", "C:\\Program Files")) / "Microsoft VS Code" / "Code.exe",
                    Path("C:/Program Files (x86)/Microsoft VS Code/Code.exe"),
                ]
                executable = next((str(candidate) for candidate in candidates if candidate.is_file()), None)
            if executable is None and sys.platform == "darwin":
                executable = _mac_support.vscode_cli()
            if executable is None and _os.name == "nt":
                shortcut = (
                    Path(_os.environ.get("APPDATA", ""))
                    / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                    / "Visual Studio Code" / "Visual Studio Code.lnk"
                )
                if shortcut.is_file():
                    import win32com.client
                    executable = win32com.client.Dispatch("WScript.Shell").CreateShortcut(
                        str(shortcut)
                    ).TargetPath
            if executable:
                subprocess.Popen(
                    [executable, "--reuse-window", *(str(path) for path in paths)],  # VS Code, found on this PC  # nosemgrep: dangerous-subprocess-use-tainted-env-args
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                opened = True
        except Exception as e:
            print(f"[Code] VS Code launch failed: {e}")

        self.ui.show_content("CODE NOTE", "\n\n".join(note_parts))
        display_paths = ", ".join(str(path.relative_to(BASE_DIR)) for path in paths)
        if opened:
            message = f"Code saved and opened in VS Code: {display_paths}"
        else:
            message = f"Code saved; VS Code could not be opened automatically: {display_paths}"
        return {"message": message, "paths": paths}

    def _build_system_prompt(self) -> str:
        """Build the system prompt from core/prompt.txt, the user's profile and the companion."""
        try:
            prompt = _load_system_prompt()
        except Exception:
            prompt = "You are AURON, a helpful AI assistant."
        try:
            from core.user_profile import personalize, prompt_block
            prompt = personalize(prompt) + "\n\n" + prompt_block()
        except Exception:
            pass
        try:
            from core.companion import get_companion
            prompt += "\n\n" + get_companion().system_block()
        except Exception as exc:
            print(f"[Companion] persona skipped: {exc}")
        return prompt
