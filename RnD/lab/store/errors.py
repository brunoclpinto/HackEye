"""Error types of the Lab store (moved verbatim from lab/analysis.py and lab/collisions.py)."""

from __future__ import annotations

NO_LENS_MESSAGE = (
    "This recording carries no lens information (no header field of view / frame K): the field of view comes only from "
    "the device's lens, so it cannot be analysed."
)

NO_IMU_MESSAGE = (
    "This recording carries no IMU (no gyroscope / accelerometer in its telemetry): "
    "a run needs the phone's own sensors, so it cannot be analysed."
)


class RunError(ValueError):
    """Bad request (maps to HTTP 4xx)."""


class RunConflict(RunError):
    """Request conflicts with current state (maps to HTTP 409)."""


class _Cancelled(Exception):
    """Raised inside the worker when a run's cancel flag is seen."""


class CollisionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
