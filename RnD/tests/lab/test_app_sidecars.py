"""HKA26.2 L2 (v26.5.22): the app's sidecars in the Lab.

Covers discovery, the iphone reader's ARKit keys, the live / timings readers, the app-vs-Lab compare, the cost view and
reviews of app events (``source: "app"``).

Fixtures: ``tests/fixtures/app_sidecars/`` (two linked parts of one session; part 2 is an ARKit recording whose
sidecars were cut off without an ``end`` line and whose timings end in a truncated line)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from engine.egosignals import iphone
from lab import analysis, recordings, reviews, server
from lab.features import appsidecars

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "app_sidecars"
P1, P2 = "Walk-center-iphone-0001", "Walk-center-iphone-0002"
T1, T2 = 1000.0, 1012.0
RUN = "0123456789ab"


def _video(path: Path, frames: int = 120) -> None:
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")  # type: ignore[attr-defined]
    w = cv2.VideoWriter(str(path), fourcc, 10.0, (64, 48))
    for _ in range(frames):
        w.write(np.zeros((48, 64, 3), np.uint8))
    w.release()


@pytest.fixture
def media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    m = tmp_path / "media"
    shutil.copytree(FIX, m)
    for name in (P1, P2):
        _video(m / name / f"{name}.avi")
    monkeypatch.setattr(recordings, "MEDIA_DIR", m)
    for mod in (analysis, recordings, reviews):
        monkeypatch.setattr(mod, "LAB_DIR", tmp_path / "lab")
    monkeypatch.setattr(analysis, "_active", {})
    return m


def _rec(rid: str) -> dict[str, Any]:
    r = recordings.get_recording(rid)
    assert r is not None
    rec: dict[str, Any] = r
    return rec


# ---- discovery -----------------------------------------------------------------------------------


def test_sidecars_and_arkit_are_discovered_per_part(media: Path) -> None:
    a, b = _rec(P1), _rec(P2)
    assert a["timings"] == str(media / P1 / f"{P1}.timings.jsonl")
    assert a["live"] == str(media / P1 / f"{P1}.live.jsonl")
    assert a["depthSensor"] is None
    assert b["depthSensor"] == "arkit"
    assert b["timings"].endswith(f"{P2}.timings.jsonl") and b["live"].endswith(f"{P2}.live.jsonl")
    assert (
        a["segment"]["nextId"] == P2 and b["segment"]["prevId"] == P1
    )  # the parts are linked through the header's segment


def test_a_recording_without_sidecars_has_none(media: Path) -> None:
    for ext in ("timings", "live"):
        (media / P1 / f"{P1}.{ext}.jsonl").unlink()
    a = _rec(P1)
    assert a["timings"] is None and a["live"] is None


# ---- the iphone reader ---------------------------------------------------------------------------


def test_arkit_lines_give_arpose_and_planes(media: Path) -> None:
    s = iphone.extract(str(media / P2 / f"{P2}.telemetry.jsonl"))
    assert s is not None
    assert s["arpose_t"].tolist() == pytest.approx([0.0, 0.5, 1.0])  # relative to firstFrameHostT
    assert s["arpose"].shape == (3, 4, 4)
    # 16 column-major floats: the translation is the last column of the row-major matrix
    assert s["arpose"][1][:3, 3].tolist() == pytest.approx([0.5, 1.5, 0.0])
    assert s["arpose"][1][3].tolist() == [0.0, 0.0, 0.0, 1.0]
    assert s["arpose_tracking"].tolist() == [1, 0, 0]
    assert iphone.ARPOSE_TRACKING[int(s["arpose_tracking"][0])] == "limited"
    assert len(s["planes"]) == 1 and s["planes"][0]["id"] == "P1" and s["planes"][0]["t"] == pytest.approx(0.2)
    assert s["planes"][0]["classification"] == "floor"


def test_a_non_arkit_recording_keeps_its_keys(media: Path) -> None:
    s = iphone.extract(str(media / P1 / f"{P1}.telemetry.jsonl"))
    assert s is not None
    assert not [k for k in s if k.startswith("arpose") or k == "planes"]
    assert "gyro" in s and "frame_t" in s


def test_arpose_survives_the_sensors_cache(media: Path) -> None:
    got = recordings.sensors_for(P2)
    again = recordings.sensors_for(P2)  # from the npz cache
    assert got is not None and again is not None
    assert again["arpose"].shape == (3, 4, 4) and again["planes"][0]["id"] == "P1"


# ---- live.jsonl ----------------------------------------------------------------------------------


def test_live_events_are_on_the_video_clock_with_the_audio_latency(media: Path) -> None:
    doc = appsidecars.live_doc(_rec(P1))
    ev = doc["events"]
    assert doc["firstFrameHostT"] == T1 and doc["truncated"] is False
    assert [e["type"] for e in ev] == ["speech", "tone", "speech", "beeps", "speech"]
    assert [e["t"] for e in ev] == pytest.approx([2.0, 2.0, 5.0, 7.0, 10.8])  # frameT - firstFrameHostT
    assert [e["latencyS"] for e in ev[:3]] == pytest.approx([0.3, 0.05, 0.2])
    assert ev[3]["tEnd"] == pytest.approx(8.5) and ev[3]["latencyS"] is None
    assert ev[4]["skipped"] is True and ev[4]["latencyS"] is None
    assert doc["counts"] == {"speech": 3, "tone": 1, "beeps": 1, "skipped": 1}
    assert doc["latency"]["count"] == 3 and doc["latency"]["medianS"] == pytest.approx(0.2)


def test_a_cut_off_live_sidecar_is_truncated_not_an_error(media: Path) -> None:
    doc = appsidecars.live_doc(_rec(P2))
    assert doc["truncated"] is True and doc["end"] is None
    assert doc["events"][0]["t"] == pytest.approx(1.0)  # part 2 has its own firstFrameHostT


# ---- timings.jsonl -------------------------------------------------------------------------------


def test_cost_per_stage_fps_dropped_and_thermal(media: Path) -> None:
    c = appsidecars.cost_doc(_rec(P1))
    assert c["frames"] == 20 and c["truncated"] is False
    assert [s["stage"] for s in c["stages"]] == ["seg", "depth", "surface_region", "audio"]  # the header's order
    seg = c["stages"][0]
    assert (seg["p50"], seg["p90"], seg["mean"], seg["max"]) == (32.0, 34.0, 32.0, 34.0)
    assert c["total"]["mean"] == pytest.approx(40.4)
    assert [s["stage"] for s in c["top"]] == ["seg", "depth", "surface_region", "audio"] and len(c["top"]) <= 5
    assert c["motion"]["count"] == 3
    assert c["fps"]["overall"] == pytest.approx(2.0)  # 19 intervals over 9.5 s
    bins = c["fps"]["bins"]
    assert [b["t"] for b in bins] == [float(i) for i in range(11)]
    assert bins[0]["fps"] == 1.0 and bins[1]["fps"] == 2.0 and bins[10]["fps"] == 1.0
    assert sum(b["fps"] for b in bins) == 20
    assert c["dropped"] == {"count": 80, "share": 0.8}
    assert c["thermal"]["timeline"] == [{"t": 0.5, "state": "nominal"}, {"t": 6.5, "state": "fair"}]
    assert c["thermal"]["counts"] == {"nominal": 12, "fair": 8}
    assert c["header"]["device"] == "iPhone13,4" and c["header"]["os"] == "27.2.1"


def test_a_truncated_timings_file_is_read_up_to_the_cut(media: Path) -> None:
    c = appsidecars.cost_doc(_rec(P2))
    assert c["truncated"] is True and c["frames"] == 20
    assert c["firstFrameHostT"] == T2


def test_top_stages_are_limited_to_five(media: Path) -> None:
    path = media / P1 / f"{P1}.timings.jsonl"
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    for o in lines:
        if o["type"] == "frame":
            o["stages"].update({f"x{i}": float(i) for i in range(4)})
    path.write_text("".join(json.dumps(o) + "\n" for o in lines))
    c = appsidecars.cost_doc(_rec(P1))
    assert len(c["top"]) == 5 and c["top"][0]["stage"] == "seg"


# ---- API -----------------------------------------------------------------------------------------


def _make_run(tmp_path: Path) -> Path:
    d = tmp_path / "lab" / "runs" / RUN
    d.mkdir(parents=True)
    run = {
        "id": RUN, "request": {"recording": P1, "start": 0.0, "end": 12.0}, "status": "done", "classNames": ["a"],
        "createdAt": "2026-12-22T10:00:00Z", "collisions": ["c1"], "collisionSeq": 1, "collisionVersion": "v-test",
    }  # fmt: skip
    (d / "run.json").write_text(json.dumps(run))
    cd = d / "collisions" / "c1"
    cd.mkdir(parents=True)
    (cd / "collision.json").write_text(
        json.dumps({"id": "c1", "status": "done", "collisionVersion": "v-test", "counts": {}})
    )
    events = [
        {"t": 2.0, "type": "speech", "text": "Pole ahead", "role": "danger"},
        {"t": 3.5, "type": "speech", "text": "Lab only", "role": "danger"},
        {"t": 5.1, "type": "speech", "text": "Person on the left", "role": "danger"},
        {"t": 7.0, "type": "beeps", "tEnd": 8.0, "text": "pole", "kind": "collision-center", "clock": 12},
    ]
    (cd / "events.json").write_text(json.dumps({"events": events}))
    (cd / "hazards.json").write_text(json.dumps({"frames": [{"t": 2.0, "hazards": []}]}))
    return d


@pytest.fixture
def client(media: Path, tmp_path: Path) -> TestClient:
    _make_run(tmp_path)
    return TestClient(server.app)


def test_listing_carries_the_sidecar_refs(client: TestClient) -> None:
    recs = {r["id"]: r for r in client.get("/api/recordings").json()}
    assert recs[P1]["live"] and recs[P1]["timings"] and recs[P2]["depthSensor"] == "arkit"


def test_live_endpoint(client: TestClient) -> None:
    j = client.get(f"/api/recordings/{P1}/live").json()
    assert j["recording"] == P1 and len(j["events"]) == 5 and j["latency"]["medianS"] == pytest.approx(0.2)
    assert client.get("/api/recordings/nope/live").status_code == 404


def test_endpoints_404_without_the_sidecar(client: TestClient, media: Path) -> None:
    (media / P1 / f"{P1}.live.jsonl").unlink()
    (media / P1 / f"{P1}.timings.jsonl").unlink()
    assert client.get(f"/api/recordings/{P1}/live").status_code == 404
    assert client.get(f"/api/recordings/{P1}/timings").status_code == 404


def test_timings_endpoint(client: TestClient) -> None:
    j = client.get(f"/api/recordings/{P1}/timings").json()
    assert j["frames"] == 20 and j["stages"][0]["stage"] == "seg" and j["dropped"]["share"] == 0.8


def test_compare_app_lists_same_changed_and_only_sides(client: TestClient) -> None:
    j = client.get(f"/api/runs/{RUN}/collisions/c1/compare-app").json()
    assert (j["a"], j["b"]) == ("app", "c1")
    ev = j["events"]
    assert ev["same"] == 2  # "Pole ahead" and the beeps (same kind + clock)
    assert [(c["a"]["text"], c["b"]["text"]) for c in ev["changed"]] == [("Person left", "Person on the left")]
    assert [e["text"] for e in ev["onlyA"]] == ["Stairs"] and ev["onlyA"][0]["skipped"] is True
    assert [e["text"] for e in ev["onlyB"]] == ["Lab only"]
    s = j["summary"]
    assert s == {
        "app": 4, "lab": 4, "same": 2, "changed": 1, "onlyApp": 1, "onlyLab": 1, "outsideRun": 0,
        "medianLatencyS": pytest.approx(0.2),
    }  # fmt: skip
    assert client.get(f"/api/runs/{RUN}/collisions/c9/compare-app").status_code == 404
    assert client.get(f"/api/runs/{RUN}/collisions/c1/compare-app", params={"x": 1}).status_code == 200


def test_compare_app_counts_events_outside_the_run_range(client: TestClient, tmp_path: Path) -> None:
    p = tmp_path / "lab" / "runs" / RUN / "run.json"
    run = json.loads(p.read_text())
    run["request"].update(start=0.0, end=3.0)
    p.write_text(json.dumps(run))
    s = client.get(f"/api/runs/{RUN}/collisions/c1/compare-app").json()["summary"]
    assert s["app"] == 1 and s["outsideRun"] == 3  # only "Pole ahead" (2.0 s) lies inside 0 .. 4 s


def test_compare_app_without_a_live_sidecar_is_404(client: TestClient, media: Path) -> None:
    (media / P1 / f"{P1}.live.jsonl").unlink()
    assert client.get(f"/api/runs/{RUN}/collisions/c1/compare-app").status_code == 404


# ---- reviews of app events -----------------------------------------------------------------------


def _verdict(**extra: Any) -> dict[str, Any]:
    return {
        "kind": "verdict", "verdict": "correct", "runId": RUN, "collisionId": "c1", "t": 2.0,
        "event": {"t": 2.0, "text": "Pole ahead", "type": "speech"}, **extra,
    }  # fmt: skip


def test_an_app_verdict_is_stored_with_source_app_and_exported(client: TestClient) -> None:
    app = client.post(f"/api/recordings/{P1}/reviews", json=_verdict(source="app"))
    assert app.status_code == 201 and app.json()["source"] == "app" and "autoCreated" not in app.json()
    lab = client.post(
        f"/api/recordings/{P1}/reviews", json=_verdict(verdict="incorrect")
    )  # same t / text: a different source
    assert lab.status_code == 201 and "source" not in lab.json()
    dup = client.post(f"/api/recordings/{P1}/reviews", json=_verdict(source="app"))
    assert dup.status_code == 409
    anns = client.get(f"/api/recordings/{P1}/reviews").json()["annotations"]
    assert sorted(a.get("source", "lab") for a in anns if not a.get("auto")) == ["app", "lab"]
    exp = client.get(f"/api/reviews/export?recording={P1}").json()["recordings"][0]["annotations"]
    assert sorted(a.get("source", "lab") for a in exp if not a.get("auto")) == ["app", "lab"]
    app_id = app.json()["id"]
    assert client.put(f"/api/recordings/{P1}/reviews/{app_id}", json={"verdict": "remove"}).json()["source"] == "app"
    assert client.delete(f"/api/recordings/{P1}/reviews/{app_id}").status_code == 204


def test_an_app_verdict_does_not_count_earlier_lab_events_correct(client: TestClient) -> None:
    r = client.post(
        f"/api/recordings/{P1}/reviews",
        json=_verdict(source="app", t=7.0, event={"t": 7.0, "text": "pole", "type": "beeps"}),
    )
    assert r.status_code == 201
    assert len(client.get(f"/api/recordings/{P1}/reviews").json()["annotations"]) == 1


def test_a_bad_source_is_422_and_old_reviews_export_as_lab(client: TestClient, tmp_path: Path) -> None:
    assert client.post(f"/api/recordings/{P1}/reviews", json=_verdict(source="phone")).status_code == 422
    added = {"kind": "added", "t": 1.0, "text": "x", "source": "app"}
    assert client.post(f"/api/recordings/{P1}/reviews", json=added).status_code == 422
    legacy = {
        "recording": P1,
        "annotations": [
            {
                "id": "old1",
                "kind": "added",
                "t": 1.0,
                "text": "x",
                "role": "danger",
                "type": "speech",
                "note": "",
                "createdAt": "2026-01-01T00:00:00Z",
            }
        ],
    }
    f = tmp_path / "lab" / "reviews" / f"{P1}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(legacy))
    exp = client.get(f"/api/reviews/export?recording={P1}").json()["recordings"][0]["annotations"]
    assert [a.get("source", "lab") for a in exp] == ["lab"] and "source" not in exp[0]
    assert "source" not in client.get(f"/api/recordings/{P1}/reviews").json()["annotations"][0]  # storage untouched
