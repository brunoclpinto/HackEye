"""v26.6.0: tools that must cope with frame-list runs (no ``fps`` of their own, ``start`` > 0), and the app-parity gate tool."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools" / "ab"


def _load(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sensor_ab = _load("sensor_ab")
hkm_maps = _load("hkm_maps")
app_parity = _load("app_parity")


def _run(root: Path, rid: str, rec: str, **req) -> None:  # type: ignore[no-untyped-def]
    (root / rid / "collisions" / "c1").mkdir(parents=True)
    (root / rid / "collisions" / "c1" / "hazards.json").write_text("{}")
    (root / rid / "collisions" / "c1" / "events.json").write_text('{"events": []}')
    request = {"recording": rec, "depth": "hkm", "start": 0.0, "end": 100.0, "fps": 6.0, **req}
    (root / rid / "run.json").write_text(json.dumps({"status": "done", "createdAt": f"2026-12-{int(rid[-2:]):02d}", "request": request}))


def test_sensor_ab_default_runs_accepts_a_frame_list_run(tmp_path: Path) -> None:
    num = next(iter(sensor_ab.V26520_RUNS))
    rec = f"Chest-x-iphone-{num}"
    _run(tmp_path, "run0000001", rec)  # 6 fps run from 0
    _run(tmp_path, "run0000002", rec, start=0.07, fps=3.2, frameTimes=[0.07, 0.4], frameTimesFrom="a.timings.jsonl")
    got = sensor_ab.default_runs(tmp_path)
    assert got[num] == "run0000002"  # the later finished run wins; its start is 0.07, not 0
    _run(tmp_path, "run0000003", rec, start=40.0)  # a ranged run is still not a truth run
    assert sensor_ab.default_runs(tmp_path)[num] == "run0000002"


def test_hkm_maps_ticks_without_fps() -> None:
    assert hkm_maps.ticks_of({"start": 0.07, "end": 1.0, "frameTimes": [0.07, 0.4, 0.9]}) == [0.07, 0.4, 0.9]
    assert hkm_maps.ticks_of({"start": 1.0, "end": 2.0, "fps": 2.0}) == [1.0, 1.5]
    assert len(hkm_maps.ticks_of({"start": 0.0, "end": 1.0})) == 6  # no fps at all: 6


@pytest.mark.parametrize(
    "a, b, cls",
    [
        ("pole at 12 in 3", "pole at 12 in 3", "same"),
        ("pole at 12 in 3", "pole at 12 in 12", "steps"),
        ("wall blocking at 12:45 in 1 step, continues 11:15", "wall blocking at 12:45 in 4 steps, continues 11:15", "steps"),
        ("curb at 12 in 7, obstacle at 11:45 in 5", "curb at 12 in 8, obstacle at 11:45 in 2", "steps"),
        ("pole at 12 in 3", "pole at 12:15 in 3", "steps"),
        ("wall blocking at 1 in 1 step, continues 11", "wall blocking at 12:45 in 1 step, continues 11:15", "steps"),
        ("pole at 12 in 3", "pole at 12:30 in 3", "text"),
        ("cyclist approaching at 12", "cyclist approaching at 12:15", "steps"),
        ("pole at 12 in 3", "tree at 12 in 3", "text"),
    ],
)
def test_classify_step_only_changes(a: str, b: str, cls: str) -> None:
    assert app_parity.classify(a, b) == cls


def test_speech_parity_share_tones_and_differences() -> None:
    sp = lambda t, a, b=None: {"t": t, "type": "speech", "text": a} if b is None else {"t": t, "type": "speech", "a": {"text": a}, "b": {"text": b}}  # noqa: E731
    events = {
        "same": 9,  # mixes speech and beeps: the share must not use it
        "changed": [
            {**sp(1.0, "x at 12 in 3", "x at 12 in 5"), "type": "speech"},
            {**sp(2.0, "x at 12 in 3", "x at 1 in 3"), "type": "speech"},
            {"t": 3.0, "type": "beeps", "a": {"text": "beeps a"}, "b": {"text": "soft b"}},
        ],
        "onlyA": [sp(4.0, "y at 12 in 3"), {"t": 5.0, "type": "beeps", "text": "beeps"}],
        "onlyB": [sp(6.0, "z at 12 in 3")],
    }
    s = app_parity.speech_parity(events, app_speech=10)
    assert (s["same"], s["changedStepsOnly"], s["changedText"], s["onlyApp"], s["onlyLab"]) == (7, 1, 1, 1, 1)
    assert s["share"] == pytest.approx(0.8)
    d = app_parity.differences(events)
    assert [r["t"] for r in d] == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    assert [r["class"] for r in d] == ["steps", "text", "beeps", "onlyApp", "onlyApp", "onlyLab"]
    assert app_parity.tone_ratio(100, 95)["ok"] and not app_parity.tone_ratio(100, 80)["ok"]
    assert app_parity.tone_ratio(0, 5)["ratio"] is None


def test_find_run_picks_the_latest_frame_list_run(tmp_path: Path) -> None:
    _run(tmp_path, "run0000001", "r1")  # fixed rate: not a frame-list run
    _run(tmp_path, "run0000002", "r1", frameTimesFrom="a.timings.jsonl", frameTimes=[0.1])
    _run(tmp_path, "run0000005", "r1", frameTimesFrom="a.timings.jsonl", frameTimes=[0.1])
    _run(tmp_path, "run0000009", "r2", frameTimesFrom="a.timings.jsonl", frameTimes=[0.1])
    assert app_parity.find_run("r1", tmp_path, "c1") == "run0000005"
    assert app_parity.find_run("r1", tmp_path, "c1", "run0000001") == "run0000001"
    with pytest.raises(SystemExit):
        app_parity.find_run("r3", tmp_path, "c1")
