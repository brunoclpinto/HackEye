"""v26.5.1 (W2): the walking frame through the whole pass: psi_w, the lane and the clock relative to the walking
axis, and the
visible ground. (v26.6.4: every run is a phone's; "mobile" = the fixture stream with a constant-heading attitude, the
other
stream has none, so no device heading and no ``heading_dev_abs`` for the GPS estimator.)"""

from __future__ import annotations

import dataclasses
import importlib.util
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

import worldmap
from engine.core.lens import Lens
from engine.egosignals import imu
from engine.pipeline.pipeline import Pipeline

_spec = importlib.util.spec_from_file_location("_tp_pipeline_w", Path(__file__).with_name("test_pipeline.py"))
assert _spec is not None
assert _spec.loader is not None
_tp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tp)


def _quat(heading_deg: float) -> list[float]:
    h = math.radians(heading_deg)
    z_dev = -np.array([math.cos(h), -math.sin(h), 0.0])
    x_dev = np.cross([0.0, 0.0, 1.0], z_dev)
    y_dev = np.cross(z_dev, x_dev)
    return [float(v) for v in Rotation.from_matrix(np.stack([x_dev, y_dev, z_dev], axis=1)).as_quat()]


def _mobile(sens: dict[str, Any]) -> dict[str, Any]:
    """The fixture stream with the host marker and a constant-heading attitude."""
    t = np.asarray(sens["gyro_t"], dtype=float)
    return {
        **sens,
        "imu": {"host": True, "camera": "host"},
        "heading_t": t,
        "q": np.tile(np.array(_quat(30.0)), (len(t), 1)),
        "heading": np.full(len(t), 30.0),
    }


def _run(
    mobile: bool,
    walking_frame: str | None = None,
    psi: float | None = None,
    ego: dict[str, Any] | None = None,
    foe_deg: float | None = None,
    drop: tuple[str, ...] = (),
    cam_yaw: float | None = None,
) -> dict[str, Any]:
    args, kw = _tp._call(worldmap.load_config())
    config = args[3]
    if walking_frame is not None:
        config["ego"]["walkingFrame"] = walking_frame
    config["ego"].update(ego or {})
    config["depth"]["mobile"]["objectFactor"] = 1.0  # v26.5.2 phone depth tuning: not under test here
    config["horizon"].update(
        mobileSource="image", mobileTilt=False
    )  # v26.5.7 phone ground geometry: not under test here
    config["ego"]["mobileRollCorrect"] = False
    config["ego"]["imu"].update(
        mobilePitchSource="accl", mobileTimeOffsetS=0.0
    )  # the v26.5.6 pitch (the sample before the frame)
    for k in ("nearHold", "sideHold", "peopleBeside"):  # v26.5.3 memory rules: not under test here
        config["roles"][k]["enabled"] = False
    # v26.5.5: no mobile camera height prior here (the lane of the two rigs is compared)
    phone = dataclasses.replace(args[4], hfov_deg=69.0, camera_height_mobile_m=None)
    args = (*args[:4], phone, *args[5:])
    kw["sensors"] = {k: v for k, v in kw["sensors"].items() if k not in drop}
    if mobile:
        kw["sensors"] = _mobile(kw["sensors"])
    if cam_yaw is not None:  # v26.6.10: see test_arkit_walking_frame_on_a_phone
        ta = np.arange(float(args[1][0]) - 6.0, float(args[1][-1]) + 2.0, 1.0 / 30.0)
        p = math.radians(cam_yaw)
        poses = np.tile(np.eye(4), (len(ta), 1, 1))
        poses[:, :3, 0] = [math.cos(p), 0.0, math.sin(p)]
        poses[:, :3, 2] = [-math.sin(p), 0.0, math.cos(p)]
        poses[:, 1, 3], poses[:, 2, 3] = 1.3, -1.4 * (ta - ta[0])
        kw["sensors"] = {
            **kw["sensors"],
            "arpose_t": ta,
            "arpose": poses,
            "arpose_tracking": np.zeros(len(ta), dtype=np.int8),
        }
    if foe_deg is not None:  # v26.5.3: a focus of expansion `foe_deg` right of the camera axis on every motion frame
        lens = Lens.from_hfov(69.0, 240, 135)
        x = 0.5 + math.tan(math.radians(foe_deg)) / (2.0 * math.tan(math.radians(69.0 / 2.0)))
        kw["motion"] = {**kw["motion"], "foe": np.full(len(kw["motion"]["t"]), x, dtype=np.float32)}
        assert abs(lens.bearing_deg(x) - foe_deg) < 1e-6
    orig = imu.walking_yaw
    if psi is not None:

        def fake(s: Any, times: Any, heading_abs: Any, cfg: Any = None) -> tuple[Any, Any, dict[str, Any]]:
            n = len(times)
            info = {"observations": 9, "estimates": 9, "medianDeg": psi, "iqrDeg": 0.0}
            return np.full(n, psi), np.ones(n, dtype=bool), info

        imu.walking_yaw = fake
    try:
        doc, _ev = Pipeline().run(*args, **kw)
    finally:
        imu.walking_yaw = orig
    out: dict[str, Any] = _tp._canon(doc)
    return out


def test_a_stream_without_the_attitude_has_psi_w_zero_and_the_source_none() -> None:
    auto = _run(False)  # the shipped "auto" (the foe estimator): no flow foe in this fixture's track, no estimate
    ego = auto["frames"][-1]["ego"]
    assert ego["walkYawDeg"] == 0.0 and ego["walkYawSource"] == "none"
    gps = _run(False, "gps")  # v26.5.1's estimator: this stream has its own (real) attitude and GPS course
    assert gps["settings"]["walkingFrame"]["estimator"] == "gps"


def test_walking_frame_camera_on_a_phone_is_the_camera_axis() -> None:
    camera = _run(True, "camera", psi=10.0)
    assert "walkYawDeg" not in camera["frames"][0]["ego"]
    assert "walkingFrame" not in camera["settings"]
    plain = _run(False, "camera")
    for fa, fb in zip(camera["frames"], plain["frames"], strict=True):
        assert fa["lane"] == fb["lane"]  # the same lane as a stream without the attitude


def test_a_phone_gets_psi_w_the_lane_the_clock_and_the_visible_ground() -> None:
    base = _run(True, "camera", psi=10.0)
    walk = _run(True, "gps", psi=10.0)  # v26.5.3: "gps" is v26.5.1's estimator ("auto" is the FOE)
    ego = walk["frames"][-1]["ego"]
    assert ego["walkYawDeg"] == 10.0
    assert ego["walkYawSource"] == "gps"
    assert walk["settings"]["walkingFrame"]["medianDeg"] == 10.0
    assert walk["settings"]["walkingFrame"]["mode"] == "walking"
    assert walk["settings"]["walkingFrame"]["estimator"] == "gps"
    assert ego["groundVisibleFromM"] is None or ego["groundVisibleFromM"] > 0.0
    # the lane runs along the walking axis: its polygon moved right
    assert walk["frames"][-1]["lane"]["mean"][0] > base["frames"][-1]["lane"]["mean"][0]
    # clock = camera bearing - psi_w; the camera bearing itself is untouched
    n = 0
    for fb, fw in zip(base["frames"], walk["frames"], strict=True):
        # v26.5.4: the shifted lane may add or drop hazards, items are matched by camera bearing
        by_bearing = {hw["bearingDeg"]: hw for hw in fw["hazards"]}
        for hb in fb["hazards"]:
            hw = by_bearing.get(hb["bearingDeg"])
            if hw is None:
                continue  # an item the lane change made another item
            if hb["clockText"] != hw["clockText"]:
                n += 1
    assert n > 0 or not any(fr["hazards"] for fr in base["frames"])


def test_without_a_course_psi_w_is_zero_and_the_source_none() -> None:
    walk = _run(True, "gps", drop=("gps", "gps_t", "gps_fix", "gps_dop", "gps_utc"))  # no GPS: no course
    ego = walk["frames"][-1]["ego"]
    assert ego["walkYawDeg"] == 0.0
    assert ego["walkYawSource"] == "none"
    assert walk["settings"]["walkingFrame"]["estimates"] == 0


def test_a_bad_walking_frame_value_is_refused() -> None:
    with pytest.raises(ValueError, match="walkingFrame"):
        _run(True, "bogus")


def _label(**ego: Any) -> str:
    return str(_run(True, "camera", ego=ego)["settings"]["headingSource"])


def test_heading_source_device_is_the_phones_attitude_and_auto_follows_auto_heading() -> None:
    assert _label(headingSource="device") == "device"
    assert _label(headingSource="imu") in ("imu", "imu+gps")
    assert _label(headingSource="auto") in ("imu", "imu+gps")  # ego.autoHeading defaults to the gyro (the A/B)
    assert _label(headingSource="auto", autoHeading="device") == "device"
    assert _label(headingSource="imu", autoHeading="device") in ("imu", "imu+gps")


def test_the_device_heading_is_the_frames_heading() -> None:
    dev = _run(True, "camera", ego={"headingSource": "device"})
    gyro = _run(True, "camera", ego={"headingSource": "gyro"})
    h = [fr["ego"]["headingDeg"] for fr in dev["frames"]]
    assert all(v == 0.0 for v in h)  # the fixture attitude does not turn
    assert any(fr["ego"]["headingDeg"] != 0.0 for fr in gyro["frames"])


def test_defaults_are_the_foe_frame_and_no_phone_gps_course() -> None:
    import collision

    ego = collision.load_config()["ego"]
    assert ego["walkingFrame"] == "auto"  # v26.5.4: the focus of expansion on mobile rigs
    assert ego["foe"]["auto"] is True
    assert ego["gps"]["mobileCourse"] is False
    doc = _run(True, None, psi=10.0)  # the shipped defaults on a phone without a flow track: no estimate, psi_w 0
    fr = doc["frames"][-1]["ego"]
    assert fr["walkYawSource"] == "none"
    assert fr["walkYawDeg"] == 0.0
    assert doc["settings"]["walkingFrame"]["estimator"] == "foe"
    assert fr["groundVisibleFromM"] is None or fr["groundVisibleFromM"] > 0.0  # a mobile rig always has it, at yaw 0
    assert doc["settings"]["headingSource"] == "imu"
    assert _run(True, "camera", psi=10.0)["frames"][-1]["lane"] == doc["frames"][-1]["lane"]  # psi_w 0


def test_foe_walking_frame_on_a_phone() -> None:
    for wf, auto in (("foe", False), ("auto", True)):  # "auto" = the focus of expansion only with ego.foe.auto
        walk = _run(True, wf, foe_deg=10.0, ego={"foe": {"minObs": 5, "windowS": 5.0, "auto": auto}})
        ego = walk["frames"][-1]["ego"]
        assert ego["walkYawSource"] == "foe", wf
        assert ego["walkYawDeg"] == pytest.approx(10.0, abs=0.01)
        assert walk["settings"]["walkingFrame"]["estimator"] == "foe"
        assert walk["settings"]["walkingFrame"]["medianDeg"] == pytest.approx(10.0, abs=0.01)
    shipped = _run(True, "auto", foe_deg=10.0, ego={"foe": {"minObs": 5, "windowS": 5.0, "auto": False}})
    assert shipped["settings"]["walkingFrame"]["estimator"] == "gps"  # auto without ego.foe.auto is v26.5.1's estimator
    # a recording without the flow track: no estimate, psi_w 0, the camera frame
    none = _run(True, "foe")
    assert none["frames"][-1]["ego"]["walkYawSource"] == "none"
    assert none["frames"][-1]["ego"]["walkYawDeg"] == 0.0


def test_arkit_walking_frame_on_a_phone() -> None:
    ego = {"arkitWalk": {"minObs": 3, "auto": True}}
    for wf in ("arkit", "auto"):
        walk = _run(True, wf, cam_yaw=-10.0, ego=ego)  # the camera 10 deg left of the travel direction: psi_w +10
        fr = walk["frames"][-1]["ego"]
        assert fr["walkYawSource"] == "arkit" and fr["walkYawDeg"] == pytest.approx(10.0, abs=0.05), wf
        assert walk["settings"]["walkingFrame"]["estimator"] == "arkit"
        assert walk["settings"]["walkingFrame"]["medianDeg"] == pytest.approx(10.0, abs=0.05)
    # "auto" without ARKit is the existing rule (foe), "arkit" without it has nothing: psi_w 0, source none
    foe_cfg = {"foe": {"minObs": 5, "windowS": 5.0, "auto": True}}
    auto_foe = _run(True, "auto", foe_deg=10.0, ego=foe_cfg)
    assert auto_foe["settings"]["walkingFrame"]["estimator"] == "foe"
    none = _run(True, "arkit")
    assert none["frames"][-1]["ego"]["walkYawSource"] == "none" and none["frames"][-1]["ego"]["walkYawDeg"] == 0.0
    # "auto" before the first ARKit estimate falls back to the foe series
    ar_cfg = {"arkitWalk": {"minObs": 3, "auto": True}, **foe_cfg}
    auto = _run(True, "auto", cam_yaw=-10.0, foe_deg=4.0, ego=ar_cfg)
    srcs = [f["ego"]["walkYawSource"] for f in auto["frames"]]
    assert srcs[-1] == "arkit" and set(srcs) <= {"arkit", "foe", "none"}
    assert auto["settings"]["walkingFrame"]["fallback"] == "foe"
    # shipped: "auto" ignores ARKit (the app has no such source), ``ego.arkitWalk.auto`` opts in
    shipped = _run(True, "auto", cam_yaw=-10.0, foe_deg=4.0, ego=foe_cfg)
    assert shipped["settings"]["walkingFrame"]["estimator"] == "foe"
