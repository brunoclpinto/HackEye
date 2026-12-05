"""v26.4.7 S3: the review fixtures under the course-source arms (I image / W world under rule tracks / WL world under
learned tracks). Per arm: speech / collision beeps, the user's correct ticks kept (same words within 0.7 s; beeps apart)
and the wrong ones (remove / incorrect) still said.

    cd /rnd && python tools/course/course_fixtures.py [--arms I,K2] [--stride N] [--json out.json]      (Lab container: needs /hackeye-models for WL)

v26.4.9: ``--stride N`` scores every N-th recorded frame (the plain low-rate arm: N = 2 is 3 fps, N = 3 is 2 fps); the arms K2 / K3 run the
keyframe mode on every 2nd / 3rd tick (``perception.keyframeEvery``); ``--arms`` picks arms by name (default I, W, WL).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import engine.core.paths  # noqa: E402,F401  (load the real ``engine`` first: collision_score puts tests/ on the path too)

sys.path.insert(0, str(ROOT / "tools"))
import collision_score as cs  # noqa: E402

ARMS = {
    "I": {},
    "W": {"roles.courseSource": "world"},
    "WL": {"roles.courseSource": "world", "worldTracks.model": "learned"},
    "K2": {"perception.keyframeEvery": 2},
    "K3": {"perception.keyframeEvery": 3},
}
DEFAULT_ARMS = ("I", "W", "WL")


def main() -> int:
    names = [n for n in cs.ALL_NAMES if json.loads((cs.FIXTURES / f"{n}.json").read_text()).get("annotations")]
    argv = sys.argv[1:]
    stride = int(argv[argv.index("--stride") + 1]) if "--stride" in argv else 1
    arms = argv[argv.index("--arms") + 1].split(",") if "--arms" in argv else list(DEFAULT_ARMS)
    out = {}
    for arm in arms:
        rows = cs.run_variant(ARMS[arm], names, stride=stride)
        tot = {k: sum(r[k] for r in rows) for k in ("sp", "bp", "n", "ex", "lb", "nbad", "bad")}
        out[arm] = {"total": tot, "rows": rows}
        print(arm, json.dumps(tot), flush=True)
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
