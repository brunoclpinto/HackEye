"""Frozen device config of the Lab default workflow (``common/docs/device-parity.md`` section 1).

Writes ``common/config/device/hkm-v<lab version>.json``: the collision config merged with the ``hkm`` depth profile,
the world-map config, the resolved sound table, and the exact inference constants the Lab uses (segmentation, HKM depth
with its conditioning, ego motion), plus the sha256 of the canonical JSON of everything else. The iOS app reads only
this file. Run inside the rnd image from ``RnD/``::

    docker compose run --rm --entrypoint python rnd tools/export_device_config.py --lab-version v26.5.22
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

RND = Path(__file__).resolve().parents[1]
for _p in (str(RND / "src"), str(RND)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SPEC = "hackeye-device-config/1"
DEPTH_PROFILE = "hkm"
SEG_MAPPING = "safety_mapping_hackeye48.json"  # the mapping of the default seg model (48 classes, model order)


def canonical(obj: Any) -> str:
    """The canonical JSON text the sha256 is taken over (contract section 1)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_of(doc: dict[str, Any]) -> str:
    """sha256 (hex) of the canonical JSON of every key of ``doc`` except ``sha256`` itself."""
    body = {k: v for k, v in doc.items() if k != "sha256"}
    return hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()


def default_hkm_collision_config() -> dict[str, Any]:
    """``collision.load_config()`` merged with the ``hkm`` depth profile and no run overrides: what
    ``lab.stages.collision.collision_pass`` builds for a default ``hkm`` run (same two functions, same order)."""
    import collision
    from lab import collisions
    from lab.store import constants

    cfg, name = collisions.apply_depth_profile(collision.load_config(), constants.canonical_depth("hkm"), {})
    if name != DEPTH_PROFILE:
        raise RuntimeError(f"depth profile {name!r}, expected {DEPTH_PROFILE!r}")
    out: dict[str, Any] = cfg
    return out


def sound_table(collision_cfg: dict[str, Any]) -> dict[str, Any]:
    """The tone table the Lab plays: ``tones.sounds`` defaults with the Lab display overrides (``lab.sounds``) applied,
    clamped to ``tones.soundRanges`` (``engine.sounds.tones.resolve_sounds``), plus the tone schedule constants."""
    from engine.sounds.tones import resolve_sounds
    from lab import sounds as lab_sounds

    tones = collision_cfg["tones"]
    profile = lab_sounds.profile()
    resolved = resolve_sounds(tones, profile)
    return {
        **resolved,
        "overrides": {"kinds": profile.get("kinds") or {}, "speechRate": profile.get("speechRate")},
        "ranges": tones["soundRanges"],
    }


def seg_block() -> dict[str, Any]:
    """The segmentation pass of ``lab.stages.inference._run_job`` for a phone recording (full frame)."""
    from engine.core.paths import find_common_dir
    from engine.infer.segmentation.mapping import _load_mapping
    from lab.store import constants
    from profiles import resolve_input_spec

    land = resolve_input_spec(3840, 2160, "736p", None, None)
    port = resolve_input_spec(2160, 3840, "736p", None, None)
    # the model's class names (``cache.class_names`` of the Lab) = the names of the mapping ``select_mapping`` picks for
    # the default model: the 48-class HackEye taxonomy
    classes, _ = _load_mapping(find_common_dir() / "config" / SEG_MAPPING)
    names = [classes[i]["name"] for i in sorted(classes)]
    return {
        "model": Path(constants.DEFAULT_MODEL).stem,
        "profile": "736p",
        "inputLandscape": [land.dst_w, land.dst_h],
        "inputPortrait": [port.dst_w, port.dst_h],
        "grid": [constants.GRID_W, round(constants.GRID_W * 2160 / 3840)],
        "gridPortrait": [constants.GRID_W, round(constants.GRID_W * 3840 / 2160)],
        "gridRule": "gridWidth 240; gridHeight = round(240 * srcH / srcW) (full-frame run, 16:9 source)",
        "resample": "INTER_AREA" if constants.MOBILE_RESAMPLE == "area" else "INTER_LINEAR",
        "resampleGoPro": "INTER_LINEAR",
        "classes": names,
        "mapping": SEG_MAPPING,
        "noData": constants.NO_DATA,
        "steps": [
            "rgb = BGR2RGB(source frame)",
            "letterbox: scale = min(dstW/srcW, dstH/srcH); resized = round(src * scale) with `resample`; centred on a "
            "black canvas (padX = (dstW - resizedW)/2, padY likewise)",
            "classIds = model(letterboxed) argmax, shape (dstH, dstW)",
            "cells in the letterbox padding (floor(pad / scaleCell) .. ceil((dst - pad) / scaleCell) - 1 per axis) "
            "become the class `nature sky`",
            "crop rows round(padY) .. round(padY + srcH * scale) and columns round(padX) .. round(padX + srcW * scale)",
            "resize the crop to the grid with INTER_NEAREST",
        ],
    }


def depth_block() -> dict[str, Any]:
    """The HKM depth pass: network input, the conditioning vector of ``lab.stages.depthcond.HkmCamera``, the metres
    formula and how the map is stored."""
    from engine.infer.depth import hkm
    from lab.store import constants

    cfg = default_hkm_collision_config()
    mod = hkm.load_student_module()
    imu = (cfg.get("ego") or {}).get("imu") or {}
    body = cfg["body"]
    return {
        "model": Path(hkm.DEFAULT_WEIGHTS).stem,
        "inputLandscape": list(hkm.LANDSCAPE_WH),
        "inputPortrait": list(hkm.PORTRAIT_WH),
        "outputStride": 4,
        "grid": [constants.DEPTH_W, constants.DEPTH_H],
        "prepare": "INTER_AREA resize to the input width (height round(h * ow / w)), then INTER_AREA to the input "
        "height when that differs; RGB uint8 / 255 -> (1, 3, H, W) float32",
        "metres": "exp(net)*f/300",
        "canonicalFocal": hkm.CANONICAL_FOCAL,
        "focal": "f = 0.5 * (fx * ow / w + fy * oh / h), (fx, fy) in pixels of the (w x h) source frame, (ow x oh) the "
        "network input",
        "storage": {
            "resize": "INTER_AREA from the net output (H/4 x W/4) to the grid",
            "invalid": "non-finite or <= 0 becomes NaN",
            "clipM": [constants.DEPTH_MIN_M, constants.DEPTH_MAX_M],
            "dtype": "float16",
        },
        "cond": {
            "vector": ["(heightM - 1.4) / 0.5", "pitchDeg / 30 deg in rad", "sin(pitch)", "cos(pitch) - 1"],
            "dim": int(mod.COND_DIM),
            "heightRefM": float(mod.HEIGHT_REF_M),
            "heightScaleM": float(mod.HEIGHT_SCALE_M),
            "pitchScaleRad": "radians(30)",
            "noInformation": "zeros(4) when heightM and pitchDeg are both absent; one absent: pitch 0 / height 1.4 m",
            "heightM": "phone with telemetry: camera_height_mobile_m = heightRatioMobile[cameraLocation] * userHeightM "
            "+ heightOffsetM, else the camera height of the settings (collision.resolve_settings)",
            "heightRatioMobile": {
                k: float(v["heightRatioMobile"]) for k, v in body["cameraLocations"].items() if "heightRatioMobile" in v
            },
            "heightOffsetM": {k: float(v.get("heightOffsetM", 0.0)) for k, v in body["cameraLocations"].items()},
            "defaultUserHeightM": float(body["defaultUserHeightM"]),
            "defaultCameraLocation": str(body["defaultCameraLocation"]),
            "pitchDeg": "minus the engine gravity pitch (engine: + = up; model: + = down), see pitchTime",
            "pitchSource": str(imu.get("mobilePitchSource", "grav")),
            "pitchTime": "np.interp(t, sensorTimes - mobileTimeOffsetS, pitch)",
            "mobileTimeOffsetS": float(imu.get("mobileTimeOffsetS", 0.0)),
            "pitchFallback": "accelerometer pitch (gravityTauS) when there is no gravity vector; 0 deg without IMU "
            "or with request depthCond = zeros",
            "gravityTauS": float((cfg.get("ego") or {}).get("gravityTauS", 0.5)),
        },
        "kSource": "per-frame K (sens.frame_K at sens.frame_t, nearest frame, scaled by srcW / lens.w), else the "
        "median lens fx / fy, else a pinhole from the horizontal field of view",
    }


def motion_block() -> dict[str, Any]:
    """The per-source-frame ego motion of ``lab.stages.frames._FrameReader`` (phase correlation + residual flow)."""
    from engine.infer.egoflow import flow
    from lab.stages import frames

    return {
        "size": [frames.MOTION_W, frames.MOTION_H],
        "every": "source frame",
        "gray": "BGR2GRAY of the full source frame, INTER_AREA resize to size, uint8",
        "phaseCorrelate": {
            "input": "float32 of the previous and the current 160x90 gray frame",
            "window": "cv2.createHanningWindow((160, 90), CV_32F)",
            "dx": "shiftX / 160",
            "dy": "shiftY / 90",
            "first": "0, 0 for the first source frame",
        },
        "residualFlow": {
            "lagFrames": flow.LAG_FRAMES,
            "texture": "hypot(Sobel(prev, CV_32F, 1, 0, ksize 3), Sobel(prev, CV_32F, 0, 1, ksize 3)) > gradMin",
            "gradMin": flow.GRAD_MIN,
            "minTextured": flow.MIN_TEXTURED,
            "farneback": {
                "pyrScale": 0.5,
                "levels": 3,
                "winsize": 15,
                "iterations": 3,
                "polyN": 5,
                "polySigma": 1.2,
                "flags": 0,
            },
            "residual": "median over textured pixels of hypot(u - median(u), v - median(v)) (px of the 160x90 frame)",
            "foe": "engine.core.foe.foe_x(u, v, textured) / 160 (fraction of the width)",
            "noVerdict": "NaN (the first lagFrames frames; fewer than minTextured textured pixels)",
        },
        "columns": ["dx", "dy", "resid", "foe"],
        "times": "video time (s) of each source frame",
    }


def build(lab_version: str) -> dict[str, Any]:
    """The device config document (with its ``sha256``)."""
    import worldmap

    cfg = default_hkm_collision_config()
    doc: dict[str, Any] = {
        "spec": SPEC,
        "labVersion": lab_version,
        "depthProfile": DEPTH_PROFILE,
        "collision": cfg,
        "worldmap": worldmap.load_config(),
        "sounds": sound_table(cfg),
        "inference": {"seg": seg_block(), "depth": depth_block(), "motion": motion_block()},
    }
    doc["sha256"] = sha256_of(doc)
    return doc


def out_path(lab_version: str, out_dir: Path | None = None) -> Path:
    from engine.core.paths import find_common_dir

    return (out_dir or find_common_dir() / "config" / "device") / f"hkm-{lab_version}.json"


def write(doc: dict[str, Any], path: Path) -> None:
    """The file: the document in its natural key order (the order the Lab's own loaders give, which a replay in Python
    keeps) with a 2-space indent and one trailing newline; the sha256 is over the canonical form, not over this text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lab-version", default=None, help="version string of the file name (default: RnD/VERSION)")
    ap.add_argument("--out-dir", type=Path, default=None, help="default: common/config/device")
    args = ap.parse_args(argv)
    version = args.lab_version or (RND / "VERSION").read_text().strip()
    doc = build(version)
    path = out_path(version, args.out_dir)
    write(doc, path)
    print(f"{path}  sha256 {doc['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
