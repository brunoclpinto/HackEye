"""Tests for engine.pipeline.pipeline (v26.3.0 p4-06): ``Pipeline``, its stats, the facade-only ``collision.py``.

(v26.6.2: the tests on GoPro fixtures were removed.)"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

import collision
from lab import collisions

SRC = Path(__file__).resolve().parents[3] / "src"
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
FIXTURE = "iphone0024_walls"  # v26.6.2: the phone window (was chest0004_review9, a GoPro fixture)
N_FRAMES = 10  # a ~1.7 s window keeps the call fast
WORLD_TRACK_FRAMES = 10


def _call(worldmap_config: dict[str, Any] | None) -> tuple[tuple[Any, ...], dict[str, Any]]:
    """(positional args, keywords) of ``run_collision`` for the first N_FRAMES frames of the fixture window."""
    meta = json.loads((FIXTURES / f"{FIXTURE}.json").read_text())
    with np.load(FIXTURES / f"{FIXTURE}.npz") as z:
        grids, times = z["w0_grids"][:N_FRAMES], z["w0_t"][:N_FRAMES]
        motion = {"t": z["w0_mt"], "dx": z["w0_mdx"], "dy": z["w0_mdy"], "resid": z["w0_mresid"]}
        d = meta["depth"]
        depth = {
            "t": times,
            "depth": z["w0_depth"][:N_FRAMES],
            "units": d["units"],
            "anchor": "plane",
        }  # v26.6.2: the phone fixture's plane-lidar needs a LiDAR; these tests run the plane anchor
        sensors = {k[len("sensors_") :]: z[k] for k in z.files if k.startswith("sensors_")}
    ov = meta.get("overrides", {})
    config = collisions.apply_overrides(collision.load_config(), ov, "collision")
    s = meta["settings"]
    settings = collision.resolve_settings(
        config,
        s["mount"],
        s["hfovDeg"],
        s["cameraHeightM"],
        s["stepLengthM"],
        distance_source=s.get("distanceSource", "ground"),
        user_height_m=s.get("userHeightM"),
        camera_location=s.get("cameraLocation"),
        camera_side=s.get("cameraSide"),
        object_distance=s.get("objectDistance"),
        use_horizon=s.get("useHorizon"),
    )
    sounds = {"kinds": {}, "speechRate": meta.get("speechRate", 1.0)}
    args = (grids, times, meta["classNames"], config, settings)
    kw = {"motion": motion, "depth": depth, "sounds": sounds, "worldmap_config": worldmap_config, "sensors": sensors}
    return args, kw


def _canon(doc: dict[str, Any]) -> Any:
    """The document the way the equivalence tool compares it: rounded, timing and version keys dropped."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
    import equivalence

    def strip(o: Any) -> Any:
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k not in equivalence.VOLATILE}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o

    return strip(equivalence.canon(doc))


def test_collision_py_is_docstring_future_imports_and_all_only() -> None:
    tree = ast.parse((SRC / "collision.py").read_text())
    body = tree.body
    doc = body[0]
    assert isinstance(doc, ast.Expr)
    assert isinstance(doc.value, ast.Constant)
    assert isinstance(doc.value.value, str)
    for node in body[1:]:
        if isinstance(node, ast.ImportFrom | ast.Import):
            continue
        if isinstance(node, ast.Assign) and [t.id for t in node.targets if isinstance(t, ast.Name)] == ["__all__"]:
            continue
        raise AssertionError(f"collision.py line {node.lineno}: {type(node).__name__} is not allowed in a facade")
