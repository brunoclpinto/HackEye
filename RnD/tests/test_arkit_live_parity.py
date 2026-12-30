"""v26.7.0 (P2-P7): the Lab's live path (``CausalRunner``) as the app's ``LiveRunner`` after HKA26.4.

* P2 (26.4.10) the ARKit walking frame when the ARKit pose is in effect;
* P3 (26.4.11) the tracking pan from the ARKit yaw (the Swift ``ARKitPanTests`` cases);
* P4 the image motion on demand: ``arkit_live_plan``, the times-only reader and the "skip leaves nothing stale" proof;
* P5 (26.4.14 / 26.4.2) no plane fit with LiDAR, none once the anchor is frozen (exact);
* P7 the runner switches and their override group.

The inputs are a clip of the golden corpus (``common/fixtures/parity``, a 12 s window of Chest-left-iphone-0014) with a synthetic ARKit
track added (a yaw ramp, walking along the view), as the Swift tests do.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

RND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RND / "tools"))
import parity_golden as pg  # noqa: E402
from engine.core import config as core_config  # noqa: E402
from engine.pipeline import stages as stages_mod  # noqa: E402
from engine.pipeline.live import CausalRunner, arkit_live_plan  # noqa: E402
from engine.pipeline.stages import STAGES, arkit_pose_in_effect  # noqa: E402

CASE = "t0068-0080__lidar"
RATE = 6.0  # deg/s of the synthetic yaw ramp (+ = right)


def _device_path() -> Path:
    return pg.common_dir() / "config" / "device" / "hkm-v26.6.11.json"


def _corpus() -> Path:
    p = pg.fixtures_dir() / CASE
    if not (p / "manifest.json").exists() or not _device_path().exists():
        pytest.skip("no parity corpus")
    return p


def ramp_pose(rate: float, t: float, x: float, z: float) -> np.ndarray:
    """A camera-to-world transform (4, 4) row-major whose ``yaw_deg`` is ``rate * t`` (+ = right)."""
    y = math.radians(rate * t)
    m = np.eye(4)
    m[0, 0], m[0, 2], m[2, 0], m[2, 2] = math.cos(y), -math.sin(y), math.sin(y), math.cos(y)
    m[0, 3], m[1, 3], m[2, 3] = x, 1.3, z
    return m


def add_arkit(
    sens: dict[str, Any], t0: float, t1: float, rate: float = RATE, bad: tuple[float, float] | None = None
) -> dict[str, Any]:
    """The sensors with a 30 Hz ARKit track over [t0, t1]: yaw ``rate`` deg/s, walking 1.3 m/s along the view; tracking limited in
    ``bad`` (a [lo, hi] span)."""
    t = np.arange(t0, t1, 1.0 / 30)
    poses, x, z = [], 0.0, 0.0
    for k, tk in enumerate(t):
        if k:
            y = math.radians(rate * (tk - t0))
            x += 1.3 / 30 * math.sin(y)
            z -= 1.3 / 30 * math.cos(y)
        poses.append(ramp_pose(rate, tk - t0, x, z))
    trk = np.array([1 if bad and bad[0] <= tk <= bad[1] else 0 for tk in t], dtype=np.int64)
    return {**sens, "arpose_t": t, "arpose": np.stack(poses), "arpose_tracking": trk}


class Clip:
    """A golden case as the arguments of ``Pipeline.run`` (frozen v26.6.11 device config, ``ego.setup`` causal)."""

    def __init__(self, mode: str = "lidar") -> None:
        case = _corpus()
        man = json.loads((case / "manifest.json").read_text())
        self.device = pg.load_device_config(_device_path())
        self.c = pg.read_inputs(case, man["inputs"])
        self.mode = mode
        self.t0, self.t1 = float(self.c.times[0]), float(self.c.times[-1])

    def args(self, arkit: bool = True, **sens_kw: Any) -> dict[str, Any]:
        a = pg.pipeline_args(self.c, self.device, self.mode)
        if arkit:
            a["sensors"] = add_arkit(a["sensors"], self.t0 - 12.0, self.t1 + 3.0, **sens_kw)
        return a

    @staticmethod
    def skip_image_motion(a: dict[str, Any]) -> dict[str, Any]:
        out = dict(a)
        m = dict(a["motion"])
        for k in ("dx", "dy", "resid", "foe"):
            m[k] = np.full(len(m["t"]), np.nan, dtype=np.float32)
        out["motion"] = m
        return out


def run(
    a: dict[str, Any], stages: list[Any] | None = None, **switches: Any
) -> tuple[CausalRunner, dict[str, Any], dict[str, Any]]:
    runner = CausalRunner(stages if stages is not None else list(STAGES), **switches)
    kw = {k: v for k, v in a.items() if k not in ("config",)}
    hz, ev = runner.run(
        kw["grids"],
        kw["times"],
        kw["class_names"],
        a["config"],
        kw["settings"],
        kw["motion"],
        kw["depth"],
        None,
        kw["sounds"],
        kw["worldmap_config"],
        None,
        kw["sensors"],
        kw["lidar"],
    )
    return runner, hz, ev


@pytest.fixture(scope="module")
def lidar_clip() -> Clip:
    return Clip("lidar")


@pytest.fixture(scope="module")
def nolidar_clip() -> Clip:
    return Clip("nolidar")


def capture(field: str, out: list[Any]) -> list[Any]:
    """The stages with the frame attribute ``field`` read after ``egosignals_lookup`` into ``out``."""
    res = []
    for st in STAGES:
        if st.name == "egosignals_lookup":
            fn = st.fn

            def wrapped(s: Any, f: Any, fn: Any = fn) -> None:
                fn(s, f)
                out.append((float(f.t), getattr(f, field)))

            st = dataclasses.replace(st, fn=wrapped)
        res.append(st)
    return res


# --- P2: the ARKit walking frame ---------------------------------------------------------------------------------------


def test_p2_arkit_walking_frame_follows_the_pose(nolidar_clip: Clip) -> None:
    a = nolidar_clip.args()
    before = copy.deepcopy(a["config"])
    r, hz, _ = run(a)
    assert r.state is not None and r.state.pose_eff == "arkit"
    assert hz["settings"]["walkingFrame"]["estimator"] == "arkit" and "fallback" not in hz["settings"]["walkingFrame"]
    assert r.state.ego_cfg["walkingFrame"] == "arkit"
    assert a["config"] == before, "the caller's config is not mutated"
    r2, hz2, _ = run(nolidar_clip.args(), arkit_walking=False)
    assert r2.state is not None and r2.state.ego_cfg["walkingFrame"] == before["ego"]["walkingFrame"]
    assert hz2["settings"]["walkingFrame"]["estimator"] != "arkit" or before["ego"]["walkingFrame"] == "arkit"
    # no ARKit track: the config's walking frame stays
    r3, _, _ = run(nolidar_clip.args(arkit=False))
    assert (
        r3.state is not None
        and r3.state.pose_eff == "legacy"
        and r3.state.ego_cfg["walkingFrame"] == before["ego"]["walkingFrame"]
    )
    assert not r3.state.arkit_pan


# --- P3: the pan from the ARKit yaw (Swift ARKitPanTests) --------------------------------------------------------------


def test_p3_sign_and_units_of_the_arkit_heading() -> None:
    from engine.egosignals.arpose import ARPoseTrack

    tr = ARPoseTrack()
    for t in np.arange(0.0, 10.0, 1 / 30):
        tr.add(float(t), ramp_pose(RATE, float(t), 0.0, 0.0), True)
    h0, h1 = tr.heading(4.0), tr.heading(5.0)
    assert h0 is not None and h1 is not None and abs((h1[0] - h0[0]) - RATE) < 1e-3  # + = right, deg per second
    left = ARPoseTrack()
    for t in np.arange(0.0, 10.0, 1 / 30):
        left.add(float(t), ramp_pose(-RATE, float(t), 0.0, 0.0), True)
    a, b = left.heading(4.0), left.heading(5.0)
    assert a is not None and b is not None and b[0] - a[0] < -5.9
    # the image path: a right turn of d degrees is a shift dx < 0 and raises the cumulative image pan by d (same sign and unit)
    from engine.egosignals.series import flow_pan

    d, hfov = 0.8, 60.0
    pan = flow_pan({"t": np.arange(20) / 30.0, "dx": np.full(20, -d / hfov)}, hfov)
    assert pan is not None and abs((pan[1][10] - pan[1][9]) - d) < 1e-9


def test_p3_the_pan_heading_is_the_arkit_yaw(nolidar_clip: Clip) -> None:
    out: list[Any] = []
    r, _, _ = run(nolidar_clip.args(), capture("flow_heading", out))
    assert r.state is not None and r.state.arkit_pan
    t = np.array([x[0] for x in out])
    fh = np.array([x[1] for x in out])
    assert len(fh) > 20
    worst = float(np.max(np.abs(np.diff(fh) - RATE * np.diff(t))))
    assert worst < 2e-3, f"per-frame step vs rate * dt: worst {worst} deg"


def test_p3_no_pan_without_a_pose_or_with_the_switch_off(nolidar_clip: Clip) -> None:
    img: list[Any] = []
    r, _, _ = run(nolidar_clip.args(), capture("flow_heading", img), arkit_panning=False)
    assert r.state is not None and not r.state.arkit_pan and r.state.pose_eff == "arkit"
    ref: list[Any] = []
    r2, _, _ = run(nolidar_clip.args(arkit=False), capture("flow_heading", ref), arkit_panning=True)
    assert r2.state is not None and not r2.state.arkit_pan  # no pose: the image pan, whatever the switch
    ref2: list[Any] = []
    run(nolidar_clip.args(arkit=False), capture("flow_heading", ref2), arkit_panning=False)
    assert ref == ref2
    assert len(img) == len(
        ref2
    )  # (the pose track alone does not touch the image pan: ``img`` is the image pan of this clip)
    # a heading source that is the flow: no ARKit pan
    a = nolidar_clip.args()
    a["config"] = copy.deepcopy(a["config"])
    a["config"]["ego"]["headingSource"] = "flow"
    r3, _, _ = run(a)
    assert r3.state is not None and not r3.state.arkit_pan


def test_p3_a_tracking_gap_holds(nolidar_clip: Clip) -> None:
    mid = (nolidar_clip.t0 + nolidar_clip.t1) / 2
    a = Clip.skip_image_motion(nolidar_clip.args(bad=(mid - 1.0, mid + 1.0)))
    out: list[Any] = []
    run(a, capture("flow_heading", out))
    t = np.array([x[0] for x in out])
    fh = np.array([x[1] for x in out])
    inside = [k for k in range(1, len(t)) if mid - 0.8 < t[k] <= mid + 1.0]
    assert inside
    for (
        k
    ) in inside:  # not normal (or the held last pose, then a new segment): no ARKit step, no image step: the pan holds
        assert fh[k] == fh[k - 1], f"frame t {t[k]}"
    # no frame jumps more than the ramp allows (the segment change adds no step)
    assert np.all(np.abs(np.diff(fh)) < RATE * np.diff(t) + 1e-3)


# --- P4: the image motion on demand ------------------------------------------------------------------------------------


def _plan_args(clip: Clip, **kw: Any) -> dict[str, Any]:
    a = clip.args(**kw)
    return {
        "config": a["config"],
        "sensors": a["sensors"],
        "frame_times": a["times"],
        "cutoffs": None,
        "motion_t": a["motion"]["t"],
    }


def test_p4_the_plan_decides_as_the_runner_does(nolidar_clip: Clip) -> None:
    p = _plan_args(nolidar_clip)
    assert arkit_live_plan(**p)
    assert not arkit_live_plan(**p, arkit_panning=False)
    assert not arkit_live_plan(**{**p, "sensors": nolidar_clip.args(arkit=False)["sensors"]})  # no ARKit track
    cfg = copy.deepcopy(p["config"])
    cfg["ego"]["headingSource"] = "flow"
    assert not arkit_live_plan(**{**p, "config": cfg})
    cfg = copy.deepcopy(p["config"])
    cfg["ego"]["poseSource"] = "legacy"
    assert not arkit_live_plan(**{**p, "config": cfg})
    cfg = copy.deepcopy(p["config"])
    cfg["ego"]["setup"] = "whole"
    assert not arkit_live_plan(**{**p, "config": cfg})
    # never ready (a single motion sample): the whole-run setup reads the image motion
    assert not arkit_live_plan(**{**p, "motion_t": p["motion_t"][:1]})
    # the same answer as the runner: arkit_pan is set exactly when the plan says so
    r, _, _ = run(nolidar_clip.args())
    assert r.state is not None and r.state.arkit_pan
    assert not arkit_live_plan(**p, arkit_walking=False) or r.state.ego_cfg["walkingFrame"] == "arkit"


def test_p4_the_pose_rule_is_shared() -> None:
    ego = {"arkit": {"minNormalFrac": 0.5, "minPoses": 4}}
    pose = np.zeros((6, 4, 4))
    sens = {"arpose": pose, "arpose_tracking": np.array([0, 0, 0, 0, 1, 1])}
    assert arkit_pose_in_effect(sens, ego, "auto") and arkit_pose_in_effect(sens, ego, "arkit")
    bad = {"arpose": pose, "arpose_tracking": np.array([0, 1, 1, 1, 1, 1])}
    assert not arkit_pose_in_effect(bad, ego, "auto") and arkit_pose_in_effect(bad, ego, "arkit")
    assert not arkit_pose_in_effect({"arpose": pose, "arpose_tracking": np.ones(6, int)}, ego, "arkit")
    assert not arkit_pose_in_effect(sens, ego, "legacy") and not arkit_pose_in_effect(None, ego, "auto")


def _stage_lines(a: dict[str, Any], **switches: Any) -> tuple[dict[str, list[str]], str, str]:
    dumper = pg.StageDumper(1)
    r, hz, ev = run(a, dumper.wrap(list(STAGES)), **switches)
    assert r.state is not None
    return dumper.lines, pg.dumps(pg.canon(hz)), pg.dumps(pg.canon(ev))


def test_p4_times_only_motion_leaves_nothing_stale(lidar_clip: Clip) -> None:
    """Swift ``skipLeavesNothingStale``: on an ARKit-live run the image motion (dx, dy, resid, foe) is never read: NaN gives the same
    events, hazards and every stage write of every frame."""
    a = lidar_clip.args()
    assert arkit_live_plan(**_plan_args(lidar_clip))
    full = _stage_lines(a)
    skipped = _stage_lines(Clip.skip_image_motion(a))
    assert skipped[1] == full[1], "hazards differ"
    assert skipped[2] == full[2], "events differ"
    assert full[0].keys() == skipped[0].keys()
    for name, lines in full[0].items():
        assert lines == skipped[0][name], f"stage {name} differs"
    assert (
        len(full[0]["egosignals_lookup"])
        == len(lidar_clip.c.times) - json.loads(full[1])["settings"]["egoSetup"]["warmupFrames"]
    )


def test_p4_without_the_arkit_pan_the_image_motion_is_read(nolidar_clip: Clip) -> None:
    """The proof is not vacuous: where the plan says no, NaN image motion does change the output."""
    a = nolidar_clip.args(arkit=False)
    full = _stage_lines(a)
    skipped = _stage_lines(Clip.skip_image_motion(a))
    assert full[1] != skipped[1] or full[0]["egosignals_lookup"] != skipped[0]["egosignals_lookup"]


# --- P4: the times-only reader -----------------------------------------------------------------------------------------


@pytest.fixture
def video(tmp_path: Path) -> dict[str, Any]:
    import cv2

    f = tmp_path / "v.avi"
    w = cv2.VideoWriter(str(f), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (64, 48))
    rng = np.random.RandomState(3)
    base = rng.randint(0, 255, (48, 96, 3)).astype(np.uint8)
    for i in range(30):
        w.write(np.ascontiguousarray(base[:, i : i + 64]))
    w.release()
    return {"fps": 10.0, "chapters": [{"file": str(f), "start": 0.0, "duration": 3.0, "frames": 30}]}


def test_p4_the_times_only_reader_keeps_the_times_and_decodes_no_image(video: dict[str, Any]) -> None:
    from lab.stages.frames import _FrameReader

    def track(image: bool) -> tuple[dict[str, Any], _FrameReader]:
        r = _FrameReader(video, motion_end=3.0, image_motion=image)
        ticks = [0.0, 0.5, 1.0, 1.5]
        for t in ticks:
            assert r.read(t) is not None
        r.finish_motion()
        r.close()
        return r.motion_track(), r

    full, rf = track(True)
    times, rt = track(False)
    assert len(full["t"]) == 30 and np.array_equal(full["t"], times["t"])
    assert np.array_equal(rt.source_times(0.0), full["t"])
    assert np.isfinite(full["dx"]).all() and np.isfinite(full["resid"][1:]).any()
    for k in ("dx", "dy", "resid", "foe"):
        assert np.isnan(times[k]).all() and times[k].dtype == np.float32
    assert rt.motion_seconds == 0.0 and rf.motion_seconds > 0.0  # no gray / resize / phase correlation at all


def test_p4_the_motion_only_pass_rebuilds_the_full_track(
    video: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``collision.image_motion_pass`` (the on-demand pass) gives exactly the track the inference pass builds, and caches it."""
    from lab import recordings
    from lab.stages import collision as stage_collision
    from lab.stages.frames import _FrameReader
    from lab.store import runs

    run_dir = tmp_path / "runs" / "r1"
    run_dir.mkdir(parents=True)
    monkeypatch.setattr(runs, "run_dir", lambda rid: run_dir)
    monkeypatch.setattr(recordings, "sensors_for", lambda rid: None)
    rec = {"id": "rec1", **video}
    ref = _FrameReader(rec, motion_end=3.0)
    for t in (0.0, 1.0, 2.0):
        ref.read(t)
    ref.finish_motion()
    ref.close()
    want = ref.motion_track()
    seen: list[float] = []
    got = stage_collision.image_motion_pass(
        "r1", {"request": {"end": 3.0}}, rec, np.array([0.0, 1.0, 2.0]), progress=seen.append
    )
    for k in want:
        assert np.array_equal(got[k], want[k], equal_nan=True), k
    with np.load(run_dir / "motion.npz") as z:
        assert bool(z["imageMotion"]) and np.array_equal(z["dx"], want["dx"])


# --- P5: the plane fit -------------------------------------------------------------------------------------------------


def test_p5_no_plane_fit_with_lidar(lidar_clip: Clip, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = stages_mod._plane_fit
    monkeypatch.setattr(stages_mod, "_plane_fit", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    r, hz, _ = run(lidar_clip.args())
    assert r.state is not None and r.state.lidar is not None and r.state.plane_fit_off
    assert not calls and r.state.anchor.fit is None
    assert all(f["ego"].get("depthPitchDeg") is None for f in hz["frames"] if not f.get("skipped"))
    # the switch brings the fit back
    calls.clear()
    r2, hz2, _ = run(lidar_clip.args(), plane_fit_with_lidar=True)
    assert r2.state is not None and not r2.state.plane_fit_off and calls
    assert any(f["ego"].get("depthPitchDeg") is not None for f in hz2["frames"] if not f.get("skipped"))


def test_p5_a_run_without_lidar_is_unchanged(nolidar_clip: Clip) -> None:
    r, hz, ev = run(nolidar_clip.args())
    r2, hz2, ev2 = run(nolidar_clip.args(), plane_fit_with_lidar=True)
    assert r.state is not None and not r.state.plane_fit_off and r2.state is not None
    assert pg.dumps(pg.canon(hz)) == pg.dumps(pg.canon(hz2)) and pg.dumps(pg.canon(ev)) == pg.dumps(pg.canon(ev2))


def test_p5_the_freeze_skip_is_exact(lidar_clip: Clip, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the freeze nothing changes but ``anchor.fit`` (which nothing reads): the plane path with the skip off gives the same
    events, hazards and stage writes (``depth_scale_out`` included)."""
    a = lidar_clip.args()
    fits: list[int] = []
    real = stages_mod._plane_fit
    monkeypatch.setattr(stages_mod, "_plane_fit", lambda *a_, **k: (fits.append(1), real(*a_, **k))[1])
    skip = _stage_lines(a, plane_fit_with_lidar=True)
    n_skip = len(fits)
    fits.clear()
    monkeypatch.setattr(stages_mod, "_FREEZE_SKIP", False)
    full = _stage_lines(a, plane_fit_with_lidar=True)
    n_full = len(fits)
    assert 0 < n_skip < n_full, (n_skip, n_full)
    assert skip[1] == full[1] and skip[2] == full[2]
    for name, lines in full[0].items():
        assert lines == skip[0][name], f"stage {name} differs"


# --- P7: the runner switches -------------------------------------------------------------------------------------------


def test_p7_defaults_and_the_override_group() -> None:
    r = CausalRunner()
    assert (r.arkit_walking, r.arkit_panning, r.plane_fit_with_lidar, r.anchored) == (True, True, False, True)
    assert core_config.RUNNER_KEYS == {
        "arkit_walking": True,
        "arkit_panning": True,
        "plane_fit_with_lidar": False,
        "anchored": True,
    }
    ok = core_config.validate_overrides({"runner": {"arkit_panning": False}, "collision": {}})
    assert ok == {"runner": {"arkit_panning": False}}
    with pytest.raises(core_config.OverrideError, match="unknown switch"):
        core_config.validate_overrides({"runner": {"arkit_pan": False}})
    with pytest.raises(core_config.OverrideError, match="bool"):
        core_config.validate_overrides({"runner": {"anchored": 1}})
    from lab import collisions
    from lab.store import errors

    with pytest.raises(errors.CollisionError):
        collisions.validate_overrides({"runner": {"nope": True}})
    # the runner group is not a config key: it is not applied to the collision config and passes check_overrides
    import collision

    import worldmap

    ov = collisions.validate_overrides({"runner": {"arkit_walking": False}})
    collisions.check_overrides(ov, collision.load_config(), worldmap.load_config())
    assert collisions.apply_overrides(collision.load_config(), ov, "collision") == collision.load_config()


def test_p7_run_collision_takes_the_switches(nolidar_clip: Clip) -> None:
    import collision

    a = nolidar_clip.args()
    kw = {k: v for k, v in a.items() if k != "lidar"}
    hz, _ = collision.run_collision(**kw, runner={"arkit_walking": False, "arkit_panning": False})
    assert hz["settings"]["walkingFrame"]["estimator"] != "arkit" or a["config"]["ego"]["walkingFrame"] == "arkit"
    hz2, _ = collision.run_collision(**kw)
    assert hz2["settings"]["walkingFrame"]["estimator"] == "arkit"
