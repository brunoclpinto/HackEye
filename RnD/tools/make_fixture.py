"""v26.2.14: build a review fixture (``tests/fixtures/<name>.{json,npz}``, the layout of chest0004_review10) from a Lab run + collision run.

Run it in the container (numpy only), e.g. the review-11 fixture:
  python tools/make_fixture.py --run 5fda5626e808 --collision c1 --name chest0004_review11 --recording Chest-center-0004 \\
      --window 0 240 --motion-end 250 --sensors-end 256 --export tests/fixtures/chest0004_review11_export.json --events-key systemEventsV26_2_13

v26.6.1: a run with ``sensor_cutoff.npz`` (phone frame list) also stores ``w<i>_cutoff`` (tests/replay.py hands it to the causal setup).

Arrays per window ``w<i>``: grids, t, index, depth (as stored), motion (``_mt/_mdx/_mdy/_mresid``, from the run start to --motion-end) and the
recording's sensors (``sensors_*``, to --sensors-end). The json carries run settings, the stored c1 events and, with --export, the review's
annotations / notes / summary. The ``source`` text is written by hand afterwards (--source)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
# v26.5.7: the time array of a sensors array whose name differs from its time key (the phone's attitude quaternion rides the heading clock, K the frame clock)
_TIME_OF = {"q": "heading", "frame_K": "frame", "arpose_tracking": "arpose"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--collision", default="c1")
    ap.add_argument("--name", required=True)
    ap.add_argument("--recording", required=True)
    ap.add_argument("--window", nargs=2, type=float, action="append", required=True, metavar=("START", "END"))
    ap.add_argument("--motion-end", type=float, required=True)
    ap.add_argument("--sensors-end", type=float, required=True)
    ap.add_argument("--export", default=None)
    ap.add_argument("--events-key", default="systemEvents")
    ap.add_argument("--source", default="")
    ap.add_argument("--lab", default="/debug/lab")
    ap.add_argument("--lidar", action="store_true", help="v26.5.7: also store the recording's LiDAR grids of the window frames (w<i>_lidar, w<i>_lidar_ok)")
    ap.add_argument("--no-arkit", action="store_true", help="v26.6.1: leave out the ARKit pose arrays and plane list (arpose*, extras.planes): the collision pass of v26.6.0 never reads them and the plane list is MBs")
    ap.add_argument("--depth-profile", action="store_true", help="v26.6.1: store the run's depth profile name (config depthProfiles; the Lab applies it since v26.5.20) so tests/replay.py applies it")
    a = ap.parse_args()
    lab = Path(a.lab)
    rdir = lab / "runs" / a.run
    run = json.load(open(rdir / "run.json"))
    cdoc = json.load(open(rdir / "collisions" / a.collision / "collision.json"))
    events = json.load(open(rdir / "collisions" / a.collision / "events.json"))["events"]
    out: dict = {}
    wins = []
    with np.load(rdir / "grids.npz") as zg, np.load(rdir / "depth.npz") as zd:
        t = zg["t"]
        for i, (s, e) in enumerate(a.window):
            m = (t >= s) & (t < e)
            out[f"w{i}_grids"], out[f"w{i}_t"], out[f"w{i}_index"] = zg["grids"][m], t[m], zg["index"][m]
            assert np.array_equal(zd["t"][m], t[m])
            out[f"w{i}_depth"] = zd["depth"][m]
            if (rdir / "sensor_cutoff.npz").exists():                                   # v26.6.1: the phone's per-frame sensor cutoffs (causal setup)
                with np.load(rdir / "sensor_cutoff.npz") as zc:
                    assert np.allclose(zc["t"], t)
                    out[f"w{i}_cutoff"] = zc["cutoff"][m]
            wins.append({"key": f"w{i}", "start": s, "end": e, "motionEnd": a.motion_end, "sensorsEnd": a.sensors_end})
            with np.load(rdir / "motion.npz") as zm:
                mm = zm["t"] <= a.motion_end
                out[f"w{i}_mt"], out[f"w{i}_mdx"], out[f"w{i}_mdy"], out[f"w{i}_mresid"] = zm["t"][mm], zm["dx"][mm], zm["dy"][mm], zm["resid"][mm]
                if "foe" in zm.files:                                                   # v26.5.7: the focus of expansion (the walking frame)
                    out[f"w{i}_mfoe"] = zm["foe"][mm]
        units = str(zd["units"]); anchor = str(zd["anchor"])
    extras: dict = {}
    with np.load(lab / "sensors" / f"{a.recording}.npz") as zs:
        keys = [k for k in zs.files if k not in ("_src", "_extras") and not (a.no_arkit and k.startswith("arpose"))]
        for k in keys:
            if k.endswith("_t"):
                continue
            if zs[k].ndim == 0:                                                         # v26.5.7: scalar flags (gyro_bias_corrected)
                out["sensors_" + k] = zs[k]
                continue
            tname = _TIME_OF.get(k, "gps" if k.startswith("gps") else k) + "_t"
            out["sensors_" + k] = zs[k][zs[tname] <= a.sensors_end]                  # gps_fix / gps_dop / gps_utc share gps_t
        for k in [k for k in zs.files if k.endswith("_t") and not (a.no_arkit and k.startswith("arpose"))]:
            out["sensors_" + k] = zs[k][zs[k] <= a.sensors_end]
        if "_extras" in zs.files:                                                       # v26.5.7: a phone's source / imu / lens extras
            extras = json.loads(str(zs["_extras"]))
            if a.no_arkit:
                extras.pop("planes", None)
    meta = {"source": a.source, "windows": wins, "classNames": run["classNames"], "gridW": run["gridW"], "gridH": run["gridH"],
            "srcW": run["srcW"], "srcH": run["srcH"], "depth": {"model": run["depth"], "units": units, "shape": list(out["w0_depth"].shape[1:]), "anchor": anchor},
            "settings": cdoc["settings"], "overrides": cdoc.get("overrides", {}), "speechRate": 1.25,
            "sensorsMeta": {"recording": a.recording, "keys": keys},
            a.events_key: [e for e in events if e["t"] < max(w[1] for w in a.window)]}
    if extras:
        meta["sensorsExtras"] = extras
    if a.depth_profile:                                                                 # v26.6.1: the run's depth profile (base < profile < overrides), applied by tests/replay.py
        sys.path.insert(0, str(ROOT / "src"))
        sys.path.insert(0, str(ROOT))
        from lab.store import constants

        meta["depthProfile"] = constants.canonical_depth(str(run["request"].get("depth") or run.get("depth") or ""))
    if a.lidar:
        meta["lidar"] = {"mode": "auto", "holdOut": 0}
        sys.path.insert(0, str(ROOT / "src"))
        sys.path.insert(0, str(ROOT))
        from lab import recordings
        from lab.stages import collision as stage_collision

        rec = recordings.get_recording(a.recording) or {}
        meta["headerHfovDeg"] = (rec.get("headerDefaults") or {}).get("hfovDeg")
        provider = stage_collision.lidar_provider(rec, tuple(out["w0_depth"].shape[1:]), 0)
        for i, _w in enumerate(a.window):
            grids_l, ok_l = [], []
            for tt in out[f"w{i}_t"]:
                g = provider(float(tt)) if provider is not None else None
                ok_l.append(g is not None)
                grids_l.append(np.full(out["w0_depth"].shape[1:], np.nan, np.float32) if g is None else g)
            out[f"w{i}_lidar"] = np.stack(grids_l).astype(np.float16)
            out[f"w{i}_lidar_ok"] = np.array(ok_l)
    if a.export:
        ex = json.load(open(a.export))
        rec = [r for r in ex["recordings"] if r["recording"] == a.recording][0]
        meta.update(annotations=rec["annotations"], notes=ex["notes"].get("text", ""), summary=rec["summary"])
    np.savez_compressed(ROOT / "tests" / "fixtures" / f"{a.name}.npz", **out)
    json.dump(meta, open(ROOT / "tests" / "fixtures" / f"{a.name}.json", "w"))


if __name__ == "__main__":
    main()
