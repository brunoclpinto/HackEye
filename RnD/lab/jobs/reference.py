"""The offline-reference job (v26.4.0): one at a time per Lab, in a daemon thread (the model runs on the GPU inside the
stage, never through the analysis queue).

`start_job` checks the run, refuses (409) while an analysis run, a collision job or another reference job is active,
writes ``reference.json`` as ``running`` and starts the thread; `Job.report` raises `errors._Cancelled` once the job was
cancelled. The analysis queue (`lab.jobs.queue.submit_run`) and the collision job refuse to start while this job is
active.
Lock order as the collision job: `collision_docs._lock`, then `runs._state_lock`. The build itself is
`lab.stages.reference.build_reference`, read as an attribute at call time (tests patch it).
"""

from __future__ import annotations

import shutil
import threading
import time
from typing import TYPE_CHECKING, Any

from lab.jobs import collision as jcoll
from lab.stages import reference as stage
from lab.store import collision_docs as cdocs
from lab.store import errors, runs, util

if TYPE_CHECKING:
    from collections.abc import Callable

_WRITE_EVERY_S = 0.5


class Job:
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.cancel = threading.Event()
        self.finished = threading.Event()
        self.progress = 0.0
        self.thread: threading.Thread | None = None
        self._written = 0.0

    def report(self, fraction: float) -> None:
        """Called between keyframes / windows by the stage; raises when the job was cancelled."""
        if self.cancel.is_set():
            raise errors._Cancelled()
        self.progress = min(max(float(fraction), 0.0), 1.0)
        now = time.monotonic()
        if now - self._written >= _WRITE_EVERY_S:
            self._written = now
            _write(self.run_id, {"status": "running", "progress": round(self.progress, 4), "error": None})


_job: Job | None = None


def _write(run_id: str, doc: dict[str, Any]) -> None:
    stage.reference_dir(run_id).mkdir(parents=True, exist_ok=True)
    util._write_json(stage.doc_path(run_id), {"runId": run_id, **doc})


def job_active() -> bool:
    j = _job
    return j is not None and not j.finished.is_set()


def active_run() -> str | None:
    j = _job
    return j.run_id if j is not None and not j.finished.is_set() else None


def cancel_job(run_id: str | None = None) -> bool:
    """Ask the running job to stop (between keyframes / windows); True when there was one (the named run's)."""
    j = _job
    if j is None or j.finished.is_set() or (run_id is not None and j.run_id != run_id):
        return False
    j.cancel.set()
    return True


def start_job(run_id: str, model_factory: Callable[[], Any] | None = None) -> dict[str, Any]:
    """Write ``reference.json`` as ``running`` and build the reference in a thread. RunConflict (409) while an analysis,
    a collision job or a reference job is active, or when the run is not finished / has no collision run (c1); returns
    the ``running`` document."""
    global _job  # noqa: PLW0603
    run = runs.get_run(run_id)
    if run is None:
        raise errors.RunError(f"Unknown run: {run_id}")
    if run.get("status") != "done":
        raise errors.RunConflict(f"Run is {run.get('status')}, not done")
    if not cdocs.ids(run):
        raise errors.RunConflict("The run has no collision run (c1); the reference needs it")
    job = Job(run_id)
    with cdocs._lock, runs._state_lock:
        if job_active():
            raise errors.RunConflict(f"A reference build is already running ({active_run()})")
        if any(d["status"] in runs.ACTIVE_STATUSES for d in runs._active.values()):
            raise errors.RunConflict("An analysis is running; wait for it to finish")
        if jcoll.job_active():
            raise errors.RunConflict("A collision re-run is running; wait for it or cancel it")
        _job = job
    try:
        shutil.rmtree(stage.reference_dir(run_id), ignore_errors=True)  # a rebuild starts clean
        doc = {"status": "running", "progress": 0.0, "error": None, "version": None, "builtAt": None}
        _write(run_id, doc)
        job.thread = threading.Thread(
            target=_run_job, args=(job, model_factory), name=f"reference-{run_id}", daemon=True
        )
        job.thread.start()
    except BaseException:
        job.finished.set()
        raise
    return {"runId": run_id, **doc}


def _run_job(job: Job, model_factory: Callable[[], Any] | None) -> None:
    run_id = job.run_id
    try:
        stage.build_reference(run_id, report=job.report, model_factory=model_factory)
    except errors._Cancelled:
        shutil.rmtree(stage.reference_dir(run_id), ignore_errors=True)
        _write(run_id, {"status": "cancelled", "progress": round(job.progress, 4), "error": None})
        util._log(f"run {run_id}: reference cancelled")
    except BaseException as exc:
        util._log(f"run {run_id}: reference FAILED: {exc!r}")
        _write(
            run_id,
            {
                "status": "error",
                "progress": round(job.progress, 4),
                "error": getattr(exc, "message", None) or str(exc) or repr(exc),
            },
        )
    finally:
        job.finished.set()
