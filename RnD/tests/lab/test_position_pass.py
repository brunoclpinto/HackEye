"""v26.4.4 (S3): ``ego.poseSource`` / ``ego.speedModel`` / ``ego.onePoseAlign`` in the collision pass."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import numpy as np

import collision
import worldmap
from engine.pipeline import run
from engine.position import default_cfg
from lab import collisions
from tests.test_worldmap_v26210 import FPS, HFOV, CAM_H, HORIZON, NAMES, _cfg, _render

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FIXTURE = "chest0004_review9"
N_FRAMES = 40
NEW_KEYS = ("poseSource", "speedModel", "onePoseAlign", "position")


def _args(overrides: dict[str, Any] | None = None, sensors: bool = True, drop_keys: bool = False) -> tuple[Any, ...]:
    meta = json.loads((FIXTURES / f"{FIXTURE}.json").read_text())
    with np.load(FIXTURES / f"{FIXTURE}.npz") as z:
        grids, times = z["w0_grids"][:N_FRAMES], z["w0_t"][:N_FRAMES]
        motion = {"t": z["w0_mt"], "dx": z["w0_mdx"], "dy": z["w0_mdy"], "resid": z["w0_mresid"]}
        d = meta["depth"]
        depth = {"t": times, "depth": z["w0_depth"][:N_FRAMES], "units": d["units"], "anchor": d["anchor"]}
        sens = {k[len("sensors_") :]: z[k] for k in z.files if k.startswith("sensors_")} if sensors else None
    config = collisions.apply_overrides(collision.load_config(), meta.get("overrides", {}), "collision")
    if overrides:
        config = collisions.apply_overrides(config, {"collision": overrides}, "collision")
    if drop_keys:  # a config as it was before v26.4.4
        for k in NEW_KEYS:
            config["ego"].pop(k, None)
    s = meta["settings"]
    settings = collision.resolve_settings(
        config,
        s["mount"],
        s["hfovDeg"],
        s["cameraHeightM"],
        s["stepLengthM"],
        projection=s.get("projection"),
        distance_source=s.get("distanceSource", "ground"),
        user_height_m=s.get("userHeightM"),
        camera_location=s.get("cameraLocation"),
        camera_side=s.get("cameraSide"),
        object_distance=s.get("objectDistance"),
        use_horizon=s.get("useHorizon"),
    )
    sounds = {"kinds": {}, "speechRate": meta.get("speechRate", 1.0)}
    return grids, times, meta["classNames"], config, settings, motion, depth, sounds, sens


def _run(overrides: dict[str, Any] | None = None, **kw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    grids, times, names, config, settings, motion, depth, sounds, sens = _args(overrides, **kw)
    out: tuple[dict[str, Any], dict[str, Any]] = run.run_collision(
        grids, times, names, config, settings, motion, depth=depth, sounds=sounds, sensors=sens
    )
    return out


def _dump(o: Any) -> str:
    return json.dumps(o, sort_keys=True, default=float)


def test_shipped_defaults() -> None:
    ego = collision.load_config()["ego"]
    assert ego["poseSource"] == "legacy" and ego["speedModel"] == "rule" and ego["onePoseAlign"] is True
    assert ego["position"] == default_cfg()  # one source of truth for the filter's numbers


def test_legacy_is_byte_identical_to_a_pre_v2644_config() -> None:
    new = _run()
    old = _run(drop_keys=True)
    assert _dump(new) == _dump(old)
    ego = new[0]["frames"][-1]["ego"]
    assert not any(k.startswith("pose") for k in ego)
    assert "ego" not in new[0]["settings"]


def test_fused_writes_the_pose_keys() -> None:
    doc, _ev = _run({"ego.poseSource": "fused"})
    st = doc["settings"]["ego"]
    assert st["poseSource"] == "fused" and st["poseSourceEffective"] == "fused"
    assert st["speedModelEffective"] == "rule"
    for fr in doc["frames"]:
        e = fr["ego"]
        assert e["poseSource"] == "fused"
        assert isinstance(e["poseX"], float) and isinstance(e["poseY"], float) and e["poseSigmaM"] >= 0.0
    assert doc["frames"][0]["ego"]["headingDeg"] == 0.0
    legacy = _run()[0]
    assert [f["ego"]["headingDeg"] for f in doc["frames"]] != [f["ego"]["headingDeg"] for f in legacy["frames"]]


def test_fused_with_the_learned_speed_model() -> None:
    doc, _ev = _run({"ego.poseSource": "fused", "ego.speedModel": "learned"})
    assert doc["settings"]["ego"]["speedModel"] == "learned"
    assert doc["settings"]["ego"]["speedModelEffective"] in ("learned", "rule")  # rule when steps.json is not there


def test_fused_without_sensors_falls_back_to_legacy() -> None:
    doc, ev = _run({"ego.poseSource": "fused"}, sensors=False)
    st = doc["settings"]["ego"]
    assert st["poseSource"] == "fused" and st["poseSourceEffective"] == "legacy"
    ref_doc, ref_ev = _run(sensors=False)
    fused_doc = copy.deepcopy(doc)
    del fused_doc["settings"]["ego"]
    assert _dump(fused_doc) == _dump(ref_doc) and _dump(ev) == _dump(ref_ev)


def test_unknown_pose_source_is_an_error() -> None:
    import pytest

    with pytest.raises(ValueError, match="poseSource"):
        _run({"ego.poseSource": "kalman"})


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
        "projection": "rectilinear",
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
