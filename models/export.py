#!/usr/bin/env python3
"""Load a fine-tuned checkpoint via Ultralytics and optionally export ONNX.

Run inside the RnD container (it needs torch + ultralytics):

    docker compose run --rm rnd \
        python /models/export.py --checkpoint /models/segmentation.pt --onnx --imgsz 896 512

The .pt files this expects come from the training repos, not from converting
the CoreML packages in Apple/Models/YOLO/ backwards — see models/README.md.
"""

import argparse
import sys

from ultralytics import YOLO


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", required=True, help="Path to a .pt checkpoint")
    parser.add_argument("--onnx", action="store_true", help="Also export to ONNX")
    parser.add_argument("--imgsz", type=int, nargs=2, metavar=("H", "W"), default=[896, 512])
    args = parser.parse_args()

    model = YOLO(args.checkpoint)
    print(f"Loaded: {args.checkpoint}")
    print(f"Task: {model.task}")

    try:
        names = model.names
        print(f"Classes ({len(names)}): {names}")
    except Exception:
        print("Could not read model.names — this may not be a standard detection/segmentation head.")

    if args.onnx:
        out = model.export(format="onnx", imgsz=args.imgsz)
        print(f"Exported ONNX: {out}")


if __name__ == "__main__":
    sys.exit(main())
