"""One turn of a tool-using model, whichever provider the user has set up.

A conversation is a list of turns, the same for every provider and safe to save:
    {"role": "user", "text": ...}
    {"role": "model", "text": ..., "calls": [{"id", "name", "args"}]}
    {"role": "tool", "results": [{"id", "name", "result"}]}
"""
from __future__ import annotations

import json
import uuid

import requests

_GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
_MAX_TOKENS = 8000
_TIMEOUT = (10, 180)


class NoModel(RuntimeError):
    """No provider could answer. ``transient``: it is worth trying again later."""

    def __init__(self, message: str, transient: bool):
        super().__init__(message)
        self.transient = transient


def _is_transient(error: Exception) -> bool:
    status = getattr(getattr(error, "response", None), "status_code", None)
    if status is not None:
        return status in (408, 409, 429) or status >= 500
    # No status: a lost connection, or an answer that was cut off or empty.
    # Ollama reports a tool call that was cut off as an error 500 in words.
    return isinstance(error, (requests.RequestException, OSError, ValueError)) or \
        "invalid tool call" in str(error)


def _call(name: str, args, call_id: str = "", **extra) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except ValueError:
            args = {}
    return {"id": call_id or f"call_{uuid.uuid4().hex[:8]}", "name": name,
            "args": args if isinstance(args, dict) else {}, **extra}


# ── Gemini ───────────────────────────────────────────────────────────────────

def to_gemini(turns: list) -> list:
    contents = []
    for turn in turns:
        if turn["role"] == "tool":
            parts = [{"functionResponse": {"name": r["name"], "response": {"result": r["result"]}}}
                     for r in turn["results"]]
        else:
            parts = [{"text": turn["text"]}] if turn.get("text") else []
            for call in turn.get("calls") or []:
                part = {"functionCall": {"name": call["name"], "args": call["args"]}}
                if call.get("signature"):       # Gemini 3 wants its own marks back
                    part["thoughtSignature"] = call["signature"]
                parts.append(part)
        role = "model" if turn["role"] == "model" else "user"
        parts = parts or [{"text": "(nothing)"}]
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"] += parts
        else:
            contents.append({"role": role, "parts": parts})
    return contents


def _ask_gemini(system: str, turns: list, decls) -> dict:
    from actions.web_search import gemini_key_list
    from core.providers.manager import get_provider
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": to_gemini(turns),
            "generationConfig": {"maxOutputTokens": _MAX_TOKENS, "temperature": 0.3}}
    if decls:
        body["tools"] = [{"functionDeclarations": [
            {key: d[key] for key in ("name", "description", "parameters")
             if key != "parameters" or (d.get(key) or {}).get("properties")} for d in decls]}]
    problem: Exception = ValueError("Gemini has no key")
    for key in gemini_key_list():
        reply = requests.post(_GEMINI.format(get_provider("gemini").default_model), json=body,
                              headers={"x-goog-api-key": key}, timeout=_TIMEOUT)
        try:
            reply.raise_for_status()
            break
        except requests.HTTPError as error:
            problem = error
            if reply.status_code not in (401, 403, 429):
                raise
    else:
        raise problem                           # every key was refused or is out of quota
    parts = ((reply.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    text, calls = "", []
    for part in parts:
        if "functionCall" in part:
            mark = {"signature": part["thoughtSignature"]} if part.get("thoughtSignature") else {}
            calls.append(_call(part["functionCall"]["name"], part["functionCall"].get("args") or {}, **mark))
        elif not part.get("thought"):
            text += part.get("text", "")
    return {"text": text, "calls": calls}


# ── Providers with an OpenAI-style interface ─────────────────────────────────

def to_openai(turns: list, system: str) -> list:
    messages = [{"role": "system", "content": system}]
    for turn in turns:
        if turn["role"] == "tool":
            messages += [{"role": "tool", "tool_call_id": r["id"], "name": r["name"], "content": r["result"]}
                         for r in turn["results"]]
            continue
        message = {"role": "assistant" if turn["role"] == "model" else "user", "content": turn.get("text") or ""}
        if turn.get("calls"):
            message["tool_calls"] = [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                for c in turn["calls"]]
        messages.append(message)
    return messages


def _plain_schema(value):
    """AURON writes schema types in capitals ("OBJECT"); these providers want "object"."""
    if isinstance(value, list):
        return [_plain_schema(item) for item in value]
    if isinstance(value, dict):
        return {k: v.lower() if k == "type" and isinstance(v, str) else _plain_schema(v) for k, v in value.items()}
    return value


def _ask_openai_style(provider, system: str, turns: list, decls) -> dict:
    messages = to_openai(turns, system)
    limit = _MAX_TOKENS
    if getattr(provider, "name", "") == "ollama":      # elsewhere the limit would count hidden reasoning too
        limit = min(part.get("local_limit", _MAX_TOKENS) for part in [*turns[-1:], *(decls or []), {}])
    if not decls:
        return {"text": provider.chat(messages, max_tokens=limit, temperature=0.3), "calls": []}
    tools = [{"type": "function", "function": {"name": d["name"], "description": d["description"],
                                               "parameters": _plain_schema(d["parameters"])}} for d in decls]
    try:
        message = provider.chat_with_tools(messages, tools, max_tokens=limit, temperature=0.3)
    except Exception as error:
        if limit == _MAX_TOKENS or "invalid tool call" not in str(error):
            raise
        # Cut off in the middle of a tool call by a limit set here. Waiting would not help: say so and go on.
        return {"text": "(This answer was too long and was cut off before the tool call was complete.)", "calls": []}
    calls = [_call(c["function"]["name"], c["function"].get("arguments"), c.get("id") or "")
             for c in message.get("tool_calls") or []]
    return {"text": message.get("content") or "", "calls": calls}


def ask(system: str, turns: list, decls: list | None) -> dict:
    """{"text", "calls"} from the first provider in the user's order that answers."""
    from core.providers.manager import cooldown_provider, get_provider, is_cooling_down, provider_order
    problems, transient = [], False
    for name in provider_order():
        provider = get_provider(name)
        if not provider.available() or (name != "gemini" and not hasattr(provider, "chat_with_tools")):
            continue
        if is_cooling_down(name):
            problems.append(f"{name} is out of quota or was failing a moment ago")
            transient = True
            continue
        try:
            answer = _ask_gemini(system, turns, decls) if name == "gemini" else \
                _ask_openai_style(provider, system, turns, decls)
            answer["text"] = answer["text"].strip()
            if not answer["text"] and not answer["calls"]:
                raise ValueError("an empty answer")
            return answer
        except Exception as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            # Not the error's own text: a request error can hold the address with the key.
            problems.append(f"{name}: {f'error {status}' if status else type(error).__name__}")
            transient = transient or _is_transient(error)
            if status == 429:
                cooldown_provider(name, 60)
    if not problems:
        raise NoModel("no tool-capable provider is configured. Add a key in Settings > AI providers", False)
    raise NoModel("; ".join(problems), transient)
