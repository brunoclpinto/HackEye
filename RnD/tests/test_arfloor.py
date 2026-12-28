"""v26.6.9: ``engine.egosignals.arfloor.ARFloorHeight`` (the causal ARKit floor-plane camera height) and the ``depth.cameraHeight.source``
choice (``stages._camera_height``)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from engine.egosignals.arfloor import ARFloorHeight
from engine.pipeline import stages
from tests.test_arkit_truth import _plane, _walk, tr


def _sens(seconds: float = 40.0, floor_y: float = 0.0) -> dict[str, Any]:
    s = _walk(seconds)
    s["planes"] = [_plane("floor", 0.5 * k, floor_y, (400.0, 400.0), ex_x=0.01 * k) for k in range(int(seconds * 2))]
    return s


def _run(af: ARFloorHeight, ts: np.ndarray, lead: float = 0.1) -> list[float | None]:
    return [af.update(float(t), float(t) + lead) for t in ts]


def test_value_is_the_floor_height_after_min_samples() -> None:
    af = ARFloorHeight()
    af.set_source(_sens())
    v = _run(af, np.arange(10.0, 20.0, 0.2))
    assert af.available and v[0] is None  # a window needs minSamples (a plane, the pose: first samples exist, the median waits)
    assert v[-1] == pytest.approx(1.3)


def test_sample_matches_the_truth_selection() -> None:
    s = _sens()
    s["planes"] += [_plane("stale", 0.5 * k, -1.0, (400.0, 400.0)) for k in range(80)]  # lower, never changes: guarded
    s["planes"] += [_plane("near", 0.5 * k, 1.1, (400.0, 400.0), ex_x=0.01 * k) for k in range(80)]  # 0.2 m below: too close
    af = ARFloorHeight()
    af.set_source(s)
    tg = np.arange(10.0, 30.0, 1.0)
    truth = tr.floor_height(s, tg)
    got = np.array([np.nan if (h := af._sample(float(t))) is None else h for t in tg])
    assert np.allclose(got, truth, equal_nan=True) and np.allclose(got, 1.3)


def test_causal_a_plane_added_later_is_not_seen() -> None:
    s = _sens(20.0)
    s["planes"] = [p for p in s["planes"] if p["t"] >= 8.0]  # the floor appears at 8 s
    af = ARFloorHeight()
    af.set_source(s)
    v = _run(af, np.arange(0.0, 7.5, 0.2))
    assert all(x is None for x in v)


def test_no_planes_or_no_pose_is_unavailable() -> None:
    af = ARFloorHeight()
    af.set_source({"arpose_t": np.zeros(1), "arpose": np.eye(4)[None], "arpose_tracking": np.zeros(1, dtype=np.int8)})
    assert not af.available and af.update(1.0, 1.1) is None and af.value() is None
    af.set_source(None)
    assert not af.available and af.update(1.0, 1.1) is None


def test_limited_tracking_gives_no_sample() -> None:
    s = _sens()
    s["arpose_tracking"] = np.full(len(s["arpose_t"]), 1, dtype=np.int8)
    af = ARFloorHeight()
    af.set_source(s)
    assert all(x is None for x in _run(af, np.arange(10.0, 15.0, 0.2)))


def test_jump_guard_holds_a_lone_outlier_and_accepts_a_sustained_change() -> None:
    af = ARFloorHeight()
    af.set_source(_sens())
    _run(af, np.arange(10.0, 20.0, 0.2))
    assert af.value() == pytest.approx(1.3)
    seq = iter([2.2] + [1.3] * 10)  # a lone 0.9 m outlier
    af._sample = lambda cut: next(seq)  # type: ignore[method-assign]
    t = 20.0
    af.update(t, t)
    assert af.guarded == 1 and af.value() == pytest.approx(1.3)
    for _ in range(10):
        t += 0.2
        af.update(t, t)
    assert af.value() == pytest.approx(1.3) and not af.pending
    af._sample = lambda cut: 2.5  # a real change (stairs): accepted after jumpHoldS of agreeing samples
    for _ in range(40):
        t += 0.2
        af.update(t, t)
    assert af.value() == pytest.approx(2.5)


def _state(source: str, lidar_h: float | None, ar_h: float | None) -> Any:
    lid = None if lidar_h is None and source != "x" else SimpleNamespace(height_m=lambda: lidar_h)
    ar = None if ar_h is None else SimpleNamespace(value=lambda: ar_h)
    return SimpleNamespace(
        h_source=source, lidar=lid, arfloor=ar, settings=SimpleNamespace(camera_height_m=1.4), config={}, sensors=None
    )


@pytest.mark.parametrize(
    ("source", "lid", "ar", "want"),
    [
        ("lidar", 1.38, 1.30, (1.38, "lidar")),
        ("lidar", None, 1.30, (None, "setting")),  # the app: LiDAR else the setting; never the plane
        ("arkit-plane", 1.38, 1.30, (1.30, "arkit-plane")),
        ("arkit-plane", 1.38, None, (None, "setting")),
        ("auto", 1.38, 1.30, (1.38, "lidar")),
        ("auto", None, 1.30, (1.30, "arkit-plane")),
        ("auto", None, None, (None, "setting")),
        ("setting", 1.38, 1.30, (None, "setting")),
    ],
)
def test_source_precedence(source: str, lid: float | None, ar: float | None, want: tuple[float | None, str]) -> None:
    s = _state(source, lid, ar)
    if lid is None:
        s.lidar = None
    assert stages._camera_height(s) == want  # type: ignore[arg-type]
    assert stages._camera_height_m(s) == (1.4 if want[0] is None else want[0])  # type: ignore[arg-type]


def test_setup_default_builds_nothing_and_a_bad_source_raises() -> None:
    s = SimpleNamespace(config={}, sensors={"planes": [1]})
    stages._camera_height_setup(s)  # type: ignore[arg-type]
    assert s.h_source == "lidar" and s.arfloor is None
    s2 = SimpleNamespace(config={"depth": {"cameraHeight": {"source": "bogus"}}}, sensors=None)
    with pytest.raises(ValueError, match="cameraHeight.source"):
        stages._camera_height_setup(s2)  # type: ignore[arg-type]
    s3 = SimpleNamespace(config={"depth": {"cameraHeight": {"source": "auto"}}}, sensors=_sens())
    stages._camera_height_setup(s3)  # type: ignore[arg-type]
    assert isinstance(s3.arfloor, ARFloorHeight) and s3.arfloor.available
