"""Exact retained-source selection for the V4.5 flow bank."""

from __future__ import annotations

import numpy as np
import pytest

from inequality_mechanisms.audits.v4_2b_artifact import expected_case_ids
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.potential_flow import (
    PotentialFlowExperimentError,
    load_potential_flow_case_banks,
    stable_flow_id,
)

FIELD_AXIS = (0, 4, 8, 12, 16, 20, 24, 28, 32)
FIELD_GRID = tuple((i, j) for i in FIELD_AXIS for j in FIELD_AXIS)
START_AXIS = (8, 16, 24)
START_GRID = tuple((i, j) for i in START_AXIS for j in START_AXIS)
TARGET = (16, 24)


@pytest.fixture(scope="module")
def first_case_bank():
    return load_potential_flow_case_banks(
        expected_case_ids()[:1],
        field_grid_indices=FIELD_GRID,
        trajectory_start_indices=START_GRID,
        target_grid_index=TARGET,
    )[0]


def test_retained_case_bank_has_exact_field_start_target_and_arm_ids(
    first_case_bank,
) -> None:
    assert first_case_bank.case_id == expected_case_ids()[0]
    assert tuple(sample.grid_index for sample in first_case_bank.field_samples) == (
        FIELD_GRID
    )
    assert (
        tuple(sample.grid_index for sample in first_case_bank.trajectory_starts)
        == START_GRID
    )
    assert first_case_bank.target.grid_index == TARGET
    assert set(first_case_bank.target.arms) == set(FROZEN_MECHANISM_IDS)
    assert first_case_bank.target.length_scale == pytest.approx(2.0, abs=1e-12)


def test_retained_case_bank_preserves_same_physical_q_x_and_distinct_u(
    first_case_bank,
) -> None:
    target = first_case_bank.target
    q_values = [arm.snapshot.q for arm in target.arms.values()]
    x_values = [arm.snapshot.x for arm in target.arms.values()]
    assert all(
        np.allclose(value, target.shared_q, atol=1e-9, rtol=0.0) for value in q_values
    )
    assert all(
        np.allclose(value, target.shared_x, atol=1e-9, rtol=0.0) for value in x_values
    )
    assert len({tuple(arm.snapshot.u) for arm in target.arms.values()}) == 3


def test_retained_case_bank_refuses_nearest_or_undeclared_grid_substitution() -> None:
    with pytest.raises(PotentialFlowExperimentError, match="members of"):
        load_potential_flow_case_banks(
            expected_case_ids()[:1],
            field_grid_indices=FIELD_GRID,
            trajectory_start_indices=(*START_GRID[:-1], (23, 24)),
            target_grid_index=TARGET,
            verify_source=False,
        )
    with pytest.raises(PotentialFlowExperimentError, match="members of"):
        load_potential_flow_case_banks(
            expected_case_ids()[:1],
            field_grid_indices=FIELD_GRID,
            trajectory_start_indices=START_GRID,
            target_grid_index=(16, 23),
            verify_source=False,
        )


def test_stable_flow_id_is_order_sensitive_and_deterministic() -> None:
    left = stable_flow_id("case", "start", "fourbar", "phi_q", "q_euclidean")
    assert left == stable_flow_id("case", "start", "fourbar", "phi_q", "q_euclidean")
    assert left != stable_flow_id("case", "start", "fourbar", "q_euclidean", "phi_q")
    assert len(left) == 24
