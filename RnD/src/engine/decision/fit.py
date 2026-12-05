"""Fitting the decision head in numpy (v26.4.8): the fine-tune of the review folds and of the Lab's Retrain.

The distillation on the Lab rows (hundreds of thousands) runs in torch on the GPU (``learned/decision/train.py`` of HackEye-Models) and ends in the
same layout; everything after it (a few thousand review rows) is this module: Adam on a masked, weighted binary cross entropy per
output, an L2 pull towards the starting weights (``l2sp``, so the rules the head started from are not forgotten where the reviews
say nothing), full-batch or mini-batch, seeded: the same inputs give the same weights. numpy only.
"""

# ruff: noqa: E501

from __future__ import annotations

import itertools
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.decision.features import N_INPUT
from engine.decision.head import OUTPUTS

F32 = npt.NDArray[np.float32]

__all__ = ["HIDDEN", "adam_fit", "forward", "init_params", "weighted_bce"]

HIDDEN: tuple[int, ...] = (64, 32)


def init_params(seed: int = 0, hidden: tuple[int, ...] = HIDDEN) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    dims = (N_INPUT, *hidden, len(OUTPUTS))
    ws = [(rng.standard_normal((a, b)) * np.sqrt(2.0 / a)).astype(np.float32) for a, b in itertools.pairwise(dims)]
    bs = [np.zeros(b, dtype=np.float32) for b in dims[1:]]
    return {"w": ws, "b": bs}


def forward(params: dict[str, Any], x: F32) -> tuple[F32, list[F32]]:
    """Logits and the layer inputs (for the backward pass)."""
    acts = [x]
    h = x
    n = len(params["w"])
    for i in range(n):
        h = h @ params["w"][i] + params["b"][i]
        if i < n - 1:
            h = np.maximum(h, 0.0)
        acts.append(h)
    return h, acts


def weighted_bce(logits: F32, y: F32, m: F32) -> float:
    """Mean masked BCE with logits (``m`` = weight, 0 = no label)."""
    z = logits.astype(np.float64)
    loss = np.maximum(z, 0) - z * y + np.log1p(np.exp(-np.abs(z)))
    return float((loss * m).sum() / max(float(m.sum()), 1e-9))


def adam_fit(
    params: dict[str, Any],
    x: F32,
    y: F32,
    m: F32,
    *,
    epochs: int = 200,
    lr: float = 3e-3,
    batch: int = 0,
    l2sp: float = 0.0,
    anchor: dict[str, Any] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Fit ``params`` (model input ``x`` ``(N, N_INPUT)``, see ``features.model_input``) to ``y`` ``(N, 3)`` with weights ``m`` ``(N, 3)`` (0 where an output has no
    label). ``l2sp`` * ||theta - anchor||^2 pulls towards ``anchor`` (default: the starting ``params``). ``batch`` 0 = full batch.
    Returns new params; the input is left alone."""
    p = {"w": [w.copy() for w in params["w"]], "b": [b.copy() for b in params["b"]]}
    a = anchor if anchor is not None else {"w": [w.copy() for w in params["w"]], "b": [b.copy() for b in params["b"]]}
    n = len(x)
    if n == 0:
        return p
    rng = np.random.default_rng(seed)
    nl = len(p["w"])
    mw = [np.zeros_like(w) for w in p["w"]]
    vw = [np.zeros_like(w) for w in p["w"]]
    mb = [np.zeros_like(b) for b in p["b"]]
    vb = [np.zeros_like(b) for b in p["b"]]
    t = 0
    bsz = n if batch <= 0 else min(batch, n)
    norm = np.maximum(m.sum(axis=0, keepdims=True), 1.0)  # per output, over the whole set
    for _ in range(epochs):
        order = rng.permutation(n) if bsz < n else np.arange(n)
        for s in range(0, n, bsz):
            idx = order[s : s + bsz]
            logits, acts = forward(p, x[idx])
            prob = 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))
            g = ((prob - y[idx]) * m[idx] / norm * (n / len(idx))).astype(np.float32)  # d loss / d logits
            g = g / len(OUTPUTS)
            t += 1
            for i in range(nl - 1, -1, -1):
                gw = acts[i].T @ g + 2.0 * l2sp * (p["w"][i] - a["w"][i])
                gb = g.sum(axis=0) + 2.0 * l2sp * (p["b"][i] - a["b"][i])
                if i > 0:
                    g = (g @ p["w"][i].T) * (acts[i] > 0)
                for arr, mo, ve, grad in ((p["w"], mw, vw, gw), (p["b"], mb, vb, gb)):
                    mo[i] = 0.9 * mo[i] + 0.1 * grad
                    ve[i] = 0.999 * ve[i] + 0.001 * grad * grad
                    arr[i] = arr[i] - lr * (mo[i] / (1 - 0.9**t)) / (np.sqrt(ve[i] / (1 - 0.999**t)) + 1e-8)
    return p
