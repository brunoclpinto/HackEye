"""v26.5.16 A1: the no-LiDAR distance curve helper."""

from engine.depthscale.nolidar import curve_factor, parse_curve


def test_parse_off():
    assert parse_curve(None) is None and parse_curve([]) is None


def test_parse_sorts():
    assert parse_curve([[3, 0.8], [1, 0.5]]) == [(1.0, 0.5), (3.0, 0.8)]


def test_factor_interpolates_and_clamps():
    c = parse_curve([[1, 0.5], [3, 0.9], [10, 1.2]])
    assert curve_factor(c, 0.2) == 0.5
    assert curve_factor(c, 1) == 0.5
    assert abs(curve_factor(c, 2) - 0.7) < 1e-12
    assert curve_factor(c, 3) == 0.9
    assert abs(curve_factor(c, 6.5) - 1.05) < 1e-12
    assert curve_factor(c, 50) == 1.2


def test_single_knot_constant():
    c = parse_curve([[5, 0.8]])
    assert curve_factor(c, 1) == curve_factor(c, 9) == 0.8
