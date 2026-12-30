"""Make the arguments the AI sent match what the tool declared.

Models send 5 where a tool declares text, "true" where it declares a switch and
"3" where it declares a number. Tools read their arguments directly, so many of
them crashed on that. Fitting the arguments once, before any tool runs, keeps
every tool simple and gives the AI a sentence it can act on when a value is
unusable.
"""
from __future__ import annotations

import json
from typing import Any

_TRUE, _FALSE = {"true", "yes", "1", "on"}, {"false", "no", "0", "off", ""}


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list) and not any(isinstance(v, (list, dict)) for v in value):
        return ", ".join(_text(v) for v in value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _switch(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    word = _text(value).strip().lower()
    if word not in _TRUE | _FALSE:
        raise ValueError
    return word in _TRUE


def _number(value: Any) -> float:
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError
    return number


def _object(value: Any) -> dict:
    if isinstance(value, str):
        value = json.loads(value or "{}")
    if not isinstance(value, dict):
        raise ValueError
    return value


_KINDS = {
    "STRING": (_text, "text"),
    "BOOLEAN": (_switch, "true or false"),
    "INTEGER": (lambda v: int(_number(v)), "a whole number"),
    "NUMBER": (lambda v: v if type(v) in (int, float) else _number(v), "a number"),
    "ARRAY": (lambda v: v if isinstance(v, list) else [v], "a list"),
    "OBJECT": (_object, "an object"),
}


def fit(parameters: dict | None, args: dict) -> dict:
    """``args`` in the types ``parameters`` (a tool's schema) declares.

    Empty values are left out, undeclared ones are passed on as they are.
    Raises ValueError with a sentence for the AI when a value cannot be used.
    """
    declared = (parameters or {}).get("properties") or {}
    fitted = {}
    for name, value in args.items():
        if value is None:
            continue
        kind = str((declared.get(name) or {}).get("type") or "").upper()
        if kind in _KINDS:
            convert, wanted = _KINDS[kind]
            try:
                value = convert(value)
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f"'{name}' must be {wanted}. Nothing was done; call the tool again.") from None
        fitted[name] = value
    return fitted


def fit_call(declarations: list[dict], tool: str, args: dict) -> dict:
    """``fit`` for a tool in the list the AI was given."""
    for declaration in declarations:
        if declaration.get("name") == tool:
            return fit(declaration.get("parameters"), args)
    return dict(args)
