"""HKA26.2 X3: full-length S2 series of the Lab's setup (the stage dumps keep only digests of them), written to
Apple/HackEyeTests/Parity/Fixtures/s2_refs.npz for an element-by-element check of the Swift port.

Run on the Mac with a venv holding numpy + scipy (+ opencv for the tools import), from anywhere:
    python make_s2_refs.py
Keys per window W (the lidar case; the nolidar twin has the same inputs): W/<name> for the arrays below."""

import sys
from pathlib import Path

import numpy as np

R = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(R / "RnD/src"), str(R / "RnD"), str(R / "RnD/tools")]
import parity_golden as pg  # noqa: E402
from engine.pipeline import stages as st  # noqa: E402

dev = pg.load_device_config(R / "common/config/device/hkm-v26.5.22.json")
out = {}
for case in ("t0003-0015__lidar", "t0068-0080__lidar", "t0269-0281__lidar"):
    c = R / "common/fixtures/parity" / case
    man = pg.json.loads((c / "manifest.json").read_text())
    ci = pg.read_inputs(c, man["inputs"])
    args = pg.pipeline_args(ci, dev, man["mode"])
    s = st.setup(**{"window": None, "progress": None, **args})
    w = case.split("__")[0]
    ss = s.sser
    flow = st._motion_series(args["motion"], s.settings.hfov_deg, s.ego_cfg, s.flow_lens)
    arrays = {
        "mt": s.mt_s, "cad_imu": ss["cad"], "stat_imu": ss["stat_imu"], "pitch": ss["pitch"], "roll": ss["roll"],
        "heading_imu": ss["heading_imu"], "heading_gps": ss["heading_gps"], "heading_dev": ss["heading_dev"],
        "heading_dev_abs": ss["heading_dev_abs"], "flow_cad": flow[1], "flow_hcum": flow[2], "flow_stat": flow[3],
        "walk_psi": s.walk_psi, "walk_valid": s.walk_valid,
    }
    for k, v in arrays.items():
        out[f"{w}/{k}"] = np.asarray(v)
dst = R / "Apple/HackEyeTests/Parity/Fixtures/s2_refs.npz"
np.savez_compressed(dst, **out)
print(dst, dst.stat().st_size, "bytes", len(out), "arrays")
