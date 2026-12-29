"""Vectors for the app's float INTER_AREA port (HKA26.3 A0.2; Apple/Models/Workflows/Live/Inference/Raster.swift).

The phone resizes the depth model's output to the 120x68 grid. Portrait output is 88 wide x 160 tall (an upscale on
the width), landscape output is 160 x 88. cv2 takes the area average only when both axes shrink; otherwise it runs
the linear path with area-mode taps, which the app ports.

Writes, into Apple/HackEyeTests/Fixtures/resize/ (float32, shape (rows, cols)):
  portrait_in.npy   (160, 88)   m[y, x] = sin(0.37 x) + 0.01 y**1.5, NaN at (x=5, y=7), 0 at (x=40, y=60)
  portrait_out.npy  (68, 120)   cv2.resize(portrait_in, (120, 68), interpolation=cv2.INTER_AREA)
  landscape_in.npy  (88, 160)   the same formula on the 160 x 88 grid (NaN at x=5, y=7, 0 at x=40, y=60)
  landscape_out.npy (68, 120)   the same resize
The positions "(5, 7)" and "(40, 60)" of the plan are (x, y), i.e. m[7, 5] and m[60, 40].

Generated with opencv-python-headless 5.1.0, numpy 2.6.0 (throwaway venv on the Mac; the Lab re-runs it in its
container). Run: python RnD/tools/resize_vectors.py [out_dir]
"""
import sys
from pathlib import Path

import cv2
import numpy as np


def make(w: int, h: int) -> np.ndarray:
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    m = (np.sin(0.37 * x) + 0.01 * y**1.5).astype(np.float32)
    m[7, 5] = np.nan
    m[60, 40] = 0.0
    return m


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "Apple/HackEyeTests/Fixtures/resize"
    out.mkdir(parents=True, exist_ok=True)
    for name, (w, h) in {"portrait": (88, 160), "landscape": (160, 88)}.items():
        m = make(w, h)
        r = cv2.resize(m, (120, 68), interpolation=cv2.INTER_AREA)
        assert m.dtype == np.float32 and r.dtype == np.float32 and r.shape == (68, 120)
        np.save(out / f"{name}_in.npy", m)
        np.save(out / f"{name}_out.npy", r)
        print(name, m.shape, "->", r.shape, "NaN cells:", int(np.isnan(r).sum()))


if __name__ == "__main__":
    main()
