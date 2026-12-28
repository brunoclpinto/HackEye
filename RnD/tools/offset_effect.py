"""v26.6.4 R8 follow-up: what the IMU / video time offsets do to the pitch (horizon) and the heading, against ARKit.

    python tools/offset_effect.py Chest-left-iphone-0024 Chest-right-iphone-0025 ...      (in the check container: media at /media)

Variants (yaw offset ``ego.imu.timeOffsetS`` / pitch offset ``ego.imu.mobileTimeOffsetS``): old (-0.10 / -0.025), new (0 / 0) and the mix
(0 / -0.025). Engine series (``sensor_series`` + ``sensor_heading``, shipped ``collision.json``) at the ARKit frame times, normal tracking only.
Pitch error = |pitch_imu - pitch_arkit| minus its median (the constant mount offset is no timing effect), degrees (+ the horizon rows of a
135-row grid: 3.1 rows / deg). Heading: drift = slope of (heading_imu - yaw_arkit) in deg / min; short-term error = |change over 1 s of the
difference|, p50 / p90."""

import copy
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engine.egosignals import iphone, series  # noqa: E402

VARIANTS = {"old -0.10/-0.025": (-0.10, -0.025), "new 0/0": (0.0, 0.0), "mix 0/-0.025": (0.0, -0.025)}


def measure(rec: str) -> dict[str, dict[str, float]]:
    cfg = json.loads((Path(__file__).resolve().parents[2] / "common" / "config" / "collision.json").read_text())
    s = iphone.extract(f"/media/{rec}/{rec}.telemetry.jsonl")
    assert s is not None
    ta, tm, tr = s["arpose_t"], s["arpose"], s["arpose_tracking"]
    ok = tr == 0
    t = ta[ok]
    r = tm[ok][:, :3, :3]
    yaw = np.degrees(np.unwrap(np.arctan2(-tm[ok][:, 0, 2], tm[ok][:, 2, 2])))
    pit = np.degrees(np.arcsin(np.clip(-r[:, 1, 2], -1, 1)))
    out: dict[str, dict[str, float]] = {}
    for name, (yo, po) in VARIANTS.items():
        ego = copy.deepcopy(cfg["ego"])
        ego["imu"]["timeOffsetS"], ego["imu"]["mobileTimeOffsetS"] = yo, po
        sser = series.sensor_series(s, t, t, ego, 65.0)
        assert sser is not None
        series.sensor_heading(sser, sser["stat_imu"], ego)
        e = sser["pitch"] - pit
        e = np.abs(e - np.median(e))
        d = sser["heading_imu"] - yaw
        d = d - d[0]
        slope = np.polyfit(t, d, 1)[0] * 60.0
        k = np.searchsorted(t, t + 1.0)
        m = k < len(t)
        short = np.abs(d[k[m]] - d[m])
        out[name] = {
            "pitch_p50": float(np.percentile(e, 50)), "pitch_p90": float(np.percentile(e, 90)),
            "horizon_rows_p50": float(np.percentile(e, 50)) * 3.09, "horizon_rows_p90": float(np.percentile(e, 90)) * 3.09,
            "drift_deg_min": float(slope), "head1s_p50": float(np.percentile(short, 50)), "head1s_p90": float(np.percentile(short, 90)),
        }
    return out


def main() -> None:
    for rec in sys.argv[1:]:
        print(rec)
        for k, v in measure(rec).items():
            print(" ", k, json.dumps({a: round(b, 4) for a, b in v.items()}))


if __name__ == "__main__":
    main()
