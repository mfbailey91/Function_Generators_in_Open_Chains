"""Independent slow-transfer loss, power and interval fixtures."""

import math
from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.metrics.edge_force_bounds import EdgeBoundStatus
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossModel,
    LossStatus,
    prepare_loss_constraints,
    prepare_loss_constraints_many,
    prepare_loss_edges,
)


@pytest.fixture(scope="module")
def arms():
    repo = Path(__file__).resolve().parents[2]
    bank = load_frozen_v3_6d_registry(repo_root=repo)
    case = next(
        row
        for row in realize_mounted_cases(bank)
        if row.case.case_id == "span_j1_145_j2_145"
    )
    return arms_for_realized(case, L1=1.0, L2=1.0)


def test_affine_arc_closed_integrals_and_signed_reversal(arms):
    a, b = [0.0, 0.0], [0.2, 0.0]
    arm = arms["identity_on_shared_q"]
    edges = prepare_loss_edges(arm, [a, b], [b, a], [0, 1], edge_n_samples=16)
    result = edges.evaluate(2.0, LossModel())
    cos_mean = math.sin(0.2) / 0.2
    cos_squared = 0.5 + math.sin(0.4) / 0.8
    cu_symmetric = 2 * (5 * 0.25**2 * cos_squared + (0.05 * 0.1) ** 2)
    cu_cross = 2 * 2 * (0.25 * 2) * (0.05 * 0.1) * cos_mean
    work = 0.5 * math.sin(0.2)
    drag = 0.05 * 0.1**2 * 2
    assert result.status.tolist() == [LossStatus.CERTIFIED_FEASIBLE] * 2
    assert result.copper == pytest.approx(
        [cu_symmetric + cu_cross, cu_symmetric - cu_cross]
    )
    assert result.drag == pytest.approx([drag, drag])
    assert result.external_work == pytest.approx([work, -work], abs=1e-15)
    assert result.shaft_work == pytest.approx([work + drag, -work + drag], abs=1e-15)
    assert result.power_residual == pytest.approx([0.0, 0.0], abs=1e-15)
    assert result.total == pytest.approx(result.copper + result.drag)
    assert result.copper[0] > result.copper[1]
    assert np.all(result.effort_upper <= 1)
    assert np.all(result.rate_upper >= np.array([[0.1, 0], [0.1, 0]]))


def test_hold_is_charged_and_zero_duration_has_typed_semantics(arms):
    q = [0.0, 0.0]
    edges = prepare_loss_edges(
        arms["identity_on_shared_q"],
        [q, q],
        [q, [0.1, 0.0]],
        [0, 1],
        edge_n_samples=16,
    )
    hold = edges.evaluate([4.0, 0.0], LossModel())
    assert hold.status.tolist() == [
        LossStatus.CERTIFIED_FEASIBLE,
        LossStatus.INVALID_DURATION,
    ]
    assert hold.copper[0] == pytest.approx(4 * (0.5**2 + 0.25**2))
    assert hold.drag[0] == hold.external_work[0] == hold.shaft_work[0] == 0
    assert math.isnan(hold.total[1])
    result = edges.evaluate(0.0, LossModel(), indices=[0])
    assert result.status.tolist() == [LossStatus.CERTIFIED_FEASIBLE]
    assert result.total.tolist() == [0.0]


def test_speed_interval_allows_drag_to_cancel_a_static_effort_overload(arms):
    edge = prepare_loss_edges(
        arms["identity_on_shared_q"], [[0, 0]], [[-0.01, 0]], [0, 1], edge_n_samples=16
    )
    constraint = edge.qualify(LossModel(force_magnitude=0.502))
    result = constraint.evaluate([0.005, 0.05, 1.0], indices=[0, 0, 0])
    assert result.status.tolist() == [
        LossStatus.CERTIFIED_INFEASIBLE_RATE,
        LossStatus.CERTIFIED_FEASIBLE,
        LossStatus.CERTIFIED_INFEASIBLE_EFFORT,
    ]
    lo, hi = constraint.duration_window()
    assert 0.005 < lo[0] <= 0.05 <= hi[0] < 1.0


def test_outward_limit_straddle_is_not_admitted(arms):
    edge = prepare_loss_edges(
        arms["identity_on_shared_q"], [[0, 0]], [[0, 0]], [0, 1], edge_n_samples=16
    )
    values = [
        edge.evaluate(0.5, LossModel(force_magnitude=f)).status[0]
        for f in (0.499, 0.5, 0.501)
    ]
    assert values == [
        LossStatus.CERTIFIED_FEASIBLE,
        LossStatus.UNRESOLVED_LIMIT,
        LossStatus.CERTIFIED_INFEASIBLE_EFFORT,
    ]


def test_zero_controls_and_unavailable_branch_are_distinct(arms):
    arm = arms["fourbar"]
    edges = prepare_loss_edges(
        arm,
        [[-0.1, 0.02], [8, 0]],
        [[0.1, 0.21], [8, 0]],
        [0.6, 0.8],
        edge_n_samples=16,
    )
    values = edges.evaluate(4.0, LossModel(force_magnitude=0.0, drag=(0.0, 0.0)))
    assert values.status.tolist() == [
        LossStatus.CERTIFIED_FEASIBLE,
        LossStatus.UNRESOLVED_BRANCH,
    ]
    assert values.branch_status[1] == EdgeBoundStatus.OUTSIDE_CERTIFIED_Q
    assert values.total[0] == values.external_work[0] == 0.0
    assert math.isnan(values.total[1])
    assert math.isinf(values.effort_upper[1][0])


def test_interior_motor_violation_with_feasible_edge_endpoints(arms):
    arm = arms["identity_on_shared_q"]
    first, last = [-0.34, 0.0], [0.34, 0.0]
    laws = prepare_loss_edges(
        arm, [first, first, last], [last, first, last], [0, 1], edge_n_samples=16
    )
    result = laws.evaluate([2, 2, 2], LossModel(force_magnitude=0.51, drag=(0.0, 0.0)))
    assert result.status.tolist() == [
        LossStatus.CERTIFIED_INFEASIBLE_EFFORT,
        LossStatus.CERTIFIED_FEASIBLE,
        LossStatus.CERTIFIED_FEASIBLE,
    ]


def test_model_qualified_batches_preserve_every_row_and_duration(arms):
    from dataclasses import fields

    a = [[0, 0], [-0.015, 0.02], [0, 0.31], [0.25, -0.2], [-0.5, 0.3]]
    b = [[0, 0], [0.01, 0.02], [0, -0.21], [0.04, -0.01], [-0.49, 0.3]]
    times = np.array([0.17, 0.4, 1.0, 3.0, 0.8])
    for arm in arms.values():
        model = LossModel(force_magnitude=0.51, drag=(0.05, 0.1))
        full = prepare_loss_edges(arm, a, b, [0.6, 0.8], edge_n_samples=32).qualify(
            model
        )
        split = prepare_loss_constraints(
            arm, a, b, [0.6, 0.8], model, edge_n_samples=32, batch_size=2
        )
        np.testing.assert_array_equal(full.duration_window(), split.duration_window())
        whole_result, split_result = full.evaluate(times), split.evaluate(times)
        for field in fields(whole_result):
            np.testing.assert_array_equal(
                getattr(whole_result, field.name), getattr(split_result, field.name)
            )
        assert not hasattr(split.edges, "effort")


def test_shared_preparation_reproduces_individually_qualified_sensitivities(arms):
    from dataclasses import fields

    arm = arms["fourbar"]
    a = [[0, 0], [-0.24, 0.01], [0, 0.31]]
    b = [[0, 0], [-0.34, 0.04], [0, -0.21]]
    models = [
        LossModel(),
        LossModel(force_magnitude=0.0),
        LossModel(force_magnitude=0.5),
        LossModel(drag=(0.0, 0.0)),
    ]
    common = prepare_loss_constraints_many(
        arm, a, b, [0.6, 0.8], models, edge_n_samples=16, batch_size=2
    )
    assert tuple(common) == tuple(models)
    assert all(value.edges is common[models[0]].edges for value in common.values())
    standalone = prepare_loss_edges(arm, a, b, [0.6, 0.8], edge_n_samples=16)
    for name in models:
        reference = standalone.qualify(name)
        np.testing.assert_array_equal(
            common[name].duration_window(), reference.duration_window()
        )
        result, expected = (
            common[name].evaluate([0.03, 0.2, 3.0]),
            reference.evaluate([0.03, 0.2, 3.0]),
        )
        for field in fields(expected):
            np.testing.assert_array_equal(
                getattr(result, field.name), getattr(expected, field.name)
            )
