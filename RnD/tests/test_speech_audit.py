"""v26.5.4: ``tools/speech_audit.py`` labels (real / wrong distance / phantom / beside / unknown) on hand-made items and LiDAR grids."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import numpy as np

RND = Path(__file__).resolve().parents[1]
LENS = {"fx": 177.0, "cx": 120.0, "w": 240.0}


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_speech_audit_tool", RND / "tools" / "speech_audit.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _item(d: float, lat: float = 0.0, role: str = "danger", **kw: object) -> dict[str, object]:
    return {"distanceM": d, "lateralM": lat, "role": role, "bboxFull": [0.4, 0.4, 0.6, 0.8], "collision": False, **kw}


def _lidar(z: float | None) -> np.ndarray:
    g = np.full((68, 120), np.nan, np.float32)
    g[:, :44] = 3.0  # the sensor works beside the item
    if z is not None:
        g[27:55, 48:72] = z
    return g


def test_labels_against_lidar_and_tracks() -> None:
    sa = _tool()
    wt = {"age": 3.0, "trusted": False, "onCourse": False}

    def lab(item: dict[str, object], z: float | None, track: dict | None = wt, warning: bool = True) -> str:
        ls = sa.lidar_stats(item, _lidar(z), LENS)
        return sa.classify(item, track, ls, LENS, 0.67, 0.6, warning)[0]

    assert lab(_item(3.0), 3.2) == "real"  # within one step of the LiDAR surface
    assert lab(_item(2.0), 3.4) == "wrong"  # a confirmed track, the distance is 1.4 m short
    assert lab(_item(2.0), 3.4, track=None) == "phantom"  # the same without a track
    assert lab(_item(3.0, lat=2.5), 3.0) == "beside"  # a warning for an item 2.5 m off the axis
    assert lab(_item(3.0, lat=2.5, role="context"), 3.0) == "real"  # context items are beside by design
    assert lab(_item(3.0, lat=2.5, collision=True), 3.0) == "real"  # on a collision course
    assert lab(_item(8.0), None) == "real"  # beyond LiDAR range: the confirmed track decides
    assert lab(_item(8.0), None, track=None) == "unknown"
    assert lab(_item(3.0), None, track=None) == "phantom"  # the sensor works at the item's rows but returns nothing at its base


def test_tally_counts_classes() -> None:
    sa = _tool()
    rows = [{"type": "speech", "cls": "real", "basis": "lidar"}, {"type": "speech", "cls": "wrong"}, {"type": "beeps", "cls": "phantom"}]
    t = sa.tally(rows, "speech")
    assert (t["total"], t["real"], t["wrong"], t["lidarReal"]) == (2, 1, 1, 1)
    assert sa.tally(rows, "beeps")["phantom"] == 1


def test_repeated_set_flags_are_all_kept() -> None:
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("_sa", Path(__file__).resolve().parents[1] / "tools" / "speech_audit.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    argv = ["run", "--set", "a.b=1", "--json", "x.json", "--set", "c=2", "d=3"]
    assert mod.set_args(argv) == ["a.b=1", "c=2", "d=3"]
