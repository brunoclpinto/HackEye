"""v26.5.20: depth profiles (config merge, precedence, profile merge) and the pure helpers of the hindsight calibration tools."""

from __future__ import annotations

import copy
import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from engine.core import config as cfgmod

RND = Path(__file__).resolve().parents[1]
CONFIG = json.loads((RND.parent / "common" / "config" / "collision.json").read_text())
HKM = "hkm"


def _tool(name: str):
    for d in (str(RND / "tools"), str(RND / "tools" / "ab")):
        if d not in sys.path:
            sys.path.insert(0, d)
    spec = importlib.util.spec_from_file_location(name, RND / "tools" / "ab" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_hkm_is_the_only_profile_and_switches_plane_tracking_off() -> None:
    assert list(CONFIG["depthProfiles"]) == [HKM]  # v26.5.21: DA2 and the two hkm-depth variants are gone
    cfg, name = cfgmod.apply_depth_profile(CONFIG, HKM)
    assert name == HKM
    assert cfg["distance"]["planeTrack"]["enabled"] is False  # no plane tracking without a LiDAR
    assert CONFIG["distance"]["planeTrack"]["enabled"] is True  # the base (``da3-*`` / ``unidepth`` / ``student*``) keeps it
    assert cfg["depth"]["mobile"]["objectFactor"] == 1.0 and cfg["depth"]["mobile"]["noLidar"]["curve"]


def test_profile_keys_exist_and_keep_types() -> None:
    for pname, prof in CONFIG["depthProfiles"].items():
        out = cfgmod.apply_overrides(CONFIG, {"collision": prof}, "collision")
        assert out is not CONFIG, pname
    keys = {frozenset(p) for p in CONFIG["depthProfiles"].values()}
    assert len(keys) == 1  # every profile lists the same keys (CONTRACTS)


def test_variant_without_profile_and_unknown_profile() -> None:
    cfg, name = cfgmod.apply_depth_profile(CONFIG, "da3-small")
    assert name == "" and cfg == CONFIG
    with pytest.raises(cfgmod.OverrideError):
        cfgmod.apply_depth_profile(CONFIG, HKM, {"collision": {"depth.profile": "nope"}})


def test_precedence_base_profile_run() -> None:
    cfg = copy.deepcopy(CONFIG)
    cfg["depthProfiles"]["hkm"]["distance.planeTrack.gamma"] = 1.5
    cfg["depthProfiles"]["hkm"]["depth.mobile.objectFactorNoLidar"] = 0.9
    merged, name = cfgmod.apply_depth_profile(cfg, "hkm")
    assert name == "hkm"
    assert merged["distance"]["planeTrack"]["gamma"] == 1.5  # profile over base (3.5)
    final = cfgmod.apply_overrides(merged, {"collision": {"distance.planeTrack.gamma": 2.0}}, "collision")
    assert final["distance"]["planeTrack"]["gamma"] == 2.0  # run override over profile
    assert final["depth"]["mobile"]["objectFactorNoLidar"] == 0.9
    assert CONFIG["distance"]["planeTrack"]["gamma"] == 3.5  # nothing mutated


def test_profile_named_by_override_selects_another_profile() -> None:
    cfg = copy.deepcopy(CONFIG)
    cfg["depthProfiles"]["hkm-refit"] = {**cfg["depthProfiles"][HKM], "distance.planeTrack.gain": 1.1}
    merged, name = cfgmod.apply_depth_profile(cfg, HKM, {"collision": {"depth.profile": "hkm-refit"}})
    assert name == "hkm-refit" and merged["distance"]["planeTrack"]["gain"] == 1.1


def test_hindsight_helpers() -> None:
    h = _tool("hindsight")
    v = np.array([2.0, 2.1, 2.2, 5.0] * 5)
    assert h.robust_depth(v, 100) == pytest.approx(2.15)
    assert h.robust_depth(v, 10) == pytest.approx(float(np.percentile(v, h.THIN_PCT)))  # a thin object: the near edge
    assert h.robust_depth(np.array([1.0, 2.0]), 100) is None  # too few pixels
    assert h.robust_depth(v, 100, area=1000) is None  # under 15 % of the lowest-rows area
    obs = [(float(t), np.array([1.0 + 0.5 * t, 2.0, 0.0])) for t in range(6)]
    p0, vel, rms = h.fit_track(obs)
    assert vel[0] == pytest.approx(0.5) and p0[0] == pytest.approx(1.0) and rms < 1e-9
    assert h.fit_track(obs[:3]) is None
    cov = h.coverage(np.array([1.0, 2.0, 7.0, 7.5]), np.array([0, 0, 2, 2]), np.array([1, 0, 3, 0]))
    assert cov["static 0-3"] == {"n": 2, "covered": 0.5, "tier1": 1, "tier2": 0, "future": 0}
    assert cov["moving 6-10"]["future"] == 1


def _prs(n: int = 40) -> list:
    # (key, T, variant m, kind, src, c1 m, plane scale)
    return [((i, 1), 1.0 + 0.7 * i, (1.0 + 0.7 * i) * 1.2, 0 if i % 2 else 2, 1, 2.0, 0.5) for i in range(n)]


def test_hindscore_band_stats_and_paired_diff() -> None:
    hs = _tool("hindscore")
    st = hs.band_stats(_prs())
    assert st["all"]["n"] == 40 and st["all"]["bias"] > 0
    assert st["near"]["n"] == sum(1 for p in _prs() if p[1] < 6)
    ref = [(p[0], p[1], p[1], p[3], p[4], p[5], p[6]) for p in _prs()]  # exact
    d = hs.paired_dev_diff(_prs(), ref)
    assert len(d) == 40 and all(x > 0 for x in d)  # the 20 % over-estimate is worse than exact
    assert all(x < 0 for x in hs.paired_dev_diff(ref, _prs()))
    assert len(hs.paired_dev_diff(_prs(), ref, near_only=True)) < 40


def test_fit_helpers() -> None:
    fp = _tool("fit_profile")
    assert fp.wmedian([1.0, 2.0, 3.0], [1.0, 1.0, 1.0]) == 2.0
    assert fp.wmedian([1.0, 2.0, 3.0], [10.0, 1.0, 1.0]) == 1.0
    rng = np.random.default_rng(1)
    x = rng.normal(0, 0.3, 500)
    y = 0.1 + 0.8 * x + rng.normal(0, 0.02, 500)
    y[:20] += 3.0  # outliers
    a, s = fp.huber_line(x, y)
    assert a == pytest.approx(0.1, abs=0.03) and s == pytest.approx(0.8, abs=0.05)
    # plane_height inverts the plane scale formula
    gain, gamma, h_ref, H, h = 0.96, 3.5, 2.46, 1.3, 2.9
    sc = gain * (H / h) * (h_ref / h) ** (gamma - 1.0)
    assert fp.plane_height(sc, H, gain, gamma, h_ref) == pytest.approx(h)
    assert fp.plane_height(0.0, H, gain, gamma, h_ref) is None
    # the stage fits recover a known multiplier
    start = {fp.KEY["gain"]: 1.0, fp.KEY["gamma"]: 1.0, fp.KEY["hRef"]: 1.4, fp.KEY["ofl"]: 1.0, fp.KEY["of"]: 1.0}
    prs = [((i, 1), 2.0 + 0.1 * i, (2.0 + 0.1 * i) / 1.25, 0, 1, 2.0, 0.7) for i in range(300)]
    fit = fp.fit_stage("OL", {"0014": prs}, {}, start, {"0014": 1.3})
    assert fit is not None and fit["f"] == pytest.approx(1.25, abs=0.01)
    fit_c = fp.fit_stage("C", {"0014": [((i, 1), 2.0 + 0.04 * i, (2.0 + 0.04 * i) / 1.25, 0, 1, 2.0, 0.7) for i in range(400)]}, {}, start, {"0014": 1.3})
    assert fit_c is not None and all(abs(f - 1.25) < 0.03 for k, f in fit_c["curve"][1:3])
    o = fp.overrides_of({"P": {"a": math.log(1.1), "s": -0.5}, "OL": {"f": 0.9}, "C": {"curve": [[1.0, 1.0]]}}, {**start, fp.KEY["ofl"]: 0.75})
    assert o[fp.KEY["gain"]] == pytest.approx(1.1) and o[fp.KEY["gamma"]] == pytest.approx(0.5)
    assert o[fp.KEY["ofl"]] == pytest.approx(0.675) and o[fp.KEY["curve"]] == [[1.0, 1.0]]
    dense = [((i, 1), 1.0 + 0.05 * i, (1.0 + 0.05 * i) * 1.1, 0, 1, 2.0, 0.5) for i in range(200)]  # T 1..11 m, 40 / 60 / 80 / 20 per band
    assert fp.score_pairs(dense) == pytest.approx(np.mean([0.1 * 2.0, 0.1 * 4.5, 0.1 * 8.0]), abs=0.05)  # bands with >= 30 pairs only
    assert fp.score_pairs(_prs(5)) is None


def test_matrix_row_resolution() -> None:
    mx = _tool("matrix")
    row = {"runs": {"0014": "plain"}, "zerosRuns": {"0014": "zeros"}, "overrides": {"depth.profile": "hkm-depth"},
           "perRec": {"0014": {"distance.planeTrack.gain": 1.1}}}
    assert mx.run_of(row, "L", "0014") == "plain" and mx.run_of(row, "LI", "0014") == "zeros"
    assert mx.run_of({"runs": {"0014": "plain"}}, "I", "0014") == "plain"  # no zeros run (DA2 rows)
    ov = mx.overrides_of(row, "LI", "0014")
    assert ov["ego.simulate.drop"] == ["lidar", "imu"] and ov["distance.planeTrack.gain"] == 1.1 and ov["depth.profile"] == "hkm-depth"


def test_report_verdict_and_ci() -> None:
    rp = _tool("report")
    lo, hi = rp.np_ci([1.0] * 100)
    assert lo == hi == 1.0
    assert rp.np_ci([]) == (0.0, 0.0)

    class C:
        def __init__(self, miss: int, sp: int = 5, bp: int = 5, spw: int = 0, bpw: int = 0) -> None:
            self.warn = {"miss": miss}
            self.guard = {"sp": sp, "bp": bp, "spW": spw, "bpW": bpw}

    ci = lambda m, lo_, hi_: {"mean": m, "ci": [lo_, hi_]}  # noqa: E731
    better = {"dist": ci(-1, -1.2, -0.8), "near": ci(-1, -1.2, -0.8), "cost": ci(-1, -1.2, -0.8)}
    assert rp.verdict(C(3), C(5), better) == ("BETTER", "")
    tie = {"dist": ci(0, -0.2, 0.2), "near": ci(-1, -1.2, -0.8), "cost": ci(-1, -1.2, -0.8)}
    assert rp.verdict(C(5), C(5), tie) == ("tie", "dm")
    worse = {"dist": ci(1, 0.8, 1.2), "near": ci(-1, -1.2, -0.8), "cost": ci(-1, -1.2, -0.8)}
    assert rp.verdict(C(3), C(5), worse)[0] == "WORSE"
    assert rp.verdict(C(3, sp=4), C(5), better) == ("WORSE", "g")
