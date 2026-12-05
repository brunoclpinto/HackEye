"""The ``decision`` pass settings: ``model`` ``rule`` | ``learned``, the weights and the thresholds (v26.4.8).

``learned`` reads ``HACKEYE_DECISION_WEIGHTS`` (the per-fold weights of ``learned/decision/fold_eval.py`` of HackEye-Models, and the tests' way to
see no weights) before ``decision.weights``. Without a readable file the pass falls back to ``rule`` and says why in
``fallback`` (also logged). Heads are cached by path and mtime.
"""

# ruff: noqa: E501

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from engine.decision.head import DecisionHead, load_head

log = logging.getLogger("hackeye.decision")
WEIGHTS_ENV = "HACKEYE_DECISION_WEIGHTS"

__all__ = ["DEFAULTS", "WEIGHTS_ENV", "DecisionPass", "settings"]

DEFAULTS: dict[str, Any] = {
    "model": "rule",
    "weights": "/hackeye-models/Decision-HackEye26.4.8.pt",
    "thresholds": {"beep": 0.0, "speak": 0.0},
}
_HEADS: dict[str, DecisionHead] = {}


def settings(cfg: dict[str, Any] | None) -> dict[str, Any]:
    out = {**DEFAULTS, **(cfg or {})}
    out["thresholds"] = {**DEFAULTS["thresholds"], **((cfg or {}).get("thresholds") or {})}
    return out


class DecisionPass:
    """One run's decision settings and the loaded head (``head`` is None under ``rule`` and after a fallback)."""

    def __init__(self, cfg: dict[str, Any] | None) -> None:
        self.cfg = settings(cfg)
        self.head: DecisionHead | None = None
        self.model_active = "rule"
        self.fallback: str | None = None
        self.seen: dict[
            int, int
        ] = {}  # image track id -> frames it was in the output so far (the ``ageFrames`` feature)
        model = str(self.cfg["model"])
        if model == "learned":
            self._load()
        elif model != "rule":
            raise ValueError(f"decision.model must be 'rule' or 'learned', not {self.cfg['model']!r}")

    @property
    def on(self) -> bool:
        return self.head is not None

    def _load(self) -> None:
        path = Path(os.environ.get(WEIGHTS_ENV) or str(self.cfg["weights"]))
        try:
            key = f"{path}:{path.stat().st_mtime_ns}"
            if key not in _HEADS:
                _HEADS[key] = load_head(path)
            self.head = _HEADS[key]
            self.model_active = "learned"
        except (OSError, ValueError, KeyError) as exc:
            self.fallback = f"decision.model 'learned' needs weights {path}: {exc}; using 'rule'"
            log.warning(self.fallback)

    def decide(self, x: Any) -> tuple[list[bool], list[bool]]:
        """``(collision, speak)`` per raw feature row (only with ``on``)."""
        assert self.head is not None
        return self.head.decide(x, self.cfg["thresholds"])

    def doc(self) -> dict[str, Any]:
        """The ``decisionSettings`` of the hazards doc (written only when ``model`` is not ``rule``)."""
        return {
            **self.cfg,
            "modelActive": self.model_active,
            "fallback": self.fallback,
            "weightsFile": None if self.head is None else self.head.name,
        }
