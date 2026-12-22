"""Speech and beep audit against objective truth (v26.5.4): labels every object phrase and every beep of a collision.

    python tools/speech_audit.py RUN [--collision cN | --config v26.5.1|v26.5.2|v26.5.3 | --set key=value ...] [--json out.json] [--rows] [--dir KEPT_DIR]
    python tools/speech_audit.py RUN --lost before.json after.json  (v26.5.7: the real events of the first audit that the second does not repeat)
    python tools/speech_audit.py RUN --compare a.json b.json        (event diff of two audits, by time and text)

Run it in the Lab container (``docker exec rnd-lab-1 sh -c "cd /rnd && python tools/speech_audit.py ..."``). ``--config`` / ``--set`` re-run the
collision pass offline on the run (a new collision dir, read, and deleted again: nothing is left in the store). The audit needs the recording's
LiDAR (``lab.stages.lidar``); without it only the track / lane tests run. The labelling (``lab/stages/audit.py``, v26.5.6) is shared with the Lab's
``GET /api/runs/<id>/collisions/<cid>/audit``.

Truth per event (item at the frame nearest to the event, ``hazards.json``):

* **LiDAR depth of the item**: the LiDAR depth (``lidar.to_grid``, the depth grid) inside the item's outline: median ``zMed``, near edge (20th
  percentile) ``zNear``, share of covered cells. Used when the spoken item is within ``LIDAR_MAX_M`` (5.5 m), >= 8 cells and >= 30% of the outline
  are covered (a large outline whose far part is out of LiDAR range counts when >= 8 cells have returns).
* **confirmed track**: the item's image track sits in a world track that is trusted or has been seen >= 1 s (``age``), or the image track itself
  has been in the frames continuously for >= 1 s (a gap of > 0.5 s starts a new run).
* **LiDAR free space**: no LiDAR return in the base band (bottom 30% of the outline's rows, >= 40 cells) of an item said to be within 4.5 m
  while >= 30% of the cells of those rows have returns (the sensor works there).
* **real**: LiDAR within ``max(1 step, 20%)`` of the item's distance (``zMed`` or ``zNear``); without LiDAR coverage: confirmed track. In the lane
  (|lateral| <= laneHalf + 0.7 m, the lateral corrected to the LiDAR depth) or on a collision course (world track ``onCourse``), or a context item
  (role ``none`` / ``context``: beside by design).
* **wrong distance**: real item (LiDAR surface in its outline, confirmed track) but the distance is off by more than one step.
* **phantom**: no confirmed track and no LiDAR support, or LiDAR shows a surface far behind the item (> max(2 m, 50%) beyond its distance).
* **beside**: a danger / final event (a warning) for an item that is not in the lane and not on a collision course.
* **unknown**: no LiDAR coverage and the track is short (< 1 s) or absent.
* **surface**: phrases / beeps that are not about an object (crosswalk, curb, sidewalk blocked, crosswalk-in / out beeps).

A beep is one ``beeps`` episode; its label is the majority label of its tones (ties: the worst). ``real`` counts both bases; ``lidar`` of those is
the number backed by LiDAR depth (the rest by the track alone)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import engine.core.paths  # noqa: E402,F401  (loads src/engine before tests/ shadows it)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.stages.audit import CLASSES, audit, classify, lidar_stats, tally  # noqa: E402,F401  (the labelling lives in the Lab since v26.5.6)

# Named configs: every v26.5.2 / v26.5.3 feature off as dotted collision overrides (v26.5.3 = the shipped default).
OFF_53 = {"roles.nearHold.enabled": "off", "roles.sideHold.enabled": "off", "roles.peopleBeside.enabled": "off", "cells.mode": "off"}
OFF_52 = {"depth.lidar.mode": "off", "depth.mobile.objectFactor": 1.0}
CONFIGS = {"v26.5.3": {}, "v26.5.2": dict(OFF_53), "v26.5.1": {**OFF_53, **OFF_52}}


def render(name: str, a: dict[str, Any]) -> str:
    cols = ("total", *CLASSES, "lidarReal")
    lines = [f"{name:10} {'':7}" + "".join(f"{c:>9}" for c in cols)]
    for k in ("speech", "beeps"):
        lines.append(f"{name:10} {k:7}" + "".join(f"{a[k][c]:>9}" for c in cols))
    return "\n".join(lines)


def run_config(run_id: str, overrides: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Re-run the collision pass of ``run_id`` offline under ``overrides`` (dotted collision keys): (hazards, events). Nothing is written into the store (``tools/offline_pass.py``)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import offline_pass  # v26.5.7: in memory + a scratch dir, no collision id, run.json untouched

    with offline_pass.scratch(run_id, {"collision": overrides}, label="speech_audit") as p:
        return p.hazards, p.events


def _labels(text: str) -> set[str]:
    """The words of a phrase that name what it is about (no numbers, clock or step counts)."""
    import re

    t = re.sub(r"\bat [\d:]+( and [\d:]+)?", "", text)
    t = re.sub(r"\bin \d+( steps?)?", "", t)
    t = re.sub(r"[\d:·]+", "", t)
    skip = {"at", "in", "and", "steps", "step", "beeps", "center", "left", "right", "the", "a"}
    return {w for w in re.findall(r"[a-z\-]+", t) if w not in skip}


def lost_real(a: dict[str, Any], b: dict[str, Any], win: float = 1.0) -> dict[str, list[dict[str, Any]]]:
    """v26.5.7: the real events of audit ``a`` that audit ``b`` does not repeat (same type, a phrase about the same thing within ``win`` s: the
    distance, clock and step count may differ) and the wrong / phantom / beside events of ``b`` that ``a`` does not have, per type. A moved
    number is not a loss; a vanished warning is."""

    def match(r: dict[str, Any], rows: list[dict[str, Any]]) -> bool:
        lab = _labels(r["text"])
        return any(x["type"] == r["type"] and abs(x["t"] - r["t"]) <= win and (not lab or lab & _labels(x["text"])) for x in rows)

    out: dict[str, list[dict[str, Any]]] = {}
    for typ in ("speech", "beeps"):
        out[f"{typ}Lost"] = [r for r in a["rows"] if r["type"] == typ and r["cls"] == "real" and not match(r, b["rows"])]
        out[f"{typ}NewBad"] = [r for r in b["rows"] if r["type"] == typ and r["cls"] in ("wrong", "phantom", "beside") and not match(r, a["rows"])]
    return out


def parse_set(items: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items:
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def compare(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """Events only in ``a`` / only in ``b`` (same type, text within 0.7 s), one line each with the class."""
    out = []
    for x, y, tag in ((a, b, "-"), (b, a, "+")):
        for r in x["rows"]:
            if not any(s["type"] == r["type"] and abs(s["t"] - r["t"]) <= 0.7 and (r["type"] == "beeps" or s["text"] == r["text"]) for s in y["rows"]):
                out.append(f"{tag} {r['t']:8.1f} {r['type']:6} {r['cls']:8} {r['text']}")
    return sorted(out, key=lambda s: float(s[2:11]))


def set_args(argv: list[str]) -> list[str]:
    """Every ``key=value`` after any ``--set`` (v26.5.6: a repeated ``--set`` used to drop all but the last group)."""
    out: list[str] = []
    on = False
    for a in argv:
        if a.startswith("--"):
            on = a == "--set"
        elif on and "=" in a:
            out.append(a)
    return out


def main() -> None:
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        return
    if "--lost" in argv:  # v26.5.7: python tools/speech_audit.py RUN --lost before.json after.json
        k = argv.index("--lost")
        a, b = (json.load(open(p)) for p in argv[k + 1 : k + 3])
        for key, rows in lost_real(a, b).items():
            print(f"{key}: {len(rows)}")
            for r in rows:
                print(f"   {r['t']:8.1f} {r['cls']:8} {r['text'][:60]}")
        return
    if "--compare" in argv:
        k = argv.index("--compare")
        a, b = (json.load(open(p)) for p in argv[k + 1 : k + 3])
        print("\n".join(compare(a, b)))
        return
    run_id = argv[0]
    opt = {a: i for i, a in enumerate(argv) if a.startswith("--")}

    def val(flag: str) -> str | None:
        return argv[opt[flag] + 1] if flag in opt else None

    from lab import recordings
    from lab.stages import lidar as stage_lidar
    from lab.store import runs

    doc = runs.get_run(run_id)
    rec = recordings.get_recording(doc["request"]["recording"]) or {}
    reader = stage_lidar.open_reader(rec)
    if "--config" in opt:
        name = val("--config") or "v26.5.3"
        overrides = {**CONFIGS[name], **parse_set(set_args(argv))}
    elif "--set" in opt:
        name, overrides = "custom", parse_set(set_args(argv))
    else:
        name, overrides = val("--collision") or "c1", None
    if "--dir" in opt:  # v26.5.7: audit a pass kept by ``ground_lidar_check.py --keep DIR`` (hazards.json + events.json)
        name = val("--dir") or "."
        hz, ev = json.load(open(Path(name) / "hazards.json")), json.load(open(Path(name) / "events.json"))["events"]
    elif overrides is None:
        from lab import collisions

        cdir = collisions.collision_dir(run_id, name)
        hz, ev = json.load(open(cdir / "hazards.json")), json.load(open(cdir / "events.json"))["events"]
    else:
        hz, ev = run_config(run_id, overrides)
    res = audit(run_id, hz, ev, reader)
    res["config"] = {"name": name, "overrides": overrides}
    print(render(name, res))
    if "--rows" in opt:
        for r in res["rows"]:
            if r["cls"] not in ("real", "surface"):
                print(f"  {r['t']:8.1f} {r['type']:6} {r['cls']:8} {r['text'][:46]:46} d={r.get('d')} lat={r.get('lat')} z={r.get('zMed')} trk={r.get('track')}")
    if "--keep" in opt:  # the hazards / events of the pass, for a closer look
        json.dump({"hazards": hz, "events": ev}, open(val("--keep") or "keep.json", "w"))
    if "--json" in opt:
        json.dump(res, open(val("--json") or "audit.json", "w"), indent=1)


if __name__ == "__main__":
    main()
