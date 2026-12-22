"""v26.5.20 (W3): the sensor-case x depth-profile matrix runner.

One job = (row, case, recording): a collision pass (``offline_pass.scratch``, nothing written into the Lab store) of the row's run under the
case's simulated drop plus the row's collision overrides, reduced at once to what the scoring reads and written to
``/debug/lab/sensor_ab/m20/<row>/<case>/<rec>.pkl.gz``: ``slim`` (``sensor_ab.slim`` + the per-frame depth camera height ``hu``), the events,
the audit tallies, the seconds. Resumable (an existing file is skipped). Jobs run in ``--workers`` spawned processes, largest recording first.

``rows.json`` (``--rows``): {row: {"runs": {rec: run id}, "zerosRuns": {rec: run id}, "overrides": {...}, "perRec": {rec: {...}}}}:
``runs`` = the stored analysis run of each recording, ``zerosRuns`` the ``depthCond zeros`` run used for the cases that drop the IMU (else ``runs``),
``overrides`` the collision overrides of the row, ``perRec`` extra overrides of one recording (the leave-one-out fold's fitted values).

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/matrix.py --rows /debug/lab/sensor_ab/m20/rows.json --cases L,LG --workers 4"
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import gzip
import json
import multiprocessing
import os
import pickle
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, "tools")
sys.path.insert(0, str(Path(__file__).parent))

OUT = Path("/debug/lab/sensor_ab/m20")
ALL_CASES = ["N", "L", "G", "I", "LG", "LI", "GI", "LGI"]
SIZE_ORDER = {"0014": 0, "0018": 1, "0021": 2, "0019": 3}


def job_path(row: str, case: str, rec: str, out: Path = OUT) -> Path:
    return out / row / case / f"{rec}.pkl.gz"


def run_of(row: dict[str, Any], case: str, rec: str) -> str:
    """The analysis run of a job: the ``depthCond zeros`` run for a case that drops the IMU, else the plain run."""
    if "I" in case and row.get("zerosRuns", {}).get(rec):
        return str(row["zerosRuns"][rec])
    return str(row["runs"][rec])


def overrides_of(row: dict[str, Any], case: str, rec: str) -> dict[str, Any]:
    """The collision overrides of a job: the case's drop + the row's + the recording's (+ ``zerosOverrides`` where the zeros run is used)."""
    import sensor_ab as ab

    zero = row.get("zerosOverrides", {}) if "I" in case and row.get("zerosRuns", {}).get(rec) else {}
    return ab.case_overrides(case, {**row.get("overrides", {}), **zero, **row.get("perRec", {}).get(rec, {})})


def sig_of(row: dict[str, Any], case: str, rec: str) -> str:
    """What a job computes: the run and the collision overrides (two rows that differ only in name share the result)."""
    return json.dumps([run_of(row, case, rec), overrides_of(row, case, rec), rec], sort_keys=True)


def index_existing(out: Path = OUT) -> dict[str, Path]:
    """sig -> job file, over every ``rows_*.json`` file of ``out`` whose jobs exist (to link instead of re-running identical passes)."""
    idx: dict[str, Path] = {}
    for rf in sorted(out.glob("rows*.json")):
        try:
            rows = json.loads(rf.read_text())
        except ValueError:
            continue
        for name, row in rows.items():
            for case in ALL_CASES:
                for rec in row.get("runs", {}):
                    p = job_path(name, case, rec, out)
                    if p.exists():
                        idx.setdefault(sig_of(row, case, rec), p)
    return idx


def run_job(args: tuple[str, str, str, dict[str, Any], str]) -> tuple[str, str, str, float]:
    row_name, case, rec, row, out = args
    import sensor_ab as ab

    path = job_path(row_name, case, rec, Path(out))
    if path.exists():
        return row_name, case, rec, 0.0
    import offline_pass

    t0 = time.time()
    rid = run_of(row, case, rec)
    with offline_pass.scratch(rid, {"collision": overrides_of(row, case, rec)}) as p:
        hz = p.hazards
        ev = p.events["events"] if isinstance(p.events, dict) else p.events
        sl = ab.slim(hz)
        sl["hu"] = {f["index"]: (f.get("ego") or {}).get("depthCameraHeightUnits") for f in hz["frames"]}
        sl["sc"] = {f["index"]: (f.get("ego") or {}).get("depthScale") for f in hz["frames"]}  # the plane scale in effect (fits gamma)
        sl["H"] = (hz.get("settings") or {}).get("cameraHeightM")
        sl["cfg"] = {"depthMobile": (hz.get("settings") or {}).get("depthMobile"), "runId": rid}
        aud: dict[str, Any] | None = None
        try:
            from lab import recordings
            from lab.stages import lidar as stage_lidar
            from lab.stages.audit import audit
            from lab.store import runs

            reader = stage_lidar.open_reader(recordings.get_recording(runs.get_run(ab.RUNS[rec])["request"]["recording"]) or {})
            a = audit(ab.RUNS[rec], hz, ev, reader)
            aud = {"speech": a["speech"], "beeps": a["beeps"]}
        except Exception as exc:  # noqa: BLE001  (a tally that cannot be computed is reported, not fatal)
            print("audit failed", row_name, case, rec, exc, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wb") as f:
        pickle.dump({"slim": sl, "events": ev, "audit": aud, "seconds": round(time.time() - t0, 1)}, f)
    tmp.rename(path)
    return row_name, case, rec, time.time() - t0


def load_job(row: str, case: str, rec: str, out: Path = OUT) -> dict[str, Any]:
    with gzip.open(job_path(row, case, rec, out), "rb") as f:
        return pickle.load(f)  # type: ignore[no-any-return]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rows", required=True, help="rows.json (see the module doc)")
    ap.add_argument("--only", default=None, help="comma list of row names (default all)")
    ap.add_argument("--cases", default=",".join(ALL_CASES))
    ap.add_argument("--recs", default="0014,0018,0019,0021")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    rows = json.loads(Path(a.rows).read_text())
    names = a.only.split(",") if a.only else list(rows)
    idx = index_existing(Path(a.out))
    jobs = []
    seen: dict[str, tuple[str, str, str]] = {}
    linked = 0
    for r in sorted(a.recs.split(","), key=lambda x: SIZE_ORDER.get(x, 9)):
        for c in a.cases.split(","):
            for n in names:
                dst = job_path(n, c, r, Path(a.out))
                if dst.exists():
                    continue
                sg = sig_of(rows[n], c, r)
                if sg in idx and idx[sg].exists():  # an identical pass exists: link it
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    os.link(idx[sg], dst)
                    linked += 1
                elif sg in seen:  # an identical job of this invocation: link after it ran
                    pass
                else:
                    seen[sg] = (n, c, r)
                    jobs.append((n, c, r, rows[n], a.out))
    print(f"{len(jobs)} jobs, {linked} linked to identical earlier passes, {a.workers} workers", flush=True)
    ctx = multiprocessing.get_context("spawn")
    done = 0
    with cf.ProcessPoolExecutor(max_workers=a.workers, mp_context=ctx, max_tasks_per_child=1) as ex:
        for res in ex.map(run_job, jobs):
            done += 1
            print(f"[{done}/{len(jobs)}] {res[0]} {res[1]} {res[2]} {res[3]:.0f}s", flush=True)
    for r in sorted(a.recs.split(",")):  # rows whose pass is identical to one that just ran
        for c in a.cases.split(","):
            for n in names:
                dst = job_path(n, c, r, Path(a.out))
                src = seen.get(sig_of(rows[n], c, r))
                if not dst.exists() and src is not None and job_path(*src[:3], Path(a.out)).exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    os.link(job_path(*src[:3], Path(a.out)), dst)
    print("MATRIX DONE", flush=True)


if __name__ == "__main__":
    main()
