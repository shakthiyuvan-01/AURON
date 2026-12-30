"""Finds tools in a folder of Python files, one tool per file.

A file in ``actions/`` describes its tool in a module-level ``TOOL`` dict whose
``handler`` is the function to call. A file in ``plugins/`` uses ``PLUGIN`` and a
function called ``run``. A broken file is skipped with the reason, and never stops
the others.
"""
from __future__ import annotations

import importlib.util
import inspect
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterable

Log = Callable[[str], None]


@dataclass
class ActionRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=dict)
    handler: Callable | None = None
    valid: bool = False
    error: str = ""


def _validate(module: Any, filename: str) -> ActionRecord:
    """What the file offers, or an invalid record that says what is wrong with it."""
    tool = getattr(module, "TOOL", None)
    if tool is None:
        tool = getattr(module, "PLUGIN", None)
    fallback = Path(filename).stem
    if not isinstance(tool, dict):
        return ActionRecord(fallback, error="No module-level TOOL or PLUGIN dict")
    name, description = tool.get("name"), tool.get("description")
    parameters = tool.get("parameters", {"type": "OBJECT", "properties": {}})
    handler = tool.get("handler") or getattr(module, "run", None)
    problem = ""
    if not isinstance(name, str) or not name.isidentifier():
        problem = "name must be an identifier: letters, digits and underscores"
    elif not isinstance(description, str) or not description.strip():
        problem = "description is missing"
    elif not isinstance(parameters, dict) or str(parameters.get("type")).upper() != "OBJECT":
        problem = "parameters must have the type OBJECT"
    elif not callable(handler):
        problem = "handler is missing or not a function"
    if problem:
        return ActionRecord(name if isinstance(name, str) else fallback, error=problem)
    return ActionRecord(name, description, parameters, handler, valid=True)


def _call_handler(handler: Callable, args: dict, context: dict) -> Any:
    """Calls ``handler`` with the arguments and those ``context`` values it takes."""
    accepted = inspect.signature(handler).parameters
    if any(p.kind is p.VAR_KEYWORD for p in accepted.values()):
        extra = dict(context)
    else:
        extra = {key: value for key, value in context.items() if key in accepted}
    first, *others = accepted
    for name in others:
        parameter = accepted[name]
        if parameter.default is parameter.empty and parameter.kind in (parameter.POSITIONAL_OR_KEYWORD,
                                                                      parameter.KEYWORD_ONLY):
            extra.setdefault(name, None)
    if "parameters" in accepted:
        return handler(parameters=args, **extra)
    extra.pop(first, None)
    return handler(args, **extra)


class ActionRegistry:
    """The usable tools of one folder."""

    def __init__(self, records: dict[str, ActionRecord], logger: Log = print):
        self._records, self._log = records, logger

    def names(self) -> set[str]:
        return set(self._records)

    def has(self, name: str) -> bool:
        return name in self._records

    def get_tool_declarations(self) -> list[dict]:
        return [{"name": r.name, "description": r.description, "parameters": r.parameters}
                for r in self._records.values()]

    def run(self, name: str, args: dict, **context) -> str:
        """The tool's reply. A crash becomes a sentence."""
        record = self._records.get(name)
        if record is None or record.handler is None:
            return f"Tool '{name}' is not available."
        try:
            return str(_call_handler(record.handler, dict(args or {}), context) or "Done.")
        except Exception as error:
            self._log(f"[Tools] {name} crashed: {type(error).__name__}: {error}")
            return f"Tool '{name}' failed: {error}"


def _load(path: Path) -> ModuleType:
    """The file as a module, called folder.file. An already loaded one is reused."""
    name = f"{path.parent.name}.{path.stem}"
    known = sys.modules.get(name)
    if known is not None and getattr(known, "__file__", None) and Path(known.__file__) == path:
        return known
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("not a Python file")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def discover_actions(folder: Path | str, reserved: Iterable[str] = (), logger: Log = print) -> ActionRegistry:
    """Every tool in ``folder``. Names in ``reserved`` belong to AURON and are refused."""
    taken, found = set(reserved), {}
    for path in sorted(Path(folder).glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            module = _load(path)
        except Exception as error:
            logger(f"[Tools] {path.name} rejected: {type(error).__name__}: {error}")
            continue
        if not hasattr(module, "TOOL") and not hasattr(module, "PLUGIN"):
            continue                    # a helper module, not a tool
        record = _validate(module, path.name)
        if record.valid and record.name in taken:
            record = ActionRecord(record.name, error=f"the name {record.name!r} is already used")
        if not record.valid:
            logger(f"[Tools] {path.name} rejected: {record.error}")
            continue
        taken.add(record.name)
        found[record.name] = record
    return ActionRegistry(found, logger)
