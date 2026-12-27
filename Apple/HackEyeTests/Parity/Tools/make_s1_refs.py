"""HKA26.2 X2: reference values for the Swift port of the S1 front end (OpenCV operations), written on the Mac.

The golden corpus (common/fixtures/parity) has no source frames for the motion track and no 4K frames for the
INTER_AREA resize, so this script makes them with OpenCV and the Lab's own motion code (RnD/src
engine.infer.egoflow.flow, engine.core.foe), from the corpus' letterboxed frames and a synthetic pattern. Output:
Apple/HackEyeTests/Parity/Fixtures/s1_refs.npz (read by S1FrontEndTests).

Run (a throwaway venv, never in the app):
    python3 -m venv /tmp/hkcv && /tmp/hkcv/bin/pip install numpy scipy "opencv-python-headless<5"
    /tmp/hkcv/bin/python -I Apple/HackEyeTests/Parity/Tools/make_s1_refs.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "RnD" / "src"))
from engine.infer.egoflow.flow import ResidualFlowTrack, residual_and_foe  # noqa: E402

FRAMES = ROOT / "common/fixtures/parity/t0003-0015__lidar/frames/seg"
OUT = ROOT / "Apple/HackEyeTests/Parity/Fixtures/s1_refs.npz"
MW, MH = 160, 90


def synth(w: int, h: int) -> np.ndarray:
    """The deterministic RGB test pattern (same formula in S1FrontEndTests.synth)."""
    y, x = np.mgrid[0:h, 0:w].astype(np.int64)
    c = np.arange(3, dtype=np.int64)[None, None, :]
    v = (x[..., None] * 7 + y[..., None] * 13 + ((x * y) % 31)[..., None] * 5 + c * 50) % 256
    return v.astype(np.uint8)


def frame_rgb(i: int) -> np.ndarray:
    """Valid 1280x720 region (rows 8..727) of letterboxed frame i, RGB."""
    bgr = cv2.imread(str(FRAMES / f"{i}.png"), cv2.IMREAD_COLOR)
    return cv2.cvtColor(bgr[8:728], cv2.COLOR_BGR2RGB)


def motion_step(prev: np.ndarray | None, small_u8: np.ndarray, win: np.ndarray) -> tuple[float, float]:
    """lab.stages.frames._FrameReader._motion, the phase-correlation half."""
    if prev is None:
        return 0.0, 0.0
    (sx, sy), _ = cv2.phaseCorrelate(prev, small_u8.astype(np.float32), win)
    return sx / MW, sy / MH


def main() -> None:
    out: dict[str, np.ndarray] = {}
    s = synth(1920, 1080)
    out["area_synth_640x360"] = cv2.resize(s, (640, 360), interpolation=cv2.INTER_AREA)  # x3 integer
    out["area_synth_160x90"] = cv2.resize(s, (160, 90), interpolation=cv2.INTER_AREA)  # x12 integer
    out["area_synth_704x400"] = cv2.resize(s, (704, 400), interpolation=cv2.INTER_AREA)  # fractional both axes
    out["area_synth2_320x180"] = cv2.resize(synth(640, 360), (320, 180), interpolation=cv2.INTER_AREA)  # x2
    f = (synth(160, 88)[..., 0].astype(np.float32) / 25.0 + 0.3)
    out["area_float_120x68"] = cv2.resize(f, (120, 68), interpolation=cv2.INTER_AREA)  # depth storage resize

    rgb0 = frame_rgb(0)
    out["gray_crop"] = cv2.cvtColor(rgb0[300:480, 400:720], cv2.COLOR_RGB2GRAY)  # BGR2GRAY of the same pixels
    out["rgb_640x360_f0"] = cv2.resize(rgb0, (640, 360), interpolation=cv2.INTER_AREA)
    out["rgb_640x352_f0"] = cv2.resize(out["rgb_640x360_f0"], (640, 352), interpolation=cv2.INTER_AREA)

    win = cv2.createHanningWindow((MW, MH), cv2.CV_32F)
    smalls = [cv2.resize(cv2.cvtColor(frame_rgb(i), cv2.COLOR_RGB2GRAY), (MW, MH), interpolation=cv2.INTER_AREA)
              for i in range(4)]
    out["gray_160x90"] = np.stack(smalls)
    out["sobel_mag"] = np.hypot(cv2.Sobel(smalls[0], cv2.CV_32F, 1, 0, ksize=3),
                                cv2.Sobel(smalls[0], cv2.CV_32F, 0, 1, ksize=3)).astype(np.float32)
    pc, flows, ra = [], [], []
    for a, b in [(0, 1), (1, 2), (2, 3)]:
        (sx, sy), _ = cv2.phaseCorrelate(smalls[a].astype(np.float32), smalls[b].astype(np.float32), win)
        pc.append([sx, sy])
        flows.append(cv2.calcOpticalFlowFarneback(smalls[a], smalls[b], None, 0.5, 3, 15, 3, 5, 1.2, 0))
        ra.append(residual_and_foe(smalls[a], smalls[b]))
    out["pc_pairs"] = np.array(pc, np.float64)
    out["flow_pairs"] = np.stack(flows).astype(np.float32)
    out["ra_pairs"] = np.array(ra, np.float64)

    # A walking-like sequence: zoom about (0.55 W, 0.5 H) plus a slow pan, 12 source frames, through the Lab's
    # motion step (phase correlation + ResidualFlowTrack).
    g = cv2.cvtColor(rgb0, cv2.COLOR_RGB2GRAY)
    seq, rows = [], []
    track, prev = ResidualFlowTrack(), None
    for k in range(12):
        sc, cx, cy = 1.0 + 0.012 * k, 0.55 * 1280, 0.5 * 720
        m = np.array([[sc, 0, (1 - sc) * cx + 2.0 * k], [0, sc, (1 - sc) * cy + 0.7 * k]], np.float64)
        warped = cv2.warpAffine(g, m, (1280, 720), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        small_u8 = cv2.resize(warped, (MW, MH), interpolation=cv2.INTER_AREA)
        dx, dy = motion_step(prev, small_u8, win)
        prev = small_u8.astype(np.float32)
        resid = track.push(small_u8)
        rows.append([dx, dy, resid, track.foe])
        seq.append(small_u8)
    out["seq_frames"] = np.stack(seq)
    out["seq_motion"] = np.array(rows, np.float64)
    out["opencv_version"] = np.array([int(v) for v in cv2.__version__.split(".")[:3]], np.int64)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT, **out)
    for k, v in out.items():
        print(k, v.shape, v.dtype)
    print("seq_motion", out["seq_motion"])
    print("pc", out["pc_pairs"], "ra", out["ra_pairs"])


if __name__ == "__main__":
    main()
