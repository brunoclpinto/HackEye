"""v26.5.1 (W2): the spoken clock and the pan are relative to the walking axis: bearing (camera frame) - psi_w."""

from __future__ import annotations

import copy
from typing import Any

import pytest

import collision as col
from engine.core.types import Item
from engine.pipeline import stages
from engine.speech.policy import SpeechPolicy


def _item(bearing: float, dist: float = 6.0, lat: float = 0.0) -> Item:
    return Item(
        group="static", class_name="pole", bbox=[0.4, 0.4, 0.5, 0.6], contact_y=0.6, distance_m=dist, lateral_m=lat,
        bearing=bearing, clock=12, pan=0.0, area_frac=0.01, clipped=False, touches=True, lane_hit=True,
        along_path=False, lane_cover=0.3,
    )  # fmt: skip


def test_walk_clock_rewrites_clock_and_pan_but_not_the_bearing() -> None:
    items = [_item(15.0), _item(-20.0), _item(0.0)]
    stages._walk_clock(items, 15.0)
    a, b, c = items
    assert (a.clock_q, a.clock_text, a.pan) == (0, "12", 0.0)  # dead ahead of the WALKER
    assert b.bearing == -20.0  # the camera bearing is untouched
    assert b.clock_q == -5
    assert c.clock_q == -2  # the camera's own axis is 15 deg left of the walking axis: 11:30
    assert c.clock_text == "11:30"
    assert c.pan < 0.0


def test_walk_clock_is_a_no_op_at_zero_and_none() -> None:
    it = _item(15.0)
    before = (it.clock, it.clock_q, it.clock_text, it.pan)
    stages._walk_clock([it], 0.0)
    stages._walk_clock([it], None)  # type: ignore[arg-type]
    assert (it.clock, it.clock_q, it.clock_text, it.pan) == before


def test_predictive_view_speaks_the_walking_clock() -> None:
    cfg: dict[str, Any] = copy.deepcopy(col.load_config())
    cfg["speech"]["predictive"]["enabled"] = True
    pol = SpeechPolicy(cfg)
    pol.ego_u = 1.2
    it = _item(15.0, dist=6.0, lat=1.6)  # atan(1.6 / 6) = 14.9 deg right of the camera axis
    it.clock_q = 2
    base = pol._view(it, 1.0)
    assert base is not None
    pol.walk_yaw = 15.0
    walk = pol._view(it, 1.0)
    assert walk is not None
    assert walk.bearing == pytest.approx(base.bearing)  # the camera bearing is the same
    assert base.clock_q is not None
    assert walk.clock_q is not None
    assert base.clock_q > walk.clock_q  # the walker's clock reads lower (more left)
    assert walk.clock_q <= 0 + pol.pred_clock_hold
