"""The npz cache of a recording's sensor dict (``Lab/sensors/<recId>.npz``): atomic save, tolerant load."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import numpy.typing as npt


def save(path: str | Path, s: dict[str, npt.NDArray[np.float64]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.stem + ".tmp.npz")
    np.savez_compressed(tmp, **s)  # type: ignore[arg-type]
    tmp.replace(p)


def load(path: str | Path) -> dict[str, npt.NDArray[np.float64]] | None:
    try:
        with np.load(path) as z:
            return {k: z[k] for k in z.files}
    except (OSError, ValueError):
        return None
