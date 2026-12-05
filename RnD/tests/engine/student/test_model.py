"""``engine.student.model`` on a tiny randomly built Ultralytics semantic model (v26.4.2)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import torch

from engine.student import model

if TYPE_CHECKING:
    from pathlib import Path

NC = 5


@pytest.fixture(scope="module")
def student() -> model.Student:
    torch.manual_seed(0)
    return model.Student(model.make_tiny_base(NC)).eval()


@pytest.mark.parametrize(("w", "h"), [(96, 64), (64, 96)])
def test_output_shapes_both_orientations(student: model.Student, w: int, h: int) -> None:
    with torch.no_grad():
        seg, depth = student(torch.rand(2, 3, h, w))
    assert seg.shape == (2, NC, h // 8, w // 8)
    assert depth.shape == (2, 1, h // 4, w // 4)
    assert bool((depth > 0).all())
    assert float(depth.mean()) == pytest.approx(8.0, abs=0.5)  # initialised to about 8 m


def test_seg_logits_equal_the_wrapped_model(student: model.Student) -> None:
    x = torch.rand(1, 3, 64, 96)
    with torch.no_grad():
        seg, _ = student(x)
        ref = student.base(x)
    assert torch.equal(seg, ref)


def test_train_mode_seg_is_the_main_output() -> None:
    torch.manual_seed(1)
    s = model.Student(model.make_tiny_base(NC))
    x = torch.rand(2, 3, 64, 64)
    s.eval()
    with torch.no_grad():
        seg_eval, _ = s(x)
    s.train()
    seg_train, depth = s(x)
    assert seg_train.shape == seg_eval.shape
    assert depth.requires_grad
    (seg_train.mean() + depth.mean()).backward()
    assert s.depth_head.out[1].weight.grad is not None


def test_param_groups_partition_the_parameters(student: model.Student) -> None:
    groups = student.param_groups(1e-5, 2e-5, 1e-3)
    ids = [id(p) for g in groups for p in g["params"]]
    assert len(ids) == len(set(ids)) == len(list(student.parameters()))
    assert [g["lr"] for g in groups] == [1e-5, 2e-5, 1e-3]
    assert [g["name"] for g in groups] == ["backbone", "seg_head", "depth_head"]


def test_freeze_base_leaves_the_depth_head_trainable() -> None:
    s = model.Student(model.make_tiny_base(NC))
    s.freeze_base(True)
    assert not any(p.requires_grad for p in s.base.parameters())
    assert all(p.requires_grad for p in s.depth_head.parameters())
    s.freeze_base(False)
    assert all(p.requires_grad for p in s.base.parameters())


def test_teacher_is_a_frozen_copy() -> None:
    s = model.Student(model.make_tiny_base(NC))
    t = s.teacher()
    assert not any(p.requires_grad for p in t.parameters())
    assert not t.training
    with torch.no_grad():
        for p in s.base.parameters():
            p.add_(1.0)
    x = torch.rand(1, 3, 64, 64)
    with torch.no_grad():
        assert not torch.equal(t(x), s.base.eval()(x))


def test_save_and_load_weights(tmp_path: Path) -> None:
    torch.manual_seed(2)
    s = model.Student(model.make_tiny_base(NC), depth_width=32).eval()
    path = str(tmp_path / "w.pt")
    model.save_weights(s, path)
    s2 = model.load_student(path, model.make_tiny_base(NC)).eval()
    x = torch.rand(1, 3, 64, 96)
    with torch.no_grad():
        a, da = s(x)
        b, db = s2(x)
    assert torch.equal(a, b)
    assert torch.equal(da, db)


def test_narrow_base_and_slice_init() -> None:
    wide = model.make_tiny_base(NC)
    narrow = model.make_narrow_base(wide, 0.125)
    n_wide = sum(p.numel() for p in wide.parameters())
    n_narrow = sum(p.numel() for p in narrow.parameters())
    assert n_narrow < n_wide
    copied, total = model.slice_init(narrow, wide.state_dict())
    assert 0 < copied <= total
    k = next(k for k, v in narrow.state_dict().items() if v.ndim == 4)
    w = wide.state_dict()[k]
    assert torch.equal(narrow.state_dict()[k], w[tuple(slice(0, n) for n in narrow.state_dict()[k].shape)])
    with torch.no_grad():
        seg = narrow.eval()(torch.rand(1, 3, 64, 96))
    assert seg.shape[1] == NC


def test_narrow_student_roundtrip(tmp_path: Path) -> None:
    s = model.Student(model.make_narrow_base(model.make_tiny_base(NC), 0.25), depth_width=16).eval()
    path = str(tmp_path / "n.pt")
    model.save_weights(s, path, {"baseWidth": 0.25})
    s2 = model.load_student(path, model.make_tiny_base(NC)).eval()
    x = torch.rand(1, 3, 64, 96)
    with torch.no_grad():
        assert torch.equal(s(x)[0], s2(x)[0])
