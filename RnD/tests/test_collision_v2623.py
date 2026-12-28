"""v26.2.3: ground + depth distance (range-corrected depth fused with the ground ray of a base on a surface) and the horizon switch
(plan ``docs/plans/v26.2.3.md``)."""

from __future__ import annotations

import copy
import hashlib
import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

import collision as col
import groundfuse
import worldmap
from lab import analysis, recordings, server
from tests.phone_lens import PHONE_HFOV_DEG

GH, GW, HFOV, CAM_H, HORIZON = 135, 240, PHONE_HFOV_DEG, 1.3, 0.45
F_PX = col.focal_px(GW, HFOV)
GEO = groundfuse.Geometry(GH, GW, HFOV, CAM_H)
GD = groundfuse.settings(col.load_config()["distance"])
REP = {"ref": 1.45, "sigmaRows": 0.6, "curve": [[5.0, 1.0], [12.0, 1.0]]}


# ---------------------------------------------------------------- config and settings

def test_config_and_defaults():
    cfg = col.load_config()
    assert cfg["version"] == "v26.6.11" and worldmap.load_config()["version"] == "v26.2.11"
    d = cfg["distance"]
    assert d["objectDistance"] == "depth" and d["useHorizon"] is True      # measured worse than depth on the user's ticks (DECISIONS v26.2.3)
    assert set(d["groundDepth"]) >= {"minRowsBelowHorizon", "binEdgesM", "emaSeconds", "holdSeconds", "extrapolate", "priorCurve", "depthRelErr",
                                     "sanityFactor", "rowSigma"}
    assert "objectDistance" not in worldmap.load_config()            # the one setting lives in collision.json (the map reads the pass's own)
    s = col.resolve_settings(cfg, "chest", PHONE_HFOV_DEG, None, None)
    assert (s.object_distance, s.use_horizon) == ("depth", True)
    s = col.resolve_settings(cfg, "chest", PHONE_HFOV_DEG, None, None, object_distance="ground-contact", use_horizon=False)
    assert (s.object_distance, s.use_horizon) == ("ground-contact", False)
    assert col.resolve_settings(cfg, "chest", PHONE_HFOV_DEG, None, None, object_distance="nonsense").object_distance == "depth"
    assert groundfuse.resolved_mode("ground+depth", False) == "depth" and groundfuse.resolved_mode("ground+depth", True) == "ground+depth"


# ---------------------------------------------------------------- the correction curve

def _squashed_ground(q=1.1, squash_from=10.0, slope=0.25):
    """A depth map of a flat floor whose depth is q x the ground ray (the lens geometry) up to ``squash_from`` m and then squashed (DA2 beyond ~12 m)."""
    rows = np.arange(GH)[:, None] * np.ones((1, GW))
    cols = np.arange(GW)[None, :] * np.ones((GH, 1))
    g = groundfuse.ground_z(GEO, rows + 0.5, cols + 0.5, HORIZON)
    mask = np.isfinite(g) & (rows + 0.5 - HORIZON * GH >= 4.0)
    g = np.where(mask, g, 1e3)
    d = q * np.where(g <= squash_from, g, squash_from + (g - squash_from) * slope)
    return d, g, mask


def test_ground_ray_is_the_lens_geometry():
    row = GH / 2.0 + 30.0
    z = groundfuse.ground_z(GEO, np.array([row]), np.array([GW / 2.0]), 0.5)[0]            # horizon on the axis: level camera
    assert z == pytest.approx(CAM_H * GEO.f_pin / 30.0)                                    # pinhole: tan(angle) = pixels / f
    rows = np.arange(80, 130, dtype=float)
    zc = groundfuse.ground_z(GEO, rows, np.full(rows.shape, GW / 2.0), HORIZON)
    assert (np.diff(zc) < 0).all()                                                          # lower in the image = nearer
    assert np.isnan(groundfuse.ground_z(GEO, np.array([HORIZON * GH - 3.0]), np.array([GW / 2.0]), HORIZON)[0])        # above the horizon
    g_side = groundfuse.ground_z(GEO, np.array([100.0]), np.array([GW - 5.0]), HORIZON)[0]  # the same row near the image side: the same planar z (a pinhole's z-depth)
    assert g_side == pytest.approx(groundfuse.ground_z(GEO, np.array([100.0]), np.array([GW / 2.0]), HORIZON)[0], rel=1e-12)


def test_correction_curve_recovers_the_near_field_factor_and_the_squash():
    d, g, mask = _squashed_ground()
    cor = groundfuse.Corrector(GD, GEO)
    rep = cor.update(0.0, mask, d, 1.0, HORIZON, 0.6)
    assert rep is not None and abs(rep["ref"] - 1.1) < 0.04 and rep["sigmaRows"] == 0.6
    curve = np.array(rep["curve"])
    assert abs(curve[0, 1] - 1.0) < 0.05 and curve[-1, 1] < 0.8 and (np.diff(curve[:, 1]) <= 1e-9).all()      # ~1 near, falls with range, never rises
    far = d[67, 100]                                                                                             # a row about 14 m away
    fixed, rho = groundfuse.correct_depth(np.array([far]), rep, GD)
    truth = 1.1 * g[67, 100]
    assert abs(fixed[0] - truth) / truth < 0.12 and abs(far - truth) / truth > 0.15 and rho[0] < 0.85
    near = groundfuse.correct_depth(np.array([4.0]), rep, GD)[0][0]
    assert abs(near - 4.0) < 0.2                                                                                 # the near field is unchanged


def test_curve_is_smoothed_held_two_seconds_and_then_dropped():
    d, g, mask = _squashed_ground()
    cor = groundfuse.Corrector(GD, GEO)
    r0 = cor.update(0.0, mask, d, 1.0, HORIZON, 0.5)
    assert cor.update(1.5, None, None, 1.0, HORIZON, 0.5) is not None            # too few samples: held
    assert cor.update(2.6, None, None, 1.0, HORIZON, 0.5) is None                # ... for holdSeconds only
    d2, _, _ = _squashed_ground(q=1.3)
    cor.update(3.0, mask, d, 1.0, HORIZON, 0.5)
    r1 = cor.update(3.1, mask, d2, 1.0, HORIZON, 0.5)                           # 0.1 s of a new level: the EMA (1 s) only moves part of the way
    assert r0["ref"] < r1["ref"] < 1.25
    sparse = np.zeros_like(mask)
    sparse[100, :10] = True
    assert groundfuse.Corrector(GD, GEO).update(0.0, sparse, d, 1.0, HORIZON, 0.5) is None        # too few near samples: no ref


def test_beyond_the_fit_the_prior_or_the_last_ratio_continues():
    rep = {"ref": 1.45, "sigmaRows": 0.5, "curve": [[5.0, 1.0], [12.0, 0.9]]}
    prior = groundfuse.rho_at(np.array([12.0, 15.0, 17.5]), rep, GD)
    last = groundfuse.rho_at(np.array([12.0, 15.0, 17.5]), rep, {**GD, "extrapolate": "last"})
    assert prior[0] == pytest.approx(0.9) and (np.diff(prior) < 0).all() and prior[2] < 0.5
    assert (last == pytest.approx(0.9))
    assert (groundfuse.rho_at(np.array([3.0, 30.0]), None, GD) == 1.0).all()


def test_horizon_sigma_is_the_row_floor_for_a_steady_horizon_and_larger_for_a_jittery_one():
    steady, jit = groundfuse.HorizonSigma(GD, GH), groundfuse.HorizonSigma(GD, GH)
    for k in range(20):
        s = steady.update(k / 6.0, 0.45)
        j = jit.update(k / 6.0, 0.45 + (0.01 if k % 2 else -0.01))
    assert s == pytest.approx(GD["rowSigma"]) and j > 1.3


# ---------------------------------------------------------------- fusion

def _resolve(d, g, rb, contact, mode="ground+depth", rep=REP):
    out, src = groundfuse.resolve([d], [g], [g * 0.6 / rb if rb > 0 else 1.0], [rb], [contact], rep, GD, mode)
    return float(out[0]), int(src[0])


def test_fusion_is_inverse_variance_weighted():
    d, g, rb = 10.5, 10.0, 20.0
    sg, sd = g * 0.6 / rb, d * GD["depthRelErr"]
    expect = (g / sg ** 2 + d / sd ** 2) / (1 / sg ** 2 + 1 / sd ** 2)
    got, src = _resolve(d, g, rb, True)
    assert got == pytest.approx(expect) and src == groundfuse.SRC_FUSED and abs(got - g) < abs(got - d)       # many rows below the horizon: the ground ray leads
    got4, _ = _resolve(10.0, 8.0, 4.0, True)                                                                    # at the band edge the ground ray is as noisy as the depth
    sg4, sd4 = 8.0 * 0.6 / 4.0, 10.0 * GD["depthRelErr"]
    assert got4 == pytest.approx((8.0 / sg4 ** 2 + 10.0 / sd4 ** 2) / (1 / sg4 ** 2 + 1 / sd4 ** 2))
    assert abs(got4 - 10.0) < abs(got4 - 8.0) + 1.0 and 8.0 < got4 < 10.0


def test_no_contact_or_outside_the_band_uses_the_corrected_depth_only():
    assert _resolve(10.5, 10.0, 20.0, False) == (pytest.approx(10.5), groundfuse.SRC_DEPTH)         # occluded base / not on a surface
    assert _resolve(10.5, 10.0, 3.0, True) == (pytest.approx(10.5), groundfuse.SRC_DEPTH)           # fewer than minRowsBelowHorizon rows below the horizon
    assert _resolve(10.5, float("nan"), 20.0, True)[1] == groundfuse.SRC_DEPTH                      # no ground ray (no ref)
    squash = {"ref": 1.45, "sigmaRows": 0.5, "curve": [[5.0, 1.0], [12.0, 1.0], [16.0, 0.5]]}
    assert _resolve(16.0, 30.0, 3.0, False, rep=squash)[0] == pytest.approx(32.0)                   # corrected = depth / rho


def test_sanity_gate_ground_wins_when_a_base_in_contact_is_nearer_than_0_7_ground():
    got, src = _resolve(2.0, 10.0, 20.0, True)
    assert got == pytest.approx(10.0) and src == groundfuse.SRC_GROUND
    got, src = _resolve(2.0, 10.0, 20.0, False)                                  # not on a surface: the ground ray is only an upper bound, no gate
    assert got == pytest.approx(2.0) and src == groundfuse.SRC_DEPTH
    got, src = _resolve(7.5, 10.0, 20.0, True)                                   # 0.75 x ground: the fusion stands
    assert src == groundfuse.SRC_FUSED and got > 7.0


def test_ground_contact_and_depth_modes():
    assert _resolve(10.5, 10.0, 20.0, True, "ground-contact") == (pytest.approx(10.0), groundfuse.SRC_GROUND)
    assert _resolve(10.5, 10.0, 20.0, False, "ground-contact") == (pytest.approx(10.5), groundfuse.SRC_DEPTH)
    assert _resolve(10.5, 10.0, 20.0, True, "depth") == (pytest.approx(10.5), groundfuse.SRC_DEPTH)
    assert _resolve(10.5, 10.0, 20.0, True, rep=None) == (pytest.approx(10.5), groundfuse.SRC_DEPTH)


def test_ground_ray_is_in_depth_metres_with_its_sigma():
    row, col = np.array([100.0]), np.array([GW / 2.0])
    g, sg = groundfuse.ground_m(GEO, row, col, HORIZON, REP, 0.6)
    assert g[0] == pytest.approx(REP["ref"] * groundfuse.ground_z(GEO, row, col, HORIZON)[0])
    assert 0 < sg[0] < 0.2 * g[0] and groundfuse.ground_m(GEO, row, col, HORIZON, REP, 1.2)[1][0] > 1.8 * sg[0]
    assert np.isnan(groundfuse.ground_m(GEO, row, col, HORIZON, None)[0]).all()


# ---------------------------------------------------------------- the collision pass on a real window


def _stripped(out):
    doc, ev = copy.deepcopy(out[0]), copy.deepcopy(out[1])
    doc["version"] = ev["version"] = "v26.2.2"
    del doc["settings"]["objectDistance"], doc["settings"]["useHorizon"]
    doc.pop("worldTracksSettings", None)                 # v26.2.9: the shadow-mode world tracks are additive (events and every other key unchanged)
    for k in ("stepLengthSource", "gpsStepWindowsS", "gpsStep"):       # v26.2.12: where the step length came from
        doc["settings"].pop(k, None)
    for f in doc["frames"]:
        f.pop("worldTracks", None)
        for h in f["hazards"]:                              # v26.2.12: the whole component of an item (the Lab's selection above the horizon)
            h.pop("bboxFull", None)
            h.pop("outlineFull", None)
    return hashlib.sha256(json.dumps([doc, ev], sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- the world map

NAMES = ["flat sidewalk", "building", "person", "nature sky"]
SW, BLD, PERSON, SKY = range(4)


def _observer(mode, use_horizon):
    cfg = worldmap.load_config()
    kind = worldmap.class_kinds(cfg, NAMES)
    settings = {"hfovDeg": HFOV, "cameraHeightM": CAM_H, "lateralOffsetM": 0.0, "distanceSource": "depth",
                "objectDistance": mode, "useHorizon": use_horizon}
    return worldmap.Observer(cfg, settings, kind, GH, GW, GD)


def _building_scene():
    grid = np.full((GH, GW), SKY, dtype=np.uint8)
    grid[70:, :] = SW
    grid[40:101, 100:140] = BLD                          # a building whose base (row 100) stands on the sidewalk
    return grid


def test_map_object_bases_follow_the_object_distance_setting():
    grid, dmap = _building_scene(), np.full((GH, GW), 8.0)
    frame = {"horizon": HORIZON, "depthScale": 1.0, "ego": {}, "dcorr": REP}
    cols = np.arange(100, 140) + 0.5
    ground = groundfuse.ground_m(GEO, np.full(cols.shape, 101.0), cols, HORIZON, REP)[0]
    for mode, expect in (("depth", np.full(40, 8.0)), ("ground-contact", ground), ("ground+depth", ground)):
        _, _, dist, _ = _observer(mode, True).object_bases(grid, frame, dmap)
        assert dist.size == 40 and np.allclose(dist, expect, atol=0.25 if mode == "ground+depth" else 1e-6), mode
    _, _, dist, _ = _observer("ground+depth", True).object_bases(grid, {**frame, "dcorr": None}, dmap)      # no curve (no ref yet): the depth
    assert np.allclose(dist, 8.0)


def test_horizon_off_the_map_uses_only_depth_for_bases_and_surfaces():
    grid, dmap = _building_scene(), np.full((GH, GW), 8.0)
    frame = {"horizon": HORIZON, "depthScale": 1.0, "ego": {}, "dcorr": REP}
    off = _observer("ground+depth", False)
    assert np.allclose(off.object_bases(grid, frame, dmap)[2], 8.0)
    assert off.object_bases(grid, {**frame, "depthScale": None}, None)[0].size == 0            # no depth, no horizon: no distance at all
    # surfaces through the depth map: a flat floor with the pitch of the horizon, z-depths from the exact ray / plane intersection
    phi = math.atan((0.5 - HORIZON) * GH / F_PX)
    rows = np.arange(GH)[:, None] * np.ones((1, GW))
    yn = (rows + 0.5 - GH / 2.0) / F_PX
    z = np.where(yn * math.cos(phi) + math.sin(phi) > 1e-3, CAM_H / np.maximum(yn * math.cos(phi) + math.sin(phi), 1e-3), 0.0)
    grid = np.full((GH, GW), SKY, dtype=np.uint8)
    grid[rows > GH * HORIZON + 5] = SW
    frame = {"horizon": HORIZON, "depthScale": 1.0, "ego": {"depthPitchDeg": math.degrees(phi)}, "dcorr": None}
    obs, w = off.observe(grid, frame, np.where(z > 0, z, 1.0))
    ref, _ = _observer("depth", True).observe(grid, frame, np.where(z > 0, z, 1.0))
    ahead = np.arange(30, 70)                                                                 # 3-7 m ahead on the centre line
    cells = off.orow - ahead
    assert (obs[cells, off.oc] == SW).mean() > 0.9 and (ref[cells, off.oc] == SW).mean() > 0.9
    both = (obs != worldmap.UNKNOWN) & (ref != worldmap.UNKNOWN)
    assert both.sum() > 500 and (obs[both] == ref[both]).all()


# ---------------------------------------------------------------- the Lab

REC = {"id": "rec1", "duration": 100.0, "width": 320, "height": 180, "fps": 10.0, "chapters": [], "name": "rec1", "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG}}
URL = "/api/recordings/rec1/settings"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(recordings, "get_recording", lambda i: REC if i == "rec1" else None)
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    monkeypatch.setattr(analysis, "_active", {})
    return tmp_path


def test_lab_settings_carry_object_distance_and_horizon(fake):
    c = TestClient(server.app)
    got = c.get(URL).json()
    assert (got["objectDistance"], got["useHorizon"]) == ("depth", True)
    assert (got["resolved"]["objectDistance"], got["resolved"]["useHorizon"]) == ("depth", True)
    put = c.put(URL, json={"objectDistance": "ground-contact", "useHorizon": False}).json()
    assert (put["objectDistance"], put["useHorizon"]) == ("ground-contact", False)
    assert (put["resolved"]["objectDistance"], put["resolved"]["useHorizon"]) == ("ground-contact", False)
    again = c.get(URL).json()
    assert (again["objectDistance"], again["useHorizon"]) == ("ground-contact", False)
    assert c.put(URL, json={}).json()["objectDistance"] == "depth"
    for bad in ({"objectDistance": "radar"}, {"useHorizon": "no"}, {"useHorizon": 0}):
        assert c.put(URL, json=bad).status_code == 422


def test_collision_pass_passes_the_two_settings_on(fake, monkeypatch):
    (fake / "runs" / "0123456789ab").mkdir(parents=True)
    d = fake / "runs" / "0123456789ab"
    (d / "run.json").write_text(json.dumps({"id": "0123456789ab", "request": {"recording": "rec1"}, "status": "done", "classNames": ["a"]}))
    np.savez(d / "grids.npz", grids=np.zeros((3, 135, 240), np.uint8), t=np.arange(3.0), index=np.arange(3))
    recordings.save_settings("rec1", {**recordings.get_settings("rec1", "chest"), "objectDistance": "ground-contact", "useHorizon": False})
    seen = {}
    real = col.run_collision

    def spy(grids, times, names, config, settings, *a, **k):
        seen["s"] = settings
        return real(grids, times, names, config, settings, *a, **k)

    monkeypatch.setattr(col, "run_collision", spy)
    analysis.collision_pass("0123456789ab")
    assert (seen["s"].object_distance, seen["s"].use_horizon) == ("ground-contact", False)
    hz = json.loads((d / "collisions" / "c1" / "hazards.json").read_text())
    assert (hz["settings"]["objectDistance"], hz["settings"]["useHorizon"]) == ("ground-contact", False)
