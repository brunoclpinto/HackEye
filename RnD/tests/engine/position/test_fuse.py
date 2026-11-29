"""engine.position.fuse: the causal fused pose filter, on synthetic walks with known truth."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.egosignals import imu
from engine.position import default_cfg, fuse

Arr = npt.NDArray[Any]
FPS = 6.0
# (duration s, speed m/s, true yaw rate deg/s (+ = right), standing)
Seg = tuple[float, float, float, bool]


class Scn:
    """A synthetic walk: sensors, per-frame inputs and the start-frame truth."""

    def __init__(
        self,
        segs: list[Seg],
        bias_dps: float = 0.0,
        theta0_deg: float = 0.0,
        gps: bool = False,
        gps_jump: tuple[float, float, float, float] | None = None,
    ) -> None:
        h = 0.01
        total = sum(s[0] for s in segs)
        tf = np.arange(0.0, total, h)
        rate = np.zeros(len(tf))
        v = np.zeros(len(tf))
        stand = np.zeros(len(tf), dtype=bool)
        t0 = 0.0
        for dur, sp, yr, st in segs:
            m = (tf >= t0) & (tf < t0 + dur)
            rate[m], v[m], stand[m] = yr, sp, st
            t0 += dur
        psi = np.cumsum(np.radians(rate) * h)
        self.psi_t, self.v_t, self.tf = psi, v, tf
        self.x_t = np.cumsum(v * np.sin(psi) * h)
        self.y_t = np.cumsum(v * np.cos(psi) * h)
        th0 = math.radians(theta0_deg)
        east = np.cumsum(v * np.sin(psi + th0) * h)
        north = np.cumsum(v * np.cos(psi + th0) * h)
        meas = np.radians(rate + bias_dps)
        gyro = np.zeros((len(tf), 3))
        gyro[:, 0] = -meas  # yawSign -1, gravity along accel axis 0
        accl = np.zeros((len(tf), 3))
        accl[:, 0] = 9.81
        self.s: dict[str, Any] = {"gyro": gyro, "gyro_t": tf, "accl": accl, "accl_t": tf}
        if gps:
            gt = np.arange(0.0, total, 1.0 / 18.0)
            e, n = np.interp(gt, tf, east), np.interp(gt, tf, north)
            if gps_jump is not None:
                a, b, de, dn = gps_jump
                m = (gt >= a) & (gt < b)
                e[m] += de
                n[m] += dn
            lat = 40.0 + n / 110540.0
            lon = 10.0 + e / (111320.0 * math.cos(math.radians(40.0)))
            self.s.update(
                {
                    "gps": np.stack([lat, lon, np.zeros_like(lat), np.interp(gt, tf, v)], axis=1),
                    "gps_t": gt,
                    "gps_fix": np.full(len(gt), 3),
                    "gps_dop": np.full(len(gt), 1.0),
                }
            )
        self.t = np.arange(0.0, total, 1.0 / FPS)
        self.stat = np.interp(self.t, tf, stand.astype(float)) > 0.5
        self.spd = np.interp(self.t, tf, v)
        self.spd[self.stat] = 0.0
        self.cad = np.where(self.stat, np.nan, 1.8)
        self.xt = np.interp(self.t, tf, self.x_t)
        self.yt = np.interp(self.t, tf, self.y_t)
        self.pt = np.degrees(np.interp(self.t, tf, psi))

    def run(self, cfg: dict[str, Any] | None = None, t_end: float | None = None, **kw: Any) -> dict[str, Any]:
        n = len(self.t) if t_end is None else int(np.searchsorted(self.t, t_end, side="right"))
        s = self.s if t_end is None else imu.crop(self.s, -1.0, float(self.t[n - 1]))
        return fuse.run(self.t[:n], s, self.cad[:n], self.stat[:n], self.spd[:n], cfg, **kw)


def test_straight_walk_learns_the_bias_while_standing() -> None:
    scn = Scn([(12.0, 0.0, 0.0, True), (60.0, 1.4, 0.0, False)], bias_dps=0.5)
    out = scn.run()
    assert abs(out["biasDegPerS"][-1] - 0.5) < 0.08
    raw_end = 0.5 * 72.0  # the raw gyro integral drifts 36 deg
    assert abs(out["headingDeg"][-1]) < 5.0
    assert abs(out["headingDeg"][-1]) < 0.15 * raw_end
    # the position goes straight ahead
    assert abs(out["x"][-1]) < 8.0
    assert abs(out["y"][-1] - 1.4 * 60.0) < 6.0


def test_square_walk_corners() -> None:
    side = (20.0, 1.4, 0.0, False)
    turn = (3.0, 0.0, 30.0, False)
    scn = Scn([side, turn] * 4 + [(5.0, 1.4, 0.0, False)])
    out = scn.run()
    err = np.hypot(out["x"] - scn.xt, out["y"] - scn.yt)
    assert err.max() < 1.5
    assert abs(out["headingDeg"][-1] - 360.0) < 3.0
    # four sides of 20 m and the fifth leg of 5 m: back near the start, 5 m along the first side
    assert math.hypot(out["x"][-1], out["y"][-1] - 5.0 * 1.4) < 2.0


def _gps_on() -> dict[str, Any]:
    """GPS is off by default (v26.4.4 E3); the GPS tests switch it on."""
    cfg = default_cfg()
    cfg["gps"]["enabled"] = True
    return cfg


def test_gps_is_off_by_default() -> None:
    assert default_cfg()["gps"]["enabled"] is False


def test_gps_outlier_is_rejected() -> None:
    scn = Scn([(90.0, 1.4, 0.0, False)], theta0_deg=30.0, gps=True, gps_jump=(40.0, 41.0, 35.0, 35.0))
    out = scn.run(_gps_on())
    assert out["info"]["counts"]["gps"]["rejected"] >= 1
    assert out["info"]["counts"]["gps"]["used"] >= 20
    k = int(np.searchsorted(scn.t, 41.5))
    assert math.hypot(out["x"][k] - scn.xt[k], out["y"][k] - scn.yt[k]) < 3.0
    assert abs(out["info"]["gpsOriginDeg"] - 30.0) < 2.0


def test_gps_pulls_a_drifting_gyro_back() -> None:
    scn = Scn([(200.0, 1.4, 0.0, False)], bias_dps=0.6, theta0_deg=75.0, gps=True)
    with_gps = scn.run(_gps_on())
    cfg = default_cfg()
    cfg["gps"]["enabled"] = False
    without = scn.run(cfg)
    assert abs(without["headingDeg"][-1]) > 100.0
    assert abs(with_gps["headingDeg"][-1]) < 10.0


def test_stationary_span_holds_the_position() -> None:
    scn = Scn([(10.0, 1.4, 0.0, False), (10.0, 1.4, 0.0, True), (10.0, 1.4, 0.0, False)])
    scn.spd[:] = 1.4  # the speed input claims walking even while standing: the stationary flag wins
    out = scn.run()
    a, b = int(np.searchsorted(scn.t, 11.0)), int(np.searchsorted(scn.t, 19.5))
    assert np.ptp(out["x"][a:b]) < 0.05 and np.ptp(out["y"][a:b]) < 0.05
    assert (out["speedMps"][a:b] == 0.0).all()


def test_no_gps_is_the_gyro_dead_reckoning() -> None:
    scn = Scn([(15.0, 1.2, 0.0, False), (6.0, 1.2, 15.0, False), (15.0, 1.2, 0.0, False)], gps=True)
    cfg = default_cfg()
    cfg["gps"]["enabled"] = False
    out = scn.run(cfg)
    err = np.hypot(out["x"] - scn.xt, out["y"] - scn.yt)
    assert err.max() < 1.0
    assert np.abs(out["headingDeg"] - scn.pt).max() < 2.0
    assert out["info"]["counts"]["gps"] == {"used": 0, "rejected": 0}


def test_causal_and_deterministic() -> None:
    segs: list[Seg] = [(30.0, 1.4, 0.0, False), (4.0, 1.0, 20.0, False), (30.0, 1.4, 0.0, True)]
    scn = Scn(segs, bias_dps=0.3, theta0_deg=20.0, gps=True)
    full = scn.run()
    for t_cut in (14.3, 40.0):
        part = scn.run(t_end=t_cut)
        m = len(part["x"])
        for key in ("x", "y", "headingDeg", "speedMps", "sigmaXY", "sigmaHeadingDeg", "biasDegPerS"):
            assert np.array_equal(full[key][:m], part[key]), key
    again = scn.run()
    for key in ("x", "y", "headingDeg", "speedMps", "sigmaXY", "sigmaHeadingDeg", "biasDegPerS"):
        assert full[key].tobytes() == again[key].tobytes()


def test_align_proposal_is_gated() -> None:
    scn = Scn([(40.0, 1.4, 0.0, False)])
    cfg = default_cfg()
    cfg["align"]["enabled"] = True
    al = np.zeros(len(scn.t))
    al[60:] = 1.0  # a 1 deg proposal: accepted
    out = scn.run(cfg, align_deg=al)
    assert out["info"]["counts"]["align"]["used"] == 1
    assert out["headingDeg"][-1] > 0.3
    al2 = np.zeros(len(scn.t))
    al2[60:] = 90.0  # a 90 deg jump: rejected by the gate
    out2 = scn.run(cfg, align_deg=al2)
    assert out2["info"]["counts"]["align"]["rejected"] == 1
    assert abs(out2["headingDeg"][-1]) < 1.0
    off = scn.run(align_deg=al)  # off by default
    assert off["info"]["counts"]["align"] == {"used": 0, "rejected": 0}


def test_speed_measurement_switch_and_hold() -> None:
    scn = Scn([(30.0, 1.4, 0.0, False)])
    cfg = default_cfg()
    cfg["speed"]["enabled"] = False
    assert scn.run(cfg)["y"][-1] < 5.0  # no speed information: it stays near zero
    scn.spd[100:] = np.nan  # the speed input goes missing: the filter holds it for holdS and then stops
    out = scn.run()
    k_hold, k_end = int(np.searchsorted(scn.t, 20.0)), len(scn.t) - 1
    assert out["speedMps"][k_hold] > 1.0
    assert out["speedMps"][k_end] < 0.3


def test_walk_bias_measurement_learns_without_a_standing_span() -> None:
    scn = Scn([(300.0, 1.4, 0.0, False)], bias_dps=0.4)
    off = scn.run()
    assert off["info"]["counts"]["walkBias"] == {"used": 0, "rejected": 0}  # off by default
    cfg = default_cfg()
    cfg["walk"]["enabled"] = True
    on = scn.run(cfg)
    assert on["info"]["counts"]["walkBias"]["used"] > 100
    assert abs(on["biasDegPerS"][-1] - 0.4) < 0.12
    assert abs(on["headingDeg"][-1]) < 0.5 * abs(off["headingDeg"][-1])
