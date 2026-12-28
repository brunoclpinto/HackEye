"""v26.6.5: ``tools/ab/arkit_truth.py`` on small synthetic inputs (a straight ARKit walk, planes, GPS fixes, a LiDAR box)."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from typing import Any

import numpy as np

_spec = importlib.util.spec_from_file_location("arkit_truth", Path(__file__).resolve().parents[1] / "tools" / "ab" / "arkit_truth.py")
assert _spec is not None
assert _spec.loader is not None
tr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tr)

HZ = 30.0
SPEED = 1.5


def _pose(psi_deg: float, x: float, y: float, z: float) -> np.ndarray:
    """Camera-to-world pose looking along heading ``psi_deg`` (clockwise from -z): forward = -R[:, 2]."""
    p = math.radians(psi_deg)
    f = np.array([math.sin(p), 0.0, -math.cos(p)])
    right = np.array([math.cos(p), 0.0, math.sin(p)])
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = right, [0, 1, 0], -f, [x, y, z]
    return T


def _walk(seconds: float = 60.0, cam_yaw: float = 0.0, tracking: int = 0) -> dict[str, Any]:
    t = np.arange(0.0, seconds, 1.0 / HZ)
    poses = np.stack([_pose(cam_yaw, 0.0, 1.3, -SPEED * q) for q in t])  # walks along -z: bearing 0
    return {"arpose_t": t, "arpose": poses, "arpose_tracking": np.full(len(t), tracking, dtype=np.int8)}


def _plane(pid: str, t: float, y: float, extent: tuple[float, float], ex_x: float = 0.0, event: str = "update") -> dict[str, Any]:
    T = np.eye(4)
    T[1, 3] = y
    return {"id": pid, "t": t, "event": event, "center": [0.0, 0.0, 0.0], "extent": [extent[0] + ex_x, extent[1]],
            "T": [float(v) for v in T.T.reshape(-1)]}  # the file's column-major floats


def test_yaw_and_pitch_of_a_pose() -> None:
    p = np.stack([_pose(10.0, 0, 0, 0)])
    assert abs(tr.yaw_deg(p)[0] - 10.0) < 1e-9
    assert abs(tr.pitch_deg(p)[0]) < 1e-9


def test_chord_speed_and_bearing_of_a_straight_walk() -> None:
    s = _walk()
    t = np.arange(0.0, 60.0, 1.0 / 6.0)
    out = tr.build({**s}, fps=6.0)
    assert np.allclose(out["t"][:3], t[:3])
    assert abs(np.nanmedian(out["speed2"]) - SPEED) < 0.01
    assert abs(np.nanmedian(out["bearing2"])) < 0.01
    assert np.isnan(out["speed2"][0])  # no chord at the start
    assert abs(np.nanmedian(out["psi_w"])) < 0.01  # looking along the walking axis


def test_psi_w_sign_is_plus_when_the_walking_axis_is_right_of_the_camera_axis() -> None:
    out = tr.build(_walk(cam_yaw=-10.0), fps=6.0)  # camera turned 10 deg LEFT: the walking axis is 10 deg to its right
    assert abs(np.nanmedian(out["psi_w"]) - 10.0) < 0.01
    out2 = tr.build(_walk(cam_yaw=10.0), fps=6.0)
    assert abs(np.nanmedian(out2["psi_w"]) + 10.0) < 0.01


def test_a_standing_user_has_no_bearing() -> None:
    s = _walk()
    s["arpose"][:, 2, 3] = 0.0
    out = tr.build(s, fps=6.0)
    assert np.nanmax(out["speed2"]) < 1e-9
    assert np.isnan(out["bearing2"]).all()


def test_only_normal_tracking_counts() -> None:
    out = tr.build(_walk(tracking=1), fps=6.0)
    assert not out["ok"].any()
    assert np.isnan(out["yaw"]).all() or not np.isfinite(out["yaw"]).any()


def test_floor_height_takes_the_lowest_fresh_plane_under_the_camera() -> None:
    s = _walk(40.0)
    planes = []
    for k in range(80):  # the floor, 1.3 m below the camera, its extent keeps growing (fresh)
        planes.append(_plane("floor", 0.5 * k, 0.0, (400.0, 400.0), ex_x=0.01 * k))
    planes += [_plane("stale", 0.5 * k, -1.0, (400.0, 400.0)) for k in range(80)]  # 2.3 m below: lowest, but its geometry never changes
    planes += [_plane("near", 0.5 * k, 1.1, (400.0, 400.0), ex_x=0.01 * k) for k in range(80)]  # 0.2 m below: too close
    planes += [_plane("away", 0.5 * k, -0.5, (1.0, 1.0), ex_x=0.01 * k) for k in range(80)]  # does not cover the camera
    planes[-1]["center"] = [30.0, 0.0, 0.0]
    for p in planes:
        if p["id"] == "away":
            p["center"] = [30.0, 0.0, 0.0]
    s["planes"] = planes
    tg = np.arange(10.0, 30.0, 1.0)
    h = tr.floor_height(s, tg)
    assert np.allclose(h, 1.3)
    assert np.allclose(tr.floor_height(s, tg, stale_s=1e9)[10:], 2.3)  # without the guard the stale lower plane wins
    s2 = dict(s)
    s2["arpose_tracking"] = np.full(len(s["arpose_t"]), 1, dtype=np.int8)
    assert np.isnan(tr.floor_height(s2, tg)).all()


def test_a_removed_plane_is_gone() -> None:
    s = _walk(20.0)
    pl = [_plane("p", 0.5 * k, 0.0, (400.0, 400.0), ex_x=0.01 * k) for k in range(20)]
    pl.append(_plane("p", 10.0, 0.0, (400.0, 400.0), event="remove"))
    s["planes"] = pl
    h = tr.floor_height(s, np.array([5.0, 12.0]))
    assert abs(h[0] - 1.3) < 1e-9 and np.isnan(h[1])


def _gps(hacc: float = 4.0, speed_scale: float = 0.9) -> dict[str, Any]:
    t = np.arange(0.0, 120.0, 1.0)
    lat = 41.0 + SPEED * t / 110540.0  # north at 1.5 m/s
    lon = np.full(len(t), -8.0)
    bad = (t % 7 == 0)
    h = np.where(bad, 50.0, hacc)
    return {"gps": np.stack([lat, lon, np.zeros(len(t)), SPEED * speed_scale * np.ones(len(t)), np.zeros(len(t))], axis=1),
            "gps_t": t, "gps_fix": np.where(bad, 2, 3), "gps_dop": h / 5.0, "gps_utc": np.zeros(len(t))}


def test_gps_chords_are_hacc_gated_and_doppler_is_integrated() -> None:
    g = tr.gps_series(_gps())
    assert g["gps_ok"].sum() == (np.arange(120) % 7 != 0).sum()
    tg = np.arange(0.0, 120.0, 1.0)
    c = tr.gps_chords(g, tg)
    i = 10
    assert abs(c["chord30_m"][i] - SPEED * 30.0) < 0.5
    assert abs(c["chord30_deg"][i]) < 0.1
    assert abs(c["doppler30_m"][i] / c["chord30_m"][i] - 0.9) < 0.01
    assert np.isnan(c["chord60_m"][100])  # t + 60 s beyond the last fix


def test_a_hacc_above_the_gate_is_not_truth() -> None:
    g = tr.gps_series(_gps(hacc=30.0))
    assert not g["gps_ok"].any()
    c = tr.gps_chords(g, np.arange(0.0, 60.0, 1.0))
    assert np.isnan(c["chord30_m"]).all()


def test_build_has_the_documented_keys_and_saves_round_trip(tmp_path: Path) -> None:
    s = {**_walk(30.0), **_gps()}
    out = tr.build(s, fps=6.0)
    for k in ("t", "yaw", "pitch", "x", "z", "ok", "speed2", "bearing2", "psi_w", "psi_w20", "floor_h", "gps_t", "gps_ok",
              "chord10_m", "chord30_m", "chord60_m", "doppler30_m"):
        assert k in out
    np.savez_compressed(tmp_path / "a.npz", **out)
    back = tr.load(tmp_path / "a.npz")
    assert np.array_equal(back["ok"], out["ok"])


def test_item_truth_distance_bearing_lateral() -> None:
    g = np.full((68, 120), np.nan, dtype=np.float32)
    g[40:60, 70:90] = 8.0
    g[55:60, 70:90] = 6.0  # the contact rows are nearer
    box = [70 / 120, 40 / 68, 90 / 120, 60 / 68]
    t = tr.item_truth(g, box, 65.0)
    assert t is not None
    assert abs(t["distance"] - 6.0) < 1e-6
    assert t["bearing"] > 0  # right of the image centre
    assert abs(t["lateral"] - 6.0 * math.sin(math.radians(t["bearing"]))) < 1e-9
    t2 = tr.item_truth(g, box, 65.0, psi_w_deg=t["bearing"])  # the walking axis points at the item
    assert t2 is not None and abs(t2["lateral"]) < 1e-9
    assert tr.item_truth(None, box, 65.0) is None
    assert tr.item_truth(np.full((68, 120), np.nan, dtype=np.float32), box, 65.0) is None
