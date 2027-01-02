"""Packages that are slow to import, loaded when they are first used."""
from __future__ import annotations

import importlib
import importlib.util
import threading
from types import ModuleType
from typing import Any, Callable


def installed(name: str) -> bool:
    """Whether ``name`` could be imported, without importing it."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


class LazyModule:
    """Stands in for a module. ``prepare(module)`` runs once, right after the import."""

    def __init__(self, name: str, prepare: Callable[[ModuleType], None] | None = None):
        self.__dict__.update(_name=name, _prepare=prepare, _module=None, _guard=threading.RLock())

    def _load(self) -> ModuleType:
        with self._guard:
            if self._module is None:
                module = importlib.import_module(self._name)
                if self._prepare is not None:
                    self._prepare(module)
                self.__dict__["_module"] = module
            return self._module

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._load(), attribute)

    def __setattr__(self, attribute: str, value: Any) -> None:
        setattr(self._load(), attribute, value)
