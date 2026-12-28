"""engine.reference snapshot transform: the hindsight map seen through the REFERENCE pose matches the Lab's snapshot.

The Lab side is the real ``engine.worldmap`` (``Observer`` ego grid, ``Fusion.update`` / ``Fusion.snapshot``); the
reference side is built analytically in the reference ground frame (x = first forward, y = left, heading
counter-clockwise).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from tests.phone_lens import PHONE_HFOV_DEG

HFOV, CAM_H, GH, GW = PHONE_HFOV_DEG, 1.4, 135, 240


Snap = tuple[npt.NDArray[Any], npt.NDArray[Any], npt.NDArray[Any], float]


def _lab_snapshot(pose2: tuple[float, float, float]) -> Snap:
    """Object blob seen from the origin pose, snapshot taken from ``pose2``: (object mask, fwd, right, cell)."""
    from engine.worldmap import Fusion, Observer, class_kinds, load_config

    cfg = {**load_config(), "gapCloseM": 0.0, "objectWinShare": 0.0}
    names = [cfg["classes"]["surface"][0], cfg["classes"]["object"][0]]
    kind = class_kinds(cfg, names)
    ob = Observer(cfg, {"hfovDeg": HFOV, "cameraHeightM": CAM_H, "distanceSource": "ground"}, kind, GH, GW)
    fu = Fusion(cfg, kind, np.array([0, 1]), (0.0, 0.0))
    obs = np.full((ob.size, ob.size), 255, np.uint8)
    # 1 m x 1 m blob 3.5-4.5 m ahead and 1-2 m to the right of the initial pose (east = right, north = ahead)
    obs[ob.orow - 45 : ob.orow - 35, ob.oc + 10 : ob.oc + 20] = 1
    w = np.where(obs != 255, 1.0, 0.0).astype(np.float32)
    fu.update(0.0, (0.0, 0.0, 0.0), obs, w, ob)
    classes, _ = fu.snapshot(0.0, pose2, ob)
    return classes == 1, ob.fwd, ob.right, float(ob.cell)


def _hindsight_of_blob() -> dict[str, object]:
    from engine.reference import hindsight_map

    east, north = np.meshgrid(np.arange(1.05, 2.0, 0.1), np.arange(3.55, 4.5, 0.1))
    pts = np.stack([north.ravel(), -east.ravel(), np.zeros(east.size)], axis=1)  # reference: x = north, y = west
    frame = {
        "points": pts,
        "kinds": np.full(len(pts), 2, np.uint8),
        "conf": np.ones(len(pts)),
        "camera_xy": np.zeros(2),
    }
    return hindsight_map([frame], cell_m=0.1, max_range_m=6.0)


def _iou(a: npt.NDArray[Any], b: npt.NDArray[Any]) -> float:
    return float((a & b).sum() / max((a | b).sum(), 1))


@pytest.mark.parametrize("pose2", [(0.0, 0.0, 0.0), (0.5, -1.0, 35.0), (-0.8, 0.6, -50.0)])
def test_hindsight_through_reference_pose_matches_lab_snapshot(pose2: tuple[float, float, float]) -> None:
    from engine.reference import ego_grid, hindsight_in_snapshot, lab_pose_to_reference

    lab_obj, fwd, right, cell = _lab_snapshot(pose2)
    assert lab_obj.any()
    hs = _hindsight_of_blob()
    xy, heading = lab_pose_to_reference(np.array([pose2]))
    f2, r2 = ego_grid(lab_obj.shape[0], lab_obj.shape[1], 100, 200, cell)
    np.testing.assert_allclose(f2, fwd)
    np.testing.assert_allclose(r2, right)
    seen = hindsight_in_snapshot(hs, xy[0], float(heading[0]), f2, r2) == 2
    assert _iou(seen, lab_obj) > 0.8


def test_wrong_heading_sign_or_axis_swap_is_detected() -> None:
    from engine.reference import ego_grid, hindsight_in_snapshot, lab_pose_to_reference

    pose2 = (0.5, -1.0, 35.0)
    lab_obj, _, _, cell = _lab_snapshot(pose2)
    hs = _hindsight_of_blob()
    xy, heading = lab_pose_to_reference(np.array([pose2]))
    f2, r2 = ego_grid(lab_obj.shape[0], lab_obj.shape[1], 100, 200, cell)
    flipped = hindsight_in_snapshot(hs, xy[0], -float(heading[0]), f2, r2) == 2
    swapped = hindsight_in_snapshot(hs, xy[0][::-1], float(heading[0]), f2, r2) == 2
    assert _iou(flipped, lab_obj) < 0.3
    assert _iou(swapped, lab_obj) < 0.3


def test_lab_pose_to_reference_axes() -> None:
    from engine.reference import lab_pose_to_reference

    xy, h = lab_pose_to_reference(np.array([[1.0, 2.0, 30.0]]))  # 1 m east, 2 m north, turned 30 deg to the right
    np.testing.assert_allclose(xy, [[2.0, -1.0]])  # reference x = ahead (north), y = left (west)
    np.testing.assert_allclose(h, [-30.0])  # a right turn is clockwise = negative
