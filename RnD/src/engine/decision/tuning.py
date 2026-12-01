"""Fine-tuning pieces of the decision head (v26.4.8), numpy only: targets of the Lab rows and of the review rows, the rehearsal
set, one fine-tune, the thresholds. Shared by ``train.py`` (the GPU container), ``fold_eval.py`` and the Lab's Retrain stage.

Rows are the ``X`` / target columns of ``learned/decision/extract_rows.py`` of HackEye-Models (``src/engine/decision/README.md``). Only the **danger
rows** (``yDanger == 1``, the rules' role) are used: the pass only decides those.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from engine.decision import fit
from engine.decision.features import column_stats, model_input
from engine.decision.head import DecisionHead, head_from_params, load_head, write_weights

if TYPE_CHECKING:
    from pathlib import Path

Arr = npt.NDArray[Any]

# defaults of the review fine-tune (fixed, not tuned on the held-out folds; see the README)
FT = {"epochs": 150, "lr": 2e-3, "l2sp": 3e-3, "replayWeight": 0.3, "balance": True, "seed": 0}
THRESHOLD_GRID = tuple(round(0.2 + 0.05 * i, 2) for i in range(13))  # 0.20 .. 0.80
AUX_WEIGHT = 0.5  # the course label's weight next to the beep / speak targets in the distillation


def load_npz(path: Path) -> dict[str, Arr]:
    with np.load(path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files if k != "meta"}


def danger(a: dict[str, Arr]) -> dict[str, Arr]:
    """The rows of a row file whose rule role is danger."""
    keep = a["yDanger"] == 1
    return {k: v[keep] for k, v in a.items() if len(v) == len(keep)}


def lab_targets(a: dict[str, Arr]) -> tuple[Arr, Arr]:
    """``(y, m)`` ``(N, 3)`` of the distillation: the rules' collision and speak, the course label (aux, where known)."""
    n = len(a["X"])
    y = np.zeros((n, 3), np.float32)
    m = np.zeros((n, 3), np.float32)
    y[:, 0], y[:, 1] = a["yCollision"], a["ySpeak"]
    m[:, 0], m[:, 1] = 1.0, 1.0
    c = a["cCourse"]
    y[:, 2] = c == 1
    m[:, 2] = (c >= 0) * AUX_WEIGHT
    return y, m


def review_targets(a: dict[str, Arr]) -> tuple[Arr, Arr]:
    """``(y, m)`` of the review rows: beep from ``rBeep``, speak from ``rSpeak`` (mask 0 where there is no review of that kind)."""
    n = len(a["X"])
    y = np.zeros((n, 3), np.float32)
    m = np.zeros((n, 3), np.float32)
    for k, col in ((0, "rBeep"), (1, "rSpeak")):
        v = a[col]
        y[:, k] = v == 1
        m[:, k] = v >= 0
    return y, m


def stack(parts: list[dict[str, Arr]]) -> dict[str, Arr]:
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]} if parts else {}


def make_replay(a: dict[str, Arr], n: int, seed: int = 0) -> dict[str, Arr]:
    """A stratified sample of ``n`` danger rows with the rules' decisions as targets: what the fine-tune must not forget
    (``X``, ``y``, ``m``). Strata: beep x speak."""
    y, m = lab_targets(a)
    rng = np.random.default_rng(seed)
    key = (y[:, 0] * 2 + y[:, 1]).astype(int)
    take: list[Arr] = []
    for k in np.unique(key):
        idx = np.flatnonzero(key == k)
        take.append(rng.choice(idx, size=min(len(idx), max(1, n // 4)), replace=False))
    sel = np.sort(np.concatenate(take))
    return {"X": a["X"][sel].astype(np.float32), "y": y[sel], "m": m[sel]}


def finetune(
    params: dict[str, Any],
    mu: Arr,
    sd: Arr,
    rev: dict[str, Arr],
    replay: dict[str, Arr] | None,
    hp: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fine-tune ``params`` on the review rows ``rev`` (``X``, ``y``, ``m``) with the replay rows mixed in at a lower weight and an
    L2 pull towards the start. Deterministic."""
    h = {**FT, **(hp or {})}
    xs = [model_input(rev["X"], mu, sd)]
    ys = [rev["y"]]
    ms = [balanced(rev["y"], rev["m"]) if h["balance"] else rev["m"]]
    if replay is not None and len(replay["X"]):
        xs.append(model_input(replay["X"], mu, sd))
        ys.append(replay["y"])
        ms.append(replay["m"] * float(h["replayWeight"]))
    return fit.adam_fit(
        params,
        np.concatenate(xs).astype(np.float32),
        np.concatenate(ys).astype(np.float32),
        np.concatenate(ms).astype(np.float32),
        epochs=int(h["epochs"]),
        lr=float(h["lr"]),
        l2sp=float(h["l2sp"]),
        seed=int(h["seed"]),
    )


def balanced(y: Arr, m: Arr) -> Arr:
    """``m`` with the weight of each output's negative review rows raised so that, per output, the negatives weigh as much in total as
    the positives (reviews are mostly "correct": 122 beep positives against 9 negatives; unbalanced, the fine-tune never learns the
    few verdicts that remove something). No free parameter."""
    out = m.copy()
    for k in range(2):
        pos = float(((y[:, k] > 0.5) & (m[:, k] > 0)).sum())
        neg = float(((y[:, k] <= 0.5) & (m[:, k] > 0)).sum())
        if pos > 0 and neg > 0:
            out[(y[:, k] <= 0.5) & (m[:, k] > 0), k] *= pos / neg
    return out


def f1(pred: Arr, truth: Arr) -> float:
    tp = float((pred & truth).sum())
    fp = float((pred & ~truth).sum())
    fn = float((~pred & truth).sum())
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def choose_thresholds(
    head: DecisionHead,
    val: dict[str, Arr] | None,
    rev: dict[str, Arr] | None,
) -> dict[str, float]:
    """Per output, the threshold on the probability that maximises F1 on the validation recordings (the rules' decisions) plus F1 on
    the review rows (the user's verdicts), equally weighted. ``val`` / ``rev`` are ``{X, y, m}`` dicts. Never the held-out fixture."""
    out: dict[str, float] = {}
    sets = []
    for d in (val, rev):
        if d is not None and len(d["X"]):
            sets.append((d, head.probs(d["X"])))
    for k, name in ((0, "beep"), (1, "speak")):
        best, best_t = -1.0, 0.5
        for t in THRESHOLD_GRID:
            score, n = 0.0, 0
            for d, p in sets:
                sel = d["m"][:, k] > 0
                if sel.sum() == 0 or (d["y"][sel, k] > 0.5).sum() == 0:
                    continue
                score += f1(p[sel, k] >= t, d["y"][sel, k] > 0.5)
                n += 1
            score = score / n if n else 0.0
            if score > best + 1e-9:
                best, best_t = score, t
        out[name] = best_t
    return out


def build_head(params: dict[str, Any], mu: Arr, sd: Arr, meta: dict[str, Any]) -> DecisionHead:
    return head_from_params(params, mu, sd, meta)


def save(path: Path, params: dict[str, Any], mu: Arr, sd: Arr, meta: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_weights(path, params["w"], params["b"], mu, sd, meta)


def load_params(path: Path) -> tuple[dict[str, Any], Arr, Arr, dict[str, Any]]:
    """``(params, mu, sd, meta)`` of a weights file."""
    h = load_head(path)
    return {"w": [w.copy() for w in h.w], "b": [b.copy() for b in h.b]}, h.mu, h.sd, h.meta


def decisions(head: DecisionHead, x: Arr, thr: dict[str, float] | None = None) -> tuple[Arr, Arr]:
    b, s = head.decide(x, thr)
    return np.array(b, dtype=bool), np.array(s, dtype=bool)


def review_counts(a: dict[str, Arr], beep: Arr, speak: Arr) -> dict[str, int]:
    """Row-level tally of decisions ``beep`` / ``speak`` (bool per row) against the review labels: kept = verdict correct and the
    head decides yes; wrong = verdict remove / incorrect and the head still decides yes."""
    out: dict[str, int] = {}
    for col, dec, name in (("rBeep", beep, "beep"), ("rSpeak", speak, "speak")):
        v = a[col]
        out[f"{name}Pos"] = int((v == 1).sum())
        out[f"{name}Kept"] = int(((v == 1) & dec).sum())
        out[f"{name}Neg"] = int((v == 0).sum())
        out[f"{name}WrongSaid"] = int(((v == 0) & dec).sum())
    return out


def dump_json(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")


__all__ = [
    "AUX_WEIGHT",
    "FT",
    "balanced",
    "build_head",
    "choose_thresholds",
    "column_stats",
    "danger",
    "decisions",
    "dump_json",
    "f1",
    "finetune",
    "lab_targets",
    "load_npz",
    "load_params",
    "make_replay",
    "review_counts",
    "review_targets",
    "save",
    "stack",
]
