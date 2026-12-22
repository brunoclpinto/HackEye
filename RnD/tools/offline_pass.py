"""v26.5.7: re-run the collision pass (and the world-map pass) of a Lab run in memory + a scratch directory: nothing is written into the Lab's
store (no collision id is allocated, ``run.json`` is not touched). Used by ``ground_lidar_check.py`` and ``speech_audit.py``.

    with offline_pass.scratch(run_id, {"collision": {"horizon.source": "fused"}}, worldmap=True) as p:
        p.hazards, p.events, p.dir (hazards.json / events.json / worldmap.npz)

Run it in the Lab container (``docker exec rnd-lab-1 sh -c "cd /rnd && python tools/..."``): it reads the run, the recording's sensors and its LiDAR.
"""
from __future__ import annotations

import contextlib
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import engine.core.paths  # noqa: E402,F401  (loads src/engine before tests/ shadows it)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@contextlib.contextmanager
def scratch(run_id: str, overrides: dict[str, Any] | None = None, worldmap: bool = False, label: str = "offline",
            reuse: str | Path | None = None, keep: str | Path | None = None) -> Iterator[SimpleNamespace]:
    """The collision pass of ``run_id`` under ``overrides`` ({"collision": {...}, "worldmap": {...}}) into a temporary directory.
    ``reuse`` = a directory kept by an earlier call (``keep``): its hazards.json / events.json stand in for the collision pass (only the world-map
    pass runs, with ``overrides["worldmap"]``). ``keep`` = copy hazards.json / events.json / worldmap.npz there when done."""
    from lab import collisions
    from lab.stages import collision as stage_collision
    from lab.stages import worldmap as stage_worldmap
    from lab.store import runs

    tmp = tempfile.TemporaryDirectory(prefix="hackeye-offline-")
    cdir = Path(tmp.name)
    store: dict[str, Any] = {}
    patched = {
        "allocate": lambda rid: "cX",
        "collision_dir": lambda rid, cid: cdir,
        "write_doc": lambda rid, cid, doc: store.update(doc=doc),
        "read_doc": lambda rid, cid: store.get("doc"),
        "register": lambda rid, cid: None,
        "resolve": lambda run, cid: "cX",
    }
    saved = {k: getattr(collisions, k) for k in patched}
    saved_update = runs._update_run
    try:
        for k, v in patched.items():
            setattr(collisions, k, v)
        runs._update_run = lambda *a, **k: None  # type: ignore[assignment]
        if reuse is not None:
            import shutil

            for n in ("hazards.json", "events.json"):
                shutil.copy(Path(reuse) / n, cdir / n)
            doc = {"id": "cX", "overrides": overrides or {}}
            store["doc"] = doc
        else:
            doc = stage_collision.collision_pass(run_id, overrides, label=label)
            assert doc is not None
        out = SimpleNamespace(dir=cdir, doc=doc, hazards=json.loads((cdir / "hazards.json").read_text()),
                              events=json.loads((cdir / "events.json").read_text())["events"])
        if worldmap:
            stage_worldmap.worldmap_pass(run_id, "cX")
        if keep is not None:
            import shutil

            Path(keep).mkdir(parents=True, exist_ok=True)
            for n in ("hazards.json", "events.json", "worldmap.npz"):
                if (cdir / n).exists():
                    shutil.copy(cdir / n, Path(keep) / n)
        yield out
    finally:
        for k, v in saved.items():
            setattr(collisions, k, v)
        runs._update_run = saved_update  # type: ignore[assignment]
        tmp.cleanup()
