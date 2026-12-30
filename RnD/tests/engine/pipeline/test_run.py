"""Characterisation tests for engine.pipeline.run (v26.3.0 p4-02): the verbatim move of ``run_collision``.

The signature parameters and the digest of the short fixture window below were printed by the legacy
``collision.run_collision`` in the hackeye-rnd image before the move (under the test conftest, which patches
``worldmap.load_config``). The engine module is imported inside each test (it does not exist yet).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

import collision
from lab import collisions

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
FIXTURE = "iphone0024_walls"  # v26.6.2: the phone window (was chest0004_review9, a GoPro fixture)
N_FRAMES = 10  # a ~1.7 s window keeps the call fast

SIGNATURE_PARAMS: list[tuple[str, str]] = [
    ("grids", "<empty>"),
    ("times", "<empty>"),
    ("class_names", "<empty>"),
    ("config", "<empty>"),
    ("settings", "<empty>"),
    ("motion", "None"),
    ("depth", "None"),
    ("window", "None"),
    ("sounds", "None"),
    ("worldmap_config", "None"),
    ("progress", "None"),
    ("sensors", "None"),
    ("lidar", "None"),
    ("sensor_cutoff_t", "None"),  # v26.6.0
    ("runner", "None"),  # v26.7.0
]
LEGACY_MODULES = ("collision", "worldmap", "groundfuse", "worldtracks", "faceedge")


def _call_args(worldmap_config: dict[str, Any] | None) -> tuple[Any, ...]:
    """Positional args and kwargs of ``run_collision`` for the first N_FRAMES frames of the fixture window."""
    meta = json.loads((FIXTURES / f"{FIXTURE}.json").read_text())
    with np.load(FIXTURES / f"{FIXTURE}.npz") as z:
        grids, times = z["w0_grids"][:N_FRAMES], z["w0_t"][:N_FRAMES]
        motion = {"t": z["w0_mt"], "dx": z["w0_mdx"], "dy": z["w0_mdy"], "resid": z["w0_mresid"]}
        d = meta["depth"]
        depth = {"t": times, "depth": z["w0_depth"][:N_FRAMES], "units": d["units"], "anchor": "plane"}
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
    return (grids, times, meta["classNames"], config, settings, motion, depth, sounds, worldmap_config, sensors)


def _canon(doc: dict[str, Any]) -> Any:
    """The hazards document the way the equivalence tool compares it: rounded, timing and version keys dropped."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
    import equivalence

    def strip(o: Any) -> Any:
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k not in equivalence.VOLATILE}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o

    return strip(equivalence.canon(doc))


def test_run_collision_is_the_legacy_name() -> None:
    from engine.pipeline import run

    assert collision.run_collision is run.run_collision


def test_run_collision_signature() -> None:
    import inspect

    from engine.pipeline import run

    sig = inspect.signature(run.run_collision)
    empty = inspect.Parameter.empty
    params = [(p.name, "<empty>" if p.default is empty else repr(p.default)) for p in sig.parameters.values()]
    assert params == SIGNATURE_PARAMS


def test_run_binds_no_legacy_module() -> None:
    from engine.pipeline import run

    bound = [n for n in LEGACY_MODULES if n in vars(run)]
    assert bound == []
