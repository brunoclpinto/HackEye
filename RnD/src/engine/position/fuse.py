"""A causal fused pose filter: one EKF stepped at the frame times, the gyro integrated in between.

State ``[x, y, psi, v, b]``: position (m, the start frame: heading 0 = +y, x to the right), heading (rad, + = right),
forward speed (m/s) and gyro yaw bias (rad/s). The inputs are the cropped ``sensors.extract`` dict, the frame times
and the pass's per-frame ``cadence`` / ``stationary`` / ``speed_mps``. Pure numpy; the estimate at a frame uses only
samples at or before it.

Why frame-rate steps: a gyro-rate EKF would run ~200 5x5 predicts per second of video for the same result; the yaw
rate is linear in the state, so integrating the gyro between frames (``Δθ``, held-sample integral, bias taken off
once per step) is exact for the heading and good to ``v Δt Δψ`` for the position at 6 fps.
"""

from __future__ import annotations

import math
from typing import Any, cast

import numpy as np
import numpy.typing as npt

from engine.egosignals import imu
from engine.position.config import merged

__all__ = ["run"]

Arr = npt.NDArray[Any]
_TWO_PI = 2.0 * math.pi


def _wrap(a: float) -> float:
    return float((a + math.pi) % _TWO_PI - math.pi)


def _causal_cum_yaw(s: dict[str, Any], tau_s: float, sign: float) -> tuple[Arr, Arr, Arr]:
    """(gyro times, cumulative yaw angle rad at each gyro sample, yaw rate rad/s). Gravity = the mean of the
    accelerometer over the trailing ``tau_s`` (held sample at the gyro time), so no sample after the gyro time is
    read."""
    at, a = np.asarray(s["accl_t"], dtype=float), np.asarray(s["accl"], dtype=float)
    cs = np.vstack([np.zeros((1, a.shape[1])), np.cumsum(a, axis=0)])
    hi = np.arange(len(at)) + 1
    lo = np.minimum(np.searchsorted(at, at - tau_s, side="right"), hi - 1)
    g = (cs[hi] - cs[lo]) / (hi - lo)[:, None]
    g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-9)
    gt = np.asarray(s["gyro_t"], dtype=float)
    k = np.clip(np.searchsorted(at, gt, side="right") - 1, 0, len(at) - 1)
    rate = sign * (np.asarray(s["gyro"], dtype=float) * g[k]).sum(axis=1)
    dt = np.diff(gt, prepend=gt[0])
    dt[0] = 0.0
    return gt, np.cumsum(rate * dt), rate


def _yaw_at(gt: Arr, cum: Arr, rate: Arr, x: Arr) -> Arr:
    """Cumulative yaw at times ``x``: the value at the last gyro sample <= x plus that sample's rate held on."""
    i = np.clip(np.searchsorted(gt, x, side="right") - 1, 0, len(gt) - 1)
    return cast("Arr", cum[i] + rate[i] * np.maximum(x - gt[i], 0.0) * (x >= gt[0]))


class _Filter:
    def __init__(self, c: dict[str, Any]) -> None:
        self.x = np.zeros(5)
        self.P = np.diag(
            [
                1e-6,
                1e-6,
                1e-6,
                float(c["speedInitSigma"]) ** 2,
                math.radians(float(c["biasInitSigmaDegS"])) ** 2,
            ]
        )
        self.q_pos = float(c["posSigmaPerSqrtS"]) ** 2
        self.q_yaw = math.radians(float(c["yawRateSigmaDegS"])) ** 2
        self.q_bias = math.radians(float(c["biasWalkDegSPerS"])) ** 2
        self.q_acc = float(c["accelSigma"]) ** 2
        self.corr = 0.0  # cumulative heading change made by the updates (lets a lagged heading be re-based)

    def predict(self, dtheta: float, dt: float) -> None:
        x, P = self.x, self.P
        v, b = x[3], x[4]
        dpsi = dtheta - b * dt
        pm = x[2] + 0.5 * dpsi
        s, co = math.sin(pm), math.cos(pm)
        F = np.eye(5)
        F[0, 2], F[0, 3], F[0, 4] = v * co * dt, s * dt, -0.5 * v * co * dt * dt
        F[1, 2], F[1, 3], F[1, 4] = -v * s * dt, co * dt, 0.5 * v * s * dt * dt
        F[2, 4] = -dt
        x[0] += v * s * dt
        x[1] += v * co * dt
        x[2] += dpsi
        Q = np.diag([self.q_pos * dt, self.q_pos * dt, self.q_yaw * dt, self.q_acc * dt, self.q_bias * dt])
        self.P = F @ P @ F.T + Q

    def update(self, H: Arr, y: Arr, R: Arr, gate: float) -> bool:
        """Joint scalar / vector update with a Mahalanobis gate; False when rejected."""
        P = self.P
        S = H @ P @ H.T + R
        try:
            Sinv = np.linalg.inv(S)
        except np.linalg.LinAlgError:
            return False
        if float(y @ Sinv @ y) > gate:
            return False
        K = P @ H.T @ Sinv
        before = self.x[2]
        self.x = self.x + K @ y
        I_KH = np.eye(5) - K @ H
        self.P = I_KH @ P @ I_KH.T + K @ R @ K.T
        self.P = 0.5 * (self.P + self.P.T)
        self.corr += self.x[2] - before
        return True

    def set_speed(self, v: float, sigma: float) -> None:
        self.x[3] = v
        self.P[3, :] = 0.0
        self.P[:, 3] = 0.0
        self.P[3, 3] = sigma * sigma


_H_V = np.array([[0.0, 0.0, 0.0, 1.0, 0.0]])
_H_PSI = np.array([[0.0, 0.0, 1.0, 0.0, 0.0]])
_H_B = np.array([[0.0, 0.0, 0.0, 0.0, 1.0]])
_H_XY = np.array([[1.0, 0.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0, 0.0]])


def run(
    t_frames: Any,
    sensors: dict[str, Any],
    cadence: Any,
    stationary: Any,
    speed_mps: Any,
    cfg: dict[str, Any] | None = None,
    align_deg: Any = None,
) -> dict[str, Any]:
    """Fused pose at every frame time. ``cadence`` (Hz, nan unknown), ``stationary`` (bool) and ``speed_mps`` (the
    walking speed input, nan unknown) are per frame. ``align_deg`` (optional, per frame) is the online map's
    accumulated heading proposal; it is used only when ``cfg["align"]["enabled"]``.

    Returns per frame arrays ``x``, ``y``, ``headingDeg``, ``speedMps``, ``sigmaXY`` (m), ``sigmaHeadingDeg``,
    ``biasDegPerS`` and ``info`` (``counts`` {measurement: {"used", "rejected"}}, ``gpsOriginDeg``,
    ``cadenceKnown`` fraction)."""
    c = merged(cfg)
    t = np.asarray(t_frames, dtype=float)
    n = len(t)
    out: dict[str, Any] = {
        k: np.zeros(n) for k in ("x", "y", "headingDeg", "speedMps", "sigmaXY", "sigmaHeadingDeg", "biasDegPerS")
    }
    counts = {
        k: {"used": 0, "rejected": 0}
        for k in ("speed", "speedHold", "zupt", "bias", "walkBias", "gps", "course", "align")
    }
    out["info"] = {"counts": counts, "gpsOriginDeg": None, "cadenceKnown": 0.0}
    if n == 0:
        return out
    if "gyro" not in sensors or len(sensors["gyro_t"]) < 2 or "accl" not in sensors:
        raise ValueError("engine.position.fuse needs the gyro and accelerometer streams")
    cad = np.asarray(cadence, dtype=float)
    stat = np.asarray(stationary, dtype=bool)
    spd = np.asarray(speed_mps, dtype=float)
    out["info"]["cadenceKnown"] = round(float(np.isfinite(cad).mean()), 3)
    icfg = imu.default_imu_cfg()
    gt, cum, rate = _causal_cum_yaw(sensors, float(icfg["yawGravityTauS"]), float(icfg["yawSign"]))
    off = min(float(c["timeOffsetS"]), 0.0)
    theta = _yaw_at(gt, cum, rate, t + off)

    sp, st, gp, al, wk = c["speed"], c["stationary"], c["gps"], c["align"], c["walk"]
    has_gps = bool(gp["enabled"]) and "gps" in sensors and len(sensors.get("gps_t", ())) >= 2
    if has_gps:
        gtm = np.asarray(sensors["gps_t"], dtype=float)
        good = imu.gps_good(sensors, int(gp["minFix"]), float(gp["maxDop"]))
        gx, gy = imu.gps_xy(sensors)
        gdop = np.asarray(sensors["gps_dop"], dtype=float)
    use_align = bool(al["enabled"]) and align_deg is not None
    aln = np.asarray(align_deg, dtype=float) if use_align else None

    f = _Filter(c)
    f.x[3] = float(spd[0]) if np.isfinite(spd[0]) and not stat[0] else 0.0
    last_speed_t = float(t[0])
    stat_since: float | None = float(t[0]) if stat[0] else None
    anchor: tuple[float, float, float, float] | None = None  # (E0, N0, x0, y0) of the first good fix
    theta0: float | None = None
    init_r: list[float] = []
    last_gps_t = -math.inf
    last_course_t = -math.inf
    gp_ptr = 0
    corr_h = np.zeros(n)
    psi_h = np.zeros(n)

    def count(name: str, ok: bool) -> None:
        counts[name]["used" if ok else "rejected"] += 1

    for k in range(n):
        tk = float(t[k])
        dt = tk - float(t[k - 1]) if k else 0.0
        if k and dt <= 0.0:
            for key in ("x", "y", "headingDeg", "speedMps", "sigmaXY", "sigmaHeadingDeg", "biasDegPerS"):
                out[key][k] = out[key][k - 1]
            psi_h[k], corr_h[k] = psi_h[k - 1], corr_h[k - 1]
            continue
        moving_again = k > 0 and bool(stat[k - 1]) and not bool(stat[k])
        if bool(stat[k]):
            stat_since = tk if stat_since is None else stat_since
        else:
            stat_since = None
        dtheta = 0.0
        if k:
            if st["enabled"] and stat[k]:
                f.set_speed(0.0, float(st["zuptSigma"]))
            elif moving_again:
                f.set_speed(float(f.x[3]), float(c["speedInitSigma"]))
            dtheta = float(theta[k] - theta[k - 1])
            f.predict(dtheta, dt)
            # stationary: v = 0 (zero-velocity update, kept tight) and the gyro rate over the step is the bias
            if st["enabled"] and stat[k]:
                counts["zupt"]["used"] += 1
                if (
                    st["biasEnabled"]
                    and stat_since is not None
                    and tk - stat_since >= float(st["minS"])
                    and abs(math.degrees(dtheta / dt)) <= float(st["maxRateDegS"])
                ):
                    r = math.radians(float(st["rateSigmaDegS"])) ** 2
                    count("bias", f.update(_H_B, np.array([dtheta / dt - f.x[4]]), np.array([[r]]), float(st["gate"])))
        # speed
        if not stat[k]:
            if sp["enabled"] and np.isfinite(spd[k]):
                z = max(float(spd[k]), 0.0)
                sig = max(float(sp["relSigma"]) * z, float(sp["minSigma"]))
                count("speed", f.update(_H_V, np.array([z - f.x[3]]), np.array([[sig * sig]]), float(sp["gate"])))
                last_speed_t = tk
            elif tk - last_speed_t > float(sp["holdS"]) and f.x[3] > 0.05:
                count("speedHold", f.update(_H_V, np.array([0.0 - f.x[3]]), np.array([[0.09]]), 1e9))
        else:
            last_speed_t = tk
        f.x[3] = max(float(f.x[3]), 0.0)
        # walking straight: on average the yaw rate is ~0, so a small rate while walking is a weak look at the bias
        if wk["enabled"] and k and not stat[k] and f.x[3] >= float(wk["minSpeedMps"]):
            rr = dtheta / dt
            if abs(math.degrees(rr)) <= float(wk["maxRateDegS"]):
                var = math.radians(float(wk["rateSigmaDegS"])) ** 2
                count("walkBias", f.update(_H_B, np.array([rr - f.x[4]]), np.array([[var]]), float(wk["gate"])))
        # image-free heading proposals of the online map (optional, offline)
        if use_align and aln is not None and k and aln[k] != aln[k - 1]:
            d = math.radians(float(aln[k] - aln[k - 1]))
            r = math.radians(float(al["sigmaDeg"])) ** 2
            count("align", f.update(_H_PSI, np.array([d]), np.array([[r]]), float(al["gate"])))
        psi_h[k], corr_h[k] = f.x[2], f.corr
        # GPS
        if has_gps:
            end = int(np.searchsorted(gtm, tk, side="right"))
            idx = np.flatnonzero(good[gp_ptr:end]) + gp_ptr
            gp_ptr = end
            if len(idx):
                i = int(idx[-1])
                if anchor is None:
                    anchor = (float(gx[i]), float(gy[i]), float(f.x[0]), float(f.x[1]))
                if theta0 is not None and anchor is not None and gtm[i] - last_gps_t >= float(gp["everyS"]):
                    last_gps_t = float(gtm[i])
                    de, dn = float(gx[i]) - anchor[0], float(gy[i]) - anchor[1]
                    rr = math.hypot(de, dn)
                    ang = math.atan2(de, dn) - theta0
                    zs = np.array([anchor[2] + rr * math.sin(ang), anchor[3] + rr * math.cos(ang)])
                    sig = max(float(gp["sigmaM"]) * float(gdop[i]), float(gp["minSigmaM"]))
                    var = sig * sig + (rr * math.radians(float(gp["originSigmaDeg"]))) ** 2
                    count("gps", f.update(_H_XY, zs - f.x[:2], np.eye(2) * var, float(gp["gate"])))
            # course over the trailing window of good fixes, only when walking
            if gp["course"] and tk - last_course_t >= float(gp["courseEveryS"]):
                w = float(gp["courseWindowS"])
                m = good[:end] & (gtm[:end] > tk - w)
                sel = np.flatnonzero(m)
                if len(sel) >= 4:
                    last_course_t = tk
                    i0, i1 = int(sel[0]), int(sel[-1])
                    de, dn = float(gx[i1] - gx[i0]), float(gy[i1] - gy[i0])
                    dist, span = math.hypot(de, dn), float(gtm[i1] - gtm[i0])
                    if (
                        span >= 0.6 * w
                        and dist >= float(gp["courseMinTravelM"])
                        and dist / span >= float(gp["courseMinSpeedMps"])
                    ):
                        hw = np.interp([tk - w, tk - 0.5 * w], t[: k + 1], psi_h[: k + 1] + (f.corr - corr_h[: k + 1]))
                        turn = abs(math.degrees(_wrap(float(f.x[2] - hw[0]))))
                        if turn <= float(gp["courseMaxTurnDeg"]):
                            r = _wrap(math.atan2(de, dn) - float(hw[1]))
                            if theta0 is None:
                                init_r.append(r)
                                if len(init_r) >= int(gp["courseInitN"]):
                                    med = float(np.median(init_r))
                                    spread = np.abs([math.degrees(_wrap(v - med)) for v in init_r])
                                    if float(np.median(spread)) < 30.0:
                                        theta0 = med
                                        out["info"]["gpsOriginDeg"] = round(math.degrees(med), 2)
                                    else:
                                        init_r.pop(0)
                            else:
                                y = _wrap(math.atan2(de, dn) - theta0 - float(hw[1]))
                                var = math.radians(float(gp["courseSigmaDeg"])) ** 2
                                ok = f.update(_H_PSI, np.array([y]), np.array([[var]]), float(gp["courseGate"]))
                                count("course", ok)
        psi_h[k], corr_h[k] = f.x[2], f.corr
        out["x"][k], out["y"][k] = f.x[0], f.x[1]
        out["headingDeg"][k] = math.degrees(f.x[2])
        out["speedMps"][k] = 0.0 if stat[k] else max(float(f.x[3]), 0.0)
        out["sigmaXY"][k] = math.sqrt(max(f.P[0, 0] + f.P[1, 1], 0.0))
        out["sigmaHeadingDeg"][k] = math.degrees(math.sqrt(max(f.P[2, 2], 0.0)))
        out["biasDegPerS"][k] = math.degrees(f.x[4])
    return out
