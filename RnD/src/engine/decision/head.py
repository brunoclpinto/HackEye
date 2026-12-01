"""The decision head (v26.4.8): a small MLP with three outputs, numpy inference only.

Outputs (logits): 0 **beep** (``Item.collision``), 1 **speak** (``Item.speak``), 2 **course** (auxiliary: the offline course label,
used by the training only; it is not read by the pass). Each of the first two has a threshold on its probability, stored in the
weights' ``meta`` (``thresholds``) and overridable by the config.

The weights file is a pickle-free numpy ``.npz`` archive kept under the ``.pt`` name of the plan, like ``Tracks-HackEye26.4.6.pt``:
``n``, ``w<i>`` / ``b<i>`` (ReLU between layers, linear output), ``mu`` / ``sd`` (the raw columns' mean / std) and ``meta`` (JSON).
"""

# ruff: noqa: E501

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.decision.features import FEATURES, N_FEATURES, N_INPUT, model_input

if TYPE_CHECKING:
    from collections.abc import Sequence

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]

__all__ = ["OUTPUTS", "DecisionHead", "head_from_params", "load_head", "write_weights"]

OUTPUTS: tuple[str, ...] = ("beep", "speak", "course")
DEFAULT_THRESHOLDS = {"beep": 0.5, "speak": 0.5}


def _sigmoid(z: F64) -> F64:
    return np.asarray(1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0))), dtype=np.float64)


class DecisionHead:
    """Weights + thresholds of one trained head."""

    def __init__(
        self,
        ws: Sequence[F32],
        bs: Sequence[F32],
        mu: F32,
        sd: F32,
        meta: dict[str, Any],
        name: str = "",
    ) -> None:
        self.name = name
        self.meta = meta
        if int(meta.get("nFeatures", N_FEATURES)) != N_FEATURES or list(meta.get("features", FEATURES)) != list(
            FEATURES
        ):
            raise ValueError(f"{name}: feature layout {meta.get('nFeatures')} != {N_FEATURES} (retrain the head)")
        self.w = [np.asarray(w, dtype=np.float32) for w in ws]
        self.b = [np.asarray(b, dtype=np.float32) for b in bs]
        self.mu = np.asarray(mu, dtype=np.float32)
        self.sd = np.asarray(sd, dtype=np.float32)
        if self.w[0].shape[0] != N_INPUT or self.w[-1].shape[1] != len(OUTPUTS):
            raise ValueError(f"{name}: network shape {self.w[0].shape} .. {self.w[-1].shape} does not fit the head")
        self.thresholds = {**DEFAULT_THRESHOLDS, **{k: float(v) for k, v in (meta.get("thresholds") or {}).items()}}

    @property
    def n_params(self) -> int:
        return int(sum(w.size + b.size for w, b in zip(self.w, self.b, strict=True)))

    def logits(self, x: F32) -> F32:
        """Raw features ``(N, N_FEATURES)`` -> ``(N, 3)`` logits."""
        h: npt.NDArray[Any] = model_input(x, self.mu, self.sd)
        for i, (w, b) in enumerate(zip(self.w, self.b, strict=True)):
            h = h @ w + b
            if i < len(self.w) - 1:
                h = np.maximum(h, 0.0)
        return np.asarray(h, dtype=np.float32)

    def probs(self, x: F32) -> F64:
        """``(N, 3)`` probabilities (beep, speak, course)."""
        if len(x) == 0:
            return np.zeros((0, len(OUTPUTS)))
        return _sigmoid(self.logits(x).astype(np.float64))

    def decide(self, x: F32, thresholds: dict[str, float] | None = None) -> tuple[list[bool], list[bool]]:
        """``(collision, speak)`` of each raw feature row. ``thresholds`` entries that are 0 or missing mean the weights' own."""
        thr = dict(self.thresholds)
        for k, v in (thresholds or {}).items():
            if v and float(v) > 0.0:
                thr[k] = float(v)
        p = self.probs(x)
        return [bool(v) for v in p[:, 0] >= thr["beep"]], [bool(v) for v in p[:, 1] >= thr["speak"]]


def write_weights(
    path: str | Path,
    ws: Sequence[npt.NDArray[Any]],
    bs: Sequence[npt.NDArray[Any]],
    mu: npt.NDArray[Any],
    sd: npt.NDArray[Any],
    meta: dict[str, Any],
) -> None:
    """Write a weights file; the feature layout is stamped into ``meta``."""
    arrs: dict[str, Any] = {"n": np.array(len(ws))}
    for i, (w, b) in enumerate(zip(ws, bs, strict=True)):
        arrs[f"w{i}"] = np.asarray(w, dtype=np.float32)
        arrs[f"b{i}"] = np.asarray(b, dtype=np.float32)
    arrs["mu"] = np.asarray(mu, dtype=np.float32)
    arrs["sd"] = np.asarray(sd, dtype=np.float32)
    stamp = {**meta, "nFeatures": N_FEATURES, "features": list(FEATURES), "outputs": list(OUTPUTS)}
    arrs["meta"] = np.array(json.dumps(stamp, sort_keys=True))
    with Path(path).open("wb") as fh:  # a file object: numpy does not append ".npz" to the name
        np.savez(fh, **arrs)


def head_from_params(params: dict[str, Any], mu: F32, sd: F32, meta: dict[str, Any], name: str = "") -> DecisionHead:
    return DecisionHead(params["w"], params["b"], mu, sd, meta, name)


def load_head(path: str | Path) -> DecisionHead:
    """Read a weights file (raises OSError / ValueError / KeyError when missing or malformed)."""
    p = Path(path)
    with np.load(p, allow_pickle=False) as z:
        n = int(z["n"])
        meta = json.loads(str(z["meta"]))
        return DecisionHead(
            [z[f"w{i}"] for i in range(n)], [z[f"b{i}"] for i in range(n)], z["mu"], z["sd"], meta, p.name
        )
