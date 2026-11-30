"""engine.birdseye inputs: warp geometry, causality, kind LUT, quantisation, labels."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

from engine.birdseye import (
    N_INPUT,
    N_STORED,
    dequantize,
    frame_channels,
    kind_lut,
    label_kinds,
    quantize,
    stack_inputs,
    warp_to,
)
from engine.reference import ego_grid
from engine.worldmap import class_kinds, load_config

SIZE, OC, OROW, CELL = 200, 100, 200, 0.1
NAMES = ["road", "sidewalk", "wall", "person", "pole"]


def _lut() -> npt.NDArray[np.uint8]:
    cfg = load_config()
    names = [cfg["classes"]["surface"][0], cfg["classes"]["object"][0]]
    return kind_lut(names, cfg)


def _grids() -> tuple[npt.NDArray[Any], npt.NDArray[Any]]:
    return ego_grid(SIZE, SIZE, OC, OROW, CELL)


def _single(row: int, col: int) -> npt.NDArray[np.float32]:
    ch = np.zeros((6, SIZE, SIZE), np.float32)
    ch[0] = 1.0
    ch[0, row, col] = 0.0
    ch[2, row, col] = 1.0
    return ch


def test_forward_shift_moves_cell_ten_rows() -> None:
    fwd, right = _grids()
    out = warp_to(_single(100, 90), (0, 0, 0), (0, 1.0, 0), fwd, right)  # the user walked 1 m north
    rows, cols = np.nonzero(out[2])
    assert (rows.tolist(), cols.tolist()) == ([110], [90])
    assert out[0, 110, 90] == 0.0 and out[0].sum() == SIZE * SIZE - 1


def test_turn_rotates_cell() -> None:
    fwd, right = _grids()
    # object 3 m ahead and 2 m right; the user turns 90 deg right on the spot: it is now 2 m ahead and 3 m to the LEFT
    out = warp_to(_single(OROW - 30, OC + 20), (0, 0, 0), (0, 0, 90.0), fwd, right)
    rows, cols = np.nonzero(out[2])
    assert (rows.tolist(), cols.tolist()) == ([OROW - 20], [OC - 30])


def test_outside_snapshot_is_unknown() -> None:
    fwd, right = _grids()
    full = np.zeros((6, SIZE, SIZE), np.float32)
    full[1] = 1.0  # a snapshot that is surface everywhere
    ahead = warp_to(full, (0, 0, 0), (0, 5.0, 0), fwd, right)  # 5 m forward: the far 5 m (rows 0-49) were never seen
    assert (ahead[0, :49] == 1.0).all() and (ahead[1, :49] == 0.0).all()
    assert (ahead[1, 52:] == 1.0).all() and (ahead[0, 52:] == 0.0).all()
    back = warp_to(full, (0, 0, 0), (0, -5.0, 0), fwd, right)  # 5 m back: the 5 m next to the user are unseen
    assert (back[0, -49:] == 1.0).all() and (back[1, :100] == 1.0).all()


def _wm(n: int = 30, dt: float = 1 / 6) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    classes = rng.integers(0, 2, (n, SIZE, SIZE)).astype(np.uint8)
    classes[:, :40] = 255
    pose = np.zeros((n, 3))
    pose[:, 1] = np.arange(n) * dt * 1.4
    return {
        "classes": classes,
        "conf": rng.integers(0, 256, (n, SIZE, SIZE)).astype(np.uint8),
        "surface": np.where(classes == 0, 0, 255).astype(np.uint8),
        "object": np.where(classes == 1, 1, 255).astype(np.uint8),
        "t": np.arange(n) * dt,
        "pose": pose,
        "cellM": 0.1,
        "origin": np.array([OC, OROW]),
    }


def test_stack_shape_and_causality() -> None:
    wm, lut = _wm(), _lut()
    x = stack_inputs(wm, 20, lut=lut)
    assert x.shape == (N_INPUT, SIZE, SIZE) and x.dtype == np.float32
    assert N_STORED == 18
    # corrupting every later frame leaves the input unchanged
    wm2 = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in wm.items()}
    for k in ("classes", "conf", "surface", "object"):
        wm2[k][21:] = 7
    wm2["pose"][21:] += 50.0
    assert np.array_equal(stack_inputs(wm2, 20, lut=lut), x)
    # coordinates
    assert abs(x[18, 0, 0] - 20.0 / 20.0) < 1e-6 and abs(x[19, 0, 0] + 10.0 / 10.0) < 1e-6


def test_history_unknown_at_start_and_known_later() -> None:
    wm, lut = _wm(), _lut()
    x0 = stack_inputs(wm, 0, lut=lut)
    assert (x0[6] == 1.0).all() and (x0[12] == 1.0).all()  # no history yet
    x = stack_inputs(wm, 20, lut=lut)
    assert x[6, 150:, 100:].mean() < 1.0  # the 1 s history carries data


def test_frame_channels_kinds() -> None:
    cfg = load_config()
    s, o = cfg["classes"]["surface"][0], cfg["classes"]["object"][0]
    names = [s, o]
    lut = kind_lut(names, cfg)
    classes = np.array([[0, 1, 255]], np.uint8)
    ch = frame_channels(
        classes,
        np.array([[255, 0, 0]], np.uint8),
        np.array([[0, 255, 255]], np.uint8),
        np.array([[255, 1, 255]], np.uint8),
        lut,
    )
    assert ch[0].tolist() == [[0.0, 0.0, 1.0]] and ch[1].tolist() == [[1.0, 0.0, 0.0]]
    assert ch[2].tolist() == [[0.0, 1.0, 0.0]]
    assert ch[3, 0, 0] == 1.0 and ch[4].tolist() == [[1.0, 0.0, 0.0]] and ch[5].tolist() == [[0.0, 1.0, 0.0]]


def test_kind_lut_matches_flat_worldmap_and_lab() -> None:
    import worldmap

    cfg = load_config()
    names = [*cfg["classes"]["surface"][:2], *cfg["classes"]["object"][:2], *cfg["classes"]["mover"][:1], "zz"]
    lut = kind_lut(names, cfg)
    ref = np.asarray(worldmap.class_kinds(cfg, names), dtype=np.uint8)
    assert np.array_equal(lut[: len(ref)], ref) and lut.shape == (256,) and lut[255] == 0
    assert np.array_equal(lut[: len(ref)][:2], class_kinds(cfg, names)[:2])


def test_quantize_round_trip() -> None:
    x = np.linspace(0, 1, 256, dtype=np.float32)
    q = quantize(x)
    assert q.dtype == np.uint8 and q[0] == 0 and q[-1] == 255
    assert np.abs(dequantize(q) - x).max() <= 0.5 / 255 + 1e-6


def test_label_kinds_remaps_movers_to_unknown() -> None:
    hind = {"kind": np.array([[1, 2, 3, 255]], np.uint8), "x0": 0.0, "y0": 0.0, "cellM": 1.0}
    xs = np.array([[0.5, 1.5, 2.5, 3.5]])
    ys = np.full((1, 4), 0.5)
    # a pose at the origin facing +x: fwd = x, right = -y
    out = label_kinds(hind, np.zeros(2), 0.0, xs, -ys)
    assert out.tolist() == [[1, 2, 255, 255]]
