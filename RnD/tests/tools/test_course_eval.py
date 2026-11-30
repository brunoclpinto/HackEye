"""tools/tracking/course_eval.py on a hand-made scene (v26.4.7 S1): a crossing walker on course, one passing at 2 m."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "tracking"
sys.path.insert(0, str(TOOLS))

import course_eval as ce  # noqa: E402
import extract_obs  # noqa: E402
import track_eval as te  # noqa: E402

from engine.tracking import offline  # noqa: E402

FPS = 6.0
DUR = 20.0
V = 1.2  # the user walks straight ahead: reference (x = V t, y = 0); Lab (x = 0, y = V t), heading 0
OBSERVED_S = 16.0  # the walkers are tracked from 0 to 16 s, so frames up to 8 s have the whole 8 s horizon
ROLES = dict(ce.ROLES_DEFAULTS)


def lab_pos_cross(t: float) -> tuple[float, float]:
    """Crosses the user's path (1 m/s sideways) and is at the user's position at t = 6 s."""
    return -6.0 + 1.0 * t, V * 6.0


def lab_pos_pass(t: float) -> tuple[float, float]:
    """Walks towards the user 2 m to the side (Lab east) and passes at 20 / 2.4 s."""
    return 2.0, 20.0 - V * t


def hz(track: int, pos: tuple[float, float], t: float, collision: bool, with_flag: bool) -> dict[str, Any]:
    d = {
        "trackId": track,
        "className": "person",
        "label": "person",
        "group": "moving",
        "moving": True,
        "source": "image",
        "role": "danger" if collision else "none",
        "bearingDeg": 0.0,
        "distanceM": pos[1] - V * t,
        "lateralM": pos[0],
        "depthM": pos[1] - V * t,
        "bbox": [0.1, 0.1, 0.2, 0.2],
    }
    if with_flag:
        d["collision"] = collision
    return d


def wt(wid: str, track: int, pos: tuple[float, float], vel: tuple[float, float], t: float, on: bool) -> dict[str, Any]:
    return {
        "id": wid, "class": "person", "family": "person", "group": "moving", "staticLike": False, "state": "seen",
        "imageTracks": [track], "trackId": track, "x": pos[0], "y": pos[1], "vx": vel[0], "vy": vel[1],
        "fwd": pos[1] - V * t, "right": pos[0], "speedMps": float(np.hypot(*vel)), "sigmaM": 0.2, "innovM": None,
        "trusted": True, "promoted": False, "onCourse": on,
    }  # fmt: skip


def scene(
    with_flag: bool = True, cross_flag: tuple[float, float] = (2.0, 5.0)
) -> tuple[dict[str, Any], np.ndarray, np.ndarray, np.ndarray]:
    frames = []
    for i in range(int(DUR * FPS)):
        t = i / FPS
        haz: list[dict[str, Any]] = []
        wts: list[dict[str, Any]] = []
        if t < OBSERVED_S:
            c1 = cross_flag[0] <= t <= cross_flag[1]  # the pass beeps for the crossing walker in this window
            c2 = 3.0 <= t <= 4.0  # ... and wrongly for the passing one
            haz.append(hz(30, lab_pos_cross(t), t, c1, with_flag))
            haz.append(hz(31, lab_pos_pass(t), t, c2, with_flag))
            wts.append(wt("W1", 30, lab_pos_cross(t), (1.0, 0.0), t, t < 6.0))
            wts.append(wt("W2", 31, lab_pos_pass(t), (0.0, -V), t, False))
        frames.append({"t": t, "ego": {"speedMps": V, "scale": 1.0}, "hazards": haz, "worldTracks": wts})
    pose = np.array([[0.0, V * f["t"], 0.0] for f in frames])
    ref_t = np.arange(0.0, DUR + 1, 0.5)
    ref_xy = np.stack([V * ref_t, np.zeros(len(ref_t))], axis=1)
    return {"frames": frames}, pose, ref_t, ref_xy


def labels_of(obs: dict[str, Any], ref_t: np.ndarray, ref_xy: np.ndarray) -> te.Labels:
    arrays = offline.build_tracks_ref(obs, ref_t, ref_xy, np.zeros(len(ref_t)))
    arrays["meta"] = np.array(json.dumps({"recording": "synthetic"}))

    class Z:
        files = list(arrays)

        def __getitem__(self, k: str) -> Any:
            return arrays[k]

    return te.Labels(Z())


def run(with_flag: bool = True, **kw: Any) -> tuple[dict[str, Any], ce.Acc]:
    doc, pose, ref_t, ref_xy = scene(with_flag, **kw)
    obs = extract_obs.extract_doc(doc, pose, np.array([f["t"] for f in doc["frames"]]))
    if not with_flag:  # an obs-v1 file written before v26.4.7 has none of the decision keys
        for k in ("hCollision", "hUrgency", "hClosing", "hLatVel", "wOnCourse", "wCpaM", "wCpaS", "wTtcS"):
            del obs[k]
    acc = ce.Acc()
    acc.add(obs, labels_of(obs, ref_t, ref_xy), ref_t, ref_xy, ROLES, 0.9, 8.0)
    return acc.summary(), acc


def test_two_movers_and_truth() -> None:
    s, _ = run()
    assert s["moverObjects"] == 2
    assert s["rows"]["trueReal"] > 10 and s["rows"]["validReal"] > s["rows"]["trueReal"]
    # the crossing walker is on the real course; the walker passing at 2 m never is, so every true frame is the first one's
    assert s["real"]["image"]["frames"]["fn"] + s["real"]["image"]["frames"]["tp"] == s["rows"]["trueReal"]
    assert s["real"]["image"]["frames"]["scored"] == s["rows"]["validReal"]


def test_image_decisions_hit_with_latency_and_one_false_run() -> None:
    s, _ = run()
    img = s["real"]["image"]
    assert img["episodes"]["n"] == 1 and img["episodes"]["hit"] == 1 and img["episodes"]["recall"] == 1.0
    assert abs(img["episodes"]["latencyS"]["median"] - 2.0) < 0.2  # the episode starts at 0 s, the first beep at 2 s
    assert 3.0 < img["episodes"]["warnS"]["median"] < 5.0  # about 4 s of warning before the meeting
    assert img["decisionRuns"] == {"n": 2, "false": 1}  # the beeps for the walker passing at 2 m are the false one
    assert img["falseBeepsPerMin"] > 0
    assert 0.0 < img["frames"]["recall"] < 1.0 and 0.0 < img["frames"]["precision"] < 1.0


def test_no_beep_misses_the_episode() -> None:
    s, _ = run(cross_flag=(20.0, 21.0))
    img = s["real"]["image"]
    assert img["episodes"]["hit"] == 0 and img["episodes"]["latencyS"]["median"] is None
    assert img["frames"]["tp"] == 0


def test_world_tracks_on_course_recomputed_from_the_track() -> None:
    s, _ = run()
    w = s["real"]["world"]
    assert w["episodes"]["hit"] == 1 and w["frames"]["recall"] > 0.8  # a correct constant-velocity track
    assert w["frames"]["precision"] > 0.8 and w["decisionRuns"]["false"] == 0  # the 2 m pass is not on course
    assert s["real"]["worldTrusted"]["frames"]["tp"] == w["frames"]["tp"]


def test_world_on_course_recomputed_for_old_obs_files() -> None:
    new, _ = run(with_flag=True)
    old, _ = run(with_flag=False)
    assert old["real"]["world"]["frames"] == new["real"]["world"]["frames"]


def test_replay_proxy_when_the_obs_has_no_flag() -> None:
    s, _ = run(with_flag=False, cross_flag=(5.2, 5.8))
    assert "proxy" in s["imageSource"]
    img = s["real"]["image"]
    assert img["frames"]["tp"] > 0  # closing 2.2 m/s, sideways under the dead band: |lateral| decides
    s2, _ = run(with_flag=True)
    assert s2["imageSource"] == "obs hCollision"


def test_straight_truth_ignores_the_users_turn() -> None:
    doc, pose, ref_t, ref_xy = scene()
    turn = ref_t > 2.0
    lab = labels_of(extract_obs.extract_doc(doc, pose, np.array([f["t"] for f in doc["frames"]])), ref_t, ref_xy)
    ref_xy = ref_xy.copy()  # the labels keep the straight walk; only the scored reference path turns
    ref_xy[turn, 0] = V * 2.0  # the real user stops and walks sideways after 2 s, away from the crossing point
    ref_xy[turn, 1] = V * (ref_t[turn] - 2.0)
    obs = extract_obs.extract_doc(doc, pose, np.array([f["t"] for f in doc["frames"]]))
    acc = ce.Acc()
    acc.add(obs, lab, ref_t, ref_xy, ROLES, 0.9, 8.0)
    s = acc.summary()
    assert s["rows"]["trueReal"] == 0 and s["rows"]["trueStraight"] >= 10


def test_cli_on_a_collision_dir(tmp_path: Path) -> None:
    doc, pose, ref_t, ref_xy = scene()
    cdir = tmp_path / "c1"
    cdir.mkdir()
    (cdir / "hazards.json").write_text(json.dumps(doc))
    np.savez(cdir / "worldmap.npz", pose=pose, t=np.array([f["t"] for f in doc["frames"]]))
    obs = te.load_obs(cdir)
    lab = offline.build_tracks_ref(obs, ref_t, ref_xy, np.zeros(len(ref_t)))
    lab["meta"] = np.array(json.dumps({"recording": "synthetic"}))
    np.savez(tmp_path / "lab.npz", **lab)
    ref = tmp_path / "ref" / "synthetic" / "reference"
    ref.mkdir(parents=True)
    np.savez(ref / "track.npz", t=ref_t, xy=ref_xy)
    out = tmp_path / "o.json"
    args = [
        "--hazards",
        str(cdir),
        "--labels",
        str(tmp_path / "lab.npz"),
        "--reference-dir",
        str(tmp_path / "ref"),
        "--json",
        str(out),
    ]
    assert ce.main(args) == 0
    run_doc = json.loads(out.read_text())["run"]
    assert run_doc["real"]["image"]["episodes"]["hit"] == 1
    assert run_doc["imageSource"] == "obs hCollision"
