"""Reads a chat answer from an OpenAI-compatible server while it is being written.

AURON starts speaking on the first phrase, so it must not wait for the last one.
"""
from __future__ import annotations

import json
from typing import Callable

import requests

# What servers answer when they, or the chosen model, cannot stream or cannot stream with tools.
_CANNOT_STREAM = (400, 404, 405, 415, 422, 501)


class NoLongerWanted(RuntimeError):
    """Raised by ``on_text`` to end a request whose answer nobody will hear."""


def post_chat(url: str, body: dict, on_text: Callable[[str], None] | None = None, **request) -> requests.Response | dict:
    """POST a chat completion. With ``on_text`` the answer is streamed to it and the whole message is
    returned. Otherwise, or when the server does not stream, this returns the plain response."""
    if on_text is None:
        return requests.post(url, json=body, **request)
    response = requests.post(url, json={**body, "stream": True}, stream=True, **request)
    if response.status_code in _CANNOT_STREAM:
        response.close()
        return requests.post(url, json=body, **request)
    if not response.ok or "text/event-stream" not in response.headers.get("Content-Type", "").lower():
        return response
    with response:
        return read_events(response.iter_lines(), on_text)


def read_events(lines, on_text: Callable[[str], None]) -> dict:
    """The message that a stream of server-sent events adds up to, as it would have come in one piece."""
    message: dict = {"role": "assistant"}
    calls: dict[int, dict] = {}
    finished = False
    for raw in lines:
        line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        if not line.startswith("data:"):
            continue                                    # a comment that keeps the connection open, or a blank line
        line = line[5:].strip()
        if line == "[DONE]":
            finished = True
            break
        event = json.loads(line)
        if event.get("error"):
            error = event["error"]
            raise RuntimeError(f"the answer broke off: {error.get('message') if isinstance(error, dict) else error}")
        for choice in (event.get("choices") or [])[:1]:
            finished = finished or bool(choice.get("finish_reason"))
            delta = choice.get("delta") or {}
            for call in delta.get("tool_calls") or []:
                _add_call(calls, call)
            for key, value in delta.items():
                if key in ("role", "tool_calls") or not value:
                    continue
                if isinstance(value, (str, list)) and isinstance(message.get(key, value), type(value)):
                    message[key] = message[key] + value if key in message else value
                else:
                    message[key] = value
            if isinstance(delta.get("content"), str) and delta["content"]:
                on_text(delta["content"])
    if not finished:
        raise ConnectionError("the answer broke off before its end")
    if calls:
        message["tool_calls"] = [calls[n] for n in sorted(calls)]
    return message


def _add_call(calls: dict[int, dict], part: dict) -> None:
    """A tool call comes in pieces: first its id and name, then its arguments a few letters at a time."""
    index = part.get("index")
    if index is None:                                   # some servers send each call whole, without a number
        index = len(calls)
    call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
    call["id"] = part.get("id") or call["id"]
    call.update({k: v for k, v in part.items() if k not in ("index", "id", "type", "function")})
    function = part.get("function") or {}
    call["function"]["name"] = function.get("name") or call["function"]["name"]
    arguments = function.get("arguments") or ""
    call["function"]["arguments"] += arguments if isinstance(arguments, str) else json.dumps(arguments)
