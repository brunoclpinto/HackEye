"""engine.reference.hindsight_map: nearest-range wins, movers ignored, height rules."""

from __future__ import annotations

from typing import Any

import numpy as np

SURFACE, OBJECT, MOVER, UNKNOWN = 1, 2, 3, 255


def _frame(
    points: list[tuple[float, float, float]],
    kinds: list[int],
    conf: list[float] | None = None,
    cam: tuple[float, float] = (0.0, 0.0),
) -> dict[str, Any]:
    return {
        "points": np.array(points, dtype=np.float64).reshape(-1, 3),
        "kinds": np.array(kinds, dtype=np.uint8),
        "conf": np.array(conf if conf is not None else [1.0] * len(kinds), dtype=np.float64),
        "camera_xy": np.array(cam, dtype=np.float64),
    }


def _at(res: dict[str, Any], x: float, y: float) -> int:
    """Kind of the cell containing (x, y); UNKNOWN when outside the grid."""
    j = int(np.floor((x - res["x0"]) / res["cellM"]))
    i = int(np.floor((y - res["y0"]) / res["cellM"]))
    kind = res["kind"]
    if i < 0 or j < 0 or i >= kind.shape[0] or j >= kind.shape[1]:
        return UNKNOWN
    return int(kind[i, j])


def _range_at(res: dict[str, Any], x: float, y: float) -> float:
    j = int(np.floor((x - res["x0"]) / res["cellM"]))
    i = int(np.floor((y - res["y0"]) / res["cellM"]))
    return float(res["rangeM"][i, j])


SENTINEL = ((1.05, 0.05, 0.0), SURFACE)


def _run(frames: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    from engine.reference import hindsight_map

    return hindsight_map(frames, cell_m=0.1, max_range_m=6.0, **kw)


def test_basic_surface_object_and_result_layout() -> None:
    f = _frame([(3.05, 0.05, 0.0), (2.05, 1.05, 1.0)], [SURFACE, OBJECT])
    res = _run([f])
    assert res["kind"].dtype == np.uint8
    assert res["kind"].ndim == 2
    assert res["rangeM"].shape == res["kind"].shape
    assert abs(res["cellM"] - 0.1) < 1e-12
    assert _at(res, 3.05, 0.05) == SURFACE
    assert _at(res, 2.05, 1.05) == OBJECT
    assert abs(_range_at(res, 3.05, 0.05) - np.hypot(3.05, 0.05)) < 0.02
    assert _at(res, 2.55, 0.55) == UNKNOWN


def test_nearest_range_wins_regardless_of_order() -> None:
    far = _frame([(3.05, 0.05, 1.0)], [OBJECT], cam=(0.0, 0.0))
    near = _frame([(3.05, 0.05, 0.0)], [SURFACE], cam=(2.0, 0.0))
    for frames in ([far, near], [near, far]):
        res = _run(frames)
        assert _at(res, 3.05, 0.05) == SURFACE
        assert abs(_range_at(res, 3.05, 0.05) - 1.05) < 0.02


def test_tie_goes_to_higher_conf() -> None:
    for c_obj, c_surf, want in ((0.9, 0.4, OBJECT), (0.3, 0.8, SURFACE)):
        obj = _frame([(2.05, 0.05, 1.0)], [OBJECT], [c_obj])
        surf = _frame([(2.05, 0.05, 0.0)], [SURFACE], [c_surf])
        for frames in ([obj, surf], [surf, obj]):
            assert _at(_run(frames), 2.05, 0.05) == want


def test_movers_are_ignored() -> None:
    sentinel = _frame([(1.05, 0.05, 0.0)], [SURFACE])
    mover_only = _frame([(2.05, 0.05, 1.0)], [MOVER])
    assert _at(_run([sentinel, mover_only]), 2.05, 0.05) == UNKNOWN
    # a nearer mover does not hide a farther surface observation
    near_mover = _frame([(3.05, 0.05, 1.0)], [MOVER], cam=(2.0, 0.0))
    far_surface = _frame([(3.05, 0.05, 0.0)], [SURFACE], cam=(0.0, 0.0))
    res = _run([near_mover, far_surface])
    assert _at(res, 3.05, 0.05) == SURFACE
    assert abs(_range_at(res, 3.05, 0.05) - np.hypot(3.05, 0.05)) < 0.02


def test_points_beyond_max_range_are_ignored() -> None:
    f = _frame([(5.85, 0.05, 0.0), (6.55, 0.05, 0.0), (1.05, 0.05, 0.0)], [SURFACE] * 3)
    res = _run([f])
    assert _at(res, 5.85, 0.05) == SURFACE
    assert _at(res, 6.55, 0.05) == UNKNOWN


def test_range_is_measured_from_the_frame_camera() -> None:
    f = _frame([(10.05, 0.05, 0.0)], [SURFACE], cam=(8.0, 0.0))
    assert _at(_run([f]), 10.05, 0.05) == SURFACE


def test_height_rules() -> None:
    pts = [
        (1.05, 0.05, 0.5),  # surface kind, 0.3-2.0 m above the plane -> object
        (2.05, 0.05, 2.5),  # too high -> ignored
        (3.05, 0.05, 0.2),  # between the surface band and the object band -> ignored
        (4.05, 0.05, 0.1),  # surface
        (5.05, 0.05, -0.1),  # surface
        (1.05, 1.05, -0.5),  # below the plane -> ignored
        (0.55, 0.55, 1.5),  # object kind
    ]
    res = _run([_frame(pts, [SURFACE] * 6 + [OBJECT])])
    assert _at(res, 1.05, 0.05) == OBJECT
    assert _at(res, 2.05, 0.05) == UNKNOWN
    assert _at(res, 3.05, 0.05) == UNKNOWN
    assert _at(res, 4.05, 0.05) == SURFACE
    assert _at(res, 5.05, 0.05) == SURFACE
    assert _at(res, 1.05, 1.05) == UNKNOWN
    assert _at(res, 0.55, 0.55) == OBJECT


def test_custom_height_thresholds() -> None:
    f = _frame([(1.05, 0.05, 0.2), (2.05, 0.05, 0.0)], [SURFACE, SURFACE])
    res = _run([f], obj_min_h=0.15, surf_tol_m=0.1)
    assert _at(res, 1.05, 0.05) == OBJECT
    assert _at(res, 2.05, 0.05) == SURFACE
