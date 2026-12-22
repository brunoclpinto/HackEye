"""v26.5.14 A/B: gender "not set" (A) vs "male" (B), both WITHOUT LiDAR; the truth is the LiDAR-enhanced Lab run (c1:
LiDAR depth anchor + near fusion + LiDAR camera height), the collision measure (user, 2026-12-18).

Run in the Lab container: ``docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/gender_ab.py"``.
Per recording: camera height of A / B vs the LiDAR ground-plane height (the Lab run's ``ego.cameraHeightM``, source lidar);
per object (frame index + track id present in all three, distance <= 20 m) the paired deviation |distance - c1 distance|
of A and B, also binned by c1 distance; the speech of A / B vs c1 (same phrase at the same time); the speech audit of both. Results: /debug/lab/gender_ab.json."""

import json
import random
import statistics as stats
import sys

sys.path.insert(0, "tools")
import offline_pass  # noqa: E402
from lab import recordings  # noqa: E402
from lab.stages import lidar as stage_lidar  # noqa: E402
from lab.stages.audit import audit  # noqa: E402
from lab.store import runs  # noqa: E402

RUNS = {"0014": "e7e456d28792", "0018": "74ec7f10e647", "0019": "60e87345a7e2", "0021": "59f87e3efcdb"}
OFF = {"depth.lidar.mode": "off"}
MALE = {"body.sex.unset.heightRatio.chest": 0.728, "body.sex.unset.heightRatioMobile.chest": 0.799}


def run_pass(rid, extra):
    with offline_pass.scratch(rid, {"collision": {**OFF, **extra}}) as p:
        ev = p.events["events"] if isinstance(p.events, dict) else p.events
        return p.hazards, ev


def dists(hz):
    return {(f["index"], z.get("trackId")): z["distanceM"] for f in hz["frames"] for z in f.get("hazards", [])
            if z.get("distanceM") is not None}


def sp(ev):
    return {(round(e["t"], 2), e.get("text")) for e in ev if e.get("type") == "speech"}


res = {}
for name, rid in RUNS.items():
    doc = runs.get_run(rid)
    reader = stage_lidar.open_reader(recordings.get_recording(doc["request"]["recording"]) or {})
    lab_hz = json.load(open(f"/debug/lab/runs/{rid}/collisions/c1/hazards.json"))
    _e = json.load(open(f"/debug/lab/runs/{rid}/collisions/c1/events.json"))
    lab_ev = _e["events"] if isinstance(_e, dict) else _e
    lidar_h = stats.median(f["ego"]["cameraHeightM"] for f in lab_hz["frames"]
                           if f.get("ego", {}).get("cameraHeightSource") == "lidar" and f["ego"].get("cameraHeightM"))
    ha, ea = run_pass(rid, {})
    hb, eb = run_pass(rid, MALE)
    tr = {k: v for k, v in dists(lab_hz).items() if v <= 20}
    a, b = dists(ha), dists(hb)
    keys = [k for k in tr if k in a and k in b]
    bins = {}
    for lo, hi in ((0, 3), (3, 6), (6, 10), (10, 20)):
        kk = [k for k in keys if lo <= tr[k] < hi]
        if kk:
            bins[f"{lo}-{hi}m"] = {"n": len(kk), "A": round(stats.mean(abs(a[k] - tr[k]) for k in kk), 4),
                                   "B": round(stats.mean(abs(b[k] - tr[k]) for k in kk), 4),
                                   "biasA": round(stats.mean(a[k] - tr[k] for k in kk), 4),
                                   "biasB": round(stats.mean(b[k] - tr[k] for k in kk), 4)}
    da = [abs(a[k] - tr[k]) for k in keys]
    db = [abs(b[k] - tr[k]) for k in keys]
    diff = [y - x for x, y in zip(da, db)]  # > 0: B (male) worse
    random.seed(0)
    boots = sorted(sum(random.choice(diff) for _ in diff) / len(diff) for _ in range(1000)) if diff else [0.0] * 1000
    aa, ab = audit(rid, ha, ea, reader), audit(rid, hb, eb, reader)
    res[name] = {
        "lidarCamH": round(lidar_h, 3),
        "camH": {"A": ha["settings"].get("cameraHeightM"), "B": hb["settings"].get("cameraHeightM")},
        "objects": len(keys),
        "meanAbsErrM": {"A": round(stats.mean(da), 4), "B": round(stats.mean(db), 4)} if keys else None,
        "medianAbsErrM": {"A": round(stats.median(da), 4), "B": round(stats.median(db), 4)} if keys else None,
        "meanDiffBminusA": round(stats.mean(diff), 4) if diff else None,
        "ci95": [round(boots[25], 4), round(boots[974], 4)],
        "B_better": sum(d < -1e-6 for d in diff),
        "B_worse": sum(d > 1e-6 for d in diff),
        "auditSpeech": {"A": aa["speech"], "B": ab["speech"]},
        "auditBeeps": {"A": aa["beeps"], "B": ab["beeps"]},
        "byDistance": bins,
        "speechMatchesC1": {"A": len(sp(ea) & sp(lab_ev)), "B": len(sp(eb) & sp(lab_ev)), "c1": len(sp(lab_ev))},
        "speechChanged": len(
            {(round(e["t"], 2), e.get("text")) for e in ea if e.get("type") == "speech"}
            ^ {(round(e["t"], 2), e.get("text")) for e in eb if e.get("type") == "speech"}
        ),
    }
    print(name, json.dumps(res[name]), flush=True)
json.dump(res, open("/debug/lab/gender_ab.json", "w"), indent=1)
