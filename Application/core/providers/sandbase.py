"""Sandbase, the third fallback: an OpenAI-compatible API. Each user adds a key of their own."""
from __future__ import annotations

import os

from .base import Provider
from .streaming import post_chat

BASE_URL = "https://api.sandbase.ai/v1"
MODEL = "deepseek/deepseek-v4.1-flash:free"


class SandbaseProvider(Provider):
    name = "sandbase"
    default_model = MODEL

    def available(self) -> bool:
        return bool(os.getenv("SANDBASE_API_KEY", "").strip())

    def _complete(self, messages, max_tokens, temperature, tools=None, key="", timeout=45, on_text=None) -> dict:
        body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if tools:
            body.update(tools=tools, tool_choice="auto")
        key = key or os.getenv("SANDBASE_API_KEY", "").strip()
        message = post_chat(f"{BASE_URL}/chat/completions", body, on_text, timeout=timeout,
                            headers={"Authorization": f"Bearer {key}"})
        if not isinstance(message, dict):
            message.raise_for_status()
            choices = message.json().get("choices") or []
            message = (choices[0].get("message") if choices else None) or {}
        if not message.get("content") and not message.get("tool_calls"):
            raise ValueError("Sandbase returned an empty response")
        return message

    def chat_with_tools(self, messages, tools, model=None, max_tokens=2000, temperature=0.4, on_text=None) -> dict:
        return self._complete(messages, max_tokens, temperature, tools, on_text=on_text)

    def chat(self, messages, model=None, max_tokens=1500, temperature=0.4) -> str:
        return str(self._complete(messages, max_tokens, temperature).get("content") or "").strip()

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        messages = [{"role": "system", "content": system}] if system else []
        return self.chat(messages + [{"role": "user", "content": prompt}],
                         max_tokens=max_tokens, temperature=temperature)

    def check(self, key: str) -> None:
        """Ask for one short answer with ``key``. Raises when none comes."""
        # Room for a model that thinks before it answers.
        self._complete([{"role": "user", "content": "Reply with the word ready."}], 200, 0.0, key=key, timeout=20)
