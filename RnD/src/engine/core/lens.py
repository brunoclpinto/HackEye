"""The camera lens: intrinsics (``fx, fy, cx, cy``), the image size they refer to and the projection model.

v26.5.1: every ray and bearing of the engine goes through a ``Lens`` instead of ``hfov_deg`` + ``projection``.
``Lens.from_hfov`` reproduces the old hfov-only maths bit for bit (GoPro output is unchanged); ``Lens.from_K`` carries a
real calibration (an iPhone: ``K`` of the written frames), whose principal point is not the image centre.

Pixel coordinates are continuous, with pixel centres at +0.5 (the grid convention of ``groundgeom``): column ``col`` is
in ``[0, w]``, the principal point of a centred lens is ``(w / 2, h / 2)``. A ray is ``(xn, yn)``, the camera ray
``(xn, yn, 1)`` (x right, y down, z along the optical axis).

Models: ``"pinhole"`` (rectilinear: ``xn = (col - cx) / fx``) and ``"equidistant"`` (fisheye: the angle off the axis is
``r / f``). ``distortion`` is an optional radial table (stored, unused in v26.5.1: the iPhone's lens is
distortion-corrected in the written frames; see the known issues)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

__all__ = ["MODELS", "Lens", "lens_for"]

MODELS = ("pinhole", "equidistant")
_PROJECTION_MODEL = {
    "rectilinear": "pinhole",
    "pinhole": "pinhole",
    "fisheye": "equidistant",
    "equidistant": "equidistant",
}
_A = npt.NDArray[np.float64]
_F = float | _A


@dataclass(frozen=True)
class Lens:
    fx: float
    fy: float
    cx: float
    cy: float
    w: float
    h: float
    model: str = "pinhole"
    distortion: tuple[float, ...] | None = None
    # set by ``from_hfov`` only: the field of view the lens was built from, so ``bearing_deg`` / ``hfov_deg`` keep the
    # old closed forms (bit-identical). Not part of the identity.
    hfov_hint: float | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.model not in MODELS:
            raise ValueError(f"lens model must be one of {list(MODELS)}")

    # -- constructors --------------------------------------------------------------------------------------------
    @classmethod
    def from_hfov(cls, hfov_deg: float, projection: str, w: float, h: float) -> Lens:
        """The hfov-only lens of today: equidistant ``f = w / hfov_rad``, pinhole ``f = (w / 2) / tan(hfov / 2)``,
        square pixels, principal point at the centre. ``projection``: "fisheye" / "equidistant" or "rectilinear" /
        "pinhole"."""
        model = _PROJECTION_MODEL.get(projection)
        if model is None:
            raise ValueError(f"unknown projection '{projection}'")
        hfov = float(hfov_deg)
        if model == "equidistant":
            f = w / math.radians(hfov)
        else:
            f = (w / 2.0) / math.tan(math.radians(hfov) / 2.0)
        return cls(f, f, w / 2.0, h / 2.0, w, h, model, None, hfov)

    @classmethod
    def from_K(cls, fx: float, fy: float, cx: float, cy: float, w: float, h: float, model: str = "pinhole") -> Lens:
        return cls(float(fx), float(fy), float(cx), float(cy), float(w), float(h), model)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Lens:
        return cls.from_K(d["fx"], d["fy"], d["cx"], d["cy"], d["w"], d["h"], d.get("model", "pinhole"))

    def to_dict(self, source: str = "K") -> dict[str, Any]:
        """``resolved.lens``: {fx, fy, cx, cy, w, h, model, source}."""
        return {
            "fx": self.fx,
            "fy": self.fy,
            "cx": self.cx,
            "cy": self.cy,
            "w": self.w,
            "h": self.h,
            "model": self.model,
            "source": source,
        }

    def scaled_to(
        self,
        grid_w: float,
        grid_h: float,
        window: dict[str, Any] | None = None,
        pad: tuple[float, float] = (0.0, 0.0),
    ) -> Lens:
        """The lens of a ``grid_w`` x ``grid_h`` image of ``window`` (``{x0, y0, w, h}`` in this lens's pixels; None =
        the whole image). The window is cut out, resized (each axis by its own factor: ``grid / window``) and padded
        by ``pad`` = (left, top) grid pixels (``profiles.camera_window`` -> ``short_side_spec`` -> letterbox). The
        stored Lab grids span the whole frame at one cell size, so a Lab run scales the full-frame window."""
        win = window or {"x0": 0, "y0": 0, "w": self.w, "h": self.h}
        sx, sy = grid_w / float(win["w"]), grid_h / float(win["h"])
        return Lens(
            self.fx * sx,
            self.fy * sy,
            (self.cx - float(win["x0"])) * sx + pad[0],
            (self.cy - float(win["y0"])) * sy + pad[1],
            float(grid_w),
            float(grid_h),
            self.model,
            self.distortion,
        )

    # -- rays ----------------------------------------------------------------------------------------------------
    def ray(self, col: _F, row: _F, roll: float = 0.0) -> tuple[_A, _A]:
        """(xn, yn) of the pixel position (``col``, ``row``; floats, pixel centres at +0.5). ``roll`` (rad, + = right
        side down) is undone about the principal point first. nan where an equidistant ray points (almost) sideways or
        backwards."""
        col, row = np.broadcast_arrays(np.asarray(col, dtype=np.float64), np.asarray(row, dtype=np.float64))
        px, py = col - self.cx, row - self.cy
        if roll:  # the pixel as a level camera would see it
            cr, sr = math.cos(roll), math.sin(roll)
            px, py = px * cr - py * sr, px * sr + py * cr
        if self.model == "pinhole":
            return px / self.fx, py / self.fy
        if self.fx != self.fy:
            py = py * (self.fx / self.fy)
        r = np.hypot(px, py)
        theta = r / self.fx
        ct = np.cos(theta)
        with np.errstate(divide="ignore", invalid="ignore"):
            k = np.where(r > 0, np.tan(theta) / np.maximum(r, 1e-12), 1.0 / self.fx)
        xn, yn = k * px, k * py
        ok = ct > 1e-3
        return np.where(ok, xn, np.nan), np.where(ok, yn, np.nan)

    def project(self, xn: _F, yn: _F, roll: float = 0.0) -> tuple[_A, _A]:
        """The exact inverse of ``ray``: (col, row) of the camera ray (``xn``, ``yn``, 1); ``roll`` puts the pixel back
        into the rolled camera's image."""
        xn, yn = np.broadcast_arrays(np.asarray(xn, dtype=np.float64), np.asarray(yn, dtype=np.float64))
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.model == "equidistant":
                rho = np.hypot(xn, yn)
                r = np.arctan(rho) * self.fx
                k = np.where(rho > 0, r / np.maximum(rho, 1e-12), self.fx)
                px, py = k * xn, k * yn
                if self.fx != self.fy:
                    py = py * (self.fy / self.fx)
            else:
                px, py = xn * self.fx, yn * self.fy
        if roll:
            cr, sr = math.cos(roll), math.sin(roll)
            px, py = px * cr + py * sr, -px * sr + py * cr
        return px + self.cx, py + self.cy

    # -- angles --------------------------------------------------------------------------------------------------
    def _angle_deg(self, u: float, f: float) -> float:
        """Angle (deg) of the image-plane offset ``u`` (pixels) along one axis through the principal point."""
        if self.model == "equidistant":
            return math.degrees(u / f)
        return math.degrees(math.atan(u / f))

    def bearing_deg(self, x_norm: float) -> float:
        """Horizontal bearing (deg, + = right) of the column ``x_norm`` (fraction of the width) on the principal row:
        the pinhole's ``atan((col - cx) / fx)`` or the equidistant ``(col - cx) / fx`` (rad)."""
        if self.hfov_hint is not None and self.cx == self.w / 2.0:  # the old closed forms, bit for bit
            if self.model == "equidistant":
                return (x_norm - 0.5) * self.hfov_hint
            t = math.tan(math.radians(self.hfov_hint) / 2.0)
            return math.degrees(math.atan((x_norm - 0.5) * 2.0 * t))
        return self._angle_deg(x_norm * self.w - self.cx, self.fx)

    def pan_fraction(self, from_deg: float, to_deg: float) -> float:
        """The sideways image shift (fraction of the width) of a bearing moving from ``from_deg`` to ``to_deg`` on the
        principal row (v26.5.3, keyframe propagation). An hfov-only lens keeps ``delta / hfov``."""
        if self.hfov_hint is not None and self.cx == self.w / 2.0:
            return (to_deg - from_deg) / self.hfov_hint
        if self.model == "equidistant":
            return math.radians(to_deg - from_deg) * self.fx / self.w
        return self.fx * (math.tan(math.radians(to_deg)) - math.tan(math.radians(from_deg))) / self.w

    @property
    def hfov_deg(self) -> float:
        """Horizontal field of view (deg) from the left to the right edge, through the principal row."""
        if self.hfov_hint is not None:
            return self.hfov_hint
        return self._angle_deg(self.w - self.cx, self.fx) + self._angle_deg(self.cx, self.fx)

    @property
    def vfov_deg(self) -> float:
        """Vertical field of view (deg) from the top to the bottom edge, through the principal column."""
        return self._angle_deg(self.h - self.cy, self.fy) + self._angle_deg(self.cy, self.fy)

    def bearing_range_deg(self) -> tuple[float, float]:
        """(left, right) bearing of the image edges (deg)."""
        return self.bearing_deg(0.0), self.bearing_deg(1.0)

    # -- depth ---------------------------------------------------------------------------------------------------
    def range_to_z(self, range_map: npt.NDArray[Any], src_w: float | None = None, src_h: float | None = None) -> Any:
        """Planar z-depth of a ray-range map ``(..., H, W)`` spanning the whole image (one cell per ``w / W`` x
        ``h / H`` block, read at its centre): ``z = range / sqrt(1 + xn^2 + yn^2)``. NaN stays NaN; cells with no ray
        in front of the lens become NaN. ``self`` is a lens of the source frame (``src_w`` / ``src_h`` rescale it)."""
        lens = self if src_w is None or src_h is None else self.scaled_to(src_w, src_h)
        h, w = range_map.shape[-2:]
        col = (np.arange(w, dtype=np.float64) + 0.5) * (lens.w / w)
        row = (np.arange(h, dtype=np.float64) + 0.5) * (lens.h / h)
        xn, yn = lens.ray(col[None, :], row[:, None])
        z = range_map.astype(np.float64) / np.sqrt(1.0 + xn * xn + yn * yn)
        return z.astype(range_map.dtype if range_map.dtype.kind == "f" else np.float64)


def lens_for(lens: Lens | None, hfov_deg: float, projection: str, w: int, h: int) -> Lens:
    """The lens of a ``w`` x ``h`` grid: ``lens`` (a calibrated lens in any size) scaled to it, else the hfov-only
    lens of the old maths."""
    if lens is None:
        return Lens.from_hfov(hfov_deg, projection, w, h)
    return lens if (lens.w, lens.h) == (w, h) else lens.scaled_to(w, h)
