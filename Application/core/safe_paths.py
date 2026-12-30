"""Paths that come from an AI reply, a download or an archive."""
from __future__ import annotations

from pathlib import Path


def inside(root: Path | str, relative: str) -> Path:
    """``root / relative``, or ValueError when that would leave ``root``."""
    base = Path(root).resolve()
    target = (base / str(relative).replace("\\", "/")).resolve()
    if target == base or base not in target.parents:
        raise ValueError(f"{relative!r} is outside the project folder")
    return target
