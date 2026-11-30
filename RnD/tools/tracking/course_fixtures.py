"""v26.4.7 S3: the review fixtures under the course-source arms (I image / W world under rule tracks / WL world under
learned tracks). Per arm: speech / collision beeps, the user's correct ticks kept (same words within 0.7 s; beeps apart)
and the wrong ones (remove / incorrect) still said.

    cd /rnd && python tools/tracking/course_fixtures.py [--json out.json]      (Lab container: needs /models for WL)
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
}


def main() -> int:
    names = [n for n in cs.ALL_NAMES if json.loads((cs.FIXTURES / f"{n}.json").read_text()).get("annotations")]
    out = {}
    for arm, ov in ARMS.items():
        rows = cs.run_variant(ov, names)
        tot = {k: sum(r[k] for r in rows) for k in ("sp", "bp", "n", "ex", "lb", "nbad", "bad")}
        out[arm] = {"total": tot, "rows": rows}
        print(arm, json.dumps(tot), flush=True)
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
