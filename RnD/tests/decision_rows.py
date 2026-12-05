"""Synthetic decision rows for the tests (shared by tests/engine/decision/test_tuning.py and tests/lab/test_decision_retrain.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from engine.decision import item_features


def make_rows(n: int, seed: int, split: str, fold: str) -> dict[str, Any]:
    """Danger rows whose rule beep is "close and in the lane" and whose speak is 1 except when very close; some non-danger rows."""
    rng = np.random.default_rng(seed)
    rows: list[Any] = []
    for _ in range(n):
        h: dict[str, Any] = {
            "group": "moving",
            "moving": True,
            "bbox": [0.4, 0.2, 0.5, 0.6],
            "distanceM": float(rng.uniform(1, 15)),
            "stepsTo": 0.0,
            "lateralM": float(rng.uniform(-2, 2)),
            "closingMps": float(rng.uniform(0, 3)),
            "latVelMps": 0.0,
            "areaFrac": 0.01,
        }
        h["stepsTo"] = h["distanceM"] / 0.7
        rows.append(item_features(h, {"speedMps": 1.2, "stationary": False}, None, int(rng.integers(0, 50))))
    x = np.array(rows, np.float32)
    d, lat = x[:, 0], x[:, 2]
    coll = (d < 6) & (np.abs(lat) < 0.9)
    return {
        "X": x,
        "frame": np.arange(n, dtype=np.int32),
        "fold": np.array([fold] * n, dtype="U64"),
        "split": np.array([split] * n, dtype="U64"),
        "yCollision": coll.astype(np.int8),
        "yDanger": (rng.random(n) < 0.8).astype(np.int8),
        "ySpeak": (~(d < 2)).astype(np.int8),
        "cCourse": np.where(rng.random(n) < 0.5, (np.abs(lat) < 1.0).astype(np.int8), -1).astype(np.int8),
        "rBeep": np.full(n, -1, np.int8),
        "rSpeak": np.full(n, -1, np.int8),
    }


def write_rows(root: Path) -> None:
    (root / "lab").mkdir(parents=True)
    for name, split, seed in (("A", "train", 1), ("B", "train", 2), ("C", "val", 3)):
        np.savez_compressed(root / "lab" / f"{name}.npz", **make_rows(300, seed, split, name))
    revs = []
    for k, fold in enumerate(("f1", "f2", "f3")):
        a = make_rows(60, 10 + k, "review", fold)
        # the user says: the beep of items within 3 m is wrong, speech of the others is fine
        a["rBeep"] = np.where(a["yCollision"] == 1, (a["X"][:, 0] > 3).astype(np.int8), -1).astype(np.int8)
        a["rSpeak"] = np.where(a["ySpeak"] == 1, 1, -1).astype(np.int8)
        a["yDanger"][:] = 1
        revs.append(a)
    np.savez_compressed(root / "reviews.npz", **{k: np.concatenate([r[k] for r in revs]) for k in revs[0]})
