"""v26.7.0 P1: the run-anchored ego series of the live path (``engine.egosignals.anchored``; the app's ``EgoIncremental``).

The definition: at every frame the series equal the whole-run batch (``ego_series`` + ``walking_frame`` of ``stages``) over the
samples so far, with the cadence step fixed at the first update, cut to the last 30 s. The fast path (a whole batch once, a bounded
seeded tail per frame) must equal that BITWISE. Checked at every frame of the golden clips (through ``CausalRunner``), on a run
tiled to 776 s (as Swift ``IncrementalEgoTests``), and on the real walk 0066 when its recording is mounted."""

from __future__ import annotations

import copy
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from engine.egosignals.anchored import AnchoredEgo, Rows
from engine.egosignals.grid import Grid
from engine.pipeline.live import CausalRunner, crop_motion, crop_sensors
from engine.pipeline.stages import ego_series, walking_frame

RND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RND / "tools"))

import parity_golden as pg  # noqa: E402

CORPUS = RND.parent / "common" / "fixtures" / "parity"
DEVICE = RND.parent / "common" / "config" / "device" / "hkm-v26.6.11.json"
# the 0014 cases first (the tests that take CASES[0..2] need a no-ARKit, GPS-free clip), then the v26.7.0 ARKit / portrait cases
CASES = sorted(p.name for p in CORPUS.glob("t*__lidar")) + sorted(p.name for p in CORPUS.glob("i*__lidar"))
WIN = 30.0
FIELDS = ("mt", "cad", "hcum", "stat", "flow", "psi", "valid", "pitch", "roll")


# ------------------------------------------------------------------------------------------------ the definition


def reference_rows(s: Any, motion: dict[str, Any], sensors: dict[str, Any], t: float, cutoff: float, dt: float) -> Rows:
    """The whole-run batch over the samples so far, as the stage functions compute it, cut to the last 30 s."""
    b = copy.copy(s)
    b.motion = crop_motion(motion, -math.inf, t)
    b.sensors = crop_sensors(sensors, -math.inf, cutoff)
    ego_series(b, gps_step=False, cad_dt=dt)
    walking_frame(b)
    mt, cad, hcum, stat = b.mser
    k = int(np.searchsorted(mt, t - WIN, side="left"))
    n = len(mt)
    psi = np.zeros(n) if b.walk_psi is None else b.walk_psi
    valid = np.zeros(n, dtype=bool) if b.walk_valid is None else b.walk_valid
    gps = {k2: v for k2, v in b.sser["s"].items() if k2.startswith("gps")}
    return Rows(
        mt[k:], cad[k:], hcum[k:], stat[k:], b.flow_hcum[k:], psi[k:], valid[k:], b.sser["pitch"][k:], b.sser["roll"][k:], gps
    )


def same(a: Any, b: Any) -> bool:
    """Equal to the last bit (NaN where NaN, the sign of zero, the dtype kind)."""
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape or a.dtype.kind != b.dtype.kind:
        return False
    if a.dtype.kind != "f":
        return bool(np.array_equal(a, b))
    na, nb = np.isnan(a), np.isnan(b)
    return bool(
        np.array_equal(na, nb)
        and np.array_equal(a[~na].view(np.int64), b[~nb].view(np.int64))
    )


def diffs(got: Rows, want: Rows) -> list[str]:
    bad = [f for f in FIELDS if not same(getattr(got, f), getattr(want, f))]
    bad += [f"gps.{k}" for k in want.gps if k not in got.gps or not same(got.gps[k], want.gps[k])]
    return bad


# ------------------------------------------------------------------------------------------------ inputs


def _case(name: str) -> dict[str, Any]:
    case = CORPUS / name
    man = json.loads((case / "manifest.json").read_text())
    c = pg.read_inputs(case, man["inputs"])
    return pg.pipeline_args(c, pg.load_device_config(DEVICE), man["mode"])


_STATES: dict[str, tuple[CausalRunner, dict[str, Any]]] = {}


def _run(name: str, patch: Any = None) -> CausalRunner:
    args = _case(name)
    if patch is not None:
        patch(args)
    r = CausalRunner()
    r.run(**args)
    return r


def _state(name: str) -> tuple[CausalRunner, dict[str, Any]]:
    if name not in _STATES:
        args = _case(name)
        r = CausalRunner()
        r.run(**args)
        _STATES[name] = (r, args)
    return _STATES[name]


def _checked_run(name: str, patch: Any = None) -> tuple[CausalRunner, int, int]:
    """Run a case through ``CausalRunner`` with every ``apply`` compared to the definition. Returns (runner, frames, tail frames)."""
    args = _case(name)
    if patch is not None:
        patch(args)
    count = {"frames": 0, "tail": 0}
    bad: list[str] = []
    orig_apply, orig_tail = AnchoredEgo.apply, AnchoredEgo._tail_rows

    def tail(self: AnchoredEgo, t: float, cutoff: float, win_s: float) -> Rows | None:
        r = orig_tail(self, t, cutoff, win_s)
        count["tail"] += r is not None
        return r

    def apply(self: AnchoredEgo, s: Any, t: float, cutoff: float, win_s: float) -> None:
        orig_apply(self, s, t, cutoff, win_s)
        count["frames"] += 1
        want = reference_rows(s, self.motion, self.sensors, t, cutoff, self.dt)
        got = Rows(
            s.mser[0], s.mser[1], s.mser[2], s.mser[3], s.flow_hcum, s.walk_psi, s.walk_valid,
            s.sser["pitch"], s.sser["roll"], s.sser["s"],
        )  # fmt: skip
        d = diffs(got, want)
        if d:
            bad.append(f"t={t:.3f} {d}")

    mp = pytest.MonkeyPatch()
    mp.setattr(AnchoredEgo, "apply", apply)
    mp.setattr(AnchoredEgo, "_tail_rows", tail)
    try:
        r = CausalRunner()
        r.run(**args)
    finally:
        mp.undo()
    assert not bad, bad[:5]
    return r, count["frames"], count["tail"]


# ------------------------------------------------------------------------------------------------ tests


def test_grid_is_the_arange_lattice() -> None:
    rng = np.random.default_rng(1)
    for _ in range(20):
        start, step = float(rng.uniform(-9, 400)), float(rng.choice([0.1, 1 / 60, 1 / 59.97, 0.2, 0.0166666667]))
        stop = start + float(rng.uniform(1, 800))
        first = int(rng.integers(0, 50))
        ref = np.arange(start, stop, step)
        g = Grid(start, step, first)
        assert same(g.points(stop), ref[first:]) and g.count(stop) == len(ref)
        k = int(rng.integers(0, len(ref)))
        assert g.at(k) == ref[k]
        j = g.index_at(float(ref[k]) - 1e-12)
        assert j <= k and ref[j] >= float(ref[k]) - 1e-12 and (j == 0 or ref[j - 1] < float(ref[k]) - 1e-12)


@pytest.mark.parametrize("name", CASES)
def test_fast_path_equals_the_batch_at_every_frame_of_a_golden_clip(name: str) -> None:
    r, frames, tail = _checked_run(name)
    assert r.ego_engine is not None and frames == len(r.refresh_ms)
    assert tail >= 10, (frames, tail)  # the clips are 12 s: the tail path runs from about 8 s on


def test_arkit_walking_frame_is_followed_too() -> None:
    def patch(args: dict[str, Any]) -> None:
        args["config"]["ego"]["walkingFrame"] = "arkit"

    r, frames, tail = _checked_run(CASES[0], patch)
    assert r.ego_engine is not None and not r.ego_engine.foe_on and tail >= 10


QUIET = ((40, 52), (120, 123), (200, 230), (300, 302), (420, 431), (520, 560), (660, 664))  # seconds the tiled phone stands still


def _tile(
    motion: dict[str, Any], sens: dict[str, Any], n: int, period: float, quiet: tuple[tuple[float, float], ...] = ()
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The clip repeated ``n`` times, ``period`` s apart (the IMU and GPS samples of one period each); the IMU is quiet (a phone
    standing still: constant accelerometer, near zero gyro) in the ``quiet`` spans, which exercises the stationary machine, the
    cadence hold and the FOE gate."""
    m = {"t": np.concatenate([motion["t"] + k * period for k in range(n)])}
    for key in ("dx", "dy", "resid", "foe"):
        m[key] = np.concatenate([motion[key]] * n)
    out: dict[str, Any] = {"gyro_bias_corrected": sens["gyro_bias_corrected"], "source": sens.get("source", "iphone")}
    lo = float(sens["accl_t"][0])
    for t_key, keys in (("accl_t", ("accl",)), ("gyro_t", ("gyro",)), ("grav_t", ("grav",)), ("gps_t", ("gps", "gps_fix", "gps_dop", "gps_utc"))):
        sel = (sens[t_key] >= lo) & (sens[t_key] < lo + period)
        out[t_key] = np.concatenate([sens[t_key][sel] + k * period for k in range(n)])
        for k2 in keys:
            out[k2] = np.concatenate([sens[k2][sel]] * n)
    rng = np.random.default_rng(7)
    t0 = float(out["accl_t"][0])
    for lo, hi in quiet:
        sel = (out["accl_t"] >= t0 + lo) & (out["accl_t"] < t0 + hi)
        out["accl"][sel] = out["accl"][sel].mean(axis=0) + rng.normal(0, 1e-3, (int(sel.sum()), 3))
        out["gyro"][sel] = rng.normal(0, 1e-4, (int(sel.sum()), 3))
    return m, out


def test_fast_path_equals_the_batch_on_a_run_tiled_to_776_s() -> None:
    r, args = _state(CASES[0])
    s = r.state
    period, n = 13.0, 60
    motion, sens = _tile(args["motion"], args["sensors"], n, period, QUIET)
    times = np.arange(3.0, 2.5 + period * n - 6.0, 0.5)
    eng = AnchoredEgo.create(s, motion, sens, float(times[0]), float(times[0]) + 0.1)
    assert eng is not None
    bad, tails, ms = [], 0, []
    for i, t in enumerate(times):
        t0 = time.perf_counter()
        got = eng.rows(float(t), float(t) + 0.1, WIN)
        ms.append((time.perf_counter() - t0) * 1000.0)
        if i < 30 or i % 20 == 0 or i >= len(times) - 3:
            want = reference_rows(s, motion, sens, float(t), float(t) + 0.1, eng.dt)
            d = diffs(got, want)
            if d:
                bad.append(f"t={t:.1f} {d}")
    assert not bad, bad[:5]
    assert len(times) > 1500 and times[-1] > 770.0
    assert 0.02 < eng.stat.mean() < 0.5 and np.isnan(eng.cad_raw).any() and 0.5 < eng.valid.mean() < 1.0  # the machines changed state
    # a frame costs the same at the start and at the end of the run (the tail is bounded)
    a, b = float(np.median(ms[60:120])), float(np.median(ms[-60:]))
    assert b < 2.0 * a + 5.0, (a, b)


def test_anchored_off_keeps_the_30_s_rebuild() -> None:
    """``anchored = False`` (P7's runner switch) is the stitched 30 s rebuild; with the engine the first frame is refreshed too."""
    r_on, _ = _state(CASES[1])
    args = _case(CASES[1])
    off = CausalRunner()
    off.anchored = False  # type: ignore[attr-defined]
    off.run(**args)
    assert off.ego_engine is None and r_on.ego_engine is not None
    assert len(off.refresh_ms) == len(r_on.refresh_ms) - 1  # the first frame is refreshed too (the 30 s arrays)


# fallback: the app's engine would be unsupported -> the 30 s rebuild stays


def _engine_state() -> tuple[Any, dict[str, Any], dict[str, Any]]:
    r, args = _state(CASES[0])
    return r.state, args["motion"], args["sensors"]


def _create(s: Any, motion: dict[str, Any], sens: dict[str, Any]) -> AnchoredEgo | None:
    return AnchoredEgo.create(s, motion, sens, 6.0, 6.1)


def test_create_supports_the_golden_run_and_refuses_what_the_app_refuses() -> None:
    s, motion, sens = _engine_state()
    assert _create(s, motion, sens) is not None
    # gyro bias not corrected by the device
    assert _create(s, motion, {**sens, "gyro_bias_corrected": np.array(False)}) is None
    s2 = copy.copy(s)
    s2.heading_source = "device"  # the device heading
    assert _create(s2, motion, sens) is None
    s2 = copy.copy(s)
    s2.use_gps = True  # the GPS course
    assert _create(s2, motion, sens) is None
    for wf in ("camera", "gps"):  # the walking frames the app has no incremental series for
        s2 = copy.copy(s)
        s2.ego_cfg = {**s.ego_cfg, "walkingFrame": wf}
        assert _create(s2, motion, sens) is None
    s2 = copy.copy(s)
    s2.sser = {**s.sser, "pitchSource": "accl"}  # no device gravity
    assert _create(s2, motion, sens) is None
    s2 = copy.copy(s)
    s2.ego_cfg = {**s.ego_cfg, "imu": {**s.ego_cfg["imu"], "yawGravityTauS": 0.5}}
    assert _create(s2, motion, sens) is None
    # samples out of order (a motion sample back in time; an IMU sample back in time)
    m2 = {**motion, "t": motion["t"].copy()}
    m2["t"][100] = m2["t"][99] - 0.001
    assert _create(s, m2, sens) is None
    t2 = sens["accl_t"].copy()
    t2[500] = t2[499]
    assert _create(s, motion, {**sens, "accl_t": t2, "gyro_t": t2, "grav_t": t2}) is None
    # the IMU streams on different time axes
    assert _create(s, motion, {**sens, "grav_t": sens["grav_t"] + 0.001}) is None
    # a tie in the rounding of the cadence window (4.00833 s over the 1/60 s step = 240.5 samples)
    s2 = copy.copy(s)
    s2.ego_cfg = {**s.ego_cfg, "cadenceWindowSeconds": 4.0 + 0.5 / 60.0}
    assert _create(s2, motion, sens) is None
    # no FOE track on a FOE run
    assert _create(s, {k: v for k, v in motion.items() if k != "foe"}, sens) is None


def test_runner_keeps_the_30_s_rebuild_for_an_unsupported_run() -> None:
    def patch(args: dict[str, Any]) -> None:
        args["sensors"] = {**args["sensors"], "gyro_bias_corrected": np.array(False)}

    r = _run(CASES[0], patch)
    assert r.ego_engine is None and len(r.refresh_ms) > 10  # the stitched rebuild ran


def test_first_update_fixes_the_cadence_step() -> None:
    """``dt`` is the median step of the vertical lattice at the first frame, and every later frame uses that value."""
    r, args = _state(CASES[2])
    eng = r.ego_engine
    assert eng is not None
    sens = args["sensors"]
    k0 = int(np.searchsorted(args["motion"]["t"], args["times"][r.first_frame], side="right"))
    hi = min(float(args["times"][r.first_frame]) + 0.1, float(args["motion"]["t"][k0 - 1]) + 6.0)
    st = sens["accl_t"]
    e = int(np.searchsorted(st, hi, side="right"))
    assert eng.dt == float(np.median(np.diff(np.arange(st[0], st[e - 1], 1 / 60.0))))


def test_real_walk_0066_every_25th_frame(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real walk (telemetry, frame times and sensor cutoffs of the recording; a stand-in motion track): every 25th frame equals
    the batch bit for bit and a frame costs the same in the first and the last minute (``tests/anchored_walk_check.py``)."""
    from lab.store import recordings

    rec_id = "Chest-left-iphone-0066"
    if not (recordings.MEDIA_DIR / rec_id).is_dir():
        pytest.skip("the walk 0066 is not mounted under /media")
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    from tests import anchored_walk_check as awc

    res = awc.check(rec_id, 25)
    assert res["mismatches"] == [] and res["checked"] > 50
    assert res["refreshMsP50LastMinute"] < 2.0 * res["refreshMsP50FirstMinute"] + 5.0
    assert res["refreshMsP50LastMinute"] < res["rebuild30sMsP50"]
