"""v26.5.22: an analysis run on an explicit list of frame times (video-clock seconds) instead of a fixed rate."""

import json

import cv2
import numpy as np
import pytest

from lab import analysis, recordings
from tests.phone_lens import PHONE_HFOV_DEG

REC = {"id": "rec1", "duration": 100.0, "width": 320, "height": 180, "fps": 10.0, "chapters": [], "name": "rec1", "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG}}
RUN = "0123456789ab"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(recordings, "get_recording", lambda i: REC if i == "rec1" else None)
    monkeypatch.setattr(analysis, "list_models", lambda: [{"path": "m.pt", "name": "m", "default": True}])
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    monkeypatch.setattr(analysis, "_active", {})
    return tmp_path


def _req(**extra):
    return {"recording": "rec1", "model": "m.pt", **extra}


def test_frame_list_sets_the_range_and_is_sorted_and_deduplicated(fake):
    r = analysis._normalise_request(_req(frameTimes=[3.0, 1.25, 1.25, 2.0000004]))
    assert r["frameTimes"] == [1.25, 2.0, 3.0]
    assert r["start"] == 1.25 and r["end"] == pytest.approx(3.1) and r["fps"] == pytest.approx(1.143, abs=1e-3)
    assert "frameTimesFrom" not in r
    assert analysis._normalise_request(_req(frameTimes=[1.0]))["fps"] == 6.0


def test_without_a_list_the_request_and_its_id_are_unchanged(fake, tmp_path):
    (tmp_path / "m.pt").write_text("x")
    plain = analysis._normalise_request({**_req(), "start": 0, "end": 10, "fps": 6})
    assert "frameTimes" not in plain
    listed = analysis._normalise_request(_req(frameTimes=[0.0, 1.0]))
    assert analysis._run_id({**plain, "model": str(tmp_path / "m.pt")}) != analysis._run_id(
        {**listed, "model": str(tmp_path / "m.pt")}
    )


@pytest.mark.parametrize(
    "extra, message",
    [
        ({"frameTimes": []}, "1 to"),
        ({"frameTimes": "x"}, "list of seconds"),
        ({"frameTimes": [0.0, "a"]}, "list of numbers"),
        ({"frameTimes": [0.0, float("nan")]}, "finite"),
        ({"frameTimes": [-1.0, 2.0]}, "inside 0"),
        ({"frameTimes": [1.0, 101.0]}, "inside 0"),
        ({"frameTimes": [1.0], "frameTimesFrom": "a.json"}, "not both"),
        ({"frameTimesFrom": "../a.json"}, "file name"),
        ({"frameTimesFrom": "missing.json"}, "has no files"),
    ],
)
def test_bad_frame_lists_are_422_errors(fake, extra, message):
    with pytest.raises(analysis.RunError, match=message):
        analysis._normalise_request(_req(**extra))


def test_sidecar_timings_are_host_times_minus_the_first_frame_host_time(fake, tmp_path, monkeypatch):
    (tmp_path / "rec1.telemetry.jsonl").write_text(json.dumps({"video": {"firstFrameHostT": 1000.0}}) + "\n")
    lines = [
        {"type": "header", "spec": "hackeye-timings/1"},
        {"type": "frame", "t": 1001.9, "frameT": 1001.5, "i": 0},
        {"type": "motion", "t": 1001.6, "frameT": 1001.6},
        {"type": "frame", "t": 1002.4, "frameT": 1002.0, "i": 1},
        {"type": "end", "frames": 2},
    ]
    (tmp_path / "rec1.timings.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    rec = {**REC, "chapters": [{"file": str(tmp_path / "rec1.mov"), "start": 0.0, "duration": 100.0, "frames": 1000}],
           "telemetry": str(tmp_path / "rec1.telemetry.jsonl")}
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec)
    r = analysis._normalise_request(_req(frameTimesFrom="rec1.timings.jsonl"))
    assert r["frameTimes"] == [1.5, 2.0] and r["frameTimesFrom"] == "rec1.timings.jsonl"
    (tmp_path / "list.json").write_text("[5, 4.5]")
    assert analysis._normalise_request(_req(frameTimesFrom="list.json"))["frameTimes"] == [4.5, 5.0]


class _FakeSeg:
    def predict_class_grid(self, img, w, h):
        return np.zeros((h, w), np.int64)


class _FakeCache:
    def __init__(self):
        self.model, self.class_names = _FakeSeg(), ["a"]

    def get(self, path, device="gpu"):
        return self.model


def test_run_job_takes_the_nearest_source_frame_of_each_listed_time(fake, tmp_path, monkeypatch):
    vid = tmp_path / "v.mp4"
    w = cv2.VideoWriter(str(vid), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for i in range(40):
        w.write(np.full((180, 320, 3), i * 5, np.uint8))
    w.release()
    rec = {**REC, "chapters": [{"file": str(vid), "start": 0.0, "duration": 4.0, "frames": 40}]}
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec)
    request = analysis._normalise_request(_req(frameTimes=[0.04, 0.52, 0.53, 1.49, 2.0], profile="default"))
    doc = {"id": RUN, "request": request, "status": "queued", "progress": 0.0}
    d = tmp_path / "runs" / RUN
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps(doc))
    analysis._active[RUN] = dict(doc)
    analysis._run_job(RUN, _FakeCache())
    with np.load(d / "grids.npz") as g:
        times = g["t"]
    # 0.52 and 0.53 fall on the same source frame (0.5): it is analysed once
    assert times.tolist() == pytest.approx([0.0, 0.5, 1.5, 2.0])
    assert len(list((d / "masks").glob("*.png"))) == 4
    assert analysis.get_run(RUN)["frameCount"] == 4
