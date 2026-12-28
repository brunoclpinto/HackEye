"""v26.6.5: the rule review of the R8 time-offset change. Every phrase / beep that changes when the IMU / video clock offset goes from
the shipped (-0.10 s yaw, -0.025 s pitch) to 0.0 is judged against the truth: BETTER / WORSE / SAME-QUALITY / UNKNOWN.

    python tools/ab/r8_review.py [--out /debug/lab/calib] [--truth /debug/lab/calib/truth] [--windows NAME ...]
        [--label r8_rule_review] [--old JSON] [--new JSON] [--with-arpose]

v26.6.6: any two config variants: ``--old`` / ``--new`` are JSON dicts of dotted collision keys (defaults: the R8 offset change as above);
``--label`` names the output (``<out>/<label>.{json,md}``). The v26.6.6 GPS speed run:
``--label v2666_gps_speed --old '{"ego.gps.speedFrom": "doppler"}' --new '{"ego.gps.speedFrom": "position"}'``.

v26.6.8: a key ``worldmap.<key>`` goes to the worldmap overrides (``--new '{"worldmap.poseFrom": "arkit"}'``).

v26.6.7: ``--with-arpose`` adds the recording's ARKit pose arrays (``arpose*``, from ``/media/<rec>/<rec>.telemetry.jsonl``) to the fixture
sensors (the fixtures are cut with ``--no-arkit``), so ``ego.poseSource`` "arkit" can be judged: ``--label v2667_arkit_pose --with-arpose
--old '{"ego.poseSource": "legacy"}' --new '{"ego.poseSource": "arkit"}'``. Windows of a recording without ARKit are unchanged.

Input: the iPhone rule windows (``tests/iphone_rules.WINDOWS`` + ``iphone0014_review1-5``, 21 windows of the fixtures), each replayed
twice through ``tests/replay.py``: the shipped config (``old``) and the same config with ``ego.imu.timeOffsetS`` /
``mobileTimeOffsetS`` / ``ego.position.timeOffsetS`` = 0 (``new``). It needs the config keys the old code still has: run it BEFORE
``mobileTimeOffsetS`` is deleted. Output ``<out>/r8_rule_review.{json,md}``.

The truth of an event is the truth of the item it is about, at the event's time (``item_truth``):

* **direct**: the fixture's LiDAR grid of the frame (the same ``lab.stages.lidar.to_grid`` map ``arkit_truth.LidarTruth`` reads) in the item's
  box: its distance D (median of the lowest rows), its bearing, and its lateral offset ``L = D sin(bearing - psi_w)`` from the walking axis
  (``psi_w`` = the ARKit travel bearing - camera yaw of ``arkit_truth``; 0 on a recording without ARKit);
* **hindsight** (static items, ARKit walks): when the item is beyond the LiDAR reach at the event, the first frames (<= 12 s later) where it is
  measured give its world position through the ARKit pose (camera position + D along yaw + bearing); that position seen from the ARKit pose at
  the event time gives D, bearing and L at the event.

An event's badness ``b = max(|d_claim - D| / max(0.3 D, 1 m), lane_excess / 0.75 m)``: ``d_claim`` is the engine's own distance of the item at the
frame (the number the steps are made of), ``lane_excess`` = how far the truth lateral lies outside the lane half width (only for the roles that
say "in your way": danger / final). ``b <= 1`` GOOD, ``<= 2`` MARGINAL, else BAD; no truth = UNKNOWN. Verdicts of a change: a text change /
time shift compares the old and the new event (both judged at their own time and item), SAME-QUALITY when both are in the same class and
``|db| < 0.5``; a removed event is BETTER when it was BAD, WORSE when it was GOOD; an added one BETTER when GOOD, WORSE when BAD; MARGINAL alone
and everything without truth is UNKNOWN.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import engine.core.paths  # noqa: E402,F401  (loads src/engine before tests/ shadows it)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import arkit_truth as truth_mod  # noqa: E402

Arr = np.ndarray[Any, Any]

OLD_KEYS: dict[str, Any] = {}
NEW_KEYS = {"ego.imu.timeOffsetS": 0.0, "ego.imu.mobileTimeOffsetS": 0.0, "ego.position.timeOffsetS": 0.0}
TITLE = "timeOffsetS -0.10 / -0.025 -> 0.0"
DANGER_ROLES = ("danger", "final")
PAIR_SAME_TEXT_S = 3.0  # the same phrase counts as the same event within this
PAIR_SAME_TRACK_S = 2.0
SAME_T_EPS = 0.05  # a row at the same time with the same text did not change
HINDSIGHT_S = 12.0
MAX_LIDAR_M = 7.0  # ARKit LiDAR measures to about 5 m; the cells beyond are sparse
MIN_COVER = 0.15
DIST_TOL_FRAC, DIST_TOL_MIN_M, LANE_TOL_M, LANE_MARGIN_M = 0.3, 1.0, 0.75, 0.25
GOOD_B, MARGINAL_B, SAME_DB = 1.0, 2.0, 0.5
VERDICTS = ("BETTER", "WORSE", "SAME-QUALITY", "UNKNOWN")


def wrap_deg(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


class Ark:
    """The ARKit truth of a walk (``arkit_truth`` npz) at a time: x, z, yaw (deg), psi_w (deg, 20 s median)."""

    def __init__(self, path: Path) -> None:
        self.z = truth_mod.load(path)
        self.t = self.z["t"]

    def at(self, t: float) -> dict[str, float] | None:
        i = int(np.clip(np.searchsorted(self.t, t), 0, len(self.t) - 1))
        if i > 0 and abs(self.t[i - 1] - t) < abs(self.t[i] - t):
            i -= 1
        if abs(self.t[i] - t) > 0.2 or not np.isfinite(self.z["yaw"][i]):
            return None
        psi = float(self.z["psi_w20"][i])
        return {"x": float(self.z["x"][i]), "z": float(self.z["z"][i]), "yaw": float(self.z["yaw"][i]),
                "psi_w": psi if math.isfinite(psi) else 0.0}


def frame_index(times: Arr, t: float) -> int:
    i = int(np.clip(np.searchsorted(times, t), 0, len(times) - 1))
    if i > 0 and abs(times[i - 1] - t) < abs(times[i] - t):
        i -= 1
    return i


class Window:
    """One replayed fixture window: the hazards by frame and track, the LiDAR grids, the truth sources."""

    def __init__(self, name: str, key: str, doc: dict[str, Any], z: Any, hfov: float, ark: Ark | None) -> None:
        self.name, self.key, self.doc, self.hfov, self.ark = name, key, doc, hfov, ark
        self.frames = doc["frames"]
        self.ft = np.array([f["t"] for f in self.frames])
        self.by_track = [{h["trackId"]: h for h in f["hazards"]} for f in self.frames]
        self.lidar = z[f"{key}_lidar"] if f"{key}_lidar" in z.files else None
        self.lidar_ok = z[f"{key}_lidar_ok"] if f"{key}_lidar_ok" in z.files else None
        self.zt = z[f"{key}_t"]
        self.half_w = float((doc.get("settings") or {}).get("laneHalfWidthM", 0.75))

    def grid(self, i: int) -> Arr | None:
        if self.lidar is None or self.lidar_ok is None:
            return None
        k = frame_index(self.zt, float(self.ft[i]))
        return self.lidar[k].astype(np.float32) if abs(self.zt[k] - self.ft[i]) < 0.07 and self.lidar_ok[k] else None

    def direct(self, i: int, tid: int) -> dict[str, Any] | None:
        h = self.by_track[i].get(tid)
        if h is None or not h.get("bbox"):
            return None
        a = self.ark.at(float(self.ft[i])) if self.ark else None
        psi = a["psi_w"] if a else 0.0
        t = truth_mod.item_truth(self.grid(i), h["bbox"], self.hfov, psi)
        if t is None or t["cover"] < MIN_COVER or t["distance"] > MAX_LIDAR_M:
            return None
        return {**t, "source": "lidar", "claim_m": h.get("distanceM"), "claim_lat": h.get("lateralM"), "moving": bool(h.get("moving"))}

    def hindsight(self, i: int, tid: int) -> dict[str, Any] | None:
        h = self.by_track[i].get(tid)
        if self.ark is None or h is None or h.get("moving"):
            return None
        a0 = self.ark.at(float(self.ft[i]))
        if a0 is None:
            return None
        pts = []
        for j in range(i + 1, len(self.frames)):
            if self.ft[j] - self.ft[i] > HINDSIGHT_S:
                break
            d = self.direct(j, tid)
            aj = self.ark.at(float(self.ft[j]))
            if d is None or aj is None:
                continue
            th = math.radians(aj["yaw"] + d["bearing"])
            pts.append((aj["x"] + d["distance"] * math.sin(th), aj["z"] - d["distance"] * math.cos(th)))
            if len(pts) >= 3:
                break
        if not pts:
            return None
        px, pz = float(np.median([p[0] for p in pts])), float(np.median([p[1] for p in pts]))
        vx, vz = px - a0["x"], pz - a0["z"]
        dist = math.hypot(vx, vz)
        b = wrap_deg(math.degrees(math.atan2(vx, -vz)) - a0["yaw"])
        return {"distance": dist, "bearing": b, "lateral": dist * math.sin(math.radians(b - a0["psi_w"])), "cover": 1.0,
                "source": "lidar+arkit", "claim_m": h.get("distanceM"), "claim_lat": h.get("lateralM"), "moving": False}

    def truth(self, t: float, tid: int | None) -> dict[str, Any] | None:
        if tid is None or not len(self.ft):
            return None
        i0 = frame_index(self.ft, t)
        for i in (i0, i0 - 1, i0 + 1):
            if 0 <= i < len(self.frames) and tid in self.by_track[i]:
                return self.direct(i, tid) or self.hindsight(i, tid)
        return None


def badness(role: str, tr: dict[str, Any], half_w: float) -> float:
    d = tr["claim_m"]
    if d is None:
        return float("nan")
    b = abs(d - tr["distance"]) / max(DIST_TOL_FRAC * tr["distance"], DIST_TOL_MIN_M)
    if role in DANGER_ROLES:  # "in your way": the lane (plus a margin) must hold the item
        excess = max(0.0, abs(tr["lateral"]) - (half_w + LANE_MARGIN_M))
        b = max(b, excess / LANE_TOL_M)
    return float(b)


def judge_event(win: Window, ev: dict[str, Any]) -> dict[str, Any]:
    """Quality of one event row (``t``, ``type``, ``role``, ``trackId``): the truth, its badness and class."""
    tr = win.truth(float(ev["t"]), ev.get("trackId"))
    out: dict[str, Any] = {"t": ev["t"], "text": ev["text"], "role": ev.get("role", ""), "trackId": ev.get("trackId")}
    if tr is None:
        return {**out, "cls": "UNKNOWN", "b": None, "truth": None}
    b = badness(str(ev.get("role", "")), tr, win.half_w)
    if not math.isfinite(b):
        return {**out, "cls": "UNKNOWN", "b": None, "truth": None}
    cls = "GOOD" if b <= GOOD_B else "MARGINAL" if b <= MARGINAL_B else "BAD"
    return {**out, "cls": cls, "b": round(b, 2),
            "truth": {"source": tr["source"], "distance": round(tr["distance"], 2), "lateral": round(tr["lateral"], 2),
                      "bearing": round(tr["bearing"], 1), "claim_m": tr["claim_m"], "claim_lat": tr["claim_lat"]}}


def compare(old: dict[str, Any] | None, new: dict[str, Any] | None) -> str:
    """The verdict of one change from the judged old / new event (None = no such event)."""
    if old is not None and new is not None:
        if old["cls"] == "UNKNOWN" or new["cls"] == "UNKNOWN":
            return "UNKNOWN"
        if old["cls"] == new["cls"] and abs(old["b"] - new["b"]) < SAME_DB:
            return "SAME-QUALITY"
        if old["cls"] == "GOOD" and new["cls"] == "GOOD":
            return "SAME-QUALITY"
        return "BETTER" if new["b"] < old["b"] else "WORSE"
    if old is not None:  # removed
        return {"BAD": "BETTER", "GOOD": "WORSE"}.get(old["cls"], "UNKNOWN")
    if new is not None:  # added
        return {"GOOD": "BETTER", "BAD": "WORSE"}.get(new["cls"], "UNKNOWN")
    return "UNKNOWN"


def rows_of(ev: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in ev["events"] if e["type"] != "tone"]


def pair_rows(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]]:
    """The changes between two event lists: (kind, old row, new row) with kind ``shifted`` (same text, another time), ``text`` (the
    same track, another phrase), ``removed`` (old only), ``added`` (new only). Rows that did not change are dropped."""
    to, tn = list(range(len(old))), list(range(len(new)))
    out: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = []
    # 1. identical rows at the same time: unchanged
    for i in list(to):
        for j in list(tn):
            a, b = old[i], new[j]
            if a["type"] == b["type"] and a["text"] == b["text"] and abs(a["t"] - b["t"]) < SAME_T_EPS:
                to.remove(i)
                tn.remove(j)
                break
    # 2. the same text at another time
    cand = sorted(((abs(old[i]["t"] - new[j]["t"]), i, j) for i in to for j in tn
                   if old[i]["type"] == new[j]["type"] and old[i]["text"] == new[j]["text"]
                   and abs(old[i]["t"] - new[j]["t"]) <= PAIR_SAME_TEXT_S))
    for _d, i, j in cand:
        if i in to and j in tn:
            to.remove(i)
            tn.remove(j)
            out.append(("shifted", old[i], new[j]))
    # 3. the same track and type, another phrase
    cand = sorted(((abs(old[i]["t"] - new[j]["t"]), i, j) for i in to for j in tn
                   if old[i]["type"] == new[j]["type"] and old[i].get("trackId") is not None
                   and old[i].get("trackId") == new[j].get("trackId") and abs(old[i]["t"] - new[j]["t"]) <= PAIR_SAME_TRACK_S))
    for _d, i, j in cand:
        if i in to and j in tn:
            to.remove(i)
            tn.remove(j)
            out.append(("text", old[i], new[j]))
    out += [("removed", old[i], None) for i in to]
    out += [("added", None, new[j]) for j in tn]
    out.sort(key=lambda r: (r[1] or r[2])["t"])  # type: ignore[index]
    return out


def _with(overrides: dict[str, Any], keys: dict[str, Any]) -> dict[str, Any]:
    """The fixture's own overrides (``{"collision": {...}, "worldmap": {...}}``) plus the collision ``keys``."""
    wm = {k[len("worldmap."):]: v for k, v in keys.items() if k.startswith("worldmap.")}  # v26.6.8: worldmap keys
    col = {k: v for k, v in keys.items() if not k.startswith("worldmap.")}
    out = {**overrides, "collision": {**(overrides.get("collision") or {}), **col}}
    if wm:
        out["worldmap"] = {**(overrides.get("worldmap") or {}), **wm}
    return out


WITH_ARPOSE = False
_ARPOSE: dict[str, dict[str, Any]] = {}


def _arpose_sensors(rec: str, key: str, z: Any) -> dict[str, Any] | None:
    """The fixture sensors plus the recording's ``arpose*`` arrays and ``planes`` (v26.6.9) (None when the recording has no ARKit lines)."""
    from engine.egosignals import iphone
    from tests.replay import fixture_sensors

    if rec not in _ARPOSE:
        sens = iphone.extract(f"/media/{rec}/{rec}.telemetry.jsonl") if rec else None
        _ARPOSE[rec] = {k: v for k, v in (sens or {}).items() if k.startswith("arpose") or k == "planes"}
    if not _ARPOSE[rec]:
        return None
    base = fixture_sensors(z, key)
    return None if base is None else {**base, **_ARPOSE[rec]}


def review_window(name: str, key: str, ark_dir: Path) -> list[dict[str, Any]]:
    from tests.replay import load_fixture, replay

    meta, z = load_fixture(name)
    ov = meta.get("overrides", {})
    rec = (meta.get("sensorsMeta") or {}).get("recording", "")
    sens = _arpose_sensors(rec, key, z) if WITH_ARPOSE else None
    with contextlib.redirect_stderr(io.StringIO()):
        _m, doc_o, ev_o = replay(name, window=key, overrides=_with(ov, OLD_KEYS), sensors=sens)
        _m, doc_n, ev_n = replay(name, window=key, overrides=_with(ov, NEW_KEYS), sensors=sens)
    ap = ark_dir / f"{rec}.npz"
    ark = Ark(ap) if ap.exists() else None
    hfov = float(((meta.get("sensorsExtras") or {}).get("lens") or {}).get("hfovDeg") or meta.get("headerHfovDeg") or 65.0)
    wo, wn = Window(name, key, doc_o, z, hfov, ark), Window(name, key, doc_n, z, hfov, ark)
    rows = []
    for kind, o, n in pair_rows(rows_of(ev_o), rows_of(ev_n)):
        jo = judge_event(wo, o) if o is not None else None
        jn = judge_event(wn, n) if n is not None else None
        rows.append({"window": f"{name}/{key}", "kind": kind, "t_old": o["t"] if o else None, "t_new": n["t"] if n else None,
                     "old": o["text"] if o else None, "new": n["text"] if n else None, "verdict": compare(jo, jn),
                     "evidence": {"old": jo, "new": jn}, "arkit": ark is not None})
    return rows


def window_list() -> list[tuple[str, str]]:
    from tests.iphone_rules import WINDOWS
    from tests.replay import load_fixture

    names = [*WINDOWS, *(f"iphone0014_review{i}" for i in range(1, 6))]
    return [(n, w["key"]) for n in names for w in load_fixture(n)[0]["windows"]]


def to_markdown(rows: list[dict[str, Any]], counts: dict[str, Any]) -> str:
    L = [f"# Rule review: {TITLE}", "",
         f"changed rows: {len(rows)}; " + ", ".join(f"{v} {counts['total'][v]}" for v in VERDICTS), "",
         "| window | BETTER | WORSE | SAME-QUALITY | UNKNOWN | rows |", "|---|---|---|---|---|---|"]
    for w, c in counts["windows"].items():
        L.append(f"| {w} | " + " | ".join(str(c[v]) for v in VERDICTS) + f" | {sum(c.values())} |")
    L += ["", "By kind: " + ", ".join(f"{k}: " + "/".join(f"{v[x]}" for x in VERDICTS) for k, v in counts["kinds"].items())
          + "  (BETTER/WORSE/SAME-QUALITY/UNKNOWN)", "",
          "| window | kind | t old -> new | old -> new | verdict | evidence (truth D / L m; claim m; badness) |", "|---|---|---|---|---|---|"]
    for r in rows:
        def ev(j: dict[str, Any] | None) -> str:
            if not j:
                return "-"
            t = j.get("truth")
            return "no truth" if not t else f"{t['source']} D {t['distance']} L {t['lateral']}; claim {t['claim_m']}; b {j['b']} {j['cls']}"
        f = lambda v: "-" if v is None else f"{v:.1f}"  # noqa: E731
        L.append(f"| {r['window']} | {r['kind']} | {f(r['t_old'])} -> {f(r['t_new'])} | {r['old'] or '-'} -> {r['new'] or '-'} | "
                 f"{r['verdict']} | old: {ev(r['evidence']['old'])}; new: {ev(r['evidence']['new'])} |")
    return "\n".join(L) + "\n"


def tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"total": dict.fromkeys(VERDICTS, 0), "windows": {}, "kinds": {}}
    for r in rows:
        out["total"][r["verdict"]] += 1
        out["windows"].setdefault(r["window"], dict.fromkeys(VERDICTS, 0))[r["verdict"]] += 1
        out["kinds"].setdefault(r["kind"], dict.fromkeys(VERDICTS, 0))[r["verdict"]] += 1
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="/debug/lab/calib")
    ap.add_argument("--truth", default="/debug/lab/calib/truth")
    ap.add_argument("--windows", nargs="*", default=None, help="fixture names (default: all)")
    ap.add_argument("--label", default="r8_rule_review", help="output file stem")
    ap.add_argument("--old", default=None, help="JSON dotted collision keys of the old variant (default: none = the shipped config)")
    ap.add_argument("--new", default=None, help="JSON dotted collision keys of the new variant (default: the R8 offsets = 0)")
    ap.add_argument("--with-arpose", action="store_true", help="add the recording's arpose arrays to the fixture sensors (v26.6.7)")
    a = ap.parse_args(argv)
    global OLD_KEYS, NEW_KEYS, TITLE, WITH_ARPOSE
    WITH_ARPOSE = a.with_arpose
    if a.old is not None:
        OLD_KEYS = json.loads(a.old)
    if a.new is not None:
        NEW_KEYS = json.loads(a.new)
    if a.old is not None or a.new is not None:
        TITLE = f"{OLD_KEYS} -> {NEW_KEYS}"
    rows: list[dict[str, Any]] = []
    for name, key in window_list():
        if a.windows and name not in a.windows:
            continue
        r = review_window(name, key, Path(a.truth))
        print(f"{name}/{key}: {len(r)} changed rows", flush=True)
        rows += r
    counts = tally(rows)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / f"{a.label}.json").write_text(json.dumps({"counts": counts, "rows": rows}, indent=1, default=float))
    (Path(a.out) / f"{a.label}.md").write_text(to_markdown(rows, counts))
    print(json.dumps(counts["total"]))


if __name__ == "__main__":
    main()
