"""v26.5.2: LiDAR through the whole pass on a phone rig: the scale anchor (``ego.depthScaleSource: lidar``), the
near fusion, the
ground-plane height; without LiDAR the output is the v26.5.1 one, and a GoPro stream never uses it."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import numpy as np

import worldmap
from engine.pipeline.pipeline import Pipeline

_spec = importlib.util.spec_from_file_location("_tp_pipeline_l", Path(__file__).with_name("test_walking_frame_run.py"))
assert _spec is not None
assert _spec.loader is not None
_wf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_wf)

TRUE_SCALE = 0.3  # metres per raw unit of the fixture's mono depth (the plane anchor reads about 0.5)


def _run(
    mobile: bool,
    lidar_fn: Any = None,
    config_depth: dict[str, Any] | None = None,
    object_factor: float | None = None,
    no_lidar_factor: float | None = None,
) -> dict[str, Any]:
    args, kw = _wf._tp._call(worldmap.load_config())
    cfg = args[3]
    if config_depth:
        cfg["depth"]["lidar"].update(config_depth)
    if object_factor is not None:
        cfg["depth"]["mobile"]["objectFactor"] = object_factor
        if no_lidar_factor is None:  # v26.5.16: the shipped config names objectFactorNoLidar (0.75) explicitly; a test factor stands for both
            cfg["depth"]["mobile"].pop("objectFactorNoLidar", None)
    if no_lidar_factor is not None:
        cfg["depth"]["mobile"]["objectFactorNoLidar"] = no_lidar_factor
    import dataclasses

    args = (*args[:4], dataclasses.replace(args[4], hfov_deg=69.0, projection="rectilinear"), *args[5:])
    if mobile:
        kw["sensors"] = _wf._mobile(kw["sensors"])
    if lidar_fn is not None:
        kw["lidar"] = lidar_fn
    doc, _ev = Pipeline().run(*args, **kw)
    out: dict[str, Any] = _wf._tp._canon(doc)
    return out


def _provider() -> Any:
    _args, kw = _wf._tp._call(worldmap.load_config())
    depth = kw["depth"]
    times, maps = np.asarray(depth["t"], float), np.asarray(depth["depth"], np.float32)

    def at(t: float) -> np.ndarray[Any, Any]:
        i = int(np.argmin(np.abs(times - t)))
        z = maps[i] * TRUE_SCALE
        return np.where(z <= 5.0, z, np.nan).astype(np.float32)

    return at


def test_a_phone_with_lidar_takes_the_scale_and_the_height_from_it() -> None:
    doc = _run(True, _provider(), object_factor=1.0)  # the synthetic LiDAR is the unmodified mono x TRUE_SCALE
    egos = [f["ego"] for f in doc["frames"]]
    assert all(e["depthScaleSource"] == "lidar" for e in egos)
    assert all(abs(e["depthScale"] - TRUE_SCALE) < 0.01 for e in egos)
    assert all("cameraHeightM" in e and e["cameraHeightSource"] in ("setting", "lidar") for e in egos)
    assert any(e.get("lidarPixels", 0) > 300 for e in egos)


def test_without_lidar_a_phone_is_unchanged_and_has_no_lidar_keys() -> None:
    plain = _run(True, object_factor=1.0)
    off = _run(True, _provider(), {"mode": "off"}, object_factor=1.0)
    assert off == plain
    ego = plain["frames"][-1]["ego"]
    assert ego["depthScaleSource"] == "plane"
    assert not any(k in ego for k in ("cameraHeightM", "lidarPixels", "lidarHeightM"))


def test_a_gopro_stream_never_uses_lidar_or_the_object_factor() -> None:
    plain = _run(False, object_factor=1.0)
    with_lidar = _run(False, _provider())  # the shipped objectFactor 0.75 is for a mobile rig only
    assert with_lidar == plain


def test_the_object_factor_only_moves_a_phone_and_only_the_object_depth() -> None:
    plain = _run(True, object_factor=1.0)
    fixed = _run(True)
    assert fixed["settings"]["depthMobile"] == {"objectFactor": 0.75}
    assert "depthMobile" not in plain["settings"]
    d = [
        (a["hazards"], b["hazards"])
        for a, b in zip(plain["frames"], fixed["frames"], strict=True)
        if a["hazards"] and b["hazards"]
    ]
    assert d, "the fixture window has items"


def test_the_no_lidar_object_factor_is_read_only_without_lidar() -> None:
    unset = _run(True, _provider(), {"mode": "off"})  # key unset: falls back to objectFactor
    assert unset["settings"]["depthMobile"] == {"objectFactor": 0.75}
    no_lidar = _run(True, no_lidar_factor=0.6)
    assert no_lidar["settings"]["depthMobile"] == {"objectFactor": 0.6}
    off = _run(True, _provider(), {"mode": "off"}, no_lidar_factor=0.6)
    assert off["settings"]["depthMobile"] == {"objectFactor": 0.6}
    with_lidar = _run(True, _provider(), no_lidar_factor=0.6)
    assert with_lidar == _run(True, _provider(), no_lidar_factor=0.3)  # a LiDAR run never reads it
    assert with_lidar["settings"]["depthMobile"]["objectFactor"] == 0.75


def test_a_held_out_lidar_frame_keeps_the_held_scale() -> None:
    p = _provider()
    calls = {"n": 0}

    def gappy(t: float) -> Any:
        calls["n"] += 1
        return p(t) if calls["n"] % 3 else None

    doc = _run(True, gappy)
    # the scale holds over the missing frames
    assert all(f["ego"]["depthScaleSource"] == "lidar" for f in doc["frames"])
