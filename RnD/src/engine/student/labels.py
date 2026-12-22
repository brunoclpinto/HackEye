"""Training labels of the perception student (v26.4.2): the reference range mapped onto the model input, portrait
windowing, range bands, the 124 -> 48 class merge. Pure numpy (plus cv2 for the one image warp).

Geometry (all in *edge units*: pixel ``i`` covers ``[i, i + 1)``; ``cv2`` / numpy pixel centres are ``i + 0.5``):

* The model input is the letterbox of the source frame (``scale``, centred, black padding), e.g. 3840x2160 -> content
  1280x720 inside the 1280x736 input (8 padding rows top and bottom).
* v26.5.2: with a pinhole ``lens`` (iPhone K, source size) the rays are the calibrated ones, ``lens=None`` is the
  equidistant fisheye below, bit for bit.
* The lens is the equidistant fisheye of ``engine.reference.rectify`` (``r = f_eq * theta``, ``f_eq = (W / 2) /
  radians(hfov / 2)``, optical centre ``((W - 1) / 2, (H - 1) / 2)``). An input pixel is a ray ``(x, y, 1)`` of the lens
  axis frame, and the *ray range* (distance along that ray, what the reference stores) does not depend on the view.
* ``RangeMap`` precomputes, for the landscape *label grid* (one cell per ``stride`` input pixels, default 2 -> 640x368),
  the nearest pixel of the rectified work grid of the reference. Cells whose ray leaves the rectified crop, the source
  frame or the content area are invalid.
* A ``View`` is the model input actually used: the landscape input itself, or a portrait window (a 9:16 slice of the
  landscape content, resized to 736x1280). It is an isotropic affine map view -> landscape input, so a view pixel keeps
  the ray of the landscape pixel it shows (the lens geometry is unchanged by windowing).
"""

from __future__ import annotations

import fnmatch
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from engine.core.lens import Lens
    from engine.reference import RectGeom

__all__ = [
    "BAND_EDGES_M",
    "IGNORE",
    "MAX_RANGE_M",
    "RangeMap",
    "View",
    "apply_range_map",
    "band_index",
    "band_weights",
    "build_range_map",
    "cm_to_range",
    "landscape_view",
    "letterbox_geometry",
    "merge_lut",
    "portrait_view",
    "portrait_x0s",
    "range_to_cm",
    "range_to_z",
    "render_view",
    "sample_grid",
    "source_plane",
    "source_to_rect",
]

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]
U8 = npt.NDArray[np.uint8]
U16 = npt.NDArray[np.uint16]

MAX_RANGE_M = 25.0
BAND_EDGES_M = (0.0, 5.0, 10.0, 15.0, 20.0, 25.0)
IGNORE = 255
_FRONT_RAD = math.radians(89.0)


# ---------------------------------------------------------------------------------------------------------------------
# Letterbox + lens
# ---------------------------------------------------------------------------------------------------------------------


def letterbox_geometry(src_w: int, src_h: int, in_w: int, in_h: int) -> tuple[float, float, float, float, float]:
    """Letterbox of the source into ``in_w x in_h``: ``(sx, sy, pad_x, pad_y, content_h)``. ``sx`` / ``sy`` are the
    effective scales (resized size / source size, the resize rounds), the pads are in input pixels, ``content_h`` is the
    resized height (the content width is ``src_w * sx``)."""
    scale = min(in_w / src_w, in_h / src_h)
    rw, rh = max(1, round(src_w * scale)), max(1, round(src_h * scale))
    return rw / src_w, rh / src_h, (in_w - rw) / 2.0, (in_h - rh) / 2.0, float(rh)


def range_to_z(
    range_map: npt.NDArray[Any], src_w: int, src_h: int, hfov_deg: float, lens: Lens | None = None
) -> npt.NDArray[Any]:
    """Planar z-depth of a ray-range map. ``range_map`` ``(..., H, W)`` has one cell per ``src_w / W`` x ``src_h / H``
    block of the source frame; each cell is read at its source-pixel centre, whose ray is ``(x, y, 1)`` of the
    equidistant lens (``source_plane``), so ``z = range / sqrt(1 + x^2 + y^2)``. The centre keeps its value; NaN stays
    NaN; cells whose ray is not in front of the lens (over 89 degrees off axis) become NaN. Floats keep their dtype."""
    h, w = range_map.shape[-2:]
    sx = (np.arange(w, dtype=np.float64) + 0.5) * (src_w / w) - 0.5
    sy = (np.arange(h, dtype=np.float64) + 0.5) * (src_h / h) - 0.5
    x, y, front = source_plane(sx[None, :], sy[:, None], src_w, src_h, hfov_deg, lens)
    secant = np.sqrt(1.0 + x * x + y * y)
    z = range_map.astype(np.float64) / secant
    z[..., ~front] = np.nan
    out: npt.NDArray[Any] = z.astype(range_map.dtype if range_map.dtype.kind == "f" else np.float64)
    return out


def _f_eq(src_w: int, hfov_deg: float) -> float:
    return (src_w / 2.0) / math.radians(hfov_deg / 2.0)


def source_to_rect(
    sx: F64, sy: F64, geom: RectGeom, src_w: int, src_h: int, hfov_deg: float, lens: Lens | None = None
) -> tuple[F64, F64, npt.NDArray[np.bool_]]:
    """Rectified-view pixel ``(u, v)`` (float, pixel centres on integers) of source pixels ``(sx, sy)`` (centres on
    integers) of the equidistant fisheye, and ``front`` (the ray is within 89 degrees of the lens axis). Inverse of
    ``engine.reference.rectify_map_geom``."""
    x, y, front = source_plane(sx, sy, src_w, src_h, hfov_deg, lens)
    return x * geom.f + geom.cx, y * geom.f + geom.cy, front


def source_plane(
    sx: F64, sy: F64, src_w: int, src_h: int, hfov_deg: float, lens: Lens | None = None
) -> tuple[F64, F64, npt.NDArray[np.bool_]]:
    """Lens-axis plane coordinates ``(x, y)`` (ray ``(x, y, 1)``) of source pixels, and ``front``. ``lens`` (a pinhole
    ``Lens`` of the source frame, v26.5.2) gives the calibrated rays ``((sx + 0.5 - cx) / fx, (sy + 0.5 - cy) / fy)``
    and ``front`` everywhere; None = the equidistant fisheye of ``hfov_deg`` (the old maths, bit for bit)."""
    if lens is not None and lens.model == "pinhole":
        x = (sx + 0.5 - lens.cx) / lens.fx
        y = (sy + 0.5 - lens.cy) / lens.fy
        return x, y, np.ones(np.broadcast(x, y).shape, dtype=bool)
    dx = sx - (src_w - 1) / 2.0
    dy = sy - (src_h - 1) / 2.0
    r = np.hypot(dx, dy)
    theta = r / _f_eq(src_w, hfov_deg)
    front = theta < _FRONT_RAD
    rho = np.where(front, np.tan(np.where(front, theta, 0.0)), 0.0)
    safe = np.where(r > 0.0, r, 1.0)
    x = np.where(r > 0.0, rho * dx / safe, 0.0)
    y = np.where(r > 0.0, rho * dy / safe, 0.0)
    return x, y, front


# ---------------------------------------------------------------------------------------------------------------------
# Views: landscape input and portrait windows
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class View:
    """The model input actually fed: ``landscape_x = a * view_x + bx``, ``landscape_y = a * view_y + by`` (edge units),
    valid where the landscape point lies inside ``[x_lo, x_hi] x [y_lo, y_hi]`` (the content area of the view)."""

    width: int
    height: int
    a: float
    bx: float
    by: float
    x_lo: float
    x_hi: float
    y_lo: float
    y_hi: float
    name: str = "landscape"

    def to_landscape(self, x: F64, y: F64) -> tuple[F64, F64]:
        return self.a * x + self.bx, self.a * y + self.by

    @property
    def is_identity(self) -> bool:
        return self.a == 1.0 and self.bx == 0.0 and self.by == 0.0


def landscape_view(in_w: int, in_h: int, pad_x: float, pad_y: float) -> View:
    """The landscape input itself; content = the input minus the letterbox padding."""
    return View(in_w, in_h, 1.0, 0.0, 0.0, pad_x, in_w - pad_x, pad_y, in_h - pad_y, "landscape")


def portrait_x0s(content_x0: float, content_w: float, content_h: float) -> list[float]:
    """Left edges (landscape input pixels) of the portrait window at the left / centre / right of the content."""
    win_w = content_h * 9.0 / 16.0
    return [content_x0, content_x0 + (content_w - win_w) / 2.0, content_x0 + content_w - win_w]


def portrait_view(land: View, x0: float, out_w: int = 736, out_h: int = 1280) -> View:
    """A 9:16 window of the landscape content starting at ``x0`` (landscape input pixels), resized to
    ``out_w x out_h`` (content = ``out_h * 9 / 16`` wide, centred, padded on both sides)."""
    content_h = land.y_hi - land.y_lo
    s = out_h / content_h  # view pixels per landscape pixel
    content_w = out_h * 9.0 / 16.0
    pad = (out_w - content_w) / 2.0
    win_w = content_h * 9.0 / 16.0
    return View(out_w, out_h, 1.0 / s, x0 - pad / s, land.y_lo, x0, x0 + win_w, land.y_lo, land.y_hi, "portrait")


def render_view(img: U8, view: View) -> U8:
    """The ``view`` of a landscape input image (``H x W x 3``): the image itself, or the portrait window warped
    (bilinear) with black padding where the view has no content."""
    if view.is_identity:
        return img
    a = view.a
    m = np.array([[a, 0.0, a * 0.5 + view.bx - 0.5], [0.0, a, a * 0.5 + view.by - 0.5]], dtype=np.float64)
    out = np.asarray(
        cv2.warpAffine(
            img,
            m,
            (view.width, view.height),
            flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_CONSTANT,
        ),
        dtype=np.uint8,
    )
    pad_l = round((view.x_lo - view.bx) / a)
    pad_r = round((view.x_hi - view.bx) / a)
    out[:, :pad_l] = 0
    out[:, pad_r:] = 0
    return out


def sample_grid(
    grid: npt.NDArray[Any],
    grid_stride: int,
    view: View,
    out_w: int,
    out_h: int,
    out_stride: int,
    fill: float = 0,
) -> tuple[npt.NDArray[Any], npt.NDArray[np.bool_]]:
    """Nearest sample of a landscape grid (one cell per ``grid_stride`` landscape-input pixels) at the pixel centres of
    an ``out_h x out_w`` grid laid over ``view`` (one cell per ``out_stride`` view pixels). Returns the values and
    ``inside`` (the cell centre is inside the view's content area and the grid); outside cells hold ``fill``."""
    cx = (np.arange(out_w, dtype=np.float64) + 0.5) * out_stride
    cy = (np.arange(out_h, dtype=np.float64) + 0.5) * out_stride
    lx, ly = view.to_landscape(cx, cy)
    gh, gw = grid.shape[:2]
    ix, iy = np.floor(lx / grid_stride).astype(np.int64), np.floor(ly / grid_stride).astype(np.int64)
    ok_x = (lx >= view.x_lo) & (lx <= view.x_hi) & (ix >= 0) & (ix < gw)
    ok_y = (ly >= view.y_lo) & (ly <= view.y_hi) & (iy >= 0) & (iy < gh)
    out = grid[np.clip(iy, 0, gh - 1)[:, None], np.clip(ix, 0, gw - 1)[None, :]].copy()
    inside = ok_y[:, None] & ok_x[None, :]
    out[~inside] = fill
    return out, inside


# ---------------------------------------------------------------------------------------------------------------------
# Reference range -> landscape label grid
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RangeMap:
    """Per label-grid cell: the nearest pixel ``(rows, cols)`` of the rectified range grid, ``ok`` (the cell's ray falls
    inside the rectified crop, the source frame and the content area) and ``secant`` (``sqrt(1 + x^2 + y^2)``, the ratio
    of ray range to optical-axis depth of a pinhole along the lens axis)."""

    rows: npt.NDArray[np.int64]
    cols: npt.NDArray[np.int64]
    ok: npt.NDArray[np.bool_]
    secant: F32
    stride: int


def build_range_map(
    geom: RectGeom,
    src_w: int,
    src_h: int,
    hfov_deg: float,
    in_w: int,
    in_h: int,
    stride: int = 2,
    lens: Lens | None = None,
) -> RangeMap:
    """The ``RangeMap`` of a landscape input ``in_w x in_h`` (letterbox of a ``src_w x src_h`` fisheye frame, lens
    ``hfov_deg``) onto the rectified range grid ``geom`` (the reference's work grid)."""
    sx_eff, sy_eff, pad_x, pad_y, content_h = letterbox_geometry(src_w, src_h, in_w, in_h)
    gw, gh = in_w // stride, in_h // stride
    ex = (np.arange(gw, dtype=np.float64) + 0.5) * stride  # input edge units of the cell centres
    ey = (np.arange(gh, dtype=np.float64) + 0.5) * stride
    px = np.broadcast_to(((ex - pad_x) / sx_eff - 0.5)[None, :], (gh, gw))  # source pixels (centres on integers)
    py = np.broadcast_to(((ey - pad_y) / sy_eff - 0.5)[:, None], (gh, gw))
    in_content = (
        (ex[None, :] >= pad_x)
        & (ex[None, :] <= pad_x + src_w * sx_eff)
        & (ey[:, None] >= pad_y)
        & (ey[:, None] <= pad_y + content_h)
    )
    x, y, front = source_plane(px, py, src_w, src_h, hfov_deg, lens)
    u = np.rint(x * geom.f + geom.cx).astype(np.int64)
    v = np.rint(y * geom.f + geom.cy).astype(np.int64)
    inside = front & in_content & (u >= 0) & (u < geom.out_w) & (v >= 0) & (v < geom.out_h)
    secant = np.sqrt(1.0 + x * x + y * y).astype(np.float32)
    return RangeMap(np.where(inside, v, 0), np.where(inside, u, 0), inside, secant, stride)


def apply_range_map(rng: npt.NDArray[Any], rmap: RangeMap, max_m: float = MAX_RANGE_M) -> F32:
    """Ray range (metres) of the label grid from the rectified range grid ``rng``; 0 marks an invalid cell (outside the
    crop, no reference value, beyond ``max_m``)."""
    r = rng[rmap.rows, rmap.cols].astype(np.float32)
    good = rmap.ok & np.isfinite(r) & (r > 0.0) & (r <= max_m)
    return np.where(good, r, 0.0).astype(np.float32)


# ---------------------------------------------------------------------------------------------------------------------
# Storage and bands
# ---------------------------------------------------------------------------------------------------------------------


def range_to_cm(rng: F32) -> U16:
    """Metres -> uint16 centimetres (0 = invalid)."""
    cm: U16 = np.clip(np.rint(rng * 100.0), 0, 65535).astype(np.uint16)
    return cm


def cm_to_range(cm: U16) -> F32:
    return (cm.astype(np.float32) / 100.0).astype(np.float32)


def band_index(rng: F32, edges: tuple[float, ...] = BAND_EDGES_M) -> npt.NDArray[np.int64]:
    """Band of every range (half-open ``[edge_i, edge_i+1)``); -1 outside (and for 0 = invalid)."""
    idx = np.digitize(rng, np.asarray(edges[1:-1], dtype=np.float32)).astype(np.int64)
    return np.where((rng > 0.0) & (rng < edges[-1]), idx, -1)


def band_weights(counts: npt.ArrayLike, max_ratio: float = 10.0) -> F64:
    """Per-band loss weights from the valid-pixel counts of the bands: inverse frequency, normalised so that the
    average weight over all valid pixels is 1 (``sum(counts * w) = sum(counts)``). The heaviest weight is capped at
    ``max_ratio`` times the lightest before normalising; an empty band gets 0."""
    c = np.asarray(counts, dtype=np.float64)
    w = np.zeros_like(c)
    full = c > 0
    if not full.any():
        return w
    w[full] = 1.0 / c[full]
    w[full] = np.minimum(w[full], w[full].min() * max_ratio)
    w *= c.sum() / float((c * w).sum())
    return w


# ---------------------------------------------------------------------------------------------------------------------
# 124 -> 48 class merge (semantics of HackEye-Models taxonomies/ + datasets/common/taxonomy.resolve_merge_map)
# ---------------------------------------------------------------------------------------------------------------------


def merge_lut(
    raw_names: dict[int, str], names0: dict[int, str], groups: dict[str, list[str]], void_ids: set[int]
) -> tuple[U8, dict[int, str]]:
    """``(lut, names)``: a 256-entry map of base class ids to merged ids (255 stays 255) and the merged names
    (``names0``: display names of the base classes, kept by classes no group lists). Members
    are fnmatch patterns on the raw names (``raw_names``; a pattern matching nothing, or a class in two groups, is an
    error); classes
    not listed keep their own class; merged ids are dense, ordered by the lowest base id of each output class. Base
    classes in ``void_ids`` that no group claims map to 255 (the 124 dataset's ``label_mapping`` ignores them)."""
    owner: dict[int, str] = {}
    resolved: dict[str, list[int]] = {}
    for group, patterns in groups.items():
        ids: list[int] = []
        for pat in patterns:
            hits = [cid for cid, raw in raw_names.items() if fnmatch.fnmatchcase(raw, pat)]
            if not hits:
                raise ValueError(f"merge group {group!r}: pattern {pat!r} matches no class")
            for cid in hits:
                if cid in owner and owner[cid] != group:
                    raise ValueError(f"class {raw_names[cid]!r} claimed by both {owner[cid]!r} and {group!r}")
                owner[cid] = group
                if cid not in ids:
                    ids.append(cid)
        resolved[group] = ids
    entries: list[tuple[int, str, list[int]]] = [
        (cid, names0[cid], [cid]) for cid in sorted(raw_names) if cid not in owner
    ]
    entries += [(min(ids), g, ids) for g, ids in resolved.items()]
    entries.sort(key=lambda e: e[0])
    lut = np.full(256, IGNORE, dtype=np.uint8)
    names: dict[int, str] = {}
    for new_id, (_, name, ids) in enumerate(entries):
        names[new_id] = name
        if len(ids) == 1 and ids[0] in void_ids and ids[0] not in owner:
            continue  # an unclaimed void class stays ignored
        for cid in ids:
            lut[cid] = new_id
    return lut, names
