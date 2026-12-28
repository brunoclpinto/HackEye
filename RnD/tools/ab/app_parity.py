"""v26.6.0: the app-parity gate (plan ``docs/plans/v26.6.md``, gate of v26.6.0): the Lab's collision run on the phone's frames against what
the app said and played live (``<name>.live.jsonl``), through ``lab.features.appsidecars.compare_app``.

Per recording: the counts same / changed / onlyApp / onlyLab, the share of the app's SPEECH that is "same, or changed only by the step
count" (the same text once every step number is replaced: ``in 7`` / ``in 1 step`` / ``5 steps``), the tone count ratio (the app's live
tones against the Lab's ``tone`` events inside the compare window) and a per-difference list (t, app text, Lab text, class).
Nothing in the Lab store is written; the report goes to ``--out`` (default ``/debug/lab/app_parity``).

Run it in a container with the Lab store mounted (the Lab's, or a one-off ``check`` container)::

    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/app_parity.py"
    docker exec rnd-lab-1 sh -c "cd /rnd && python tools/ab/app_parity.py --recording Chest-left-iphone-0024 --run 569dbdb413d0 --cid c1"

The Lab run of a recording is, unless ``--run`` names it, the latest finished run whose request is a frame list
(``frameTimesFrom``) and which has the collision ``--cid`` (default ``c1``)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

DEFAULT_RECORDINGS = ("Chest-left-iphone-0024", "Chest-right-iphone-0026")
OUT = Path("/debug/lab/app_parity")
GATE_SHARE = 0.90  # plan gate: >= 90 % of app speech is same or changed only by the step count
GATE_TONES = 0.10  # tones within +-10 %

# "in 7", "in 1 step" (the distance of a phrase) and "5 steps" / "1 step" (a count anywhere): the step number is the only thing that may differ.
_IN_STEPS = re.compile(r"\bin \d+(?: steps?)?\b")
_N_STEPS = re.compile(r"\b\d+ steps?\b")


def norm_steps(text: str) -> str:
    """The text with every step number replaced: ``wall blocking at 12:45 in 1 step, continues 11:15`` ->
    ``wall blocking at 12:45 in #, continues 11:15``."""
    return _N_STEPS.sub("# steps", _IN_STEPS.sub("in #", text or "")).strip()


_CLOCK = re.compile(r"\b(1[0-2]|[1-9])(?::(15|30|45))?\b(?! steps?)")


def _clock_min(h: str, m: str | None) -> int:
    return (int(h) % 12) * 60 + int(m or 0)


def norm_clock(text: str) -> tuple[str, list[int]]:
    """The text with every clock replaced by ``@`` and the clocks in minutes (v26.6.0: model-stage tolerance)."""
    mins: list[int] = []

    def sub(m: re.Match[str]) -> str:
        mins.append(_clock_min(m.group(1), m.group(2)))
        return "@"

    return _CLOCK.sub(sub, text), mins


def classify(app_text: str, lab_text: str) -> str:
    """``same`` | ``steps`` (same text but the step numbers and / or clocks within one quarter, 7.5 deg: the model
    stages differ, Core ML int8 vs PyTorch and the phone's hardware scaler) | ``text`` (anything else)."""
    if app_text == lab_text:
        return "same"
    a, am = norm_clock(norm_steps(app_text))
    b, bm = norm_clock(norm_steps(lab_text))
    if a != b or len(am) != len(bm):
        return "text"
    ok = all(min(abs(x - y), 720 - abs(x - y)) <= 15 for x, y in zip(am, bm, strict=True))
    return "steps" if ok else "text"


def speech_parity(events: dict[str, Any], app_speech: int) -> dict[str, Any]:
    """The speech numbers of a ``compare_app`` ``events`` block: ``same`` (speech only: the app's speech minus the changed and
    only-app ones), the changed pairs split by class, ``share`` of the app's speech that is same or steps-only."""
    changed = [c for c in events["changed"] if c["type"] == "speech"]
    only_app = [e for e in events["onlyA"] if e["type"] == "speech"]
    only_lab = [e for e in events["onlyB"] if e["type"] == "speech"]
    steps = [c for c in changed if classify(c["a"]["text"], c["b"]["text"]) == "steps"]
    same = app_speech - len(changed) - len(only_app)
    good = same + len(steps)
    return {
        "app": app_speech,
        "same": same,
        "changedStepsOnly": len(steps),
        "changedText": len(changed) - len(steps),
        "onlyApp": len(only_app),
        "onlyLab": len(only_lab),
        "share": round(good / app_speech, 4) if app_speech else None,
    }


def tone_ratio(app_tones: int, lab_tones: int) -> dict[str, Any]:
    """The app's live tones against the Lab's: ``ratio`` = Lab / app (None without app tones), ``ok`` = within the gate."""
    ratio = round(lab_tones / app_tones, 4) if app_tones else None
    return {"app": app_tones, "lab": lab_tones, "ratio": ratio, "ok": ratio is not None and abs(ratio - 1.0) <= GATE_TONES}


def differences(events: dict[str, Any]) -> list[dict[str, Any]]:
    """Every difference of a ``compare_app`` ``events`` block, by time: changed pairs (class ``steps`` / ``text``), only-app, only-Lab."""
    rows: list[dict[str, Any]] = []
    for c in events["changed"]:
        a, b = c["a"], c["b"]
        cls = classify(a["text"], b["text"]) if c["type"] == "speech" else "beeps"
        rows.append({"t": round(c["t"], 2), "type": c["type"], "kind": "changed", "class": cls, "app": a["text"], "lab": b["text"]})
    for e in events["onlyA"]:
        rows.append({"t": round(e["t"], 2), "type": e["type"], "kind": "onlyApp", "class": "onlyApp", "app": e["text"], "lab": None})
    for e in events["onlyB"]:
        rows.append({"t": round(e["t"], 2), "type": e["type"], "kind": "onlyLab", "class": "onlyLab", "app": None, "lab": e["text"]})
    rows.sort(key=lambda r: (r["t"], r["kind"]))
    return rows


def find_run(rec_id: str, runs_dir: Path, cid: str, run_id: str | None = None) -> str:
    """``run_id`` itself, else the latest finished frame-list run of the recording that has collision ``cid``."""
    if run_id:
        return run_id
    best: tuple[str, str] | None = None
    for rj in runs_dir.glob("*/run.json"):
        try:
            d = json.loads(rj.read_text())
        except (OSError, ValueError):
            continue
        rq = d.get("request") or {}
        if (
            rq.get("recording") == rec_id
            and d.get("status") == "done"
            and rq.get("frameTimesFrom")
            and (rj.parent / "collisions" / cid / "events.json").exists()
        ):
            key = str(d.get("createdAt", ""))
            if best is None or key > best[0]:
                best = (key, rj.parent.name)
    if best is None:
        raise SystemExit(f"{rec_id}: no finished frame-list run with collision {cid} in {runs_dir} (use --run)")
    return best[1]


def tones_in(rec: dict[str, Any], run_id: str, cid: str, window: list[float]) -> tuple[int, int]:
    """(the app's live tones, the Lab's ``tone`` events) inside the compare window (video clock)."""
    from lab.features import appsidecars
    from lab.store import collision_docs, requests

    t0 = requests.first_frame_host_t(rec.get("telemetry"))
    live = appsidecars.read_live(appsidecars.sidecar_path(rec, "live"), t0)
    lo, hi = window
    app = sum(1 for e in live["events"] if e["type"] == "tone" and lo <= e["t"] <= hi)
    raw = json.loads((collision_docs.collision_dir(run_id, cid) / "events.json").read_text()).get("events", [])
    return app, sum(1 for e in raw if e.get("type") == "tone" and lo <= e["t"] <= hi)


def parity(rec_id: str, runs_dir: Path, cid: str = "c1", run_id: str | None = None) -> dict[str, Any]:
    """The parity report of one recording."""
    from lab.features import appsidecars
    from lab.store import recordings, requests, runs

    rec = recordings.get_recording(rec_id)
    if rec is None:
        raise SystemExit(f"unknown recording {rec_id!r}")
    rid = find_run(rec_id, runs_dir, cid, run_id)
    run = runs.get_run(rid)
    if run is None:
        raise SystemExit(f"unknown run {rid!r}")
    doc = appsidecars.compare_app(rec, run, cid)
    ev = doc["events"]
    live = appsidecars.read_live(appsidecars.sidecar_path(rec, "live"), requests.first_frame_host_t(rec.get("telemetry")))
    lo, hi = doc["window"]
    app_speech = sum(1 for e in live["events"] if e["type"] == "speech" and lo <= e["t"] <= hi)
    app_tones, lab_tones = tones_in(rec, rid, cid, doc["window"])
    speech = speech_parity(ev, app_speech)
    tones = tone_ratio(app_tones, lab_tones)
    req = run.get("request") or {}
    return {
        "recording": rec_id,
        "run": rid,
        "cid": cid,
        "schedule": {"frameTimesFrom": req.get("frameTimesFrom"), "frames": len(req.get("frameTimes") or []), "fps": req.get("fps")},
        "window": doc["window"],
        "counts": doc["summary"],
        "speech": speech,
        "tones": tones,
        "gate": {
            "speechShare": speech["share"],
            "speechOk": speech["share"] is not None and speech["share"] >= GATE_SHARE,
            "tonesOk": tones["ok"],
        },
        "differences": differences(ev),
    }


def markdown(reports: list[dict[str, Any]]) -> str:
    out = ["# App parity (v26.6.0 gate)", "", f"Gate: speech share >= {GATE_SHARE:.0%}, tones within +-{GATE_TONES:.0%}.", ""]
    out += ["| recording | run | app | Lab | same | changed | only app | only Lab | speech same or steps-only | tones Lab/app |"]
    out += ["|---|---|---|---|---|---|---|---|---|---|"]
    for r in reports:
        c, s, t = r["counts"], r["speech"], r["tones"]
        share = "n/a" if s["share"] is None else f"{s['share']:.1%} {'ok' if r['gate']['speechOk'] else 'FAIL'}"
        tr = "n/a" if t["ratio"] is None else f"{t['lab']}/{t['app']} = {t['ratio']:.2f} {'ok' if t['ok'] else 'FAIL'}"
        out.append(f"| {r['recording']} | {r['run']} {r['cid']} | {c['app']} | {c['lab']} | {c['same']} | {c['changed']} | {c['onlyApp']} | {c['onlyLab']} | {share} | {tr} |")
    for r in reports:
        out += ["", f"## {r['recording']} (run {r['run']} {r['cid']})", ""]
        s = r["speech"]
        out.append(
            f"Speech: app {s['app']}, same {s['same']}, changed by step count only {s['changedStepsOnly']}, changed text {s['changedText']}, "
            f"only app {s['onlyApp']}, only Lab {s['onlyLab']}."
        )
        out += ["", "| t | type | class | app | Lab |", "|---|---|---|---|---|"]
        for d in r["differences"]:
            out.append(f"| {d['t']} | {d['type']} | {d['class']} | {d['app'] or ''} | {d['lab'] or ''} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--recording", action="append", help="recording id (repeatable); default 0024 and 0026")
    ap.add_argument("--run", help="the Lab run id (single recording)")
    ap.add_argument("--cid", default="c1", help="the collision id (default c1)")
    ap.add_argument("--runs-dir", default="/debug/lab/runs")
    ap.add_argument("--out", default=str(OUT), help="report directory (written: app_parity.json + .md)")
    ap.add_argument("--label", default="app_parity")
    a = ap.parse_args(argv)
    recs = a.recording or list(DEFAULT_RECORDINGS)
    if a.run and len(recs) != 1:
        ap.error("--run needs exactly one --recording")
    reports = [parity(r, Path(a.runs_dir), a.cid, a.run) for r in recs]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{a.label}.json").write_text(json.dumps(reports, indent=1))
    md = markdown(reports)
    (out / f"{a.label}.md").write_text(md)
    print(md)
    return 0 if all(r["gate"]["speechOk"] and r["gate"]["tonesOk"] for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
