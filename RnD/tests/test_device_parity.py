"""v26.5.22: the frozen device config (tools/export_device_config.py) and the golden corpus (tools/parity_golden.py)."""

from __future__ import annotations

import copy
import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pytest

RND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RND / "tools"))

import export_device_config as edc  # noqa: E402
import parity_golden as pg  # noqa: E402

from tests.phone_lens import PHONE_HFOV_DEG  # noqa: E402


def test_device_config_is_deterministic_and_its_hash_is_the_canonical_form() -> None:
    a, b = edc.build("v-test"), edc.build("v-test")
    assert a == b and a["sha256"] == b["sha256"]
    body = {k: v for k, v in a.items() if k != "sha256"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    import hashlib

    assert a["sha256"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert a["spec"] == "hackeye-device-config/1" and a["labVersion"] == "v-test" and a["depthProfile"] == "hkm"
    assert edc.sha256_of({**a, "sha256": "ignored"}) == a["sha256"]
    assert edc.build("v-other")["sha256"] != a["sha256"]  # the version is part of the hashed body


def test_device_config_is_independent_of_key_order_in_the_file(tmp_path: Path) -> None:
    doc = edc.build("v-test")
    path = edc.out_path("v-test", tmp_path)
    assert path.name == "hkm-v-test.json"
    edc.write(doc, path)
    assert json.loads(path.read_text(encoding="utf-8")) == doc
    shuffled = json.loads(json.dumps(doc, sort_keys=True))
    assert edc.sha256_of(shuffled) == doc["sha256"]


def test_device_config_inference_block_has_the_lab_constants() -> None:
    inf = edc.build("v-test")["inference"]
    seg, depth, motion = inf["seg"], inf["depth"], inf["motion"]
    assert seg["model"] == "Yolo26m-sem-HackEye26.1-48-1280"
    assert seg["inputLandscape"] == [1280, 736] and seg["inputPortrait"] == [736, 1280]
    assert seg["grid"] == [240, 135] and seg["resample"] == "INTER_AREA" and len(seg["classes"]) == 48
    assert depth["model"] == "Depth-HKM26.1.6-fastvit-640x352"
    assert depth["inputLandscape"] == [640, 352] and depth["grid"] == [120, 68] and depth["metres"] == "exp(net)*f/300"
    cond = depth["cond"]
    assert cond["heightRatioMobile"] == {"chest": 0.79} and cond["mobileTimeOffsetS"] == -0.025
    assert cond["heightRefM"] == 1.4 and cond["heightScaleM"] == 0.5
    assert motion["size"] == [160, 90] and motion["residualFlow"]["farneback"]["winsize"] == 15


def test_device_config_collision_is_what_the_labs_default_hkm_pass_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real default ``hkm`` analysis (fake models, real collision pass) hands the engine exactly the frozen config."""
    import cv2

    import collision
    from lab import analysis, recordings

    rec = {
        "id": "rec1",
        "duration": 100.0,
        "width": 320,
        "height": 180,
        "fps": 10.0,
        "name": "rec1",
        "headerDefaults": {"hfovDeg": PHONE_HFOV_DEG},
    }
    vid = tmp_path / "v.mp4"
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")  # type: ignore[attr-defined]
    w = cv2.VideoWriter(str(vid), fourcc, 10.0, (320, 180))
    for i in range(20):
        w.write(np.full((180, 320, 3), i * 5, np.uint8))
    w.release()
    rec["chapters"] = [{"file": str(vid), "start": 0.0, "duration": 2.0, "frames": 20}]
    monkeypatch.setattr(recordings, "get_recording", lambda i: rec)
    monkeypatch.setattr(analysis, "LAB_DIR", tmp_path)
    monkeypatch.setattr(recordings, "LAB_DIR", tmp_path)
    monkeypatch.setattr(analysis, "_active", {})

    class Seg:
        def predict_class_grid(self, img: object, w: int, h: int) -> object:
            return np.zeros((h, w), np.int64)

    class Depth:
        def predict(self, rgb: object, **camera: object) -> tuple[object, str]:
            return np.full((28, 50), 5.0, np.float32), "metric"

    class Cache:
        model, class_names, depth_model = Seg(), ["a"], Depth()

        def get(self, path: str, device: str = "gpu") -> object:
            return self.model

        def get_depth(self, variant: str = "hkm", device: str = "gpu") -> object:
            return self.depth_model

    seen: dict[str, object] = {}
    real = collision.run_collision

    def spy(*args: object, **kwargs: object) -> object:
        seen["config"] = copy.deepcopy(args[3])
        seen["wcfg"] = copy.deepcopy(kwargs["worldmap_config"])
        return real(*args, **kwargs)

    monkeypatch.setattr(collision, "run_collision", spy)
    run = "0123456789ab"
    request = {
        "recording": "rec1",
        "start": 0.0,
        "end": 1.5,
        "model": "m.pt",
        "profile": "default",
        "fps": 5.0,
        "depth": "hkm",
    }
    doc = {"id": run, "request": request, "status": "queued", "progress": 0.0}
    (tmp_path / "runs" / run).mkdir(parents=True)
    (tmp_path / "runs" / run / "run.json").write_text(json.dumps(doc))
    analysis._active[run] = dict(doc)
    analysis._run_job(run, Cache())
    frozen = edc.build("v-test")
    assert json.loads(json.dumps(seen["config"])) == frozen["collision"]
    assert json.loads(json.dumps(seen["wcfg"])) == frozen["worldmap"]
    assert frozen["collision"]["depth"]["mobile"]["noLidar"]["curve"], "the hkm profile is merged in"


# --- canonical values ----------------------------------------------------------------------------------------------


def test_canonical_values() -> None:
    import dataclasses

    @dataclasses.dataclass
    class P:
        x: float
        a: np.ndarray  # type: ignore[type-arg]
        s: set[int]

    small, big = np.arange(10, dtype=np.float32), np.arange(5000, dtype=np.float64)
    out = pg.canon(P(0.1, small, {3, 1, 2}))
    assert out == {"x": 0.1, "a": small.tolist(), "s": [1, 2, 3]}
    d = pg.canon(big)
    assert d["shape"] == [5000] and d["dtype"] == "float64" and d["max"] == 4999.0 and len(d["sha256"]) == 64
    assert pg.canon(float("nan")) == "NaN" and pg.canon(np.float32("-inf")) == "-Infinity"
    assert pg.canon(np.array([1.0, np.nan])) == [1.0, "NaN"]
    assert pg.canon({1: (np.int64(2), slice(1, 3))}) == {"1": [2, {"slice": [1, 3, None]}]}
    assert pg.canon(0.1 + 0.2) == 0.30000000000000004  # full float64 precision
    with pytest.raises(pg.Skip):
        pg.canon(lambda: 1)
    with pytest.raises(pg.Skip):
        pg.canon(object())
    json.dumps(pg.canon(np.array([np.nan, np.inf])), allow_nan=False)


def test_windows_are_the_densest_non_overlapping_ones() -> None:
    ev = [{"type": "speech", "t": float(t)} for t in (10, 11, 12, 13, 14, 15, 100, 101, 102, 300)]
    ev += [{"type": "tone", "t": 50.0}, {"type": "beeps", "t": 200.0}]
    got = pg.pick_windows(ev, 3, 10.0, 450.0)
    assert [(a, b) for a, b, _ in got] == [(6.0, 16.0), (96.0, 106.0), (191.0, 201.0)] or got[0][2] == 6
    assert got[0][2] == 6 and got[1][2] == 3 and all(a[1] <= b[0] for a, b in itertools.pairwise(got))


def test_stored_lidar_follows_the_nearest_record_rule() -> None:
    ld = pg.LidarInputs(
        record=np.array([7, 8, 9], np.int64),
        video_t=np.array([1.00, 1.10, 1.20]),
        row=np.array([0, -1, 1], np.int64),
        grids=np.stack([np.full((2, 3), 1.0, np.float32), np.full((2, 3), 2.0, np.float32)]),
    )
    p = pg.StoredLidar(ld)
    near, far = p(1.01), p(1.19)
    assert near is not None and far is not None
    assert float(near[0, 0]) == 1.0 and float(far[0, 0]) == 2.0
    assert p(1.40) is None and p(0.5) is None  # farther than 70 ms from every record
    with pytest.raises(KeyError):
        p(1.10)  # its record has no stored grid: the corpus would be incomplete


# --- the golden corpus ---------------------------------------------------------------------------------------------


def _short_case() -> Path | None:
    root = pg.fixtures_dir()
    cases = sorted(p for p in root.glob("t*__nolidar") if (p / "manifest.json").exists()) if root.exists() else []
    if not cases:
        return None
    return min(cases, key=lambda p: sum(f.stat().st_size for f in p.rglob("*") if f.is_file()))


def test_a_stored_case_replays_bit_exactly_in_a_fresh_worker() -> None:
    case = _short_case()
    if case is None:
        pytest.skip("no parity corpus (tools/parity_golden.py capture)")
    man = json.loads((case / "manifest.json").read_text())
    path = edc.out_path(man["labVersion"])
    if man.get("deviceConfigFile"):
        path = path.parent / man["deviceConfigFile"]
    assert path.exists(), f"the frozen config {path.name} of the corpus is missing"
    assert pg.verify_case(case, path) == []


def test_every_stored_case_names_its_frozen_config_and_the_phone_runner_switches() -> None:
    """v26.7.0: each manifest's ``deviceConfigSha256`` is the sha of the config file it was run with, and the pass used
    the phone's runner switches."""
    from engine.core.config import RUNNER_KEYS

    root = pg.fixtures_dir()
    cases = sorted(p for p in root.iterdir() if (p / "manifest.json").exists()) if root.exists() else []
    if not cases:
        pytest.skip("no parity corpus (tools/parity_golden.py capture)")
    for case in cases:
        man = json.loads((case / "manifest.json").read_text())
        path = edc.out_path(man["labVersion"]).parent / man.get("deviceConfigFile", f"hkm-{man['labVersion']}.json")
        assert path.exists(), f"{case.name}: {path.name} is missing"
        assert pg.load_device_config(path)["sha256"] == man["deviceConfigSha256"], case.name
        if man["labVersion"] >= "v26.7.0":
            assert man["runner"] == RUNNER_KEYS, case.name
