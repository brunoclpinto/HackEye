"""The points of ``np.arange`` as a lattice (v26.7.0 P1; Swift ``EgoIncremental.Grid``).

``np.arange(start, stop, step)`` fills ``start``, ``start + step`` and then ``start + i * delta`` with ``delta`` the
difference of the first two, so the i-th point does not depend on ``stop``: a longer run only adds points. A
run-anchored series keeps the lattice of the whole run and computes only a few of its points (a tail), bit for bit the
same values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Arr = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Grid:
    """The lattice ``np.arange(start, ., step)``, read from point ``first`` on."""

    start: float
    step: float
    first: int = 0

    def count(self, stop: float) -> int:
        """``len(np.arange(start, stop, step))``."""
        return max(math.ceil((stop - self.start) / self.step), 0)

    def at(self, k: int) -> float:
        """The point with index ``k`` (the same arithmetic as ``points``)."""
        if k == 0:
            return self.start
        if k == 1:
            return self.start + self.step
        return self.start + float(k) * ((self.start + self.step) - self.start)

    def points(self, stop: float) -> Arr:
        """``np.arange(start, stop, step)[first:]``."""
        n = self.count(stop)
        i = np.arange(self.first, n, dtype=np.float64)
        out: Arr = self.start + i * ((self.start + self.step) - self.start)
        if self.first == 0 and n > 0:
            out[0] = self.start
        if self.first <= 1 < n:
            out[1 - self.first] = self.start + self.step
        return out

    def index_at(self, t: float) -> int:
        """The first point with value >= ``t``."""
        k = max(math.floor((t - self.start) / self.step) - 1, 0)
        while self.at(k) < t:
            k += 1
        return k
