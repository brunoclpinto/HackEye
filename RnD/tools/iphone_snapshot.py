"""v26.6.1: (re)write ``tests/fixtures/iphone_rules_snapshots.json``, the behaviour snapshots of the iPhone rule windows.

Run in the Lab container (numpy + the engine), after an INTENDED behaviour change only, and say so in DECISIONS.md:
  docker exec -w /rnd rnd-lab-1 python tools/iphone_snapshot.py            # every window of tests/iphone_rules.WINDOWS + iphone0014_review1-5
  docker exec -w /rnd rnd-lab-1 python tools/iphone_snapshot.py NAME ...   # only these fixtures (the others are kept)
The replay is ``tests/replay.py`` with the shipped defaults (no conftest pins), the same code the tests run with the pins off."""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))


def main() -> None:
    from tests.iphone_rules import SNAPSHOTS, WINDOWS, snap
    from tests.replay import load_fixture, replay

    names = sys.argv[1:] or [*WINDOWS, *(f"iphone0014_review{i}" for i in range(1, 6))]
    out: dict = json.load(open(SNAPSHOTS)) if SNAPSHOTS.exists() else {}
    for name in names:
        meta, _ = load_fixture(name)
        for w in meta["windows"]:
            with contextlib.redirect_stderr(io.StringIO()):
                _m, _doc, ev = replay(name, window=w["key"])
            key = f"{name}/{w['key']}"
            out[key] = snap(ev)
            print(f"{key}: {len(out[key]['events'])} events, {len(out[key]['tones'])} tones")
    with open(SNAPSHOTS, "w") as f:
        json.dump(dict(sorted(out.items())), f, separators=(",", ":"))


if __name__ == "__main__":
    main()
