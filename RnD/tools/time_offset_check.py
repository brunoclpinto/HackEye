"""v26.6.4 R8: the IMU / video time offset of an iPhone recording, by cross-correlating the gyro yaw rate with the ARKit yaw rate
(``ego.imu.timeOffsetS``) and the device-gravity pitch rate with the ARKit pitch rate (``ego.imu.mobileTimeOffsetS``).

    python tools/time_offset_check.py Chest-left-iphone-0024 ...      (in the check / Lab container: media at /media)

Sign convention = the engine's: the video frame at t shows what the IMU felt at t + offset. Lag resolution 2.5 ms (parabola refined),
rates box-smoothed over 0.1 s, ARKit samples with normal tracking only; per-30 s segment lags give the spread."""
import json
import sys

import numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "src"))
from engine.egosignals import iphone, imu

def load(rec):
    p = f"/media/{rec}/{rec}.telemetry.jsonl"
    s = iphone.extract(p)
    return s

def unwrap_deg(a): return np.degrees(np.unwrap(np.radians(a)))

def corr_at(tr, rr, tg, rg, lag):
    g = np.interp(tr + lag, tg, rg)
    a, b = rr - rr.mean(), g - g.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-12))

def best_lag(tr, rr, tg, rg, lags):
    c = np.array([corr_at(tr, rr, tg, rg, l) for l in lags])
    i = int(np.argmax(c))
    if 0 < i < len(c) - 1:  # parabola refine
        y0, y1, y2 = c[i - 1], c[i], c[i + 1]
        d = (y0 - 2 * y1 + y2)
        sh = 0.5 * (y0 - y2) / d if d != 0 else 0.0
        lag = lags[i] + sh * (lags[1] - lags[0])
    else:
        lag = lags[i]
    return lag, float(c[i]), c

def analyse(name, tg, rg, tr, rr, seg_s=30.0):
    lags = np.arange(-0.5, 0.5 + 1e-9, 0.0025)
    lag, peak, c = best_lag(tr, rr, tg, rg, lags)
    # sidelobe: best correlation farther than 0.15 s from the peak
    far = np.abs(lags - lag) > 0.15
    side = float(c[far].max())
    # per-segment lags
    segs = []
    t0, t1 = tr[0], tr[-1]
    k = t0
    while k + seg_s <= t1:
        m = (tr >= k) & (tr < k + seg_s)
        if m.sum() > 100 and rr[m].std() > 0:
            l, p, _ = best_lag(tr[m], rr[m], tg, rg, lags)
            if p > 0.5:
                segs.append(l)
        k += seg_s
    segs = np.array(segs)
    out = dict(sig=name, lagS=round(lag, 4), peakR=round(peak, 3), sidelobeR=round(side, 3), nSeg=int(len(segs)),
               segMedianS=round(float(np.median(segs)), 4) if len(segs) else None,
               segIqrS=round(float(np.subtract(*np.percentile(segs, [75, 25]))), 4) if len(segs) else None,
               segMin=round(float(segs.min()), 4) if len(segs) else None, segMax=round(float(segs.max()), 4) if len(segs) else None)
    return out

def run(rec):
    s = load(rec)
    ta = s["arpose_t"]; T = s["arpose"]; trk = s["arpose_tracking"]
    ok = trk == 0
    R = T[:, :3, :3]
    yaw = np.degrees(np.arctan2(-T[:, 0, 2], T[:, 2, 2]))
    fwd = -R[:, :, 2]  # camera looks along -z of the camera in world
    pitch_ar = np.degrees(np.arcsin(np.clip(fwd[:, 1], -1, 1)))
    yaw_u = unwrap_deg(yaw)
    dt = np.diff(ta)
    tm = 0.5 * (ta[1:] + ta[:-1])
    good = (dt > 0.01) & (dt < 0.1) & ok[1:] & ok[:-1]
    yr = np.diff(yaw_u) / np.where(dt > 0, dt, 1)
    pr = np.diff(pitch_ar) / np.where(dt > 0, dt, 1)
    # gyro yaw rate (+ = right) as the engine computes it
    gt, rate = imu.yaw_rate(s, {})
    gr = np.degrees(rate)
    # low-pass both to the same ~ 0.1 s box for a fair comparison
    def box(t, x, w):
        return imu.smooth(t, x[:, None], w)[:, 0]
    gr_s = box(gt, gr, 0.1)
    res = []
    m = good
    tm_g, yr_g = tm[m], yr[m]
    # smooth arkit rate over the same window (nonuniform: use the interp'd box on the kept samples)
    yr_s = box(tm_g, yr_g, 0.1)
    # decide sign
    l0, p0, _ = best_lag(tm_g, yr_s, gt, gr_s, np.arange(-0.5, 0.5, 0.01))
    l1, p1, _ = best_lag(tm_g, -yr_s, gt, gr_s, np.arange(-0.5, 0.5, 0.01))
    sg = 1.0 if p0 >= p1 else -1.0
    res.append(analyse("yaw gyro vs ARKit (imu.timeOffsetS)", gt, gr_s, tm_g, sg * yr_s))
    res[-1]["arkitSign"] = sg
    # pitch: device gravity pitch vs ARKit pitch (mobileTimeOffsetS); rate form
    dev = imu.gravity_angles_device(s, {})
    if dev is not None:
        pt, ppitch, proll = dev
        prate = np.gradient(ppitch, pt)
        prate_s = box(pt, prate, 0.1)
        pr_g = pr[m]; pr_s = box(tm[m], pr_g, 0.1)
        l0, p0, _ = best_lag(tm[m], pr_s, pt, prate_s, np.arange(-0.5, 0.5, 0.01))
        l1, p1, _ = best_lag(tm[m], -pr_s, pt, prate_s, np.arange(-0.5, 0.5, 0.01))
        sg2 = 1.0 if p0 >= p1 else -1.0
        r = analyse("pitch grav vs ARKit (mobileTimeOffsetS)", pt, prate_s, tm[m], sg2 * pr_s)
        r["arkitSign"] = sg2
        res.append(r)
    return res

def main() -> None:
    for rec in sys.argv[1:]:
        print(rec)
        for r in run(rec):
            print(json.dumps(r))


if __name__ == "__main__":
    main()
