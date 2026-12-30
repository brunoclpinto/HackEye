"""The run-anchored ego series of the live path (v26.7.0 P1; Swift ``EgoIncremental``, HKA26.4 26.4.4).

Definition (the app's): at every analysed frame the series of a run equal the Lab's whole-run batch (``ego_series``
+ ``walking_frame``) evaluated over the motion samples so far (``crop_motion(-inf, t)``) and the sensors so far
(``crop_sensors(-inf, cutoff)``), bit for bit, with the cadence resampling step fixed at the first update. The
stages get the last ``win_s`` seconds of those rows, as ``EgoIncremental.apply`` writes them. No heading stitching:
the headings are the run's.

How it stays cheap: a batch over the whole recording is computed once (``AnchoredEgo.create``). Every formula of the
batch is append-stable except near the end of the data (centred moving averages, interpolation onto the next sample,
the cadence windows, the FOE gate that looks 0.5 s ahead): a row older than ``H`` seconds before the end of the data
is final, so the whole batch's row is the prefix batch's row. The rest, the tail, is recomputed with the batch's own
functions on a bounded crop of the samples that starts on the whole run's lattices (``Grid``) and is seeded with the
running sums and machine states of the whole batch (numpy adds in order, so a seeded tail gives the same bits). The
cost per frame is about a short rebuild, flat in the run length.

``AnchoredEgo.prefix_rows`` is the brute-force definition (the first seconds of a run, which a tail cannot start in,
and the tests, next to the stage functions' own batch). Runs the app's engine does not support (see
``AnchoredEgo.create``) keep the 30 s rebuild of ``CausalRunner._refresh``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import numpy.typing as npt

from engine.egosignals import foe as _foe
from engine.egosignals import imu
from engine.egosignals.grid import Grid
from engine.egosignals.series import IMU_STATIONARY_DEFAULT, Tail, flow_pan, sensor_series

Arr = npt.NDArray[np.float64]

__all__ = ["AnchoredEgo", "Rows"]

_GPS_KEYS = ("gps", "gps_t", "gps_fix", "gps_dop", "gps_utc")
_FOE_AHEAD_S = 0.5  # the FOE gate reads the heading 0.5 s ahead
_SLACK_S = 2.0  # margin on the provisional zone


@dataclass
class Rows:
    """The series the stages read: the last ``win_s`` seconds of motion rows (``EgoIncremental.apply``)."""

    mt: Arr
    cad: Arr
    hcum: Arr
    stat: Arr
    flow: Arr
    psi: Arr
    valid: Arr
    pitch: Arr
    roll: Arr
    gps: dict[str, Any]  # the GPS fixes of ``sser["s"]``


def _tie(ratio: float) -> bool:
    """A rounding that depends on the last bits (Swift: ``abs(frac - 0.5) > 1e-6`` or unsupported)."""
    return abs((ratio - math.floor(ratio)) - 0.5) <= 1e-6


def _gps_slice(sens: dict[str, Any], lo: float, hi: float) -> dict[str, Any]:
    """The GPS keys of ``imu.crop(sens, lo, hi)`` (a sorted stream: two searches instead of a mask)."""
    out: dict[str, Any] = {}
    if "gps_t" not in sens:
        return out
    a = int(np.searchsorted(sens["gps_t"], lo, side="left"))
    b = int(np.searchsorted(sens["gps_t"], hi, side="right"))
    for k in _GPS_KEYS:
        if k in sens:
            out[k] = sens[k][a : max(a, b)]
    return out


class AnchoredEgo:
    """The whole-run batch (fixed ``dt``) of a recording and the tails that make it the series of the samples so far."""

    @classmethod
    def create(
        cls,
        s: Any,
        motion: dict[str, Any],
        sensors: dict[str, Any] | None,
        t_first: float,
        cut_first: float,
        why: list[str] | None = None,
    ) -> AnchoredEgo | None:
        """The engine of ``s`` (a run state after ``setup`` at the first frame, time ``t_first``, sensor cutoff
        ``cut_first``), or None when the app's engine would be unsupported: no device gyro bias correction, the GPS /
        device heading, a walking frame other than the FOE or ARKit one, no device gravity, IMU streams on different
        axes, samples out of order, or a rounding tie of a window length. ``why`` receives the reason."""
        try:
            return cls(s, motion, sensors, t_first, cut_first)
        except _Unsupported as e:
            if why is not None:
                why.append(str(e))
            return None

    def __init__(
        self, s: Any, motion: dict[str, Any], sensors: dict[str, Any] | None, t_first: float, cut_first: float
    ) -> None:
        cfg = s.ego_cfg
        icfg = cfg.get("imu") or {}
        c = {**imu.default_imu_cfg(), **icfg}
        if sensors is None or s.sser is None or s.lens is None or motion is None:
            raise _Unsupported("no sensors, motion or lens")
        wf = str(cfg.get("walkingFrame", "camera"))
        kind = ("foe" if (cfg.get("foe") or {}).get("auto", False) else "gps") if wf == "auto" else wf
        if kind not in ("foe", "arkit") or (kind == "arkit" and s.ar_walk is None):
            raise _Unsupported("walking frame is not foe or arkit")
        if s.heading_source != "imu" or s.use_gps or s.sser.get("pitchSource") != "grav":
            raise _Unsupported("heading is not the device-free gyro heading, or no device gravity")
        if "gyro_bias_corrected" not in sensors or not bool(np.asarray(sensors["gyro_bias_corrected"])):
            raise _Unsupported("gyro bias not corrected by the device")
        if float(c["yawGravityTauS"]) != 1.0 or float(icfg.get("activityWindowS", 1.0)) <= 0.0:
            raise _Unsupported("imu config (yawGravityTauS / activityWindowS)")
        self.foe_on = kind == "foe"
        mt = np.asarray(motion["t"], dtype=float)
        if len(mt) < 2 or not np.all(np.diff(mt) > 0) or (self.foe_on and len(motion.get("foe", ())) != len(mt)):
            raise _Unsupported("motion samples out of order or no FOE track")
        self.mt, self.motion = mt, motion
        self.s_cfg, self.icfg, self.c = cfg, icfg, c
        # the whole run's IMU: one time axis for accelerometer, gyro and gravity, strictly increasing
        S = imu.crop(sensors, float(mt[0]) - 6.0, float(mt[-1]) + 6.0)
        if not all(k in S for k in ("accl", "gyro", "grav", "accl_t", "gyro_t", "grav_t")):
            raise _Unsupported("a device stream (accl, gyro, grav) is missing")
        st = np.asarray(S["accl_t"], dtype=float)
        if len(st) < 300 or not (np.array_equal(st, S["gyro_t"]) and np.array_equal(st, S["grav_t"])):
            raise _Unsupported("accl, gyro and grav are not on one time axis")
        if not np.all(np.diff(st) > 0):
            raise _Unsupported("IMU samples out of order")
        self.S, self.st = S, st
        self.sensors = sensors
        self.rate = float(icfg.get("cadenceRateHz", 60.0))
        if not self.rate > 0:
            raise _Unsupported("cadence rate")
        # the cadence step, fixed at the first update: the median step of the vertical lattice of the samples then
        k0 = int(np.searchsorted(mt, t_first, side="right"))
        e0 = int(np.searchsorted(st, min(cut_first, float(mt[max(k0 - 1, 0)]) + 6.0), side="right"))
        if k0 < 2 or e0 < 2:
            raise _Unsupported("too few samples at the first frame")
        vt0 = np.arange(st[0], st[e0 - 1], 1.0 / self.rate)
        if len(vt0) < 8:
            raise _Unsupported("too few samples at the first frame")
        self.dt = float(np.median(np.diff(vt0)))
        if not self.dt > 0:
            raise _Unsupported("cadence step")
        win_s = float(cfg["cadenceWindowSeconds"])
        # the window length and stride are roundings: a tie would make them depend on the run length (swift:
        # unsupported)
        if _tie(win_s / self.dt) or _tie(0.1 / self.dt):
            raise _Unsupported("rounding tie of the cadence window / stride")
        self.win = max(8, int(round(win_s / self.dt)))  # noqa: RUF046
        self.min_n = max(8, int(0.6 * self.win))
        self.stride = max(1, int(round(0.1 / self.dt)))  # noqa: RUF046
        self.hold_s = win_s
        stc = {**IMU_STATIONARY_DEFAULT, **(icfg.get("stationary") or {})}
        ratio = float(stc["medianSeconds"]) / 0.1
        if _tie(ratio):
            raise _Unsupported("rounding tie of the stationary median")
        self.stat_n = max(3, int(round(ratio)))  # noqa: RUF046
        # lattices of the whole run
        self.vtg = Grid(float(st[0]), 1.0 / self.rate)
        self.cadg = Grid(float(st[0]), self.dt)
        self.statg = Grid(float(mt[0]), 0.1)
        # the whole-run batch with the fixed step
        pan = flow_pan(motion, s.settings.hfov_deg, s.flow_lens)
        if pan is None:
            raise _Unsupported("no flow pan")
        self.flow, self.hfov = pan[1], float(s.settings.hfov_deg)
        fcfg = cfg.get("foe") or {}
        self.foe_win, self.foe_min = float(fcfg.get("windowS", 20.0)), int(fcfg.get("minObs", 30))
        self.foe_clamp, self.foe_hold = float(fcfg.get("clampDeg", 25.0)), float(fcfg.get("holdS", 10.0))
        self.foe_step, self.foe_rate = float(fcfg.get("stepS", 0.2)), float(fcfg.get("maxYawRateDegS", 6.0))
        self.foeg = Grid(float(mt[0]), self.foe_step)
        self.foe_bearing = _foe.foe_bearing(motion["foe"], s.lens) if self.foe_on else None
        tr: dict[str, Any] = {}
        htr: dict[str, Any] = {}
        b = self._batch(len(mt), math.inf, tr, htr)
        self.cad, self.stat, self.hcum = b.sser["cad"], b.sser["stat_imu"], b.hcum
        self.psi, self.valid, self.ok, self.est_t, self.est_v = b.psi, b.valid, b.ok, b.est_t, b.est_v
        self.vt, self.cad_raw = tr["vt"], tr["cad_raw"]
        self.stat_flags, self.stat_since = tr["stat_flags"], tr["stat_since"]
        self.cum_run, self.h0 = htr["cum"], htr["h0"]
        # the lattices must be the arange values (checked once; a build where they differ falls back)
        if not (
            np.array_equal(self.vtg.points(st[-1]), self.vt)
            and np.array_equal(self.statg.points(mt[-1] + 0.05), tr["stat_tu"])
        ):
            raise _Unsupported("a lattice differs from numpy's arange")
        # the running sums before every IMU sample (``smooth``'s ``cs``)
        zero1 = np.zeros((1, 1))
        an = np.linalg.norm(S["accl"], axis=1)[:, None]
        gn = np.linalg.norm(S["gyro"], axis=1)[:, None]
        self.cs_accl = np.vstack([np.zeros((1, 3)), np.cumsum(S["accl"], axis=0)])
        self.cs_an = np.vstack([zero1, np.cumsum(an, axis=0)])
        self.cs_an2 = np.vstack([zero1, np.cumsum(an * an, axis=0)])
        self.cs_gn = np.vstack([zero1, np.cumsum(gn, axis=0)])
        self.cs_gn2 = np.vstack([zero1, np.cumsum(gn * gn, axis=0)])
        # the zone before the end of the data whose rows are not final yet (see the module doc)
        self.half = max(0.5, float(icfg.get("activityWindowS", 1.0)) / 2.0)
        off = max(abs(float(icfg.get("timeOffsetS", 0.0))), abs(float(icfg.get("mobileTimeOffsetS", 0.0))))
        self.H = self.half + off + _FOE_AHEAD_S + _SLACK_S

    # ------------------------------------------------------------------------------------------------ per frame

    def rows(self, t: float, cutoff: float, win_s: float) -> Rows:
        """The series the stages read at the frame ``t`` (sensors up to ``cutoff``): the tail path, or the brute force
        where a tail cannot start yet."""
        tail = self._tail_rows(t, cutoff, win_s)
        return tail if tail is not None else self.prefix_rows(t, cutoff, win_s)

    def prefix_rows(self, t: float, cutoff: float, win_s: float) -> Rows:
        """The definition by brute force: the batch over the samples so far (cost: their length), cut to the last
        ``win_s``."""
        K = int(np.searchsorted(self.mt, t, side="right"))
        b = self._batch(K, min(cutoff, float(self.mt[K - 1]) + 6.0))
        k = int(np.searchsorted(self.mt[:K], t - win_s, side="left"))
        ser = b.sser
        return Rows(
            self.mt[k:K],
            ser["cad"][k:],
            b.hcum[k:],
            ser["stat_imu"][k:],
            self.flow[k:K],
            b.psi[k:],
            b.valid[k:],
            ser["pitch"][k:],
            ser["roll"][k:],
            {kk: v for kk, v in ser["s"].items() if kk in _GPS_KEYS},
        )

    def _batch(
        self, K: int, hi_t: float, trace: dict[str, Any] | None = None, htrace: dict[str, Any] | None = None
    ) -> _Batch:
        """The batch (``ego_series`` + ``walking_frame``) over the first ``K`` motion rows and the sensors up to
        ``hi_t``."""
        mt = self.mt[:K]
        sub = imu.crop(self.sensors, float(self.mt[0]) - 6.0, hi_t)
        ser = sensor_series(sub, mt, mt, self.s_cfg, self.hfov, self.dt, None, trace)
        if ser is None:
            raise _Unsupported("no usable IMU")
        hcum = imu.heading_series(ser["s"], mt, None, None, self.icfg, None, htrace)[0]
        if not self.foe_on:
            return _Batch(ser, hcum, None, np.zeros(K), np.zeros(K, dtype=bool), np.zeros(0), np.zeros(0))
        assert self.foe_bearing is not None
        bearing = self.foe_bearing[:K]
        ok = _foe.foe_gate(mt, bearing, hcum, ser["stat_imu"], self.foe_rate)
        te = np.arange(mt[0], mt[-1] + 1e-9, self.foe_step)
        et, ev = (
            np.asarray(x) for x in _foe.foe_estimates(mt, bearing, ok, te, self.foe_win, self.foe_min, self.foe_clamp)
        )
        if not len(et):
            return _Batch(ser, hcum, ok, np.zeros(K), np.zeros(K, dtype=bool), et, ev)
        psi, valid = _foe.foe_hold(mt, et, ev, self.foe_hold)
        return _Batch(ser, hcum, ok, psi, valid, et, ev)

    def walk_info(self, t: float, cutoff: float) -> dict[str, Any]:
        """The FOE run totals at the end of a run whose last frame is at ``t`` (sensors up to ``cutoff``): Swift
        ``EgoIncremental.walkInfo()`` (v26.7.1), the batch over the motion rows and sensors the run has seen.
        ``observations`` (gated rows), ``estimates``, and the median / IQR of the estimates rounded to 2 decimals;
        ``source`` "foe". Only the FOE walking frame has them (``foe_on``)."""
        K = int(np.searchsorted(self.mt, t, side="right"))
        b = self._batch(K, min(cutoff, float(self.mt[K - 1]) + 6.0))
        assert b.ok is not None  # ``foe_on``
        ev = np.asarray(b.est_v, dtype=float)
        info: dict[str, Any] = {
            "observations": int(b.ok.sum()),
            "estimates": len(ev),
            "medianDeg": 0.0,
            "iqrDeg": 0.0,
            "source": "foe",
        }
        if len(ev):
            q = np.percentile(ev, [25, 50, 75])
            info["medianDeg"], info["iqrDeg"] = round(float(q[1]), 2), round(float(q[2] - q[0]), 2)
        return info

    def apply(self, s: Any, t: float, cutoff: float, win_s: float, gps_cutoff: float | None = None) -> None:
        """Set the run state's series (``EgoIncremental.apply``): the arrays the stages read, the last ``win_s``
        seconds. ``gps_cutoff`` (v26.7.1): the GPS fixes newer than it are left out (the phone's GPS lags its IMU)."""
        r = self.rows(t, cutoff, win_s)
        if gps_cutoff is not None and "gps_t" in r.gps:
            keep = np.asarray(r.gps["gps_t"], dtype=float) <= gps_cutoff
            if not bool(keep.all()):
                r = replace(r, gps={k: v[keep] for k, v in r.gps.items()})
        s.mser = (r.mt, r.cad, r.hcum, r.stat)
        s.mt_s, s.cad_s, s.stat_s = r.mt, r.cad, r.stat
        s.flow_hcum = r.flow
        s.walk_psi, s.walk_valid = r.psi, r.valid
        s.sser = {**s.sser, "mt": r.mt, "pitch": r.pitch, "roll": r.roll, "s": r.gps}

    def _tail_rows(self, t: float, cutoff: float, win_s: float) -> Rows | None:
        mt, st = self.mt, self.st
        K = int(np.searchsorted(mt, t, side="right"))
        if K < 2:
            return None
        mt_last = float(mt[K - 1])
        hi_t = min(cutoff, mt_last + 6.0)
        e = int(np.searchsorted(st, hi_t, side="right"))
        if e < 2:
            return None
        t_end = float(st[e - 1])
        t_s = min(t_end, mt_last) - self.H  # rows from here on are recomputed
        k0 = int(np.searchsorted(mt[:K], t_s, side="left"))
        if K - k0 < 2:
            return None
        # cadence: the windows whose end is at or after t_s - 0.5, on the whole run's window lattice
        cadg, vtg = self.cadg, self.vtg
        jt = cadg.index_at(t_s - 0.5)
        j_w = jt + (self.min_n - 1 - jt) % self.stride
        ic0 = j_w - self.win + 1
        iv0 = vtg.index_at(cadg.at(ic0)) - 2 if ic0 >= 1 else 0
        if ic0 < 1 or iv0 < 1:
            return None
        t_j = cadg.at(j_w)  # the first window's end: the held series starts at the first vertical row it reaches
        rh = vtg.index_at(t_j - 1e-9)
        while vtg.at(rh) + 1e-9 < t_j:
            rh += 1
        while rh > 0 and vtg.at(rh - 1) + 1e-9 >= t_j:
            rh -= 1
        lb = max(0, rh - math.ceil(self.hold_s * self.rate) - 2)
        seg = np.flatnonzero(~np.isnan(self.cad_raw[lb:rh]))
        hold = (float(self.cad_raw[lb + seg[-1]]), float(self.vt[lb + seg[-1]])) if len(seg) else (math.nan, -math.inf)
        # the IMU tail: from before the first vertical row it needs (the smoothing windows reach 0.5 s each way)
        a = int(np.searchsorted(st, vtg.at(iv0) - self.half - 0.5, side="right")) - 1
        if a < 1 or e - a < 200:
            return None
        skip = int(np.searchsorted(st[a:e], float(st[a]) + self.half + 0.01, side="left"))  # rows with a whole window
        if skip < 1 or a + skip >= e:
            return None
        seed = imu.IMUSeed(
            self.cs_accl[a],
            self.cs_an[a],
            self.cs_an2[a],
            self.cs_gn[a],
            self.cs_gn2[a],
            float(self.cum_run[a + skip - 1]),
            skip,
            self.h0,
        )
        # the stationary machine: from the 10 Hz point at about t_s, with the median's context before it
        jb = self.statg.index_at(t_s - 0.3)
        ctx = self.stat_n - 1
        if jb - ctx < 1:
            return None
        tail = Tail(
            seed,
            Grid(vtg.start, vtg.step, iv0),
            Grid(cadg.start, cadg.step, ic0),
            rh - iv0,
            hold,
            Grid(self.statg.start, self.statg.step, jb - ctx),
            ctx,
            (
                bool(self.stat_flags[jb - 1]),
                None if math.isnan(self.stat_since[jb - 1]) else float(self.stat_since[jb - 1]),
            ),
        )
        S = self.S
        sub = {
            "accl_t": st[a:e],
            "accl": S["accl"][a:e],
            "gyro_t": st[a:e],
            "gyro": S["gyro"][a:e],
            "gyro_bias_corrected": S["gyro_bias_corrected"],
        }
        m_tail = mt[k0:K]
        ser = sensor_series(sub, m_tail, m_tail, self.s_cfg, 0.0, self.dt, tail)
        if ser is None:
            return None
        h_tail = imu.heading_series(sub, m_tail, None, None, self.icfg, seed)[0]
        cad_t, stat_t = ser["cad"], ser["stat_imu"]
        psi_t, valid_t = self._foe_tail(t_s, k0, K, h_tail, stat_t)
        # splice: the whole batch's final rows, then the tail; the last ``win_s`` seconds
        k30 = int(np.searchsorted(mt[:K], t - win_s, side="left"))
        n_head = max(k0 - k30, 0)
        skip_t = max(k30 - k0, 0)

        def join(head: Arr, tl: Arr) -> Arr:
            return np.concatenate([head[k30:k0], tl[skip_t:]]) if n_head else tl[skip_t:]

        mt30 = mt[k30:K]
        pitch, roll = self._pitch_roll(mt30, e)
        return Rows(
            mt30,
            join(self.cad, cad_t),
            join(self.hcum, h_tail),
            join(self.stat, stat_t),
            self.flow[k30:K],
            join(self.psi, psi_t) if self.foe_on else np.zeros(K - k30),
            join(self.valid, valid_t) if self.foe_on else np.zeros(K - k30, dtype=bool),
            pitch,
            roll,
            _gps_slice(self.S, float(mt[0]) - 6.0, hi_t),
        )

    def _foe_tail(self, t_s: float, k0: int, K: int, h_tail: Arr, stat_tail: Arr) -> tuple[Arr, Arr]:
        """psi and valid of the motion rows ``k0:K``: the final estimates of the whole batch, then the estimates from
        ``t_s`` on."""
        if not self.foe_on:
            return np.zeros(K - k0), np.zeros(K - k0, dtype=bool)
        mt = self.mt
        assert self.foe_bearing is not None and self.ok is not None
        kg = int(np.searchsorted(mt[:K], t_s - 2.0, side="left"))  # the gate reads +-0.5 s of heading
        kg = min(kg, k0)
        hd = np.concatenate([self.hcum[kg:k0], h_tail])
        sd = np.concatenate([self.stat[kg:k0], stat_tail])
        ok_tail = _foe.foe_gate(mt[kg:K], self.foe_bearing[kg:K], hd, sd, self.foe_rate)[k0 - kg :]
        ie0 = self.foeg.index_at(t_s)
        t_e0 = self.foeg.at(ie0)
        ke = int(np.searchsorted(mt[:K], t_e0 - self.foe_win - 1.0, side="left"))
        ke = min(ke, k0)
        ok = np.concatenate([self.ok[ke:k0], ok_tail])
        te = Grid(self.foeg.start, self.foeg.step, ie0).points(float(mt[K - 1]) + 1e-9)
        bear = self.foe_bearing[ke:K]
        nt, nv = _foe.foe_estimates(mt[ke:K], bear, ok, te, self.foe_win, self.foe_min, self.foe_clamp)
        a = int(np.searchsorted(self.est_t, t_s - self.foe_hold - 1.0, side="left"))
        b = int(np.searchsorted(self.est_t, t_e0, side="left"))
        et = np.concatenate([self.est_t[a:b], np.asarray(nt)])
        ev = np.concatenate([self.est_v[a:b], np.asarray(nv)])
        if not len(et):
            return np.zeros(K - k0), np.zeros(K - k0, dtype=bool)
        return _foe.foe_hold(mt[k0:K], et, ev, self.foe_hold)

    def _pitch_roll(self, mt30: Arr, e: int) -> tuple[Arr, Arr]:
        """``np.interp(mt + off, grav t, angle)`` of the device gravity over the output rows (the brackets lie in a
        short slice)."""
        off = float(self.icfg.get("mobileTimeOffsetS", 0.0))
        x = mt30 + off
        g0 = max(int(np.searchsorted(self.st, float(x[0]), side="right")) - 3, 0)
        g = {"grav": self.S["grav"][g0:e], "grav_t": self.st[g0:e]}
        res = imu.gravity_angles_device(g, self.icfg)
        assert res is not None
        pt, pitch, roll = res
        return np.interp(x, pt, pitch), np.interp(x, pt, roll)


@dataclass
class _Batch:
    """The series of the batch over a prefix of the run: ``sensor_series``' dict, the heading, the FOE gate and
    walking yaw."""

    sser: dict[str, Any]
    hcum: Arr
    ok: Arr | None
    psi: Arr
    valid: Arr
    est_t: Arr
    est_v: Arr


class _Unsupported(Exception):
    """The app's engine would not follow this run exactly (the message says why): the 30 s rebuild stays."""
