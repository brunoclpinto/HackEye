"""Validation gates (a)-(e) of v26.5.0 W1 on an iPhone recording (telemetry + optional LiDAR).

    python tools/iphone_check.py [<recording dir or name>]      (default /media/Chest-left-iphone-0014 in the Lab container)
    python tools/iphone_check.py --heading-ab [<recording>]     (v26.5.1: device vs gyro vs gyro+GPS against the GPS course; psi_w)

Gates:
  (a) gravity unit from the mapped accel vs the mapped CoreMotion ``grav``: median angle < 3 deg;
  (b) gyro yaw (``imu.heading_series``) vs the unwrapped CoreMotion ``headingDeg``: over every 60 s window the change
      differs by a median abs error < 5 deg;
  (c) accelerometer cadence in 1.4-2.4 Hz on > 60% of the moving time;
  (d) chest-mount pitch within +-25 deg of level on >= 80% of the walk;
  (e) LiDAR image-centre median depth in 0.3-20 m and ``videoT`` lands on frame times (max residual < 1/60 s).
Exit status 0 when every gate that could be evaluated passes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from engine.egosignals import imu, iphone, lidar, series  # noqa: E402

DEFAULT = "/media/Chest-left-iphone-0014"


def _ego_cfg() -> dict[str, Any]:
    for p in (ROOT.parent / "common" / "config" / "collision.json", Path("/common/config/collision.json")):
        if p.exists():
            return dict(json.loads(p.read_text())["ego"])
    return {
        "cadenceWindowSeconds": 4.0,
        "cadenceBandHz": [0.8, 3.5],
        "cadenceMinPeakRatio": 3.0,
        "gravityTauS": 0.5,
        "imu": {},
    }


def _angle_deg(a: Any, b: Any) -> Any:
    a = a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    b = b / np.maximum(np.linalg.norm(b, axis=1, keepdims=True), 1e-12)
    return np.degrees(np.arccos(np.clip((a * b).sum(axis=1), -1, 1)))


def files_of(arg: str) -> tuple[Path, Path | None]:
    p = Path(arg)
    if p.is_file():
        p = p.parent
    name = p.name
    tel = p / f"{name}.telemetry.jsonl"
    lid = p / f"{name}.lidar.bin"
    return tel, (lid if lid.exists() else None)


def run(arg: str = DEFAULT) -> list[dict[str, Any]]:
    tel_path, lid_path = files_of(arg)
    s = iphone.extract(str(tel_path))
    assert s is not None, "no IMU in the telemetry"
    hd = iphone.read_telemetry(str(tel_path))["header"]
    ego = _ego_cfg()
    icfg = ego.get("imu") or {}
    rows: list[dict[str, Any]] = []

    def add(gate: str, what: str, value: Any, limit: str, ok: bool | None) -> None:
        rows.append({"gate": gate, "what": what, "value": value, "limit": limit, "ok": ok})

    # (a)
    gu = imu.gravity_unit(s, float(ego.get("gravityTauS", 0.5)))
    ang = _angle_deg(gu, s["grav"])
    add("a", "median angle accel-gravity vs grav (deg)", round(float(np.median(ang)), 3), "< 3", bool(np.median(ang) < 3))
    add("a", "p95 angle (deg)", round(float(np.percentile(ang, 95)), 2), "info", None)

    # sensors on the frame time base, as the Lab pass does
    mt = s["frame_t"]
    sser = series.sensor_series(s, None, mt, ego, 70.0)
    assert sser is not None
    stat = sser["stat_imu"]
    # (b) heading_series skips bias removal for a device-bias-corrected gyro (source "device")
    h, info = imu.heading_series(s, s["heading_t"], mt, stat, icfg)
    hc = np.degrees(np.unwrap(np.radians(s["heading"])))
    errs = []
    for t0 in np.arange(s["heading_t"][0], s["heading_t"][-1] - 60.0, 30.0):
        a, b = np.searchsorted(s["heading_t"], [t0, t0 + 60.0])
        if b >= len(h):
            break
        errs.append(abs((h[b] - h[a]) - (hc[b] - hc[a])))
    med = float(np.median(errs))
    add("b", "median |dyaw60 gyro - dheading60 CoreMotion| (deg)", round(med, 2), "< 5", bool(med < 5.0))
    add("b", "windows / p90 error (deg)", f"{len(errs)} / {np.percentile(errs, 90):.1f}", "info", None)
    add("b", "whole-walk turn gyro vs CoreMotion (deg); bias source", f"{h[-1] - h[0]:.1f} vs {hc[-1] - hc[0]:.1f}; {info['biasSource']}", "info", None)
    # (b2) information: gyro heading change vs the GPS course (hAcc <= 10 m, speed >= 0.8 m/s)
    tel = iphone.read_telemetry(str(tel_path))["gps"]
    t_v = float((hd.get("video") or {}).get("firstFrameHostT", 0.0))
    gk = (tel["hAcc"] >= 0) & (tel["hAcc"] <= 10.0) & (tel["speed"] >= 0.8) & (tel["course"] >= 0)
    gtv, gc = tel["t"][gk] - t_v, np.degrees(np.unwrap(np.radians(tel["course"][gk])))
    e2 = []
    for i in range(len(gtv)):
        j = np.flatnonzero(np.abs(gtv - (gtv[i] + 60.0)) < 5.0)
        if len(j):
            j0 = int(j[np.argmin(np.abs(gtv[j] - (gtv[i] + 60.0)))])
            hh = np.interp([gtv[i], gtv[j0]], s["heading_t"], h)
            e2.append(abs((hh[1] - hh[0]) - (gc[j0] - gc[i])))
    add(
        "b2",
        "gyro dheading60 vs GPS course (deg): median / p90, n pairs",
        f"{np.median(e2):.1f} / {np.percentile(e2, 90):.1f}, {len(e2)}" if e2 else f"no pairs ({int(gk.sum())} usable fixes)",
        "info",
        None,
    )
    # (c)
    cad = sser["cad"]
    moving = ~stat
    ok_c = np.isfinite(cad) & (cad >= 1.4) & (cad <= 2.4)
    frac = float(ok_c[moving].mean()) if moving.any() else float("nan")
    add("c", "share of moving time with cadence in 1.4-2.4 Hz", round(frac, 3), "> 0.60", bool(frac > 0.6))
    add("c", "moving share of the clip / cadence median (Hz)", f"{moving.mean():.2f} / {np.nanmedian(cad[moving]):.2f}", "info", None)
    # (d)
    pit = sser["pitch"]
    share = float((np.abs(pit) <= 25.0).mean())
    add("d", "share of the walk with |pitch| <= 25 deg", round(share, 3), ">= 0.80", bool(share >= 0.8))
    add("d", "pitch median / p5 / p95 (deg); roll median", f"{np.median(pit):.1f} / {np.percentile(pit, 5):.1f} / {np.percentile(pit, 95):.1f}; {np.median(sser['roll']):.1f}", "info", None)
    # (e)
    if lid_path is None:
        add("e", "LiDAR", "no .lidar.bin", "optional", None)
    else:
        t0 = float((hd.get("video") or {}).get("firstFrameHostT", 0.0))
        r = lidar.open(lid_path, t0)
        n = len(r)
        meds = []
        for k in range(0, n, max(1, n // 400)):
            d = r.read(k)[0]
            hh, ww = d.shape
            c = d[hh // 2 - hh // 8 : hh // 2 + hh // 8 + 1, ww // 2 - ww // 8 : ww // 2 + ww // 8 + 1]
            if np.isfinite(c).any():
                meds.append(float(np.nanmedian(c)))
        m = float(np.median(meds)) if meds else float("nan")
        add("e", "LiDAR frames / median centre depth (m)", f"{n} / {m:.2f}", "0.3-20", bool(0.3 <= m <= 20.0))
        add("e", "centre depth p5 / p95 over the walk (m)", f"{np.percentile(meds, 5):.2f} / {np.percentile(meds, 95):.2f}", "info", None)
        vt = r.video_t
        ft = np.sort(mt)
        j = np.clip(np.searchsorted(ft, vt), 1, len(ft) - 1)
        res = np.minimum(np.abs(ft[j] - vt), np.abs(ft[j - 1] - vt))
        add("e", "videoT vs nearest frame time: max / median residual (ms)", f"{res.max()*1e3:.2f} / {np.median(res)*1e3:.2f}", "< 16.7 max", bool(res.max() < 1 / 60))
        hit = [r.at_video_t(float(t)) is not None for t in ft[:: max(1, len(ft) // 500)]]
        add("e", "frames with a LiDAR record within 70 ms", round(float(np.mean(hit)), 3), "info", None)
    return rows


def heading_ab(arg: str = DEFAULT, window_s: float = 60.0, h_acc_m: float = 10.0, min_speed: float = 0.8) -> list[dict[str, Any]]:
    """v26.5.1 heading A/B: each heading source's change over ``window_s`` windows against the GPS course's change (fixes
    with hAcc <= ``h_acc_m`` and speed >= ``min_speed``; GPS course unwrapped). Sources: ``device`` (CoreMotion
    attitude), ``imu`` (gyro, no GPS), ``imu+gps`` (gyro + the slow GPS course correction), ``headingDeg`` (CoreMotion's
    own heading, information). Rows: {source, n, median, p90, mean (signed), total turn} in degrees."""
    tel_path, _ = files_of(arg)
    s = iphone.extract(str(tel_path))
    assert s is not None, "no IMU in the telemetry"
    tel = iphone.read_telemetry(str(tel_path))
    ego = _ego_cfg()
    mt = s["frame_t"]
    sser = series.sensor_series(s, None, mt, ego, 70.0)
    assert sser is not None
    series.sensor_heading(sser, sser["stat_imu"], ego)
    t_v = float((tel["header"].get("video") or {}).get("firstFrameHostT", 0.0))
    g = tel["gps"]
    gk = (g["hAcc"] >= 0) & (g["hAcc"] <= h_acc_m) & (g["speed"] >= min_speed) & (g["course"] >= 0)
    gtv, gc = g["t"][gk] - t_v, np.degrees(np.unwrap(np.radians(g["course"][gk])))
    hd = np.degrees(np.unwrap(np.radians(np.where(s["heading"] >= 0, s["heading"], np.nan))))
    srcs: dict[str, Any] = {"imu": sser["heading_imu"], "imu+gps": sser["heading_gps"]}
    if "heading_dev" in sser:
        srcs["device"] = sser["heading_dev"]
    srcs["headingDeg"] = np.interp(mt, s["heading_t"], hd)
    rows = []
    for name in ("device", "imu", "imu+gps", "headingDeg"):
        if name not in srcs:
            continue
        h = srcs[name]
        errs, signed = [], []
        for i in range(len(gtv)):
            j = np.flatnonzero(np.abs(gtv - (gtv[i] + window_s)) < 5.0)
            if not len(j):
                continue
            j0 = int(j[np.argmin(np.abs(gtv[j] - (gtv[i] + window_s)))])
            hh = np.interp([gtv[i], gtv[j0]], mt, h)
            d = float(imu.wrap_deg((hh[1] - hh[0]) - (gc[j0] - gc[i])))
            errs.append(abs(d))
            signed.append(d)
        rows.append(
            {
                "source": name,
                "n": len(errs),
                "median": round(float(np.median(errs)), 1) if errs else None,
                "p90": round(float(np.percentile(errs, 90)), 1) if errs else None,
                "mean": round(float(np.mean(signed)), 1) if signed else None,
                "turn": round(float(h[-1] - h[0]), 1),
            }
        )
    return rows


def walk_yaw_report(arg: str = DEFAULT) -> dict[str, Any]:
    """v26.5.1: psi_w on the recording (median / IQR / min / max over the walk) with the phone's attitude heading."""
    tel_path, _ = files_of(arg)
    s = iphone.extract(str(tel_path))
    assert s is not None
    ego = _ego_cfg()
    mt = s["frame_t"]
    sser = series.sensor_series(s, None, mt, ego, 70.0)
    assert sser is not None
    series.sensor_heading(sser, sser["stat_imu"], ego)
    psi, valid, info = imu.walking_yaw(sser["s"], mt, sser["heading_dev_abs"], {**ego["gps"], **ego.get("walkYaw", {})})
    v = psi[valid]
    return {
        **info,
        "validShare": round(float(valid.mean()), 3),
        "min": round(float(v.min()), 1) if len(v) else None,
        "max": round(float(v.max()), 1) if len(v) else None,
        "p10": round(float(np.percentile(v, 10)), 1) if len(v) else None,
        "p90": round(float(np.percentile(v, 90)), 1) if len(v) else None,
    }


def main(argv: list[str]) -> int:
    if len(argv) > 1 and argv[1] == "--heading-ab":
        path = argv[2] if len(argv) > 2 else DEFAULT
        print("source        n   median   p90   mean(signed)   whole-walk turn (deg)")
        for r in heading_ab(path):
            print(f"{r['source']:<12} {r['n']:>4} {r['median']:>7} {r['p90']:>6} {r['mean']:>10} {r['turn']:>14}")
        print("walking yaw:", walk_yaw_report(path))
        return 0
    rows = run(argv[1] if len(argv) > 1 else DEFAULT)
    w = max(len(r["what"]) for r in rows)
    for r in rows:
        flag = {True: "PASS", False: "FAIL", None: "    "}[r["ok"]]
        print(f"({r['gate']}) {r['what']:<{w}}  {str(r['value']):>24}  {r['limit']:<10} {flag}")
    return 0 if all(r["ok"] is not False for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
