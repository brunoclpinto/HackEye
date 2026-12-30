"""v26.7.0 P9: the stage-record reader (``lab/stages/phonerecord.py``) and the replay diff (``tools/ab/phone_replay.py``)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

RND = Path(__file__).resolve().parents[1]
for _p in (RND / "tools" / "ab", RND / "tools"):
    sys.path.insert(0, str(_p))

import phone_replay as pr  # noqa: E402
from engine.pipeline.stages import Stage  # noqa: E402
from engine.pipeline.state import FrameState  # noqa: E402

from lab.stages import phonerecord as rec  # noqa: E402

DEVICE = RND.parent / "common" / "config" / "device" / "hkm-v26.6.11.json"
REAL = Path("/media/Chest-left-iphone-0066")


# --- a synthetic record ---------------------------------------------------------------------------------------------


def _device(sha_ok: bool = True) -> dict[str, Any]:
    doc: dict[str, Any] = {"spec": "hackeye-device-config/1", "labVersion": "v-test", "collision": {"a": 1}}
    doc["sha256"] = rec.config_sha256(doc) if sha_ok else "0" * 64
    return doc


def _write_record(
    tmp: Path, device: dict[str, Any], drop: tuple[int, ...] = (2,), n: int = 5, end: dict[str, Any] | None = None
) -> Path:
    """``n`` analysed frames of a 3 x 4 seg grid; the frames in ``drop`` are not written (gaps). Frame 1 has no depth."""
    head = {
        "type": "header",
        "spec": "hackeye-stages/1",
        "name": "syn",
        "configSha256": device["sha256"],
        "canonical": {"listMax": 63, "sameMinChars": 256},
        "stages": [{"name": "s1", "writes": ["a", "b"]}],
        "skipped": {"s1.c": "engine object"},
    }
    lines = [json.dumps(head)]
    blob = bytearray()
    kept = 0
    for i in range(n):
        if i in drop:
            continue
        seg = np.full((3, 4), i + 1, np.uint8)
        depth = None if i == 1 else np.full((2, 2), i + 0.5, np.float16)
        block = seg.tobytes() + (b"" if depth is None else depth.astype("<f2").tobytes())
        line = {
            "type": "frame",
            "i": i,
            "src": 10 * i,
            "frameT": 100.0 + i,
            "t": 100.1 + i,
            "videoT": 1.0 * i,
            "binOffset": len(blob),
            "binLength": len(block),
            "seg": [3, 4],
            "depth": None if depth is None else [2, 2],
            "stages": {"s1": {"a": i, "b": [1.5, 2.5]}},
        }
        blob += block
        kept += 1
        lines.append(json.dumps(line))
    lines.append(json.dumps(end or {"type": "end", "frames": kept, "dropped": len(drop), "bytes": len(blob)}))
    jsonl = tmp / "syn.stages.jsonl"
    jsonl.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (tmp / "syn.stages.bin").write_bytes(bytes(blob))
    return jsonl


def test_reader_streams_frames_blocks_and_gaps(tmp_path: Path) -> None:
    dev = _device()
    with rec.PhoneRecord(_write_record(tmp_path, dev)) as r:
        r.check_config(dev)
        frames = list(r.frames())
        assert [f.i for f in frames] == [0, 1, 3, 4]
        assert r.end is not None and r.end["frames"] == 4
        assert r.gaps() == [2]
        assert r.stage_writes == {"s1": ["a", "b"]}
        assert r.skipped == {"s1.c"} and r.canonical == {"listMax": 63, "sameMinChars": 256}
        seg, depth = r.read_block(frames[0])
        assert seg.shape == (3, 4) and seg.dtype == np.uint8 and int(seg[0, 0]) == 1
        assert depth is not None and depth.dtype == np.float16 and float(depth[0, 0]) == 0.5
        seg1, depth1 = r.read_block(frames[1])
        assert depth1 is None and int(seg1[2, 3]) == 2
        seg3, depth3 = r.read_block(frames[2])
        assert int(seg3[1, 1]) == 4 and depth3 is not None and float(depth3[1, 1]) == 3.5
        assert frames[2].stages == {"s1": {"a": 3, "b": [1.5, 2.5]}}
        assert [f.i for f in r.frames(until_video_t=1.0)] == [0, 1, 3]  # stops after the first frame past 1.0
        assert [f.stages for f in r.frames(with_stages=False)] == [{}] * 4


def test_reader_rejects_a_broken_record(tmp_path: Path) -> None:
    dev = _device()
    jsonl = _write_record(tmp_path, dev)
    with rec.PhoneRecord(jsonl) as r:
        with pytest.raises(rec.PhoneRecordError, match="sha256"):
            r.check_config(_device(sha_ok=False))
        with pytest.raises(rec.PhoneRecordError, match="configSha256"):
            r.check_config({**_device(), "labVersion": "other", "sha256": rec.config_sha256({**_device(), "labVersion": "other"})})
    # a block that does not start where the last one ended
    text = jsonl.read_text().replace('"binOffset": 32', '"binOffset": 33')
    jsonl.write_text(text)
    with rec.PhoneRecord(jsonl) as r, pytest.raises(rec.PhoneRecordError, match="binOffset"):
        list(r.frames())


def test_reader_checks_lengths_end_line_and_header(tmp_path: Path) -> None:
    dev = _device()
    (tmp_path / "a").mkdir()
    jsonl = _write_record(tmp_path / "a", dev, end={"type": "end", "frames": 9, "dropped": 1, "bytes": 1})
    with rec.PhoneRecord(jsonl) as r, pytest.raises(rec.PhoneRecordError, match="end.frames"):
        list(r.frames())
    (tmp_path / "b").mkdir()
    jsonl = _write_record(tmp_path / "b", dev)
    jsonl.write_text(jsonl.read_text().replace('"binLength": 12', '"binLength": 13', 1))
    with rec.PhoneRecord(jsonl) as r, pytest.raises(rec.PhoneRecordError, match="binLength"):
        list(r.frames())
    (tmp_path / "c").mkdir()
    jsonl = _write_record(tmp_path / "c", dev)
    jsonl.write_text('{"type":"frame"}\n')
    with pytest.raises(rec.PhoneRecordError, match="not a header"):
        rec.PhoneRecord(jsonl)
    with pytest.raises(rec.PhoneRecordError, match="no such"):
        rec.PhoneRecord(tmp_path / "missing.stages.jsonl")


def test_reader_without_end_line_is_cut_short(tmp_path: Path) -> None:
    jsonl = _write_record(tmp_path, _device())
    jsonl.write_text("".join(jsonl.read_text().splitlines(keepends=True)[:-1]))
    with rec.PhoneRecord(jsonl) as r:
        with pytest.raises(rec.PhoneRecordError, match="no end line"):
            list(r.frames())
        assert [f.i for f in r.frames(until_video_t=0.5)] == [0, 1]  # a partial read needs no end line


@pytest.mark.skipif(not (REAL / "Chest-left-iphone-0066.stages.jsonl").exists(), reason="/media recording not available")
def test_reader_on_the_first_frames_of_a_real_record() -> None:
    dev = json.loads(DEVICE.read_text())
    with rec.PhoneRecord(REAL / "Chest-left-iphone-0066.stages.jsonl", REAL / "Chest-left-iphone-0066.stages.bin") as r:
        r.check_config(dev)
        frames = list(r.frames(until_video_t=2.0))
        assert [f.i for f in frames][:3] == [0, 1, 2] and frames[0].seg_shape == (180, 240)
        assert frames[0].depth_shape == (68, 120) and frames[0].bin_offset == 0
        seg, depth = r.read_block(frames[0])
        assert seg.shape == (180, 240) and int(seg.max()) < 48
        assert depth is not None and depth.dtype == np.float16 and bool(np.isfinite(depth).any())
        assert "egosignals_lookup" in frames[0].stages and "surface_region" in r.stage_writes


# --- the diff ---------------------------------------------------------------------------------------------------------


def _digest(sha: str, mean: float = 1.0, shape: tuple[int, ...] = (68, 120)) -> dict[str, Any]:
    return {"shape": list(shape), "dtype": "float16", "mean": mean, "min": 0.0, "max": 2.0, "sha256": sha}


def test_equal_values_have_no_leaves() -> None:
    v = {"a": [1, 2.5, "NaN", None, {"x": True}], "d": _digest("aa")}
    assert pr.diff_values(v, json_roundtrip(v)) == []


def json_roundtrip(v: Any) -> Any:
    return json.loads(json.dumps(v))


def test_floats_exact_then_within_tolerance() -> None:
    (lf,) = pr.diff_values(5.0, 5.0 + 1e-12)
    assert lf.tol is True
    (lf,) = pr.diff_values(1000.0, 1000.0 + 5e-4)  # rel 5e-7 < 1e-6
    assert lf.tol is True
    (lf,) = pr.diff_values(1000.0, 1000.0 + 5e-3)  # rel 5e-6
    assert lf.tol is False
    (lf,) = pr.diff_values(0.0, 5e-7)  # abs floor 1e-6
    assert lf.tol is True
    (lf,) = pr.diff_values(0.0, 5e-6)
    assert lf.tol is False
    assert pr.within_tol(1.0, 1.0 + 9e-7) and not pr.within_tol(1.0, 1.0 + 2e-6)


def test_integers_strings_bools_and_labels_are_exact() -> None:
    (lf,) = pr.diff_values(3, 4)
    assert lf.tol is False
    (lf,) = pr.diff_values("road", "sidewalk")
    assert lf.tol is False
    (lf,) = pr.diff_values(True, False)
    assert lf.tol is False
    (lf,) = pr.diff_values("NaN", 1.0)
    assert lf.tol is False
    (lf,) = pr.diff_values(None, 0.0)
    assert lf.tol is False


def test_nested_paths_missing_keys_and_list_lengths() -> None:
    a = {"p": {"q": [1.0, 2.0, 3.0]}, "only_phone": 1}
    b = {"p": {"q": [1.0, 2.0 + 1e-9, 3.0]}, "only_replay": 2}
    leaves = {lf.path: lf for lf in pr.diff_values(a, b)}
    assert leaves["p.q[1]"].tol is True
    assert leaves["only_phone"].replay == "<missing>" and leaves["only_phone"].tol is False
    assert leaves["only_replay"].phone == "<missing>"
    (lf,) = pr.diff_values([1, 2], [1, 2, 3], "x")
    assert lf.path == "x[len]" and (lf.phone, lf.replay) == (2, 3)


def test_digest_compare() -> None:
    assert pr.diff_values(_digest("aa"), _digest("aa")) == []
    (lf,) = pr.diff_values(_digest("aa"), _digest("bb"))  # same stats, other bytes
    assert lf.tol is True and lf.digest_only is True
    (lf,) = pr.diff_values(_digest("aa"), _digest("bb", mean=1.5))
    assert lf.tol is False and lf.digest_only is False
    (lf,) = pr.diff_values(_digest("aa"), _digest("bb", shape=(68, 121)))
    assert lf.tol is False
    (lf,) = pr.diff_values(_digest("aa", mean=1.0), _digest("bb", mean=1.0 + 1e-9))
    assert lf.tol is True and lf.digest_only is True


def test_same_references_resolve_against_the_frames_values() -> None:
    seen: dict[str, Any] = {}
    big = {"id": 7, "v": [0.1] * 5}
    phone_a = {"tr": big}
    phone_b = {"tr": {"$same": "a.tr"}, "z": 1}
    assert pr.diff_stage(phone_a, {"tr": big}, set(), "a", seen) == {}
    assert pr.diff_stage(phone_b, {"tr": big, "z": 1}, set(), "b", seen) == {}  # the reference equals the replay's value
    changed = {"id": 8, "v": [0.1] * 5}
    out = pr.diff_stage(phone_b, {"tr": changed, "z": 1}, set(), "b", seen)
    assert list(out) == ["tr"] and out["tr"][0].path == "id"
    assert pr.resolve_same({"$same": "nope.x"}, {}) == {"$same": "nope.x"}  # an unknown reference is left as it is


def test_skipped_attributes_and_stages_are_ignored_on_both_sides() -> None:
    skipped = {"s.geo", "out"}
    assert pr.diff_stage({"a": 1}, {"a": 1, "geo": object.__name__}, skipped, "s", {}) == {}
    assert pr.diff_stage({"geo": 1}, {}, skipped, "s", {}) == {}
    assert pr.diff_stage({"x": 1}, {"x": 2}, skipped, "out", {}) == {}  # a whole stage
    assert list(pr.diff_stage({"a": 1}, {}, skipped, "s", {})) == ["a"]  # missing on the replay side is a difference


# --- the streaming comparer ------------------------------------------------------------------------------------------


def _frame(i: int, stages: dict[str, Any], video_t: float | None = None) -> rec.RecordFrame:
    return rec.RecordFrame(
        i=i, src=i, frame_t=float(i), t=float(i), video_t=float(i) if video_t is None else video_t, bin_offset=0, bin_length=0,
        seg_shape=(1, 1), depth_shape=None, stages=stages,
    )


def _stages(values: dict[int, float]) -> list[Stage]:
    def fn(s: Any, f: FrameState) -> None:
        s.v = values.get(int(f.i), 1.0)

    return [Stage("s1", (), ("v",), None, fn)]


def test_comparer_counts_first_differences_and_unmatched_frames() -> None:
    record = [_frame(1, {"s1": {"v": 1.0}}), _frame(2, {"s1": {"v": 1.0}}), _frame(3, {"s1": {"v": 1.0}}), _frame(5, {"s1": {"v": 1.0}})]
    cmp_ = pr.Comparer(record, ["s1"], set(), 0.0, 99.0, 1, gap_from=4, dump_below=3)
    stages = cmp_.wrap(_stages({2: 1.0 + 1e-9, 3: 2.0, 4: 7.0, 5: 3.0}))
    s = SimpleNamespace(v=None)
    for i in range(0, 6):  # frame 0 has no record line, 4 was dropped by the writer; 6 frames run
        f = FrameState()
        f.i, f.t = i, float(i)
        for st in stages:
            st.fn(s, f)
    cmp_.finish()
    assert cmp_.no_record == [0, 4] and cmp_.not_run == []
    assert (cmp_.all.frames, cmp_.all.exact_diff_frames, cmp_.all.beyond_tol_frames) == (4, 3, 2)
    assert (cmp_.clean.frames, cmp_.clean.exact_diff_frames, cmp_.clean.beyond_tol_frames) == (3, 2, 1)  # frames before the gap
    assert cmp_.first_exact is not None and cmp_.first_exact["i"] == 2 and cmp_.first_exact["withinTolerance"] is True
    assert cmp_.first_beyond is not None and cmp_.first_beyond["i"] == 3
    assert cmp_.all.stages["s1"].attrs_exact["v"] == 3 and cmp_.all.stages["s1"].attrs_beyond["v"] == 2
    assert [r["i"] for r in cmp_.rows] == [2, 3, 5] and cmp_.rows[-1]["afterGap"] is True
    assert [d["i"] for d in cmp_.dump] == [2]


def test_comparer_window_stride_and_unrun_recorded_frames() -> None:
    record = [_frame(i, {"s1": {"v": 1.0}}) for i in range(6)]
    cmp_ = pr.Comparer(record, ["s1"], set(), 0.0, 4.0, 2, gap_from=None)
    stages = cmp_.wrap(_stages({}))
    s = SimpleNamespace(v=None)
    for i in range(2, 6):  # the runner skipped frames 0 and 1 (warm-up)
        f = FrameState()
        f.i, f.t = i, float(i)
        for st in stages:
            st.fn(s, f)
    cmp_.finish()
    assert cmp_.all.frames == 2  # frames 2 and 4: inside [0, 4], every 2nd
    assert cmp_.not_run == [0]  # an eligible recorded frame the replay did not run; 1 is off the stride, 5 past the window
    assert cmp_.first_exact is None and cmp_.rows == []


# --- speech and tones ------------------------------------------------------------------------------------------------


def test_compare_events_counts_and_first_mismatch() -> None:
    live = [
        {"type": "speech", "t": 1.0, "text": "pole at 12 in 5", "role": "danger", "clock": 12, "urgency": "danger"},
        {"type": "speech", "t": 2.0, "text": "tree", "role": "context", "clock": 11, "urgency": "none", "skipped": True},
        {"type": "tone", "t": 3.0, "kind": "collision-left", "frequencyHz": 660, "durationSeconds": 0.25, "urgency": "final"},
    ]
    lab = [
        {"type": "speech", "t": 1.0001, "text": "pole at 12 in 5", "role": "danger", "clock": 12, "urgency": "danger"},
        {"type": "speech", "t": 2.5, "text": "x", "role": "context", "clock": 1, "urgency": "none", "unspoken": True},
        {"type": "tone", "t": 3.0, "kind": "collision-right", "frequencyHz": 660, "durationSeconds": 0.25, "urgency": "final"},
        {"type": "tone", "t": 3.2, "kind": "collision-right", "frequencyHz": 660, "durationSeconds": 0.25, "urgency": "final"},
    ]
    out = pr.compare_events(live, lab, 10.0)
    assert out["speech"]["equal"] is True and out["speech"]["phoneSkipped"] == 1 and out["speech"]["replayUnspoken"] == 1
    assert out["tone"]["equal"] is False and out["tone"]["firstMismatch"]["keys"] == ["kind"]
    assert out["beeps"]["equal"] is True
    late = pr.compare_events(live, lab, 0.5)  # events past the replayed span are not counted
    assert late["speech"]["phone"] == 0 and late["speech"]["replay"] == 0
    count = pr.compare_events([], lab, 10.0)["tone"]["firstMismatch"]
    assert count is not None and count["keys"] == ["count"]


def test_markdown_renders_a_report_document() -> None:
    doc = {
        "recording": "r", "deviceConfig": "d.json", "configSha256": "a" * 64, "window": [0, 1], "stride": 1, "seconds": 1.0,
        "inputs": {"replayFrames": 3, "timingsFrames": 3, "recordedFrames": 2, "droppedFrames": [1], "maxTimeDeviationS": 0.0},
        "notRun": [],
        "clean": {"framesCompared": 1, "framesWithDifferingWrite": 0, "framesBeyondTolerance": 0, "stages": {}},
        "all": {"framesCompared": 2, "framesWithDifferingWrite": 1, "framesBeyondTolerance": 1,
                "stages": {"s1": {"framesDiffering": 1, "framesBeyondTolerance": 1, "attrs": {"v": 1}}}},
        "firstDifference": {"i": 2, "t": 1.0, "stage": "s1", "attr": "v", "path": ".", "phone": "1", "replay": "2", "afterGap": True, "withinTolerance": False},
        "firstBeyondTolerance": None,
        "firstByAttr": {"s1.v": {"i": 2, "phone": "1", "replay": "2", "withinTolerance": False}},
        "events": {"speech": {"phone": 1, "replay": 1, "equalPrefix": 1, "equal": True, "firstMismatch": None}},
    }
    md = pr.markdown(doc)
    assert "# Phone replay: r" in md and "| s1 | 1 | 1 | v 1 |" in md and "after a gap" in md
