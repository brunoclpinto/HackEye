"""v26.5.20 (W3): scoring a variant pass against the LiDAR hindsight truth (``hindsight.py``).

A variant hazard is paired with a c1 hazard by the geometric pairing of ``sensor_ab`` (same class, bearing within 8 deg, boxes overlap, greedy
one-to-one, the distance is not used), the c1 hazard's hindsight distance ``T`` is its truth: ``dev = |variant distance - T|``. Objects without a
truth value (``T`` missing) and ``T`` > 30 m are not scored; ``coverage`` says how many there are. Kinds: ``static`` (0) and ``feature`` (1) are
both "static" in the tables (a ground feature is static), ``mover`` (2) = person / rider / vehicle.

Pure helpers (``hpairs``, ``band_stats``, ``paired_dev_diff``) need no Lab and are unit-tested; ``load_truth`` reads ``/debug/lab/hindsight/<rec>.npz``."""

from __future__ import annotations

import statistics as stats
from pathlib import Path
from typing import Any

import numpy as np

HIND = Path("/debug/lab/hindsight")
BANDS = ((0, 3), (3, 6), (6, 10), (10, 20), (20, 30))
MAX_T = 30.0
NEAR_M = 6.0
STATIC, FEATURE, MOVER = 0, 1, 2
Pair = tuple[Any, float, float, int, int, float, float | None]  # key, T, variant m, kind, src, c1 m, plane scale in effect (ego.depthScale)


def load_truth(rec: str, root: Path = HIND) -> dict[tuple[int, int], tuple[float, int, int, float]]:
    """{(frame index, c1 track id): (T, kind, src, c1 distance)} of the hazards that have a hindsight value."""
    z = np.load(root / f"{rec}.npz")
    out: dict[tuple[int, int], tuple[float, int, int, float]] = {}
    for f, tid, tr, k, s, c in zip(z["frame"].tolist(), z["tid"].tolist(), z["truth"].tolist(), z["kind"].tolist(), z["src"].tolist(), z["c1"].tolist(), strict=True):
        if tr == tr and tr <= MAX_T:  # not NaN
            out[(int(f), int(tid))] = (float(tr), int(k), int(s), float(c))
    return out


def hpairs(c1slim: dict[str, Any], vslim: dict[str, Any], truth: dict[tuple[int, int], tuple[float, int, int, float]],
           mode: str = "geom") -> list[Pair]:
    """The scored objects of a variant: [(key, T, variant m, kind, src, c1 m, plane scale)]; sorted by key. Pairing as ``sensor_ab.pairs`` but not limited to c1 <= 20 m."""
    import sensor_ab as ab

    out: list[Pair] = []
    sc = vslim.get("sc") or {}
    for key, c1m, vm, _a, _b in ab.pairs(c1slim, vslim, max_m=1e9, mode=mode):
        tv = truth.get(key)
        if tv is None:
            continue
        out.append((key, tv[0], vm, tv[1], tv[2], c1m, sc.get(key[0])))
    return out


def group_of(kind: int) -> str:
    return "mover" if kind == MOVER else "static"


def band_of(t: float) -> str | None:
    for lo, hi in BANDS:
        if lo <= t < hi:
            return f"{lo}-{hi}"
    return None


def band_stats(prs: list[Pair]) -> dict[str, Any]:
    """Per (group, band of T) and overall: n, mean / median |dev|, bias; near-field (T < 6 m) and 0-3 / 3-6 inside the bands."""
    out: dict[str, Any] = {}

    def one(sel: list[Pair]) -> dict[str, Any]:
        if not sel:
            return {"n": 0}
        d = [abs(p[2] - p[1]) for p in sel]
        return {"n": len(sel), "mean": round(stats.mean(d), 4), "median": round(stats.median(d), 4),
                "bias": round(stats.mean(p[2] - p[1] for p in sel), 4)}

    out["all"] = one(prs)
    out["near"] = one([p for p in prs if p[1] < NEAR_M])
    for g in ("static", "mover"):
        gp = [p for p in prs if group_of(p[3]) == g]
        out[g] = one(gp)
        for lo, hi in BANDS:
            out[f"{g} {lo}-{hi}"] = one([p for p in gp if lo <= p[1] < hi])
    return out


def paired_dev_diff(prs: list[Pair], ref: list[Pair], near_only: bool = False) -> list[float]:
    """Per object (same key in both): |variant - T| - |reference - T| (< 0 = the variant is better)."""
    rd = {p[0]: abs(p[2] - p[1]) for p in ref}
    return [abs(p[2] - p[1]) - rd[p[0]] for p in prs if p[0] in rd and (not near_only or p[1] < NEAR_M)]
