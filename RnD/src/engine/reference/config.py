"""``common/config/reference.json`` loader."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from engine.core.paths import find_common_dir

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["load_config"]


def load_config(path: Path | None = None) -> dict[str, Any]:
    with open(path or (find_common_dir() / "config" / "reference.json")) as f:
        cfg: dict[str, Any] = json.load(f)
    return cfg
