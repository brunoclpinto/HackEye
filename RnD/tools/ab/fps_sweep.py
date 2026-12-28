"""v26.6.11: the fps sweep. Does the collision output depend on the analysis frame rate?

For each (recording, window) it analyses the same footage at several frame rates plus the phone's own frame list (the
reference), then scores every run per minute: speech, beeps per kind, tones, and the first danger warning per object (paired
with the reference by label + clock + first warning within ``PAIR_S``). ``lab.stages.audit`` tallies are added when the Lab API
answers.

Modes
  create   (default) POST /api/runs for every (window, fps), one job at a time (the harness waits for each run to be done and
           never submits while another run is running), then scores each run's collision ``--cid`` (default c1).
  --reuse FILE   re-score the runs of an earlier sweep after a code change: a NEW collision re-run per run (``--overrides``
           JSON, e.g. '{"collision": {"roles.confirmS": 0.3}}') so the model stage is not repeated. The re-run goes through
           the Lab API (needs the Lab restarted after engine changes) or, with ``--inproc``, through ``lab.jobs.collision``
           in THIS process (run it in a one-off container so the engine you just edited is the one that runs; the Lab keeps
           reading the same /debug store).
  --score-only FILE   score the existing collision ``--cid`` of every run of FILE, no re-run.

Output: ``/debug/lab/fps_sweep/<label>.json`` and ``<label>.md``. Run it where /debug is mounted (the Lab container, or a
one-off ``check`` container)::

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/fps_sweep.py --label baseline"
    docker compose -f tools/check.compose.yaml run --rm --no-deps -T --entrypoint python check \
        tools/ab/fps_sweep.py --reuse /debug/lab/fps_sweep/baseline.json --inproc --label fixed
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

API = "http://127.0.0.1:8765"
OUT = Path("/debug/lab/fps_sweep")
RUNS = Path("/debug/lab/runs")
MODEL = "/hackeye-models/Yolo26m-sem-HackEye26.1-48-1280.pt"
PAIR_S = 4.0
SCORE_START_S = 2.0  # the phone's first analysed frames: skip the start-up second(s) for every run alike

# (recording, start, end, phone-walk run whose frame list is the reference)
WINDOWS = [
    ("Chest-left-iphone-0024", 0.0, 180.0, "569dbdb413d0"),
    ("Chest-right-iphone-0027", 0.0, 180.0, "6db7f301d91b"),
    ("Chest-right-iphone-0032", 0.0, 180.0, "25a25b778fb1"),
    ("Chest-left-iphone-0028", 150.0, 228.0, "c5a6b2925a6d"),
]
FPS = [2.5, 3.3, 5.0, 10.0]
PHONE = "phone"


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------


def _call(method: str, path: str, body: Any = None, timeout: float = 60.0) -> Any:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def wait_run(run_id: str, every: float = 15.0) -> dict[str, Any]:
    while True:
        doc = _call("GET", f"/api/runs/{run_id}")
        if doc["status"] in ("done", "error", "cancelled"):
            return doc  # type: ignore[no-any-return]
        time.sleep(every)


def wait_collision(run_id: str, cid: str, every: float = 5.0) -> dict[str, Any]:
    while True:
        docs = _call("GET", f"/api/runs/{run_id}/collisions")
        doc = next((d for d in docs if d["id"] == cid), None)
        if doc is None or doc.get("status") in ("done", "error"):
            return doc or {}
        time.sleep(every)


def idle() -> bool:
    return not any(r["status"] in ("queued", "running") for r in _call("GET", "/api/runs"))


def wait_idle() -> None:
    while not idle():
        time.sleep(15)


def create_run(rec: str, w0: float, w1: float, fps: Any, phone_times: list[float]) -> str:
    body: dict[str, Any] = {"recording": rec, "model": MODEL, "profile": "736p", "depth": "hkm"}
    if fps == PHONE:
        body["frameTimes"] = [t for t in phone_times if w0 - 1e-6 <= t <= w1 + 1e-6]
    else:
        body.update({"start": w0, "end": w1, "fps": fps})
    wait_idle()
    doc = _call("POST", "/api/runs", body)
    return str(doc["id"])


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

_LABEL = re.compile(r"^(.*?)(?: (?:at|approaching|standing|stopped|moving away|cutting in front|blocking|blocked)\b.*)?$")


def _label(ev: dict[str, Any]) -> str:
    if ev.get("label"):
        return str(ev["label"])
    m = _LABEL.match(str(ev.get("text", "")))
    return (m.group(1) if m else str(ev.get("text", ""))).strip()


def _pct(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 3)


def first_warnings(events: list[dict[str, Any]], t0: float, t1: float) -> list[dict[str, Any]]:
    """The first danger warning (a danger-role beep episode or phrase) of every object (track id), in [t0, t1]."""
    first: dict[Any, dict[str, Any]] = {}
    for e in sorted(events, key=lambda x: x["t"]):
        if e.get("type") not in ("beeps", "speech") or e.get("role") != "danger" or not (t0 <= e["t"] <= t1):
            continue
        if e.get("type") == "beeps" and str(e.get("kind", "")).startswith("proximity"):
            continue
        tid = e.get("trackId")
        if tid is None or tid in first:
            continue
        first[tid] = {"t": e["t"], "label": _label(e), "clock": e.get("clock"), "type": e["type"]}
    return sorted(first.values(), key=lambda x: x["t"])


def pair_warnings(ref: list[dict[str, Any]], test: list[dict[str, Any]]) -> dict[str, Any]:
    """Greedy pairing by label + clock (+- 1 h) + first-warning time within PAIR_S, nearest first."""
    cands = []
    for i, r in enumerate(ref):
        for j, c in enumerate(test):
            if r["label"] != c["label"]:
                continue
            ck = abs(((r["clock"] or 0) - (c["clock"] or 0) + 6) % 12 - 6) if r["clock"] is not None and c["clock"] is not None else 0
            if ck > 1 or abs(c["t"] - r["t"]) > PAIR_S:
                continue
            cands.append((abs(c["t"] - r["t"]), i, j))
    cands.sort()
    ui: set[int] = set()
    uj: set[int] = set()
    dts: list[float] = []
    for _d, i, j in cands:
        if i in ui or j in uj:
            continue
        ui.add(i)
        uj.add(j)
        dts.append(test[j]["t"] - ref[i]["t"])
    adt = [abs(d) for d in dts]
    return {
        "paired": len(dts), "refOnly": len(ref) - len(ui), "testOnly": len(test) - len(uj),
        "dtMedian": _pct(dts, 0.5), "absP50": _pct(adt, 0.5), "absP90": _pct(adt, 0.9),
    }


def score_events(events: list[dict[str, Any]], t0: float, t1: float) -> dict[str, Any]:
    """Counts and per-minute rates of the events inside [t0, t1]."""
    mins = max((t1 - t0) / 60.0, 1e-9)
    ev = [e for e in events if t0 <= e["t"] <= t1]
    kinds: dict[str, int] = {}
    for e in ev:
        if e["type"] == "beeps":
            kinds[str(e.get("kind"))] = kinds.get(str(e.get("kind")), 0) + 1
    counts = {
        "speech": sum(1 for e in ev if e["type"] == "speech"),
        "beeps": sum(1 for e in ev if e["type"] == "beeps"),
        "tones": sum(1 for e in ev if e["type"] == "tone"),
    }
    out: dict[str, Any] = {"minutes": round(mins, 3), "counts": counts, "kinds": kinds}
    out["perMin"] = {k: round(v / mins, 2) for k, v in counts.items()}
    out["kindsPerMin"] = {k: round(v / mins, 2) for k, v in kinds.items()}
    return out


def audit_tally(run_id: str, cid: str) -> dict[str, Any] | None:
    try:
        doc = _call("GET", f"/api/runs/{run_id}/collisions/{cid}/audit", timeout=300)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    tally: dict[str, int] = {}
    for r in doc.get("rows", []):
        k = f"{r.get('type')}:{r.get('cls')}"
        tally[k] = tally.get(k, 0) + 1
    return tally


def load_events(run_id: str, cid: str) -> list[dict[str, Any]]:
    p = RUNS / run_id / "collisions" / cid / "events.json"
    return list(json.loads(p.read_text())["events"])


# --------------------------------------------------------------------------
# Re-run
# --------------------------------------------------------------------------


def rerun(run_id: str, overrides: dict[str, Any], label: str, inproc: bool) -> str:
    if inproc:
        from lab.jobs import collision as jc  # noqa: PLC0415

        doc = jc.start_job(run_id, overrides or None, label)
        jc._job.thread.join()  # type: ignore[union-attr]
        cid = str(doc["id"])
        from lab.store import collision_docs as cdocs  # noqa: PLC0415

        got = cdocs.read_doc(run_id, cid)
        if (got or {}).get("status") != "done":
            raise RuntimeError(f"{run_id} {cid}: {(got or {}).get('status')} {(got or {}).get('error')}")
        return cid
    wait_idle()
    doc = _call("POST", f"/api/runs/{run_id}/collision", {"overrides": overrides, "label": label})
    cid = str(doc["id"])
    res = wait_collision(run_id, cid)
    if res.get("status") != "done":
        raise RuntimeError(f"{run_id} {cid}: {res.get('status')} {res.get('error')}")
    return cid


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


def phone_times_of(run_id: str) -> list[float]:
    req = json.loads((RUNS / run_id / "run.json").read_text())["request"]
    return [float(t) for t in req.get("frameTimes") or []]


def build_table(result: dict[str, Any]) -> str:
    lines = [f"# fps sweep {result['label']}", "", f"overrides: `{json.dumps(result.get('overrides') or {})}`", ""]
    for w in result["windows"]:
        lines += [f"## {w['recording']} {w['start']:.0f}-{w['end']:.0f} s", ""]
        lines.append("| run | fps | speech/min | beeps/min | tones/min | beeps by kind (/min) | speech % | beeps % | tones % | paired | absP50 | absP90 | refOnly | testOnly |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        ref = next((r for r in w["runs"] if r["fps"] == PHONE), None)
        for r in w["runs"]:
            pm = r["score"]["perMin"]
            rp = ref["score"]["perMin"] if ref else None

            def rel(k: str, pm: dict[str, float] = pm, rp: dict[str, float] | None = rp) -> str:
                return "" if not rp or not rp[k] else f"{100 * (pm[k] / rp[k] - 1):+.0f}"

            pr = r.get("pair") or {}
            kinds = ", ".join(f"{k.replace('collision-', '')} {v}" for k, v in sorted(r["score"]["kindsPerMin"].items()))
            lines.append(
                f"| {r['runId']}/{r['cid']} | {r['fps']} | {pm['speech']} | {pm['beeps']} | {pm['tones']} | {kinds} | {rel('speech')} | {rel('beeps')} | {rel('tones')} "
                f"| {pr.get('paired', '')} | {pr.get('absP50', '')} | {pr.get('absP90', '')} | {pr.get('refOnly', '')} | {pr.get('testOnly', '')} |"
            )
        lines.append("")
        lines.append("Audit tallies: " + "; ".join(f"{r['fps']}: {json.dumps(r.get('audit'))}" for r in w["runs"] if r.get("audit")))
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", default="sweep")
    ap.add_argument("--cid", default="c1", help="collision id to score (create / score-only)")
    ap.add_argument("--reuse", help="an earlier sweep json: re-run the collision of its runs, then score")
    ap.add_argument("--score-only", help="an earlier sweep json: score the existing --cid of its runs")
    ap.add_argument("--overrides", default="{}", help='JSON: {"collision": {"dotted.key": value}}')
    ap.add_argument("--inproc", action="store_true", help="--reuse: run the collision pass in this process, not through the API")
    ap.add_argument("--windows", help="comma list of recording ids to keep (default all)")
    ap.add_argument("--fps", help="comma list, e.g. 2.5,3.3,5,10,phone (default all)")
    ap.add_argument("--no-audit", action="store_true")
    a = ap.parse_args()
    overrides = json.loads(a.overrides)
    keep = set(a.windows.split(",")) if a.windows else None
    fps_list: list[Any] = [PHONE if v == PHONE else float(v) for v in a.fps.split(",")] if a.fps else [*FPS, PHONE]
    OUT.mkdir(parents=True, exist_ok=True)
    prev = json.loads(Path(a.reuse or a.score_only).read_text()) if (a.reuse or a.score_only) else None
    result: dict[str, Any] = {"label": a.label, "overrides": overrides, "windows": []}
    for rec, w0, w1, walk in WINDOWS:
        if keep and rec not in keep:
            continue
        pw = None
        if prev:
            pw = next((w for w in prev["windows"] if w["recording"] == rec and w["start"] == w0), None)
            if pw is None:
                continue
        phone_times = phone_times_of(walk)
        win: dict[str, Any] = {"recording": rec, "start": w0, "end": w1, "runs": []}
        for fps in fps_list:
            if pw:
                src = next((r for r in pw["runs"] if r["fps"] == fps), None)
                if src is None:
                    continue
                run_id = src["runId"]
                cid = src["cid"] if a.score_only else rerun(run_id, overrides, a.label, a.inproc)
            else:
                run_id = create_run(rec, w0, w1, fps, phone_times)
                doc = wait_run(run_id)
                if doc["status"] != "done":
                    print(f"{rec} {fps}: run {run_id} {doc['status']} {doc.get('error')}", flush=True)
                    continue
                cid = a.cid
            events = load_events(run_id, cid)
            sc = score_events(events, max(w0, SCORE_START_S), w1)
            fw = first_warnings(events, max(w0, SCORE_START_S), w1)
            entry = {"runId": run_id, "cid": cid, "fps": fps, "score": sc, "firstWarnings": fw}
            if not a.no_audit:
                entry["audit"] = audit_tally(run_id, cid)
            win["runs"].append(entry)
            print(f"{rec} {fps} {run_id}/{cid}: {sc['perMin']}", flush=True)
        ref = next((r for r in win["runs"] if r["fps"] == PHONE), None)
        for r in win["runs"]:
            if ref is not None and r is not ref:
                r["pair"] = pair_warnings(ref["firstWarnings"], r["firstWarnings"])
        result["windows"].append(win)
        (OUT / f"{a.label}.json").write_text(json.dumps(result, indent=1))
        (OUT / f"{a.label}.md").write_text(build_table(result))
    with contextlib.suppress(Exception):
        print((OUT / f"{a.label}.md").read_text())


if __name__ == "__main__":
    main()
