"""v26.5.20: byte-identity of the default-DA2 collision pass under the depth-profile merge (Lab container).

    python tools/ab/equiv_profile.py 0019 [0021 ...]     scratch pass of the default run vs its stored c1: hazards.json / events.json bytes"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "tools")
sys.path.insert(0, str(Path(__file__).parent))
import offline_pass  # noqa: E402
import sensor_ab as ab  # noqa: E402


def main() -> int:
    bad = 0
    for rec in sys.argv[1:]:
        rid = ab.RUNS[rec]
        c1 = ab.RUNS_DIR / rid / "collisions" / "c1"
        with tempfile.TemporaryDirectory() as tmp, offline_pass.scratch(rid, {}, keep=tmp):
            for n in ("hazards.json", "events.json"):
                same = (Path(tmp) / n).read_bytes() == (c1 / n).read_bytes()
                print(rec, n, "byte-identical" if same else "DIFFERENT", flush=True)
                bad += 0 if same else 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
