"""The decision head's Retrain step (v26.4.8, CPU): fine-tune the distilled weights on the review rows of today.

``status()`` reports the active weights (the release the pass reads), its date, its fold scores and the last retrain.
``retrain(annotations)`` rebuilds the review rows -- the reviewed fixtures replayed under ``rule`` (``extract_rows.py`` of HackEye-Models ``learned/decision/``)
plus the Lab's current reviews, mapped on the hazards / events of the collision run each verdict was made against -- fine-tunes from
the distilled weights (``Decision-HackEye26.4.8-distilled.pt``, with its rehearsal sample ``-replay.npz``, both written by
``learned/decision/train.py`` of HackEye-Models), picks the thresholds, and writes ``<LAB_DIR>/decision/Decision-<stamp>.pt`` plus ``decision.json``.
Nothing is activated: point ``decision.weights`` (or ``HACKEYE_DECISION_WEIGHTS``) at the new file and set ``decision.model``
``learned``. The same numpy fine-tune as the training tool (``engine.decision.tuning``); never the GPU. ``extract_rows`` and the tracking modules it needs are imported from the
HackEye-Models repo mounted read-only at ``HACKEYE_MODELS_REPO`` (default ``/hackeye-models-repo``); without that mount the Retrain
answers 503 (``ModelsRepoMissing``) and ``status()`` still works.
"""

# ruff: noqa: E501

from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from lab.store import collision_docs, recordings, util

if TYPE_CHECKING:
    from collections.abc import Iterator

DEFAULT_WEIGHTS = "/hackeye-models/Decision-HackEye26.4.8.pt"
_ROOT = Path(__file__).resolve().parents[2]
_TOOLS = _ROOT / "tools"


class ModelsRepoMissing(RuntimeError):
    """The HackEye-Models repo (``learned/decision`` + ``learned/tracking``) is not mounted: Retrain cannot run."""


def models_repo() -> Path:
    return Path(os.environ.get("HACKEYE_MODELS_REPO", "/hackeye-models-repo"))


def repo_tool_dirs() -> tuple[Path, Path]:
    """``(learned/decision, learned/tracking)`` of the HackEye-Models repo; raises ModelsRepoMissing when either is not there."""
    dec, trk = models_repo() / "learned" / "decision", models_repo() / "learned" / "tracking"
    if not (dec / "extract_rows.py").is_file() or not trk.is_dir():
        raise ModelsRepoMissing(
            f"The HackEye-Models repo is not mounted at {models_repo()} (learned/decision/extract_rows.py): "
            "the decision Retrain needs it (HACKEYE_MODELS_REPO, compose mount ../../HackEye-Models:/hackeye-models-repo:ro)"
        )
    return dec, trk


def weights_path() -> Path:
    """The release the pass reads: ``HACKEYE_DECISION_WEIGHTS``, else the default of ``decision.weights`` (a per-run config override of
    that key is not visible here)."""
    return Path(os.environ.get("HACKEYE_DECISION_WEIGHTS") or DEFAULT_WEIGHTS)


def base_path() -> Path:
    env = os.environ.get("HACKEYE_DECISION_BASE")
    if env:
        return Path(env)
    w = weights_path()
    return w.with_name(w.stem + "-distilled.pt")


def replay_path() -> Path:
    b = base_path()
    return b.with_name(b.stem.removesuffix("-distilled") + "-replay.npz")


def report_path() -> Path:
    w = weights_path()
    return w.with_name(w.stem + "-report.json")


def decision_dir() -> Path:
    return Path(recordings.LAB_DIR) / "decision"


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _weights_info(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    if not out["exists"]:
        return out
    from engine.decision import load_head

    st = path.stat()
    out.update(
        modifiedAt=datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),  # noqa: UP017
        bytes=st.st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest()[:16],
    )
    try:
        h = load_head(path)
        out.update(
            parameters=h.n_params,
            thresholds=h.thresholds,
            kind=h.meta.get("kind"),
            version=h.meta.get("version"),
            stamp=h.meta.get("stamp"),
            reviewRows=h.meta.get("reviewRows"),
        )
    except (OSError, ValueError, KeyError) as exc:
        out["error"] = str(exc)
    return out


def status() -> dict[str, Any]:
    """``{active, base, foldScores, last}``: the release, the retrain base, the fold scores of the training report, the last retrain."""
    rep = _read(report_path())
    return {
        "active": _weights_info(weights_path()),
        "base": {"path": str(base_path()), "exists": base_path().is_file(), "replay": replay_path().is_file()},
        "foldScores": None
        if rep is None
        else {"pooledHeldOut": rep.get("pooledHeldOut"), "folds": rep.get("folds"), "version": rep.get("version")},
        "last": _read(decision_dir() / "decision.json"),
    }


# ----------------------------------------------------------------------------------------------------- rows
@contextlib.contextmanager
def _tool_paths() -> Iterator[None]:
    """The tool directories on ``sys.path`` for the duration of the block only (HackEye-Models ``learned/tracking`` has a ``replay`` and a ``dataset``
    that must not shadow the tests' own modules afterwards)."""
    dec, trk = repo_tool_dirs()
    saved = list(sys.path)
    try:
        for p in (dec, _TOOLS, trk, _ROOT / "src"):
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
        import engine.decision  # noqa: F401  (load the real src/engine before tests/ shadows it)

        for p in (_ROOT / "tests", _ROOT):
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
        yield
    finally:
        sys.path[:] = saved


def _tools() -> tuple[Any, Any, Any]:
    """``(extract_rows, collision_score, tuning)``."""
    with _tool_paths():
        er = importlib.import_module("extract_rows")
        tu = importlib.import_module("engine.decision.tuning")
        cs = importlib.import_module("collision_score")
    return er, cs, tu


def fixture_rows(er: Any, tmp: Path) -> dict[str, npt.NDArray[Any]]:
    """The reviewed fixtures replayed under ``rule`` (``extract_rows reviews``) as one row dict."""
    with _tool_paths():
        er.run_reviews(SimpleNamespace(out=tmp, fixture=None))
    with np.load(tmp / "reviews.npz", allow_pickle=False) as z:
        return {k: z[k] for k in z.files if k != "meta"}


def lab_review_rows(
    er: Any, cs: Any, annotations: dict[str, list[dict[str, Any]]]
) -> tuple[list[dict[str, npt.NDArray[Any]]], dict[str, Any]]:
    """Row dicts of the Lab's current reviews: per recording and (run, collision run) the verdicts are mapped on that run's
    ``hazards.json`` / ``events.json`` (a wiped run is skipped and counted)."""
    parts: list[dict[str, npt.NDArray[Any]]] = []
    stat: dict[str, Any] = {"annotations": 0, "runsUsed": 0, "skippedNoRun": 0, "matched": 0}
    for rec, anns in sorted(annotations.items()):
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for a in anns:
            if a.get("kind") not in ("verdict", "added"):
                continue
            stat["annotations"] += 1
            if a.get("runId") and a.get("collisionId"):
                groups.setdefault((str(a["runId"]), str(a["collisionId"])), []).append(a)
            else:
                stat["skippedNoRun"] += 1
        for (run_id, cid), group in sorted(groups.items()):
            d = collision_docs.collision_dir(run_id, cid)
            try:
                doc = json.loads((d / "hazards.json").read_text())
                events = er.load_events(d / "events.json") or []
            except (OSError, ValueError):
                stat["skippedNoRun"] += len(group)
                continue
            meta = {"annotations": group}
            ticks, bads = cs.verdict_events(meta)
            items = er.review_items(meta, ticks, bads)
            cols, st = er.review_rows(doc, events, items, f"lab:{rec}")
            arr = er.to_arrays(cols)
            if len(arr["X"]):
                parts.append(arr)
            stat["runsUsed"] += 1
            stat["matched"] += st["matched"]
    return parts, stat


# ----------------------------------------------------------------------------------------------------- retrain
def retrain(annotations: dict[str, list[dict[str, Any]]], report: Any = None) -> dict[str, Any]:
    """Rebuild the review rows, fine-tune from the distilled weights and write the stamped weights file + ``decision.json``.
    ``annotations``: the Lab's reviews by recording (``reviews.list_annotations``); ``report(fraction)`` between the steps.
    Raises FileNotFoundError without the distilled weights / rehearsal sample."""
    from engine.decision.features import model_input  # noqa: F401  (import check: the engine package is there)

    base, replay_file = base_path(), replay_path()
    if not base.is_file() or not replay_file.is_file():
        raise FileNotFoundError(
            f"the retrain base {base} / {replay_file} is missing (learned/decision/train.py of HackEye-Models writes them)"
        )
    rep = report or (lambda _f: None)
    t0 = time.time()
    er, cs, tu = _tools()
    rep(0.05)
    with tempfile.TemporaryDirectory(prefix="decision-") as tmp:
        fix = fixture_rows(er, Path(tmp))
    rep(0.55)
    lab_parts, lab_stat = lab_review_rows(er, cs, annotations)
    allrows = tu.danger(tu.stack([fix, *lab_parts]))
    ry, rm = tu.review_targets(allrows)
    rev = {"X": allrows["X"], "y": ry, "m": rm}
    with np.load(replay_file, allow_pickle=False) as z:
        replay = {k: z[k] for k in z.files}
    params, mu, sd, meta0 = tu.load_params(base)
    rep(0.65)
    p = tu.finetune(params, mu, sd, rev, replay)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")  # noqa: UP017
    meta = {
        **{k: v for k, v in meta0.items() if k in ("version", "trainRows", "valRows")},
        "kind": "retrain",
        "stamp": stamp,
        "reviewRows": len(rev["X"]),
        "ft": tu.FT,
    }
    h = tu.build_head(p, mu, sd, meta)
    meta["thresholds"] = tu.choose_thresholds(
        h, replay, rev
    )  # no validation recordings in the Lab: the rehearsal sample stands in
    h = tu.build_head(p, mu, sd, meta)
    out = decision_dir() / f"Decision-{stamp}.pt"
    tu.save(out, p, mu, sd, meta)
    b, s = tu.decisions(h, allrows["X"])
    b0, s0 = tu.decisions(tu.build_head(params, mu, sd, meta0), allrows["X"])
    doc = {
        "stamp": stamp,
        "weights": str(out),
        "base": str(base),
        "finishedAt": util._now(),
        "seconds": round(time.time() - t0, 1),
        "rows": {
            "fixtureDangerRows": len(tu.danger(fix)["X"]),
            "labReviewRows": int(sum(len(x["X"]) for x in lab_parts)),
            "total": len(rev["X"]),
            "beepLabels": int((rm[:, 0] > 0).sum()),
            "speakLabels": int((rm[:, 1] > 0).sum()),
        },
        "labReviews": lab_stat,
        "thresholds": meta["thresholds"],
        "inSample": {"base": tu.review_counts(allrows, b0, s0), "retrained": tu.review_counts(allrows, b, s)},
    }
    util._write_json(decision_dir() / "decision.json", doc)
    rep(1.0)
    return doc
