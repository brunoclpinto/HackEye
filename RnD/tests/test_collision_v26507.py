"""v26.5.7 (W1): the phone's ground geometry: the absolute gravity horizon (above the image too), the tilted pinhole ground maths (round trip),
the gating (a GoPro run is untouched), the wobble weight of the map, the lane of a tilted camera and the review-1 fixture of
Chest-left-iphone-0014 (plan ``docs/plans/v26.5.7.md``)."""
from __future__ import annotations

import math

import numpy as np
import pytest

import worldmap
from engine.core import groundgeom as gg
from engine.core.lens import Lens
from engine.output.hazards import lane_polygon
from engine.surface.horizon import HorizonAbsolute
from tests.replay import load_fixture, replay

K = Lens.from_K(176.96, 176.96, 120.35, 68.87, 240.0, 135.0)       # the iPhone 4K K scaled to the 240 x 135 grid


# -- 1. the absolute horizon ----------------------------------------------------------------------------------------------------------------

def test_absolute_horizon_follows_the_pitch_only():
    hz = HorizonAbsolute({}, K)
    assert hz.update(0.0, 0.0, 0.9, "absolute") == pytest.approx(68.87 / 135.0)      # level: the principal point's row, whatever the image says
    h12 = hz.update(1.0, -12.85, 0.5, "absolute")                                     # looking 12.85 deg down: the issue's 0.21
    assert h12 == pytest.approx((68.87 - 176.96 * math.tan(math.radians(12.85))) / 135.0, abs=1e-9)
    assert 0.20 < h12 < 0.22
    assert hz.update(2.0, 10.0, 0.5, "absolute") > 68.87 / 135.0                      # looking up: the horizon moves down
    assert hz.update(3.0, -12.85, 0.1, "absolute") == h12                            # no memory: no EMA, no max step, no image level


def test_absolute_horizon_is_not_clamped_and_may_lie_above_or_below_the_image():
    hz = HorizonAbsolute({}, K)
    assert hz.update(0.0, -25.0, 0.4, "absolute") < 0.0                               # beyond ~21 deg down it is above the top edge
    assert hz.update(0.0, 40.0, 0.4, "absolute") > 1.0
    assert HorizonAbsolute({"mobilePitchOffsetDeg": 2.0}, K).update(0.0, -10.0, 0.4, "absolute") == hz.update(0.0, -8.0, 0.4, "absolute")


def test_a_horizon_above_the_image_keeps_every_row_ground_eligible():
    geo = gg.frame_geometry(135, 240, -0.2, 1.4, K.fx, 68.3, 0.6, None, 3, "rectilinear", 0.0, False, K, 0.0, True)
    assert geo.below.all()                                                            # every row is below a horizon above the top edge
    assert geo.lens is not None and geo.tilt
    d_top = gg.ground_dist(geo, 1.0 / 135, 120.0)
    d_bottom = gg.ground_dist(geo, 1.0, 120.0)
    assert d_top is not None and d_bottom is not None and d_bottom < d_top < 40.0
    assert geo.lane[-1].any() and geo.lane[0].sum() >= 1                              # the lane exists on every row (narrower further up)
    poly = lane_polygon(geo, 0.6, 7.0)
    assert all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for x, y in poly)
    assert poly[2][1] < 1.0                                                           # the far end of the lane is in the picture


# -- 2. the tilted pinhole ground maths -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("horizon", [-0.3, 0.0, 0.2105, 0.51, 0.7])
def test_pinhole_ground_pixel_round_trips_below_0_01_px(horizon):
    geo = gg.Geometry.from_lens(K, 1.4)
    rows = np.linspace(2.0, 133.0, 30)
    cols = np.linspace(3.0, 237.0, 30)
    rr, cc = np.meshgrid(rows, cols)
    fwd, right = gg.ground_point(geo, rr, cc, horizon)
    ok = np.isfinite(fwd)
    if horizon > 0.55:
        assert not ok.all()                                                           # rows above a low horizon see no ground
    assert ok.any()
    r2, c2 = gg.ground_pixel(geo, fwd[ok], right[ok], horizon)
    assert np.abs(r2 - rr[ok]).max() < 0.01 and np.abs(c2 - cc[ok]).max() < 0.01
    lat = gg.lateral_at(geo, rr[ok], cc[ok], fwd[ok], horizon)
    assert np.allclose(lat, right[ok], atol=1e-6)


def test_tilted_pinhole_matches_the_closed_form_and_the_level_formula_is_off_when_tilted():
    geo = gg.Geometry.from_lens(K, 1.4)
    phi = math.radians(12.0)                                                          # looking 12 deg down
    horizon = (K.cy - K.fy * math.tan(phi)) / 135.0
    row = 100.5
    yn = (row - K.cy) / K.fy
    fwd, _ = gg.ground_point(geo, row, 120.35, horizon)
    assert float(fwd) == pytest.approx(1.4 / math.tan(phi + math.atan(yn)), rel=1e-9)  # H / tan(depression)
    level = 1.4 * K.fx / ((row / 135.0 - horizon) * 135.0)                            # the old formula with the same horizon
    assert float(fwd) < level < float(fwd) * 1.12                                    # ...is a few percent too far already; the old fused horizon made it 1.3 - 5 x


# -- 3. gating: a GoPro (or a ground-distance run) keeps today's formulas -----------------------------------------------------------------------

def test_frame_geometry_builds_the_pinhole_lens_only_when_asked():
    base = (135, 240, 0.4, 1.3, K.fx, 68.3, 0.6, None, 3, "rectilinear", 0.0, False, K, 0.0)
    off, on = gg.frame_geometry(*base), gg.frame_geometry(*base, True)
    assert off.lens is None and not off.tilt                                          # today's pinhole formulas: unchanged
    assert on.lens is not None and on.tilt
    assert gg.ground_dist(off, 0.8, 100.0) == pytest.approx(1.3 * K.fx / ((0.8 - 0.4) * 135.0))
    fish = gg.frame_geometry(135, 240, 0.4, 1.3, 130.0, 118.0, 0.6, None, 3, "fisheye", 0.0, True, None, 0.0, True)
    assert fish.lens is not None and not fish.tilt                                    # a fisheye run keeps its own lens geometry (never the pinhole tilt)
    assert np.array_equal(off.lane, gg.frame_geometry(*base, False).lane)


def test_gopro_run_is_untouched_by_the_phone_switches():
    """The GoPro fixture replays the same with the phone switches forced off and on (they never reach a run without ``imu.host``)."""
    base = {"collision": {}}
    off = {"collision": {"horizon.mobileSource": "fused", "horizon.mobileTilt": False, "ego.mobileRollCorrect": False}}
    on = {"collision": {"horizon.mobileSource": "absolute", "horizon.mobileTilt": True, "ego.mobileRollCorrect": True}}
    _, doc0, ev0 = replay("chest0004_review9", overrides={**base, "collision": {**load_fixture("chest0004_review9")[0]["overrides"]["collision"]}})
    ov = load_fixture("chest0004_review9")[0]["overrides"]["collision"]
    _, doc1, ev1 = replay("chest0004_review9", overrides={"collision": {**ov, **off["collision"]}})
    _, doc2, ev2 = replay("chest0004_review9", overrides={"collision": {**ov, **on["collision"]}})
    key = lambda e: [(x["t"], x["type"], x.get("text")) for x in e["events"]]       # noqa: E731
    assert key(ev0) == key(ev1) == key(ev2)
    assert doc0["frames"][50]["horizonY"] == doc2["frames"][50]["horizonY"]
    assert "groundGeometry" not in doc2["settings"] and doc2["settings"]["horizonSource"] != "absolute"


# -- 4. the map ---------------------------------------------------------------------------------------------------------------------------

def _observer(tilt):
    names = ["flat road", "flat sidewalk", "building", "pole", "nature sky"]
    cfg = worldmap.load_config()
    kind = worldmap.class_kinds(cfg, names)
    st = {"hfovDeg": 68.3, "lens": K.to_dict("K"), "cameraHeightM": 1.3, "projection": "rectilinear", "distanceSource": "depth", "objectDistance": "depth",
          "useHorizon": True, **({"groundGeometry": "tilt"} if tilt else {})}
    return worldmap.Observer(cfg, st, kind, 135, 240, None, names), names


def test_observer_ground_xy_is_the_inverse_of_the_surface_projection():
    ob, _ = _observer(True)
    horizon = (K.cy - K.fy * math.tan(math.radians(15.0))) / 135.0                   # looking 15 deg down
    rr, cc = np.meshgrid(np.linspace(80.0, 130.0, 12), np.linspace(10.0, 230.0, 12))
    fwd, lat = ob.ground_xy(rr, cc, horizon, 1.4)
    row_f, col_f = gg.ground_pixel(ob.geo, fwd, lat, horizon, 1.4)                   # the map's surface projection (right = lateral: no body offset)
    assert np.abs(row_f - rr).max() < 0.01 and np.abs(col_f - cc).max() < 0.01
    lvl, _ = _observer(False)
    f0, _ = lvl.ground_xy(rr, cc, horizon, 1.4)
    assert (f0 > fwd).all()                                                          # the level formula puts the ground further than the tilted one


def test_wobble_confidence_is_off_by_default_and_down_weights_a_jolt():
    ob, _ = _observer(True)
    fr = {"ego": {"pitchRateDegS": 30.0}}
    assert ob.wobble_confidence(fr) == 1.0                                           # worldmap.wobbleDegPerS 0 = off
    ob.wobble = 10.0
    assert ob.wobble_confidence({"ego": {"pitchRateDegS": 0.0}}) == 1.0
    assert ob.wobble_confidence(fr) == pytest.approx(0.1)
    ob.wobble_free = 20.0                                                            # the walking wobble every frame has: no penalty up to it
    assert ob.wobble_confidence(fr) == pytest.approx(0.5) and ob.wobble_confidence({"ego": {"pitchRateDegS": 15.0}}) == 1.0
    assert ob.wobble_confidence({"ego": {}}) == 1.0 and ob.wobble_confidence({}) == 1.0


def test_camera_height_is_the_lidar_planes_on_a_tilted_run_only():
    on, _ = _observer(True)
    off, _ = _observer(False)
    fr = {"ego": {"cameraHeightM": 1.41, "cameraHeightSource": "lidar"}}
    assert on.frame_cam_h(fr) == 1.41 and off.frame_cam_h(fr) == 1.3 and on.frame_cam_h({}) == 1.3


# -- 5. the review-1 fixture (Chest-left-iphone-0014, run e7680c2e2761) ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def phone():
    meta, z = load_fixture("iphone0014_review1")
    return meta, z


def test_fixture_is_the_users_review(phone):
    meta, z = phone
    assert len(meta["annotations"]) == 12 and meta["summary"] == {"correct": 8, "incorrect": 4, "remove": 0, "added": 0}
    assert {a["t"] for a in meta["annotations"]} >= {14.6676, 68.0041}
    assert z["w0_lidar"].shape == z["w0_depth"].shape and bool(z["w0_lidar_ok"].any())
    assert meta["sensorsExtras"]["imu"]["host"] is True


def _crosswalk(ev, t0, t1):
    return [e for e in ev["events"] if e["type"] == "speech" and t0 <= e["t"] <= t1 and "crosswalk" in e["text"]]


def _frame(doc, t):
    return min(doc["frames"], key=lambda f: abs(f["t"] - t))


def test_review1_a_feature_is_placed_by_the_tilted_ground_not_by_the_mono_depth():
    """14.67 s: the crosswalk's near edge (grid row 63) read 9.09 m from the mono depth (v26.5.6: "crosswalk at 12 in 14", the user's truth 8).
    A crosswalk lies ON the ground: its distance is the tilted ground ray's (the LiDAR plane's camera height, the IMU pitch's horizon, the
    roll), which is what the LiDAR check validates within 2 % at 1 - 5 m; the mono depth stays in ``depthM``."""
    meta, doc, _ = replay("iphone0014_review1", "w0")
    fr = _frame(doc, 14.6676)
    cw = [h for h in fr["hazards"] if h["className"] == "crosswalk"]
    assert cw
    geo = gg.Geometry.from_lens(K, fr["ego"]["cameraHeightM"])
    geo.roll = math.radians(fr["ego"]["rollCorrectDeg"])
    for h in cw:
        want = float(gg.ground_point(geo, h["contactY"] * 135.0, 120.0, fr["horizonY"])[0])
        assert math.isfinite(want) and want < h["depthM"]                             # nearer than the mono depth (far ground reads 20 % too far)
        assert 0.7 < h["distanceM"] / want < 1.3                                      # (the track's smoothed contact row and its column: a few %)
        assert h["distanceM"] < 0.95 * h["depthM"]
    _, off, _ = replay("iphone0014_review1", "w0", overrides={"collision": {"distance.mobileFeatureGround": False}})
    assert all(abs(h["distanceM"] - h["depthM"]) < 1e-6 for h in _frame(off, 14.6676)["hazards"] if h["className"] == "crosswalk")  # the switch: depth


def test_review1_crosswalk_phrase_is_not_farther_than_before(phone):
    """v26.5.6 said "crosswalk at 11:45 in 11" with stepsNow 14 at 14.67 s (the user: truth 8). The ground geometry is exact to 2 % against the
    LiDAR at 1 - 5 m; beyond it the crosswalk (7 - 9 m) is as far as the roll-corrected ground ray puts it (DECISIONS v26.5.7: 11 - 14 steps,
    the user's 8 is not reached; both reviewed crosswalk phrases are about 0.9 m per counted step)."""
    meta, _, ev = replay("iphone0014_review1", "w0")
    cw = _crosswalk(ev, 13.5, 15.5)
    assert cw, "the 14.67 s crosswalk phrase is still said"
    assert cw[0]["predicted"]["stepsNow"] <= 14
    stored = [e for e in meta["systemEventsV26_2_14"] if e["type"] == "speech" and "crosswalk" in e["text"] and 13.5 <= e["t"] <= 15.5][0]
    assert stored["predicted"]["stepsNow"] == 14


def test_review1_hazards_carry_the_phone_geometry(phone):
    meta, doc, _ = replay("iphone0014_review1", "w0")
    st = doc["settings"]
    assert st["horizonSource"] == "absolute" and st["groundGeometry"] == "tilt"
    hy = np.array([f["horizonY"] for f in doc["frames"]])
    pitch = np.array([f["ego"]["pitchDeg"] for f in doc["frames"]])
    assert hy.min() < 0.3 and np.corrcoef(hy, pitch)[0, 1] > 0.99                   # the horizon is the pitch's, not the slow image estimate
    assert all("pitchRateDegS" in f["ego"] for f in doc["frames"])
