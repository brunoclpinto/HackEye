"""v26.6.0: a request with no frame schedule analyses the phone's frames (timings sidecar), else 5 fps (v26.7.0; 3 at v26.6.11, 6 before); per-frame sensor cutoffs."""

import json

import numpy as np
import pytest

from lab import analysis, recordings
from lab.stages import collision as stage_collision
from lab.store import requests
from tests.phone_lens import PHONE_HFOV_DEG

HOST0 = 1000.0


@pytest.fixture
def env(monkeypatch, tmp_path):
    (tmp_path / "m.pt").write_text("x")
    (tmp_path / "rec1.telemetry.jsonl").write_text(json.dumps({"video": {"firstFrameHostT": HOST0}}) + "\n")
    rec = {
        "id": "rec1", "duration": 100.0, "width": 320, "height": 180, "fps": 10.0, "name": "rec1", "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG},
        "chapters": [{"file": str(tmp_path / "rec1.mov"), "start": 0.0, "duration": 100.0, "frames": 1000}],
        "telemetry": str(tmp_path / "rec1.telemetry.jsonl"), "timings": None,
    }
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec if i == "rec1" else None)
    monkeypatch.setattr(analysis, "list_models", lambda: [{"path": str(tmp_path / "m.pt"), "name": "m", "default": True}])
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    return rec, tmp_path


def _sidecar(tmp_path, rows):
    lines = [{"type": "header", "spec": "hackeye-timings/1"}] + [
        {"type": "frame", "frameT": HOST0 + ft, "t": HOST0 + done, "totalMs": ms, "i": i}
        for i, (ft, done, ms) in enumerate(rows)
    ]
    p = tmp_path / "rec1.timings.jsonl"
    p.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return p


def _req(tmp_path, **extra):
    return {"recording": "rec1", "model": str(tmp_path / "m.pt"), "start": 0, "end": 50, **extra}


def test_sidecar_present_means_phone_frames_and_the_choice_is_stored(env):
    rec, tmp = env
    rec["timings"] = str(_sidecar(tmp, [(1.0, 1.20, 100.0), (1.5, 1.70, 100.0), (2.0, 2.2, 90.0)]))
    r = analysis._normalise_request(_req(tmp))
    assert r["frameTimes"] == [1.0, 1.5, 2.0] and r["frameTimesFrom"] == "rec1.timings.jsonl"
    assert r["start"] == 1.0 and r["fps"] == 2.0


def test_the_auto_request_and_the_explicit_one_share_a_run_id(env):
    rec, tmp = env
    rec["timings"] = str(_sidecar(tmp, [(1.0, 1.2, 100.0), (1.5, 1.7, 100.0)]))
    auto = analysis._normalise_request(_req(tmp))
    explicit = analysis._normalise_request(_req(tmp, frameTimesFrom="rec1.timings.jsonl"))
    assert auto == explicit
    assert analysis._run_id(auto) == analysis._run_id(explicit)
    assert analysis._run_id(auto) == analysis._run_id(analysis._normalise_request(_req(tmp)))  # deterministic


def test_no_sidecar_means_5_fps_with_the_old_request_form(env):
    _rec, tmp = env
    r = analysis._normalise_request(_req(tmp))
    assert r["fps"] == 5.0 and "frameTimes" not in r and "frameTimesFrom" not in r
    assert r == analysis._normalise_request(_req(tmp, fps=5.0))
    assert analysis._run_id(r) == analysis._run_id(analysis._normalise_request(_req(tmp, fps=5)))


def test_explicit_fps_wins_over_the_sidecar_and_keeps_its_old_id(env):
    rec, tmp = env
    plain = analysis._normalise_request(_req(tmp, fps=2.0))
    rec["timings"] = str(_sidecar(tmp, [(1.0, 1.2, 100.0), (1.5, 1.7, 100.0)]))
    r = analysis._normalise_request(_req(tmp, fps=2.0))
    assert r == plain and r["fps"] == 2.0 and "frameTimes" not in r
    assert analysis._run_id(r) == analysis._run_id(plain)


def test_explicit_frame_times_win_over_the_sidecar(env):
    rec, tmp = env
    rec["timings"] = str(_sidecar(tmp, [(1.0, 1.2, 100.0), (1.5, 1.7, 100.0)]))
    r = analysis._normalise_request(_req(tmp, frameTimes=[3.0, 4.0]))
    assert r["frameTimes"] == [3.0, 4.0] and "frameTimesFrom" not in r


def test_an_unusable_sidecar_falls_back_to_5_fps(env):
    rec, tmp = env
    rec["timings"] = str(_sidecar(tmp, [(1.0, 1.2, 100.0), (500.0, 501.0, 100.0)]))  # a time outside the recording
    assert analysis._normalise_request(_req(tmp))["fps"] == 5.0
    rec["timings"] = str(tmp / "missing.timings.jsonl")
    assert "frameTimes" not in analysis._normalise_request(_req(tmp))
    (tmp / "empty.timings.jsonl").write_text(json.dumps({"type": "header"}) + "\n")
    rec["timings"] = str(tmp / "empty.timings.jsonl")
    assert "frameTimes" not in analysis._normalise_request(_req(tmp))


def test_cutoff_is_finish_minus_the_rule_stages_on_the_video_clock(env):
    rec, tmp = env
    _sidecar(tmp, [(1.0, 1.20, 100.0), (1.5, 1.75, 150.0)])
    times, cuts = requests.read_frame_timings(rec, "rec1.timings.jsonl")
    assert times == pytest.approx([1.0, 1.5])
    # v26.7.0: no ``stages`` on the lines: finish - 0.017 s, on the video clock (finish - firstFrameHostT)
    assert cuts == pytest.approx([1.20 - 0.017, 1.75 - 0.017])
    assert requests.sensor_cutoffs(rec, "rec1.timings.jsonl", [1.0, 1.5]) == pytest.approx([1.183, 1.733])


def test_cutoffs_are_none_when_a_line_has_no_finish_time(env):
    rec, tmp = env
    (tmp / "rec1.timings.jsonl").write_text(
        json.dumps({"type": "frame", "frameT": HOST0 + 1.0, "totalMs": 100.0}) + "\n"
    )
    assert requests.sensor_cutoffs(rec, "rec1.timings.jsonl", [1.0]) is None


def test_listed_times_on_one_rounded_time_take_the_larger_cutoff(env):
    rec, tmp = env
    _sidecar(tmp, [(1.0, 1.2, 100.0), (1.0000001, 1.5, 100.0), (2.0, 2.2, 100.0)])
    assert requests.sensor_cutoffs(rec, "rec1.timings.jsonl", [1.0, 2.0]) == pytest.approx([1.5 - 0.017, 2.2 - 0.017])


def test_collapse_keeps_cutoffs_aligned_with_the_deduplicated_frames():
    seen = [(1.00, 0.9), (1.00, 1.1), (1.20, 1.0), (1.50, 1.3), (1.50, 1.2), (1.50, 1.25), (2.0, 1.8)]
    assert requests.collapse_cutoffs(seen) == pytest.approx([1.1, 1.0, 1.3, 1.8])
    assert requests.collapse_cutoffs([]) == []


def test_collision_pass_reads_the_stored_cutoffs_only_when_they_line_up(tmp_path):
    t = np.array([1.0, 1.5, 2.0])
    np.savez_compressed(tmp_path / "sensor_cutoff.npz", t=t, cutoff=np.array([1.1, 1.6, 2.1]))
    assert stage_collision.sensor_cutoff_for(tmp_path, t).tolist() == pytest.approx([1.1, 1.6, 2.1])
    assert stage_collision.sensor_cutoff_for(tmp_path, t[:2]) is None
    assert stage_collision.sensor_cutoff_for(tmp_path, t + 0.5) is None
    assert stage_collision.sensor_cutoff_for(tmp_path / "none", t) is None
