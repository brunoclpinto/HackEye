"""Characterisation tests for engine.surface (v26.3.0 p2-06).

(v26.6.2: the tests on GoPro fixtures were removed.)"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

import collision
from common_paths import find_common_dir

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


_ATTRS_SURFACE = [
    "_evidence",
    "_run",
    "_run_since",
    "_seen",
    "_window",
    "announce_first",
    "lead_s",
    "lookback_s",
    "majority",
    "need_evidence",
    "persist_s",
    "stable",
    "window_s",
]
_ATTRS_CROSSWALK = ["_since", "enter_f", "enter_s", "exit_f", "exit_s", "inside"]


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------


def _config() -> dict[str, Any]:
    with open(find_common_dir() / "config" / "collision.json") as fh:
        cfg: dict[str, Any] = json.load(fh)
    return cfg


def _fixture(name: str) -> tuple[dict[str, Any], Any]:
    with open(FIXTURES / f"{name}.json") as fh:
        meta: dict[str, Any] = json.load(fh)
    return meta, np.load(FIXTURES / f"{name}.npz")


def _engine_api() -> Any:
    region = importlib.import_module("engine.surface.region")
    horizon = importlib.import_module("engine.surface.horizon")
    trackers = importlib.import_module("engine.surface.trackers")
    return SimpleNamespace(
        walking_region=region.walking_region,
        smooth_bounds=region.smooth_bounds,
        estimate_horizon=horizon.estimate_horizon,
        SurfaceTracker=trackers.SurfaceTracker,
        CrosswalkTracker=trackers.CrosswalkTracker,
        seed_fraction=trackers.seed_fraction,
    )


def _ids(cfg: dict[str, Any], names: list[str]) -> Any:
    from engine.core.classes import resolve_class_ids

    return resolve_class_ids(cfg, names)


# --------------------------------------------------------------------------
# Digests
# --------------------------------------------------------------------------


def _bound_digest(a: Any) -> list[Any]:
    valid = np.flatnonzero(~np.isnan(a))
    first = float(a[valid[0]]) if valid.size else None
    last = float(a[valid[-1]]) if valid.size else None
    return [
        str(a.dtype),
        list(a.shape),
        int(np.isnan(a).sum()),
        float(np.nansum(a)) if valid.size else 0.0,
        first,
        last,
    ]


def _region_digest(r: Any) -> Any:
    if r is None:
        return None
    return {
        "group": r.group,
        "label": r.label,
        "shape": list(r.mask.shape),
        "dtype": str(r.mask.dtype),
        "sum": int(r.mask.sum()),
        "sha": hashlib.sha256(np.packbits(r.mask).tobytes()).hexdigest(),
        "left": _bound_digest(r.left),
        "right": _bound_digest(r.right),
    }


def _series_digest(values: list[float]) -> dict[str, Any]:
    a = np.array(values, dtype=np.float64)
    return {
        "n": len(values),
        "head": [float(v) for v in a[:3]],
        "tail": [float(v) for v in a[-3:]],
        "sum": float(a.sum()),
        "min": float(a.min()),
        "max": float(a.max()),
    }


def _rle(states: list[Any]) -> list[Any]:
    """[(first frame, state)] where the state differs from the previous frame's."""
    out: list[Any] = []
    for i, s in enumerate(states):
        if not out or out[-1][1] != s:
            out.append((i, s))
    return out


def _vars(obj: Any) -> list[str]:
    return sorted(vars(obj))


# --------------------------------------------------------------------------
# Collectors (run on the legacy code for EXPECTED, on the engine in the tests)
# --------------------------------------------------------------------------


def _synthetic_bounds() -> tuple[Any, Any]:
    gh = 100
    y = (np.arange(gh) + 0.5) / gh
    left = np.where(y > 0.45, 0.5 - 0.8 * (y - 0.45), np.nan)
    right = np.where(y > 0.45, 0.5 + 0.8 * (y - 0.45), np.nan)
    return left, right


def _nearest(t: Any, mt: Any) -> Any:
    return np.array([int(np.argmin(np.abs(t - m))) for m in mt])


def _fractions(api: Any, name: str, frames: range) -> list[float]:
    cfg = _config()
    meta, z = _fixture(name)
    cw = meta["classNames"].index("crosswalk")
    return [api.seed_fraction(z["w0_grids"][i], cw, cfg["surfaces"]["seedBox"]) for i in frames]


def _crosswalk_run(api: Any, name: str, frames: range, stationary_from: int | None) -> dict[str, Any]:
    cfg = _config()
    meta, z = _fixture(name)
    cw = meta["classNames"].index("crosswalk")
    tr = api.CrosswalkTracker(cfg["crosswalk"])
    t = z["w0_t"]
    states = []
    events = []
    for i in frames:
        stat = stationary_from is not None and i >= stationary_from
        res = tr.update(float(t[i]), api.seed_fraction(z["w0_grids"][i], cw, cfg["surfaces"]["seedBox"]), stat)
        if res:
            events.append((i, res))
        states.append((tr.inside, tr._since))
    return {"events": events, "states": _rle(states), "attrs": _vars(tr), "final": [tr.inside, tr._since]}


def _surface_state(tr: Any, res: Any) -> Any:
    return [None if res is None else list(res), tr.stable, len(tr._window), tr._run, tr._run_since]


def _surface_run(api: Any, name: str, frames: range, scfg: dict[str, Any], evidence_at: list[int]) -> dict[str, Any]:
    cfg = _config()
    meta, z = _fixture(name)
    ids = _ids(cfg, meta["classNames"])
    tr = api.SurfaceTracker(scfg)
    t = z["w0_t"]
    states = []
    for i in frames:
        r = api.walking_region(z["w0_grids"][i], ids, cfg)
        if i in evidence_at:
            tr.note_evidence(float(t[i]))
        res = tr.update(float(t[i]), None if r is None else r.group)
        states.append(_surface_state(tr, res))
    return {
        "states": _rle(states),
        "stable": tr.stable,
        "seen": {k: list(v) for k, v in tr._seen.items()},
        "evidence": list(tr._evidence),
        "window": [[a, b] for a, b in tr._window][:3] + [[a, b] for a, b in tr._window][-2:],
    }


SHORT_CFG: dict[str, Any] = {
    "windowSeconds": 4.0,
    "majority": 0.6,
    "minPersistSeconds": 2.0,
    "requireCrossingEvidence": True,
    "announceFirstSurface": True,
    "evidenceLookbackSeconds": 3.0,
    "evidenceLeadSeconds": 2.0,
}


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


def _same(actual: Any, expected: Any, where: str = "") -> None:
    if isinstance(expected, float):
        assert isinstance(actual, float), where
        if math.isnan(expected):
            assert math.isnan(actual), where
        else:
            assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12), where
    elif isinstance(expected, dict):
        assert isinstance(actual, dict), where
        assert list(actual) == list(expected), where
        for k in expected:
            _same(actual[k], expected[k], f"{where}/{k}")
    elif isinstance(expected, list | tuple):
        assert isinstance(actual, list | tuple), where
        assert len(actual) == len(expected), where
        for i, (a, e) in enumerate(zip(actual, expected, strict=True)):
            _same(a, e, f"{where}[{i}]")
    else:
        assert actual == expected, where
        assert type(actual) is type(expected), where


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


def test_facade_identity() -> None:
    region = importlib.import_module("engine.surface.region")
    horizon = importlib.import_module("engine.surface.horizon")
    trackers = importlib.import_module("engine.surface.trackers")
    assert collision.walking_region is region.walking_region
    assert collision._smooth_bounds is region.smooth_bounds
    assert collision.estimate_horizon is horizon.estimate_horizon
    assert not hasattr(collision, "HorizonGravity")  # v26.6.4: deleted
    assert collision._SurfaceTracker is trackers.SurfaceTracker
    assert collision._CrosswalkTracker is trackers.CrosswalkTracker
    assert collision._seed_fraction is trackers.seed_fraction


def test_package_reexports_the_public_api() -> None:
    pkg = importlib.import_module("engine.surface")
    region = importlib.import_module("engine.surface.region")
    horizon = importlib.import_module("engine.surface.horizon")
    trackers = importlib.import_module("engine.surface.trackers")
    expected = {
        "walking_region": region.walking_region,
        "smooth_bounds": region.smooth_bounds,
        "estimate_horizon": horizon.estimate_horizon,
        "SurfaceTracker": trackers.SurfaceTracker,
        "CrosswalkTracker": trackers.CrosswalkTracker,
        "seed_fraction": trackers.seed_fraction,
    }
    for name, obj in expected.items():
        assert name in pkg.__all__, name
        assert getattr(pkg, name) is obj, name


def test_instance_attribute_lists() -> None:
    api = _engine_api()
    cfg = _config()
    assert _vars(api.SurfaceTracker(cfg["surfaces"])) == _ATTRS_SURFACE
    assert _vars(api.CrosswalkTracker(cfg["crosswalk"])) == _ATTRS_CROSSWALK
