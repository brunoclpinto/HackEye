"""The decision-head Retrain job (v26.4.8): one at a time, in a daemon thread, CPU only (never the GPU queue).

`start_retrain(annotations)` starts the thread and returns the ``running`` document; `status()` is that document (also kept in
``<LAB_DIR>/decision/job.json``, so a Lab restart mid-job reads as an error). The work is `lab.stages.decision.retrain`, read as an
attribute at call time (tests patch it).
"""

# ruff: noqa: E501

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from lab.stages import decision as stage
from lab.store import errors, util

if TYPE_CHECKING:
    from pathlib import Path

_lock = threading.Lock()
_state: dict[str, Any] = {"status": "idle"}
_thread: threading.Thread | None = None


def _path() -> Path:
    return stage.decision_dir() / "job.json"


def _set(**kw: Any) -> None:
    _state.update(kw)
    try:
        _path().parent.mkdir(parents=True, exist_ok=True)
        util._write_json(_path(), dict(_state))
    except OSError:
        pass


def job_active() -> bool:
    return _thread is not None and _thread.is_alive()


def status() -> dict[str, Any]:
    """The job document: ``idle`` | ``running`` | ``done`` (with the retrain document) | ``error``. A ``running`` document without a live
    thread (the Lab restarted) reads as an error."""
    with _lock:
        doc = dict(_state)
    if doc["status"] == "idle":
        old = stage._read(_path())
        if isinstance(old, dict):
            doc = old
    if doc.get("status") == "running" and not job_active():
        doc = {**doc, "status": "error", "error": "The retrain was interrupted (the Lab restarted)"}
    return doc


def start_retrain(annotations: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Start the retrain; RunConflict (409) while one runs."""
    global _thread  # noqa: PLW0603
    with _lock:
        if job_active():
            raise errors.RunConflict("A retrain is already running")
        _set(status="running", progress=0.0, error=None, startedAt=util._now(), result=None)
        _thread = threading.Thread(target=_run, args=(annotations,), name="decision-retrain", daemon=True)
        _thread.start()
        return dict(_state)


def _run(annotations: dict[str, list[dict[str, Any]]]) -> None:
    t0 = time.time()
    try:
        doc = stage.retrain(annotations, report=lambda f: _set(progress=round(float(f), 3)))
        _set(status="done", progress=1.0, error=None, result=doc, seconds=round(time.time() - t0, 1))
    except BaseException as exc:
        util._log(f"decision retrain FAILED: {exc!r}")
        _set(status="error", error=getattr(exc, "message", None) or str(exc) or repr(exc))
