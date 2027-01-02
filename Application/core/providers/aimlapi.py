"""AI/ML API OpenAI-compatible chat provider."""
from __future__ import annotations

import os

from .base import Provider
from .streaming import post_chat


class AimlapiProvider(Provider):
    name = "aimlapi"

    @property
    def default_model(self):
        return os.getenv("AIMLAPI_MODEL", "alibaba/qwen3.7-max").strip()

    def available(self) -> bool:
        return bool(os.getenv("AIMLAPI_API_KEY", "").strip() and self.default_model)

    def _chat_complete(self, messages, model=None, max_tokens=1500,
                       temperature=0.4, tools=None, on_text=None):
        key = os.getenv("AIMLAPI_API_KEY", "").strip()
        base_url = os.getenv(
            "AIMLAPI_BASE_URL", "https://api.aimlapi.com/v1"
        ).rstrip("/")
        selected_model = (model or self.default_model).strip()
        if not key:
            raise RuntimeError("AIMLAPI_API_KEY is not configured")
        if not selected_model:
            raise RuntimeError("AIMLAPI_MODEL is not configured")

        body = {
            "model": selected_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        response = post_chat(
            f"{base_url}/chat/completions", body, on_text,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            timeout=45,
        )
        if isinstance(response, dict):
            return response
        response.raise_for_status()
        choices = response.json().get("choices") or []
        if not choices:
            raise ValueError("AI/ML API returned no chat choices")
        return choices[0].get("message") or {}

    def chat(self, messages, model=None, max_tokens=1500, temperature=0.4):
        message = self._chat_complete(
            messages, model=model, max_tokens=max_tokens,
            temperature=temperature,
        )
        content = message.get("content")
        if not content:
            raise ValueError("AI/ML API returned an empty response")
        return content.strip() if isinstance(content, str) else str(content)

    def chat_with_tools(self, messages, tools, model=None, max_tokens=2000,
                        temperature=0.4, on_text=None):
        return self._chat_complete(
            messages, model=model, max_tokens=max_tokens,
            temperature=temperature, tools=tools, on_text=on_text,
        )

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self.chat(
            messages, model=model, max_tokens=max_tokens,
            temperature=temperature,
        )
