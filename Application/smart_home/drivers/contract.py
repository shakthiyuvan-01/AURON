"""What AURON expects from a smart home driver."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, NamedTuple

from ..changes import Applied, Change


class LoginField(NamedTuple):
    key: str
    label: str
    hint: str = ""
    secret: bool = False
    required: bool = False


class Driver(ABC):
    key: str
    name: str
    login: tuple[LoginField, ...] = ()
    simulated = False     # True: nothing real is contacted

    def clean_login(self, typed: dict[str, Any]) -> dict[str, str]:
        """Keep this brand's own fields, trimmed, and insist on the required ones."""
        kept = {f.key: str(typed.get(f.key) or "").strip() for f in self.login}
        missing = [f.label for f in self.login if f.required and not kept[f.key]]
        if missing:
            raise ValueError(f"{self.name} needs: {', '.join(missing)}.")
        return kept

    def account_name(self, login: dict[str, str]) -> str:
        return self.name

    @abstractmethod
    def scan(self, login: dict[str, str]) -> list[dict[str, Any]]:
        """Devices on this account, as the dicts SmartHomeStorage saves."""

    @abstractmethod
    def apply(self, device: dict[str, Any], login: dict[str, str], change: Change) -> Applied:
        """Do one change. Raise if the device did not accept it."""
