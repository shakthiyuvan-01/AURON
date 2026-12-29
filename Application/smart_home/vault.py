"""Keeps smart home logins unreadable in the database.

The key sits in its own file, so a copied database alone gives nothing away.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def _key(file: Path) -> bytes:
    file.parent.mkdir(parents=True, exist_ok=True)
    try:   # "x" semantics: never replace a key, because old logins would be lost
        handle = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return file.read_bytes().strip()
    with os.fdopen(handle, "wb") as out:
        key = Fernet.generate_key()
        out.write(key)
    return key


class Vault:
    def __init__(self, key_file: Path):
        self._box = Fernet(_key(Path(key_file)))

    def seal(self, login: dict) -> str:
        return self._box.encrypt(json.dumps(login).encode()).decode()

    def unseal(self, sealed: str) -> dict:
        """The login, or {} if it was sealed with another key. The driver then asks for it again."""
        try:
            return json.loads(self._box.decrypt(sealed.encode()))
        except (InvalidToken, ValueError):
            print("[SmartHome] A saved login can't be read with this key. Connect the device again.")
            return {}
