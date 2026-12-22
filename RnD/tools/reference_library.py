"""Maintenance of the reference library (v26.4.1).

    docker exec rnd-lab-1 python /rnd/tools/reference_library.py --gait [recording ...]

``--gait`` recomputes ``metrics.pose.gait`` of every library copy in place (CPU only, no rebuild): the recording's accelerometer
(``sensors_for``: GoPro GPMF or the iPhone host IMU) over the run range, the library copy's ``reference.json`` (path, duration) and its c1 ``collision.json``
(user height, camera height). The library is ``HACKEYE_REFERENCE_DIR`` (default ``/media/reference``)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import reference as ref  # noqa: E402
from lab import recordings  # noqa: E402
from lab.stages import reference as stage  # noqa: E402


def _sensors(rec: str):  # type: ignore[no-untyped-def]
    """The recording's telemetry on its time line through the Lab (``sensors_for``): GoPro GPMF, or the host IMU of an
    iPhone / folder recording (v26.5.2). None when the recording or its telemetry is gone."""
    try:
        return recordings.sensors_for(rec)
    except Exception as exc:  # noqa: BLE001
        print(f"{rec}: Lab sensors unavailable ({exc!r})", file=sys.stderr)
        return None


def recompute(lib: Path, rec: str, cfg: dict) -> dict:  # type: ignore[type-arg]
    d = lib / rec
    doc_path = d / "reference" / "reference.json"
    doc = json.loads(doc_path.read_text())
    req = json.loads((d / "run.json").read_text())["request"]
    coll = json.loads((d / "collision.json").read_text()) if (d / "collision.json").exists() else {}
    resolved = coll.get("resolved") or {}
    pose = doc["metrics"]["pose"]
    cam_h = float(resolved.get("cameraHeightM") or doc["settings"]["cameraHeightM"])
    gait = stage.gait_from_sensors(
        _sensors(rec),
        float(req["start"]),
        float(req["end"]),
        float(pose["pathM"]),
        float(pose["durationS"]),
        resolved.get("userHeightM"),
        cam_h,
        cfg,
    )
    pose["gait"] = gait
    tmp = doc_path.with_name("reference.json.tmp")
    tmp.write_text(json.dumps(doc))
    os.replace(tmp, doc_path)
    return gait  # type: ignore[no-any-return]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gait", action="store_true", help="recompute metrics.pose.gait of every library copy")
    ap.add_argument("recordings", nargs="*")
    args = ap.parse_args()
    if not args.gait:
        ap.error("nothing to do: pass --gait")
    lib = stage.library_dir()
    cfg = ref.load_config()
    recs = args.recordings or sorted(p.name for p in lib.iterdir() if (p / "reference" / "reference.json").is_file())
    for rec in recs:
        try:
            g = recompute(lib, rec, cfg)
        except Exception as exc:  # noqa: BLE001
            print(f"{rec}: FAILED {exc!r}")
            continue
        print(f"{rec}: {json.dumps(g)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
