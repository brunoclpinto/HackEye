"""v26.4.4 (S3): ``ego.poseSource`` / ``ego.speedModel`` / ``ego.onePoseAlign`` in the collision pass."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import numpy as np

import collision
import worldmap
from engine.position import default_cfg
from tests.test_worldmap_v26210 import FPS, HFOV, CAM_H, HORIZON, NAMES, _cfg, _render

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
N_FRAMES = 40
NEW_KEYS = ("poseSource", "speedModel", "onePoseAlign", "position")


def _dump(o: Any) -> str:
    return json.dumps(o, sort_keys=True, default=float)


def test_shipped_defaults() -> None:
    ego = collision.load_config()["ego"]
    assert ego["poseSource"] == "legacy" and ego["speedModel"] == "rule" and ego["onePoseAlign"] is True
    assert ego["position"] == default_cfg()  # one source of truth for the filter's numbers


def _walk(coll_cfg: dict[str, Any]) -> Any:
    n = int(20.0 * FPS)
    times = np.arange(n) / FPS
    grids = np.stack([_render(0.0, 1.2 * t, 0.0) for t in times])
    egos = [{"speedMps": 1.2, "headingDeg": (1.5 if t > 3.0 else 0.0), "stationary": False} for t in times]
    frames = [{"horizon": HORIZON, "scale": 1.0, "depthScale": None, "ego": e} for e in egos]
    settings = {
        "hfovDeg": HFOV,
        "cameraHeightM": CAM_H,
        "lateralOffsetM": 0.0,
        "distanceSource": "ground",
    }
    wm = worldmap.WorldMap(grids, times, NAMES, frames, settings, coll_cfg, _cfg(poseAlign=True))
    for i in range(n):
        wm.step(i)
    return wm


def test_one_pose_align_false_leaves_align_deg_zero() -> None:
    base = collision.load_config()
    on = _walk(base)
    assert abs(on.align_deg[-1]) > 0.5  # the map does correct the 1.5 deg error by itself
    off_cfg = copy.deepcopy(base)
    off_cfg["ego"]["onePoseAlign"] = False
    off = _walk(off_cfg)
    assert np.all(off.align_deg == 0.0) and np.all(off.align_m == 0.0)
    assert abs(off.pose[-1, 2] - 1.5) < 1e-9
