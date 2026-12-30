"""v26.7.0: the Lab's LiDAR frame, lens K and sensor cutoff as the phone has them (`tools/ab/phone_replay.py` found the gaps)."""

import json

import numpy as np
import pytest

from engine.egosignals import iphone
from lab.stages import collision as stage_collision
from lab.stages import lidar as stage_lidar
from lab.store import requests

HOST0 = 5000.0


def test_frame_cutoff_is_finish_minus_the_rule_stages():
    line = {"t": 10.0, "totalMs": 60.0, "stages": {"seg": 40.0, "depth": 6.0, "preprocess": 2.0, "motion": 9.0, "detection": 3.0, "worldmap_step": 7.0}}
    assert requests.frame_cutoff(line) == pytest.approx(10.0 - 0.010)  # seg / depth / preprocess / motion run before the ingest
    assert requests.frame_cutoff({"t": 10.0, "totalMs": 60.0}) == pytest.approx(10.0 - requests.CUTOFF_FALLBACK_LEAD_S)
    assert np.isnan(requests.frame_cutoff({"totalMs": 60.0}))


def _timings(tmp_path, frame_src, scheduler="paced-5fps"):
    (tmp_path / "r.telemetry.jsonl").write_text(json.dumps({"video": {"firstFrameHostT": HOST0}}) + "\n")
    lines = [{"type": "header", "scheduler": scheduler}]
    lines += [{"type": "motion", "src": s, "frameT": HOST0 + s / 30.0} for s in range(0, 40) if s != 3]  # src 3 skipped the motion step
    lines += [{"type": "frame", "i": 0, "src": frame_src, "frameT": HOST0 + frame_src / 30.0, "t": HOST0 + 2.0}]
    (tmp_path / "r.timings.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return {"chapters": [{"file": str(tmp_path / "r.mov")}], "telemetry": str(tmp_path / "r.telemetry.jsonl")}


def test_lens_frames_are_the_paced_frames_up_to_the_first_one(tmp_path):
    rec = _timings(tmp_path, 18)
    got = requests.lens_frame_times(rec, "r.timings.jsonl")
    assert got == pytest.approx([0.0, 0.2, 0.4, 0.6])  # src 0, 6, 12, 18 (every 6th: 1/5 s - 1/60 s apart at least)
    assert requests.lens_frame_times(_timings(tmp_path, 17), "r.timings.jsonl") is None  # the replay must end on the first frame
    assert requests.lens_frame_times(_timings(tmp_path, 18, scheduler="free"), "r.timings.jsonl") is None
    assert requests.lens_frame_times(rec, "missing.jsonl") is None


def test_lens_of_frames_takes_the_median_k_of_those_frames_only():
    ft = np.arange(0.0, 1.0, 1 / 30)
    fk = np.stack([np.full(len(ft), 1000.0) + np.arange(len(ft)), np.full(len(ft), 1000.0), np.full(len(ft), 640.0), np.full(len(ft), 480.0)], axis=1)
    sens = {"frame_t": ft, "frame_K": fk, "lens": {"fx": 1015.0, "fy": 1000.0, "cx": 640.0, "cy": 480.0, "w": 1280, "h": 960, "hfovDeg": 64.0}}
    out = iphone.lens_of_frames(sens, [0.0, 6 / 30, 12 / 30])
    assert out["lens"]["fx"] == pytest.approx(1006.0) and out["lens"]["fy"] == 1000.0
    assert out["lens"]["hfovDeg"] == pytest.approx(np.degrees(2 * np.arctan(1280 / (2 * 1006.0))))
    assert sens["lens"]["fx"] == 1015.0  # the cached sensors are not touched
    assert iphone.lens_of_frames(sens, [50.0]) is None  # no telemetry frame near: the caller keeps the whole-recording lens


class _Reader:
    """Records at 15 Hz (video time 0, 1/15, ...), a grid of k per record; record 2 has a hole in cell 0."""

    def __init__(self):
        self.video_t = np.arange(6) / 15.0

    def at_video_t(self, t, max_gap_s=0.07):
        j = int(np.argmin(np.abs(self.video_t - t)))
        return j if abs(self.video_t[j] - t) <= max_gap_s else None

    def read(self, k):
        d = np.full((4, 4), float(k + 1), np.float32)
        if k == 2:
            d[0, 0] = np.nan
        return d, None, 1, 1, 0, 0


def test_lidar_provider_interpolates_between_the_records_around_the_frame(monkeypatch):
    monkeypatch.setattr(stage_lidar, "open_reader", lambda rec: _Reader())
    at = stage_collision.lidar_provider({}, (4, 4))
    assert at(1 / 15.0)[1, 1] == pytest.approx(2.0)  # on a record: that record
    assert at(1 / 15.0 + 0.0005)[1, 1] == pytest.approx(2.0, abs=0.01)
    mid = at(1.5 / 15.0)  # between the records 1 and 2 (the 30 fps frames the file does not keep)
    assert mid[1, 1] == pytest.approx(2.5) and np.isnan(mid[0, 0])  # a cell missing in one record is missing
    assert at(1.25 / 15.0)[1, 1] == pytest.approx(2.25)  # time weights
    assert at(0.0 - 0.03)[1, 1] == pytest.approx(1.0)  # before the first record: it alone, inside 70 ms
    assert at(2.0) is None  # nothing within 70 ms
    assert stage_collision.lidar_provider({}, (4, 4), hold_out=2)(2 / 15.0) is None  # record 2 withheld for the held-out score
