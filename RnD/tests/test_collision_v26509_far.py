"""v26.5.9 (W1): far distances and merged items -- the ground-contact cross-check beyond the LiDAR's reach
(``distance.groundCheck``) and the people split by depth ratio (``personSplit.depthRatio``); plan ``docs/plans/v26.5.9.md``,
fixture ``iphone0014_review4`` (the 142.0 s jogger + far walkers, the 88.84 s vehicle)."""
from __future__ import annotations

import copy
import types

import numpy as np
import math

import pytest

import collision as col
from engine.depthscale import GroundCheck
from tests.replay import replay
from tests.test_collision import CONFIG, F, H, HC, HV, ID, NAMES, W, base_grid, row_for

D = 6.0
GC = col.load_config()["distance"]["groundCheck"]
LUT = np.zeros(len(NAMES), dtype=bool)
LUT[ID["flat road"]] = True


def _item(cls="person", depth=12.6, base_row=60, base_col=10, clipped=False):
    return types.SimpleNamespace(class_name=cls, depth_m=depth, base_row=base_row, base_col=base_col, clipped=clipped,
                                 raw_depth_m=None, ground_m=None, dist_source="")


def _grid(h=100, w=20):
    g = np.zeros((h, w), dtype=int)
    g[61:, :] = ID["flat road"]
    return g


def _check(it, ground, y=0.5, horizon=0.3, **cfg):
    gc = GroundCheck({**GC, **cfg}, 100, LUT)
    return gc.apply(it, _grid(), y, horizon, ground)


# -- the ground-contact cross-check -------------------------------------------------------------------------------------------------------

def test_config_ships_the_rule():
    c = col.load_config()
    assert c["distance"]["groundCheck"]["enabled"] is True and c["distance"]["groundCheck"]["maxRatio"] == 1.25
    assert c["distance"]["groundCheck"]["fromM"] == 5.0 and c["personSplit"]["depthRatio"] == 1.5


def test_a_far_depth_that_disagrees_with_the_ground_is_replaced_by_the_ground():
    it = _item(depth=12.6)
    assert _check(it, 8.7) == 8.7
    assert (it.dist_source, it.raw_depth_m, it.ground_m) == ("ground", 12.6, 8.7)


def test_agreement_within_the_ratio_keeps_the_depth():
    it = _item(depth=10.0)
    assert _check(it, 8.5) is None and it.dist_source == ""
    assert _check(_item(depth=10.0), 11.5) is None


def test_the_lidar_range_is_never_touched():
    assert _check(_item(depth=4.0), 3.0) is None        # both inside the LiDAR's reach
    assert _check(_item(depth=4.9), 12.0) is None       # a near LiDAR reading under a far contact is another surface: it stays
    assert _check(_item("vehicle", depth=2.3), 15.0) is None
    assert _check(_item(depth=3.0), 4.4) is None


def test_a_depth_beyond_the_lidar_that_reads_too_near_is_corrected():
    it = _item("vehicle", depth=6.0)
    assert _check(it, 15.0) == 15.0 and it.dist_source == "ground"


def test_only_ground_standing_classes_on_a_surface_are_checked():
    assert _check(_item("pole", depth=12.6), 8.7) is None                                   # not a listed class
    assert _check(_item(depth=12.6, clipped=True), 8.7) is None                             # its distance is a lower bound
    assert _check(_item(depth=12.6, base_row=30), 8.7) is None                              # nothing walkable under its base
    assert _check(_item(depth=12.6), 8.7, y=0.31) is None                                   # 1 row below the horizon: no ground contact
    assert _check(_item(depth=12.6), 80.0) is None                                          # a ground beyond maxGroundM is noise
    assert _check(_item(depth=None), 8.7) is None


def test_blend_mode_is_the_geometric_mean():
    assert _check(_item(depth=12.6), 8.7, mode="blend") == pytest.approx((12.6 * 8.7) ** 0.5)


# -- the people split by depth ratio -----------------------------------------------------------------------------------------------------

def _split_items(ratio_dmap, **over):
    g = base_grid()
    bottom = int(round(row_for(D)))
    top = bottom - int(round(1.7 * F / D))
    lo, hi = int(W / 2 - 0.6 * F / D), int(W / 2 + 0.6 * F / D)
    g[top:bottom, lo:hi] = ID["person"]                                    # a flat-topped blob 1.2 m wide: no head valley
    config = copy.deepcopy(CONFIG)
    config["personSplit"] = {**config["personSplit"], "enabled": True, "splitDepthJumpM": 0.0, "depthRatio": 1.5, **over}
    ids = col.resolve_class_ids(config, NAMES)
    region = col.walking_region(g, ids, config)
    geo = col._frame_geometry(H, W, HV, HC, F, 118.0, 0.6, region, config["roles"]["boundaryMarginPx"])
    return [i for i in col.detect_items(g, ids, geo, config, None, ratio_dmap) if i.class_name == "person"]


def test_a_depth_ratio_splits_the_near_person_from_the_far_ones():
    dmap = np.full((H, W), 10.0)
    dmap[:, W // 2:] = 25.0                                                # the right half reads 2.5 times deeper
    assert len(_split_items(None)) == 1
    assert len(_split_items(dmap)) == 2


def test_a_ratio_below_the_threshold_or_off_is_one_item():
    dmap = np.full((H, W), 10.0)
    dmap[:, W // 2:] = 13.0                                                # 1.3 < 1.5
    assert len(_split_items(dmap)) == 1
    dmap[:, W // 2:] = 25.0
    assert len(_split_items(dmap, depthRatio=0.0)) == 1


# -- the review 4 cases -------------------------------------------------------------------------------------------------------------------

def _frame(doc, t):
    return min(doc["frames"], key=lambda f: abs(f["t"] - t))


def test_142_s_the_jogger_is_his_own_item_at_about_9_m():
    _meta, doc, _ev = replay("iphone0014_review4", "w2")
    people = [h for h in _frame(doc, 142.0)["hazards"] if h["className"] == "person" and 0.45 <= h["bbox"][0] <= 0.7]
    jogger = [h for h in people if h["bbox"][3] > 0.5 and h["bbox"][0] >= 0.52]
    assert len(jogger) == 1 and jogger[0]["bbox"][2] - jogger[0]["bbox"][0] < 0.07       # the jogger only, not the 3-person box
    assert 8.0 <= jogger[0]["distanceM"] <= 10.0 and jogger[0]["distanceSource"] == "ground"
    walker = [h for h in people if abs(h["bbox"][0] - 0.6167) < 0.02]
    assert len(walker) == 1 and 8.0 <= walker[0]["distanceM"] <= 10.0


def test_lidar_range_distances_of_review_4_are_unchanged():
    """No item whose depth distance is <= 5 m changes (a ground-sourced item has a depth beyond 5 m)."""
    _meta, doc, _ev = replay("iphone0014_review4", "w2")
    for f in doc["frames"]:
        for h in f["hazards"]:
            if h.get("distanceSource") == "ground":
                assert h["rawDepthM"] > 5.0


# -- v26.5.16 A4: the near no-LiDAR blend (default off; never on a LiDAR pass) ----------------------------------------------------------------

def test_near_nolidar_blend_is_off_by_default_and_weighted_when_on():
    assert GC["noLidar"]["enabled"] is False
    assert _check(_item(depth=4.0), 2.5) is None  # off: inside the LiDAR range, untouched
    nl = {"noLidar": {"enabled": True, "fromM": 2.0, "toM": 6.0, "maxRatio": 1.25, "weight": 0.5}}
    it = _item(depth=4.0)
    assert _check(it, 2.5, **nl) == pytest.approx(math.sqrt(4.0 * 2.5)) and it.dist_source == "ground"
    assert _check(_item(depth=4.0), 3.6, **nl) is None  # within the ratio
    assert _check(_item(depth=4.0), 2.5, **{"noLidar": {**nl["noLidar"], "weight": 1.0}}) == pytest.approx(2.5)
    assert _check(_item(depth=7.0), 4.0, **nl) == 4.0  # beyond toM: the v26.5.9 far rule


# -- v26.5.16 A5: the no-LiDAR warning-reach margin ---------------------------------------------------------------------------------------

def test_widen_roles_scales_only_the_reach_keys():
    from engine.pipeline.stages import widen_roles

    r = col.load_config()["roles"]
    w = widen_roles(r, 0.25)
    for k in ("dangerSteps", "movingDangerSteps", "approachDangerSteps", "proximitySteps"):
        assert w[k] == pytest.approx(r[k] * 1.25)
    assert w["finalSteps"] == r["finalSteps"] and r is not w and r["dangerSteps"] == 10
    assert col.load_config()["calibration"]["noLidar"]["stepMargin"] == 0.0
