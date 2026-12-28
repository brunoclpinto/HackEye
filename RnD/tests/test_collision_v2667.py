"""v26.6.7: ``ego.poseSource`` "auto" / "arkit": the phone's ARKit pose (``engine.egosignals.arpose.ARPoseTrack``, a port of the
app's ``ARPose.swift``) as the heading, speed and position of a run. Expected values are hand-checked against the Swift code (the
cases of ``Apple/HackEyeTests/ARPoseTests.swift`` and a few more)."""

from __future__ import annotations

import copy
import math
from types import SimpleNamespace

import numpy as np
import pytest

import collision as col
from engine.egosignals import imu
from engine.egosignals.arpose import ARPoseTrack, yaw_deg
from engine.pipeline import stages
from engine.pipeline.live import CausalRunner, setup_mode
from tests.test_collision import CONFIG, NAMES, SETTINGS, base_grid, motion


def swift_t(x: float, z: float, yaw: float) -> list[float]:
    """The 16 column-major floats of ``ARPoseTests.T(x:z:yawDeg:)`` (the file format of the ``arpose`` lines): right, up, back, pos."""
    r = math.radians(yaw)
    return [math.cos(r), 0, math.sin(r), 0, 0, 1, 0, 0, -math.sin(r), 0, math.cos(r), 0, x, 1.4, z, 1]


def mat(x: float, z: float, yaw: float) -> np.ndarray:
    """What the importer stores: ``np.array(16 floats).reshape(4, 4).T`` (row-major (4, 4) camera-to-world)."""
    return np.array(swift_t(x, z, yaw), dtype=float).reshape(4, 4).T


# ----------------------------------------------------------------------------- the index mapping and the yaw formula


def test_index_mapping_matches_the_swift_flat_indices() -> None:
    flat = np.arange(16, dtype=float)  # a transform whose entry k is k: Swift T[k]
    m = flat.reshape(4, 4).T  # the importer
    assert (m[0, 2], m[2, 2], m[0, 3], m[2, 3]) == (flat[8], flat[10], flat[12], flat[14])
    # Swift yawDeg: fx = -T[8], fz = -T[10], atan2(fx, -fz) = atan2(-T[8], T[10]); here T[8] = 8, T[10] = 10
    assert yaw_deg(m) == pytest.approx(math.degrees(math.atan2(-8.0, 10.0)))


@pytest.mark.parametrize("yaw", [0.0, 30.0, 90.0, 135.0, -60.0, -179.0])
def test_yaw_formula_is_plus_right(yaw: float) -> None:
    # hand check: back axis = (-sin r, 0, cos r), the camera looks along -back = (sin r, 0, -cos r): r = 90 looks along +x (right of -z)
    assert yaw_deg(mat(0, 0, yaw)) == pytest.approx(yaw, abs=1e-9)


# ----------------------------------------------------------------------------- the Swift tests, ported


def test_track_speed_position_unwrap() -> None:
    a = ARPoseTrack()
    for i in range(91):  # walk 1.5 m/s along the start heading (world -z)
        a.add(i / 30, mat(0, -1.5 * i / 30, 0), True)
    assert a.speed(3.0) == pytest.approx(1.5, abs=1e-3)
    p = a.position(3.0)
    assert p is not None and abs(p[0]) < 1e-3 and abs(p[1] - 4.5) < 1e-3  # 4.5 m forward
    for i in range(1, 61):  # turn right through +-180 to 200 deg
        a.add(3 + i / 30, mat(0, -4.5, i * 200 / 60), True)
    h = a.heading(5.0)
    assert h is not None and h[0] == pytest.approx(200.0, abs=1e-3)  # unwrapped past 180
    h4 = a.heading(4.0)
    assert h4 is not None and h4[0] == pytest.approx(100.0, abs=1e-3)  # interpolated
    s5 = a.speed(5.0)
    assert s5 is not None and s5 < 1e-6  # standing and turning
    assert a.heading(5.6) is None and a.speed(5.6) is None  # 0.6 s past the last pose


def test_segments_and_speed_chord() -> None:
    a = ARPoseTrack()
    for i in range(31):
        a.add(i / 30, mat(0, -i / 30, 0), True)
    h0 = a.heading(1.0)
    assert h0 is not None
    a.add(1.1, mat(0, 0, 0), False)
    for i in range(21):  # relocalised: the origin jumped 50 m and the yaw 90 deg
        a.add(1.2 + i / 30, mat(50, 0, 90), True)
    h = a.heading(1.8)
    assert h is not None and h[1] == h0[1] + 1
    assert a.speed(1.8) is None  # 0.6 s of the new segment: below the 1 s chord
    assert a.position(1.8) is None  # the start frame is the first segment's
    # between the two segments: the nearer pose within 0.5 s, else nothing (1.0 | 1.2): t = 1.1 -> p (0.1 s), t = 1.15 -> q (0.05 s)
    assert a.heading(1.1) is not None and a.heading(1.15) is not None


def test_not_normal_poses_only_break_the_segment() -> None:
    a = ARPoseTrack()
    a.add(0.0, mat(0, 0, 0), False)  # before the first normal pose: nothing exists
    assert a.heading(0.0) is None and a.position(0.0) is None
    a.add(0.1, mat(0, 0, 0), True)
    assert a.heading(0.1) == (0.0, 1)
    a.add(0.2, np.zeros((3, 3)), True)  # a bad transform (Swift: T.count != 16) is ignored
    assert len(a.samples) == 1


def test_keep_window_prunes_old_poses() -> None:
    a = ARPoseTrack(keep_s=10.0)
    for i in range(401):
        a.add(i / 30, mat(0, -i / 30, 0), True)  # 13.3 s
    assert a.samples[0].t >= 13.33 - 10.0 - 1e-9 and a.heading(1.0) is None  # gone
    assert a.speed(13.3) == pytest.approx(1.0, abs=1e-3)


def test_position_in_the_start_frame_after_a_turn() -> None:
    # hand check (Swift position): origin yaw 90 (looking +x); the camera then moves +x by 2 m: forward 2, right 0.
    # forward (sin r, -cos r) = (1, 0), right (cos r, sin r) = (0, 1) in (x, z): dx = 2, dz = 0 -> (0, 2)
    a = ARPoseTrack()
    a.add(0.0, mat(0, 0, 90), True)
    a.add(1.0, mat(2, 0, 90), True)
    p = a.position(1.0)
    assert p == pytest.approx((0.0, 2.0), abs=1e-9)
    # then 1 m along +z (behind the world -z): dx = 2, dz = 1, r = 90: x = dx cos r + dz sin r = 1, y = dx sin r - dz cos r = 2
    a.add(2.0, mat(2, 1, 90), True)
    assert a.position(2.0) == pytest.approx((1.0, 2.0), abs=1e-9)


# ----------------------------------------------------------------------------- the stage hook (Swift stageHooks)


def _state(a: ARPoseTrack) -> SimpleNamespace:
    return SimpleNamespace(
        ar_track=a,
        ar_src=None,
        ar_cut=None,
        ar_off=None,
        ar_seg=None,
        ar_last=None,
        ar_last_leg=None,
        ego_cfg={},
    )


@pytest.fixture
def _no_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stages, "_arkit_feed", lambda s, f: None)


def test_stage_hook_matches_swift_hand_values(_no_feed: None) -> None:
    a = ARPoseTrack()
    for i in range(61):  # yaw 10 + t * 5, 1.2 m/s along -z (the Swift stageHooks case)
        a.add(i / 30, mat(0, -1.2 * i / 30, 10 + i / 6), True)
    s = _state(a)

    def frame(t: float, legacy: float) -> SimpleNamespace:
        f = SimpleNamespace(t=t, heading=legacy, ego_pose={})
        stages._arkit_heading(s, f)  # type: ignore[arg-type]
        return f

    assert frame(0.0, 40.0).heading == pytest.approx(40.0, abs=1e-9)  # the run's heading kept, ARKit's own zero offset away
    f1 = frame(1.0, 60.0)
    assert f1.heading == pytest.approx(45.0, abs=1e-9)  # ARKit turned 5 deg, the gyro claims 20: ARKit wins
    # position at t = 1: origin yaw 10 deg, dz = -1.2: x = dz sin 10 = -0.2084, y = -dz cos 10 = 1.1817
    assert f1.ego_pose == {"poseX": -0.21, "poseY": 1.18}
    assert frame(3.0, 63.0).heading == pytest.approx(48.0, abs=1e-9)  # past the track: the gyro's change (+3) from the last ARKit one
    assert a.speed(2.0) == pytest.approx(1.2, abs=1e-3)


def test_tracking_dropout_new_segment_continues_the_heading(_no_feed: None) -> None:
    a = ARPoseTrack()
    for i in range(31):  # 1 s at yaw 0 .. 30 (30 deg/s)
        a.add(i / 30, mat(0, 0, float(i)), True)
    a.add(1.05, mat(0, 0, 0), False)
    a.add(1.10, mat(0, 0, 0), False)
    # relocalised: ARKit's world turned (yaw 200), the origin moved
    for i in range(31):
        a.add(1.2 + i / 30, mat(30, 40, 200 + i), True)
    s = _state(a)
    out = []
    for t, leg in ((0.5, 15.0), (1.0, 30.0), (1.4, 42.0), (2.0, 60.0)):
        f = SimpleNamespace(t=t, heading=leg, ego_pose={})
        stages._arkit_heading(s, f)  # type: ignore[arg-type]
        out.append(f.heading)
    # t = 0.5: legacy 15 -> offset 0 (yaw 15); t = 1.0: ARKit 30 -> 30; t = 1.4: a new segment: the offset = (last 30 + (42 - 30)) - ARKit(1.4)
    # = 42 - 206 (yaw at 1.4 = 200 + 6) -> heading 42; t = 2.0: 42 + (206 - 206 + 18 ...) ARKit yaw(2.0) = 200 + 24 = 224 -> 224 - 164 = 60
    assert out == pytest.approx([15.0, 30.0, 42.0, 60.0], abs=1e-6)
    # no normal pose at t = 1.17 (the gap 1.0 -> 1.2 is > 0.5? no: 0.17 s): the nearest pose is used; far gaps follow the gyro
    b = ARPoseTrack()
    for i in range(10):
        b.add(i / 30, mat(0, 0, 0), True)
    b.add(0.3, mat(0, 0, 0), False)
    s2 = _state(b)
    stages._arkit_heading(s2, SimpleNamespace(t=0.2, heading=5.0, ego_pose={}))  # type: ignore[arg-type]
    g = SimpleNamespace(t=2.0, heading=11.0, ego_pose={})
    stages._arkit_heading(s2, g)  # type: ignore[arg-type]
    assert g.heading == pytest.approx(5.0 + 6.0)  # pure gyro bridge


# ----------------------------------------------------------------------------- config, crop, the pipeline


def test_default_is_auto_and_the_mode_is_causal_capable() -> None:
    e = col.load_config()["ego"]
    assert e["poseSource"] == "auto" and e["arkit"]["minNormalFrac"] == 0.5
    for src in ("legacy", "auto", "arkit"):
        assert setup_mode({"ego": {"setup": "causal", "poseSource": src}}, motion(2)) == "causal"
    assert setup_mode({"ego": {"setup": "causal", "poseSource": "fused"}}, motion(2)) == "whole"


def test_crop_keeps_arpose_and_planes() -> None:
    t = np.arange(0.0, 10.0, 0.1)
    s = {
        "gyro_t": t,
        "gyro": np.zeros((len(t), 3)),
        "arpose_t": t,
        "arpose": np.stack([np.eye(4)] * len(t)),
        "arpose_tracking": np.zeros(len(t), dtype=np.int8),
        "planes": [{"t": 1.0, "id": "a"}, {"t": 4.0, "id": "b"}, {"t": 8.0, "id": "c"}],
    }
    c = imu.crop(s, 3.0, 5.0)
    assert len(c["arpose"]) == len(c["arpose_t"]) == len(c["arpose_tracking"]) == 21
    assert c["arpose_t"].min() >= 3.0 and c["arpose_t"].max() <= 5.0
    assert [p["id"] for p in c["planes"]] == ["b"]
    assert "arpose" not in imu.crop({"gyro_t": t, "gyro": s["gyro"]}, 0.0, 1.0)


FPS = 6.0


def _arkit_sensors(n_s: float, yaw_rate: float = 0.0, normal: np.ndarray | None = None, v: float = 1.2) -> dict:
    g, a = np.arange(0, n_s, 0.01), np.arange(0, n_s, 1 / 60)
    t = np.arange(0.0, n_s, 1 / 30)
    poses = np.stack([mat(0, -v * ti, yaw_rate * ti) for ti in t])
    trk = np.zeros(len(t), dtype=np.int8) if normal is None else np.where(normal, 0, 1).astype(np.int8)
    return {
        "gyro_t": g,
        "gyro": np.zeros((len(g), 3)),
        "accl_t": a,
        "accl": np.zeros((len(a), 3)),
        "arpose_t": t,
        "arpose": poses,
        "arpose_tracking": trk,
    }


def _run(cfg_over: dict, sens: dict | None, causal: bool = True, n: int = 60):
    cfg = copy.deepcopy(CONFIG)
    cfg["ego"]["setup"] = "causal" if causal else "whole"
    cfg["ego"].update(cfg_over)
    times = np.arange(n) / FPS + 5.0
    grids = np.stack([base_grid()] * n)
    return col.run_collision(grids, times, NAMES, cfg, SETTINGS, motion(20.0), sensors=sens)


def _heads(doc: dict) -> list[float]:
    return [f["ego"]["headingDeg"] for f in doc["frames"] if not f.get("skipped")]


def test_pipeline_follows_the_arkit_heading_causal_and_whole() -> None:
    sens = _arkit_sensors(20.0, yaw_rate=4.0)  # ARKit turns right 4 deg/s; the gyro says nothing
    for causal in (True, False):
        doc, _ = _run({"poseSource": "arkit"}, sens, causal)
        h = _heads(doc)
        # the run's heading at the first frame is the legacy one (0); then ARKit's change: 4 deg/s over 9.8 s
        assert h[-1] - h[0] == pytest.approx(4.0 * 9.8, abs=0.3), (causal, h[0], h[-1])
        assert doc["settings"]["ego"] == {"poseSource": "arkit", "poseSourceEffective": "arkit"}
        assert "poseX" in doc["frames"][-1]["ego"] or any("poseX" in f["ego"] for f in doc["frames"])
    legacy, _ = _run({"poseSource": "legacy"}, sens)
    assert abs(_heads(legacy)[-1] - _heads(legacy)[0]) < 1.0  # the gyro heading is flat
    assert "ego" not in legacy["settings"]


def test_causal_equals_whole_with_arkit() -> None:
    sens = _arkit_sensors(20.0, yaw_rate=-3.0)
    hc = _heads(_run({"poseSource": "arkit"}, sens, True)[0])
    hw = _heads(_run({"poseSource": "arkit"}, sens, False)[0])
    assert np.allclose(hc, hw, atol=0.2)


def test_without_arpose_every_source_is_legacy() -> None:
    sens = _arkit_sensors(20.0, yaw_rate=4.0)
    plain = {k: v for k, v in sens.items() if not k.startswith("arpose")}
    for src in ("arkit", "auto"):
        doc, _ = _run({"poseSource": src}, plain)
        base, _ = _run({"poseSource": "legacy"}, plain)
        assert doc == base  # no arpose: byte-identical to legacy, no settings.ego


def test_auto_needs_mostly_normal_tracking() -> None:
    n = len(_arkit_sensors(20.0)["arpose_t"])
    bad = np.zeros(n, dtype=bool)  # 100 % limited
    bad[: n // 4] = True  # 25 % normal
    # the whole-run setup sees all poses; the causal one decides on the poses so far (the app has no such decision: ARKit frames = ARKit pose)
    doc, _ = _run({"poseSource": "auto"}, _arkit_sensors(20.0, 4.0, bad), causal=False)
    assert "ego" not in doc["settings"]  # below minNormalFrac: legacy
    doc, _ = _run({"poseSource": "arkit"}, _arkit_sensors(20.0, 4.0, bad), causal=False)
    assert doc["settings"]["ego"]["poseSourceEffective"] == "arkit"  # explicit "arkit" takes any normal pose
    ok = np.ones(n, dtype=bool)
    ok[n // 2 : n // 2 + 20] = False  # a 0.7 s dropout
    doc, _ = _run({"poseSource": "auto"}, _arkit_sensors(20.0, 4.0, ok))
    assert doc["settings"]["ego"]["poseSourceEffective"] == "arkit"


def test_dropout_in_the_pipeline_bridges_with_the_gyro() -> None:
    n = len(_arkit_sensors(20.0)["arpose_t"])
    ok = np.ones(n, dtype=bool)
    ok[150:300] = False  # 5 s without a normal pose (video 5.0 .. 10.0): the heading follows the (flat) gyro, then ARKit again
    doc, _ = _run({"poseSource": "arkit"}, _arkit_sensors(20.0, yaw_rate=4.0, normal=ok), n=75)
    h = _heads(doc)
    assert all(np.isfinite(h)) and max(abs(np.diff(h))) < 6.0  # no jump at the gap edges (a jump would be a re-anchoring error)


def test_causal_runner_feeds_poses_up_to_the_cutoff() -> None:
    sens = _arkit_sensors(20.0, yaw_rate=4.0)
    cfg = copy.deepcopy(CONFIG)
    cfg["ego"].update({"setup": "causal", "poseSource": "arkit"})
    n = 30
    times = np.arange(n) / FPS + 5.0
    r = CausalRunner()
    r.run(np.stack([base_grid()] * n), times, NAMES, cfg, SETTINGS, motion(20.0), sensors=sens)
    s = r.state
    assert s is not None and s.ar_track is not None
    # the last frame's cutoff is t + 0.10: no later pose was fed
    assert s.ar_track.samples[-1].t <= times[-1] + 0.10 + 1e-9
    assert s.ar_track.samples[-1].t > times[-1] - 0.1


def test_auto_does_not_judge_on_a_few_poses() -> None:
    """v26.6.8: the causal setup sees the first frames only; ARKit's first ~1.4 s are "limited" (walk 0025): fewer than
    ``ego.arkit.minPoses`` poses are not judged (the app's rule: ARKit frames -> the ARKit pose)."""
    sens = _arkit_sensors(20.0, 4.0)
    few = {k: (v[:100] if k.startswith("arpose") else v) for k, v in sens.items()}
    few["arpose_tracking"] = np.ones(100, dtype=np.int8)  # 100 poses, none normal
    for src in ("auto", "arkit"):
        doc, _ = _run({"poseSource": src}, few, causal=False)
        assert doc["settings"]["ego"]["poseSourceEffective"] == "arkit"
