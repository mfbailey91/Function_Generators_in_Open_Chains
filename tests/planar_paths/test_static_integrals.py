"""P01 force-area identities with independent operands and singular diagnostics."""

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.static_integrals import (
    _fixture_checks,
    _integral_checks,
)
from inequality_mechanisms.metrics.static_force_integrals import (
    gauss_interval,
    integrate_separable_inverse,
    inverse_diagonal,
    ordered_polygon_area,
)


def test_full_crop_reflection_affine_and_singular_controls():
    fixtures = _fixture_checks((16, 32, 64, 128), 1e-6)
    assert all(record["passed"] for record in fixtures.values())
    for name in ("non_affine_separable", "reflected_branch"):
        assert fixtures[name]["target"]["fourbar"] == pytest.approx(16.0)
    assert not fixtures["cropped_unequal_input_volumes"][
        "uniform_q_target_equals_one_at_tolerance"
    ]
    assert fixtures["duplicate_affine_arms"]["uniform_q_target_equals_one_at_tolerance"]
    samples = fixtures["singular_geometry_diagnostics"]["samples"]
    assert samples["exact"]["typed_status"] == "unbounded_ideal_direction"
    assert samples["near"]["typed_status"] == "near_singular"
    assert all(row["change_of_variables_integrand"] == 4.0 for row in samples.values())


def test_split_tensor_retry_is_retained_and_recovers_midpoint_cusp():
    def nonlinear(axis: int, q: float) -> float:
        return 1.0 + abs(q) if axis == 0 else 1.0

    check = _integral_checks(
        ((-1.0, -1.0), (1.0, 1.0)),
        {"fourbar": nonlinear, "span_matched_gearbox": lambda _axis, _q: 1.0},
        {"fourbar": 6.0, "span_matched_gearbox": 4.0},
        (16, 32, 64, 128),
        1e-6,
    )

    assert check["passed"]
    assert [x["rectangles"] for x in check["attempts"]] == [1, 4]
    assert [x["passed"] for x in check["attempts"]] == [False, True]


def test_separable_quadrature_and_polygon_operands():
    box = ((-1.0, 0.0), (1.0, 2.0))
    # The inverse derivative has one reflected axis. The determinant weight
    # is positive and exactly integrates (2 + q0)*(1 + q1) on this box.
    volume = integrate_separable_inverse(
        box, lambda axis, q: -(2.0 + q) if axis == 0 else 1.0 + q, 16
    )
    assert volume == pytest.approx(16.0)
    assert inverse_diagonal(np.diag([-2.0, 4.0])).tolist() == [0.5, 0.25]
    vertices = [[-1.0, -1.0], [2.0, -1.0], [3.0, 1.0], [0.0, 1.0]]
    assert ordered_polygon_area(vertices) == pytest.approx(6.0)
    assert ordered_polygon_area(vertices[::-1]) == pytest.approx(6.0)


def test_unusable_inputs_fail_closed():
    with pytest.raises(ValueError, match="nonempty interval"):
        gauss_interval(0.0, 0.0, 16)
    with pytest.raises(ValueError, match="separable nonsingular"):
        inverse_diagonal([[1.0, 0.1], [0.0, 1.0]])
    with pytest.raises(ValueError, match="separable nonsingular"):
        inverse_diagonal(np.diag([0.0, 1.0]))
    with pytest.raises(ValueError, match="four finite"):
        ordered_polygon_area([[0.0, 0.0], [1.0, 1.0]])
