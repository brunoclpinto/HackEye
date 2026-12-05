"""engine.reference metric functions on hand-made data."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

U = 255
F64 = npt.NDArray[Any]


def _grids() -> tuple[npt.NDArray[Any], npt.NDArray[Any], F64]:
    # one row, 20 cells of 1 m; ahead = cell centre
    lab = np.array([[2, 1, U, 1, 2], [2, 2, 1, 1, 1], [2, 2, 2, 2, 1], [U, U, U, U, U]], dtype=np.uint8).reshape(1, 20)
    ref = np.array([[2, 2, 2, 1, 1], [U, U, U, U, U], [2, 2, 2, 2, 1], [1, 1, 1, 1, 1]], dtype=np.uint8).reshape(1, 20)
    ahead = (np.arange(20) + 0.5).reshape(1, 20)
    return lab, ref, ahead


def test_map_band_scores_hand_made_grids() -> None:
    from engine.reference import map_band_scores

    lab, ref, ahead = _grids()
    out = map_band_scores(lab, ref, ahead)
    assert [b["bandM"] for b in out] == [[0, 5], [5, 10], [10, 15], [15, 20]]
    b0, b1, b2, b3 = out
    assert b0["cells"] == 4
    assert b0["objectPrecision"] == pytest.approx(1 / 2)
    assert b0["objectRecall"] == pytest.approx(1 / 2)
    assert b0["objectIoU"] == pytest.approx(1 / 3)
    assert b0["surfaceAgreement"] == pytest.approx(1 / 2)
    assert b0["labUnknownShare"] == pytest.approx(0.2)
    # reference unknown everywhere: nothing to score
    assert b1["cells"] == 0
    for k in ("objectPrecision", "objectRecall", "objectIoU", "surfaceAgreement", "labUnknownShare"):
        assert b1[k] is None
    # perfect agreement
    assert b2["cells"] == 5
    assert b2["objectPrecision"] == pytest.approx(1.0)
    assert b2["objectRecall"] == pytest.approx(1.0)
    assert b2["objectIoU"] == pytest.approx(1.0)
    assert b2["surfaceAgreement"] == pytest.approx(1.0)
    assert b2["labUnknownShare"] == pytest.approx(0.0)
    # lab unknown everywhere
    assert b3["cells"] == 0
    assert b3["objectPrecision"] is None
    assert b3["labUnknownShare"] == pytest.approx(1.0)


def test_map_band_edges_are_half_open_and_2d_grids() -> None:
    from engine.reference import map_band_scores

    lab = np.full((2, 3), 2, dtype=np.uint8)
    ref = np.full((2, 3), 2, dtype=np.uint8)
    ahead = np.array([[4.99, 5.0, 19.99], [20.0, 25.0, 0.0]])
    out = map_band_scores(lab, ref, ahead)
    assert [b["cells"] for b in out] == [2, 1, 0, 1]


def _pose_t() -> F64:
    return np.arange(0.0, 40.5, 0.5)


def _arc(t: F64, speed: float, omega_deg_s: float) -> tuple[F64, F64]:
    w = np.radians(omega_deg_s)
    r = speed / w
    xy = np.stack([r * np.sin(w * t), r * (1 - np.cos(w * t))], axis=1)
    return xy, omega_deg_s * t


def _expected_arc_error(speed_lab: float, speed_ref: float, omega_deg_s: float, seg: float) -> float:
    w = np.radians(omega_deg_s)
    r = speed_lab / w
    lab = np.array([r * np.sin(w * seg), r * (1 - np.cos(w * seg))])
    return float(np.linalg.norm(lab - np.array([speed_ref * seg, 0.0])))


def test_relative_pose_error_constant_heading_drift() -> None:
    from engine.reference import relative_pose_errors

    t = _pose_t()
    ref_xy = np.stack([1.2 * t, np.zeros_like(t)], axis=1)
    ref_h = np.zeros_like(t)
    lab_xy, lab_h = _arc(t, 1.2, 0.5)
    out = relative_pose_errors(t, ref_xy, ref_h, lab_xy, lab_h)
    assert out["segments"] == 7
    want = _expected_arc_error(1.2, 1.2, 0.5, 10.0)
    assert out["transM"] == pytest.approx(want, rel=1e-3)
    assert out["headingDeg"] == pytest.approx(5.0, abs=1e-6)
    assert out["speedRatio"] == pytest.approx(1.0, abs=1e-3)
    assert len(out["transErrM"]) == len(out["headingErrDeg"]) == len(out["speedRatios"]) == 7
    assert max(out["transErrM"]) - min(out["transErrM"]) < 1e-6


def test_relative_pose_error_speed_ratio_and_frame_alignment() -> None:
    from engine.reference import relative_pose_errors

    t = _pose_t()
    ref_xy = np.stack([1.2 * t, np.zeros_like(t)], axis=1)
    ref_h = np.zeros_like(t)
    lab_xy, lab_h = _arc(t, 1.32, 0.5)
    ang = np.radians(37.0)
    rot = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    lab_xy_w = lab_xy @ rot.T + np.array([100.0, -50.0])  # lab lives in its own global frame
    out = relative_pose_errors(t, ref_xy, ref_h, lab_xy_w, lab_h + 37.0)
    assert out["transM"] == pytest.approx(_expected_arc_error(1.32, 1.2, 0.5, 10.0), rel=1e-3)
    assert out["headingDeg"] == pytest.approx(5.0, abs=1e-6)
    assert out["speedRatio"] == pytest.approx(1.1, rel=1e-3)


def test_relative_pose_error_identical_paths_and_wrapped_headings() -> None:
    from engine.reference import relative_pose_errors

    t = _pose_t()
    xy = np.stack([t, 0.1 * t], axis=1)
    h = (np.degrees(np.arctan2(0.1, 1.0)) + 20.0 * t + 180.0) % 360.0 - 180.0
    out = relative_pose_errors(t, xy, h, xy + 7.0, h)
    assert out["transM"] == pytest.approx(0.0, abs=1e-9)
    assert out["headingDeg"] == pytest.approx(0.0, abs=1e-6)
    assert out["speedRatio"] == pytest.approx(1.0, abs=1e-9)


def test_relative_pose_error_segments_start_at_multiples_of_step() -> None:
    from engine.reference import relative_pose_errors

    t = np.arange(2.0, 42.5, 0.5)
    xy = np.stack([t, np.zeros_like(t)], axis=1)
    out = relative_pose_errors(t, xy, np.zeros_like(t), xy, np.zeros_like(t))
    assert out["segments"] == 6  # starts at 5, 10, ..., 30 (35 needs t = 45)


def test_relative_pose_error_no_segment() -> None:
    from engine.reference import relative_pose_errors

    t = np.arange(0.0, 8.0, 0.5)
    xy = np.stack([t, np.zeros_like(t)], axis=1)
    out = relative_pose_errors(t, xy, np.zeros_like(t), xy, np.zeros_like(t))
    assert out["segments"] == 0
    assert out["transM"] is None
    assert out["headingDeg"] is None
    assert out["speedRatio"] is None


def test_depth_band_abs_rel() -> None:
    from engine.reference import depth_band_abs_rel

    nan = float("nan")
    ref = np.array([1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 16.0, nan, 25.0, 12.0])
    err = np.array([0.1, -0.1, 0.2, 0.3, 0.0, 0.0, 0.5, 0.5, 0.5, 0.0])
    depth = ref * (1 + err)
    depth[6] = nan  # unusable estimate
    out = depth_band_abs_rel(ref.reshape(2, 5), depth.reshape(2, 5))
    assert [b["bandM"] for b in out] == [[0, 5], [5, 10], [10, 15], [15, 20]]
    assert [b["count"] for b in out] == [4, 2, 1, 0]
    assert out[0]["median"] == pytest.approx(0.15)
    assert out[0]["p90"] == pytest.approx(0.27)
    assert out[1]["median"] == pytest.approx(0.0, abs=1e-12)
    assert out[1]["p90"] == pytest.approx(0.0, abs=1e-12)
    assert out[2]["median"] == pytest.approx(0.0, abs=1e-12)
    assert out[3]["median"] is None
    assert out[3]["p90"] is None
