"""P03 outward effort enclosures, independent peaks and unresolved branches."""

import math
from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.edge_force_bounds import (
    EdgeBoundStatus,
    _fourbar_endpoint_proof,
    _fourbar_gain,
    _hull,
    _point,
    _trig,
    bound_output_linear_effort,
)


@pytest.fixture(scope="module")
def arms():
    root = Path(__file__).resolve().parents[2]
    registry = load_frozen_v3_6d_registry(repo_root=root)
    case = next(
        row
        for row in realize_mounted_cases(registry)
        if row.case.case_id == "span_j1_145_j2_175"
    )
    return arms_for_realized(case, L1=1.0, L2=1.0)


def test_bounded_trig_near_critical_points_and_with_wide_intervals():
    center = np.r_[np.linspace(-7.2, 7.2, 101), np.arange(-8, 9) * math.pi / 2]
    a, b = center - 0.004, center + 0.005
    sine, cosine = _trig(_hull(_point(a), _point(b)))
    for fraction in np.linspace(0.0, 1.0, 17):
        q = a + (b - a) * fraction
        for values, enclosure in ((np.sin(q), sine), (np.cos(q), cosine)):
            assert np.all(values >= enclosure.lo)
            assert np.all(values <= enclosure.hi)
    wide, _ = _trig(_hull(_point(-100.0), _point(100.0)))
    assert wide.lo == -1.0 and wide.hi == 1.0


def test_fourbar_off_midpoint_demand_is_bounded_against_independent_scalar_geometry(
    arms,
):
    arm = arms["fourbar"]
    model = Planar2R()
    a, b = np.array([-0.42, 0.58]), np.array([-0.37, 0.50])
    d = np.array([[0.6, -0.8], [0.0, 1.0]])
    bound = bound_output_linear_effort(arm, a[None], b[None], d, edge_n_samples=16)
    assert bound.certified.tolist() == [True]
    points = [a + (b - a) * s for s in np.linspace(0.0, 1.0, 257)]
    observed = np.max(
        [
            np.max(
                np.abs(
                    d @ model.jacobian(q) @ arm.branch.jacobian(arm.branch.inverse(q))
                ),
                axis=1,
            )
            for q in points
        ],
        axis=0,
    )
    assert np.all(bound.lower[0] <= observed + 1e-9)
    assert np.all(bound.upper[0] >= observed - 1e-9)
    assert np.all(bound.upper[0] - bound.lower[0] < 0.005)
    assert bound.sampled_complete.tolist() == [True]


def test_robot_rank_loss_does_not_invalidate_forward_effort_certificate(arms):
    arm = arms["identity_on_shared_q"]
    q_from = [[-0.256, 0.0], [0.0, 0.0]]
    q_to = [[0.54, 0.0], [0.0, 0.0]]
    result = bound_output_linear_effort(
        arm, q_from, q_to, [[0, 1], [1, 0]], edge_n_samples=16
    )
    assert result.certified.tolist() == [True, True]
    assert result.sampled_rank_deficient.tolist() == [True, True]
    assert result.lower[0, 0] <= 2.0 <= result.upper[0, 0]
    assert result.sampled_max[0, 0] < 2.0  # interior maximum between nominal samples.
    assert result.sampled_ideal[1, 1]
    assert result.lower[1, 1] == 0.0 and result.upper[1, 1] < 1e-12


def test_unresolved_root_pole_and_wrong_sheet_remain_distinct():
    root = _fourbar_gain(_point(np.array([[0.0]])), (1.0, 1.0, 1.0), 1, 1)
    assert int(root.status[0, 0]) == EdgeBoundStatus.INVERSE_DISCRIMINANT_UNRESOLVED
    pole = _fourbar_gain(_point(np.array([[0.4]])), (1.0, 0.5, 0.5), 1, -1)
    assert int(pole.status[0, 0]) == EdgeBoundStatus.FORWARD_DENOMINATOR_UNRESOLVED
    false_sheet = _fourbar_gain(_point(np.array([[0.0]])), (1.0, 0.5, 0.0), 1, -1)
    assert int(false_sheet.status[0, 0]) == EdgeBoundStatus.BRANCH_SIGN_MISMATCH
    assert not _fourbar_endpoint_proof(
        _point(np.asarray([0.4])),
        np.asarray([1.6]),
        -3.0,
        3.0,
        (1.0, 0.5, 0.5),
        1,
        -1,
    )[0]


def test_q_certificate_failures_keep_unknown_endpoint_interval(arms):
    result = bound_output_linear_effort(
        arms["fourbar"],
        [[np.nan, 0], [5, 0]],
        [[0, 0], [0, 0]],
        [1, 0],
        edge_n_samples=16,
    )
    assert result.status.tolist() == [
        EdgeBoundStatus.NONFINITE_Q,
        EdgeBoundStatus.OUTSIDE_CERTIFIED_Q,
    ]
    assert np.all(result.lower == 0.0) and np.all(np.isinf(result.upper))
    assert np.all(np.isnan(result.sampled_max))
    assert not np.any(result.sampled_complete)
