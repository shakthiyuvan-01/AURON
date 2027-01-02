"""core/tool_registry.py — the one place a tool call passes through.

A tool is a name, a schema, a handler and a policy. The registry checks what the
model sent against the schema, applies the policy, runs the handler, and records
what happened. An agent is given a registry holding only the tools it may use,
so a limit is enforced here rather than asked for in a prompt.

RISK
    read        looks at something and changes nothing
    workspace   writes inside the task's own folder
    act         reaches the computer or the outside world

    Every tool must earn a lower level by saying so: a TOOL dict with no "risk"
    counts as `act`. An `act` tool runs only when the registry was given an
    `approve` callback and it returns True. Background agents get no callback,
    so nothing they are told, by a page or by a person, lets them act.

TWO USERS
    Background agents (core/tasks/tools.py) call ``run`` and get text. The live
    assistant (core/assistant/live_tools.py) calls ``call``, which also gives the
    handler's own value and the exception, and passes its own ``check`` because a
    person is waiting: it converts more and refuses less.

TIMEOUTS AND RETRIES
    A handler that outlives its timeout is reported as unverified, not failed:
    Python cannot stop a thread, so it may still finish. Only `read` tools are
    ever retried, because running anything else twice may do it twice. A tool with
    no timeout (None) runs on the caller's own thread.

ADDING A TOOL FROM AN ACTION FILE
    The same TOOL dict action_loader.py reads, with three optional keys:

        TOOL = {"name": ..., "description": ..., "parameters": ..., "handler": ...,
                "risk": "read", "timeout": 60, "retries": 1}

        registry.register_tool(module.TOOL)
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from core import outcome, permissions

READ, WORKSPACE, ACT = "read", "workspace", "act"
RISKS = (READ, WORKSPACE, ACT)

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_SECRET_RE = re.compile(r"key|token|secret|password|passcode|credential|authorization", re.I)
_MAX_HISTORY = 500
_RETRY_PAUSE = 0.5
_log_lock = threading.Lock()


class InvalidArguments(ValueError):
    """What the model sent does not fit the tool's schema."""


@dataclass(frozen=True)
class ToolResult:
    """What a call came to. ``status``: ok, failed, invalid, refused or timeout."""
    text: str                             # for the model
    status: str
    attempts: int = 0
    error: Exception | None = None
    value: Any = None                     # what the handler returned, unchanged


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[dict], Any]
    risk: str = ACT
    timeout: float | None = 60.0
    retries: int = 0

    def __post_init__(self):
        if not _NAME_RE.match(self.name or ""):
            raise ValueError(f"not a valid tool name: {self.name!r}")
        if self.risk not in RISKS:
            raise ValueError(f"{self.name}: risk must be one of {', '.join(RISKS)}")
        if not callable(self.handler):
            raise ValueError(f"{self.name}: handler is not callable")
        if not isinstance(self.parameters, dict) or \
                str(self.parameters.get("type", "")).upper() != "OBJECT":
            raise ValueError(f"{self.name}: parameters must be an OBJECT schema")

    def declaration(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


# ── Arguments ─────────────────────────────────────────────────────────────

def _coerce(value: Any, schema: dict, where: str) -> Any:
    """`value` as the schema's type. Models often send "5" for 5 or 8.0 for 8;
    those are understood. Anything that would need a guess is refused."""
    kind = str(schema.get("type") or "").upper()
    if kind == "STRING":
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise InvalidArguments(f"{where} must be text")
        value = str(value)
        options = schema.get("enum")
        if options and value not in options:
            match = next((o for o in options if str(o).lower() == value.strip().lower()), None)
            if match is None:
                raise InvalidArguments(f"{where} must be one of: {', '.join(map(str, options))}")
            value = match
        return value
    if kind in ("INTEGER", "NUMBER"):
        if isinstance(value, bool):
            raise InvalidArguments(f"{where} must be a number")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise InvalidArguments(f"{where} must be a number") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise InvalidArguments(f"{where} must be a finite number")
        if kind == "NUMBER":
            return value if isinstance(value, (int, float)) else number
        if not number.is_integer():
            raise InvalidArguments(f"{where} must be a whole number")
        return int(number)
    if kind == "BOOLEAN":
        if isinstance(value, bool):
            return value
        word = str(value).strip().lower()
        if word in ("true", "yes", "1"):
            return True
        if word in ("false", "no", "0"):
            return False
        raise InvalidArguments(f"{where} must be true or false")
    if kind == "ARRAY":
        if not isinstance(value, (list, tuple)):
            raise InvalidArguments(f"{where} must be a list")
        item = schema.get("items")
        return [_coerce(v, item, f"{where}[{i}]") for i, v in enumerate(value)] if item else list(value)
    if kind == "OBJECT":
        if not isinstance(value, dict):
            raise InvalidArguments(f"{where} must be an object")
        return validate(value, schema, where + ".") if schema.get("properties") else dict(value)
    return value


def validate(args: dict, schema: dict, prefix: str = "") -> dict:
    """The arguments a handler may receive: known names only, right types, nothing
    required missing. Raises InvalidArguments with a sentence the model can act on."""
    if not isinstance(args, dict):
        raise InvalidArguments("arguments must be an object")
    properties = schema.get("properties") or {}
    out = {}
    for name, value in args.items():
        if name in properties and value is not None:
            out[name] = _coerce(value, properties[name] or {}, prefix + name)
    missing = [prefix + n for n in schema.get("required") or [] if n not in out]
    if missing:
        unknown = [n for n in args if n not in properties]
        hint = f" (there is no argument called {', '.join(unknown)})" if unknown else ""
        raise InvalidArguments(f"missing: {', '.join(missing)}{hint}")
    return out


def redact(args: Any, limit: int = 200) -> Any:
    """Arguments as they may be written to a log: no secrets, nothing long."""
    if isinstance(args, dict):
        return {k: "[hidden]" if _SECRET_RE.search(str(k)) else redact(v, limit) for k, v in args.items()}
    if isinstance(args, (list, tuple)):
        return [redact(v, limit) for v in list(args)[:20]]
    if isinstance(args, str) and len(args) > limit:
        return args[:limit] + f"… ({len(args)} characters)"
    return args


def _is_transient(error: Exception) -> bool:
    if isinstance(error, (ConnectionError, TimeoutError)):
        return True
    return type(error).__name__ in ("ConnectTimeout", "ReadTimeout", "ConnectionError", "ChunkedEncodingError")


# ── The registry ──────────────────────────────────────────────────────────

class ToolRegistry:
    def __init__(self, *, approve: Callable[[ToolSpec, dict], bool] | None = None,
                 log_path: Path | None = None, owner: str = "", log: Callable[[str], None] = print,
                 check: Callable[[dict, dict], dict] = validate):
        self._specs: dict[str, ToolSpec] = {}
        self._approve = approve
        self._log_path = Path(log_path) if log_path else None
        self._owner = owner
        self._log = log
        self._check = check
        self._history: deque = deque(maxlen=_MAX_HISTORY)

    # -- what there is --
    def register(self, spec: ToolSpec) -> ToolSpec:
        if spec.name in self._specs:
            raise ValueError(f"a tool called {spec.name!r} is already registered")
        self._specs[spec.name] = spec
        return spec

    def register_tool(self, tool: dict, **overrides) -> ToolSpec:
        """Register an action file's TOOL dict. Its handler keeps its own signature."""
        from core.action_loader import _call_handler
        handler = tool.get("handler")
        if not callable(handler):
            raise ValueError(f"{tool.get('name')}: handler is not callable")
        fields = {"name": tool.get("name"), "description": tool.get("description") or "",
                  "parameters": tool.get("parameters") or {"type": "OBJECT", "properties": {}},
                  "handler": lambda args: _call_handler(handler, args, {}),
                  "risk": tool.get("risk", ACT), "timeout": float(tool.get("timeout", 60)),
                  "retries": int(tool.get("retries", 0))}
        fields.update(overrides)
        return self.register(ToolSpec(**fields))

    def names(self) -> list[str]:
        return list(self._specs)

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def declarations(self) -> list[dict]:
        return [s.declaration() for s in self._specs.values()]

    def history(self) -> list[dict]:
        return list(self._history)

    # -- running one --
    def run(self, name: str, args: dict | None = None) -> str:
        """Always returns text for the model; never raises."""
        return self.call(name, args).text

    def call(self, name: str, args: dict | None = None) -> ToolResult:
        """``run``, with everything that is known about how it went."""
        began = time.monotonic()
        spec = self._specs.get(name)
        if spec is None:
            result = ToolResult(outcome.failed(name, "this tool is not available to this agent"), "refused")
        else:
            try:
                clean = self._check(args or {}, spec.parameters)
            except ValueError as e:              # InvalidArguments is one
                result = ToolResult(outcome.failed(name, str(e)), "invalid", error=e)
            else:
                off = permissions.refusal(name, clean)
                if off:
                    result = ToolResult(outcome.failed(
                        name, off + " Tell the user. Do not try to get at it another way"), "refused")
                elif spec.risk == ACT and not self._approved(spec, clean):
                    result = ToolResult(
                        outcome.failed(name, "this needs the user's approval, and was not given it"), "refused")
                else:
                    result = self._attempt(spec, clean)
        self._record(name, args, result.status, result.attempts, time.monotonic() - began, spec, result.text)
        return result

    def _approved(self, spec: ToolSpec, args: dict) -> bool:
        if self._approve is None:
            return False
        try:
            return self._approve(spec, args) is True
        except Exception as e:
            self._log(f"[Tools] approval for {spec.name} failed: {e}")
            return False

    def _attempt(self, spec: ToolSpec, args: dict) -> ToolResult:
        tries = 1 + (max(0, spec.retries) if spec.risk == READ else 0)
        for attempt in range(1, tries + 1):
            box: dict = {}

            def work(box=box):
                try:
                    box["result"] = spec.handler(dict(args))
                except Exception as e:
                    box["error"] = e

            if spec.timeout is None:
                work()
            else:
                th = threading.Thread(target=work, daemon=True, name=f"tool-{spec.name}")
                th.start()
                th.join(spec.timeout)
                if th.is_alive():
                    return ToolResult(outcome.unverified(
                        spec.name, f"no answer after {spec.timeout:g} seconds; it may still be running"),
                        "timeout", attempt)
            error = box.get("error")
            if error is None:
                text = str(box.get("result") or "Done.")
                status = "failed" if text.startswith(f"status={outcome.FAILED} ") else "ok"
                return ToolResult(text, status, attempt, value=box.get("result"))
            if attempt < tries and _is_transient(error):
                time.sleep(_RETRY_PAUSE * attempt)
                continue
            return ToolResult(outcome.failed(spec.name, f"{type(error).__name__}: {error}"), "failed", attempt,
                              error=error)
        raise AssertionError("unreachable")

    def _record(self, name, args, status, attempts, seconds, spec, result) -> None:
        entry = {"t": round(time.time(), 3), "owner": self._owner, "tool": name,
                 "risk": spec.risk if spec else "", "args": redact(args or {}), "status": status,
                 "attempts": attempts, "seconds": round(seconds, 3)}
        if status != "ok":
            entry["reason"] = str(result)[:300]
        self._history.append(entry)
        if self._log_path is None:
            return
        try:
            with _log_lock:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        except OSError as e:
            self._log(f"[Tools] run log could not be written: {e}")
