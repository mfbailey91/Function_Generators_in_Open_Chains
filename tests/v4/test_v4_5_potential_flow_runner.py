"""Exact V4.5 task matrix and retained/live runner controls."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.potential_flow import (
    OperatingBranchFlowPlant,
    PotentialFlowExperimentError,
    assert_flow_start_matches,
    evaluate_potential_flow_field,
    iter_potential_flow_field_specs,
    iter_potential_flow_run_specs,
    load_configured_potential_flow_case_banks,
    resolve_potential_flow_arms,
    run_retained_potential_flow,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    load_potential_flow_contract,
    load_potential_flow_experiment,
)


@pytest.fixture(scope="module")
def prospective_contracts():
    return load_potential_flow_experiment(), load_potential_flow_contract()


@pytest.fixture(scope="module")
def smoke_banks():
    return load_configured_potential_flow_case_banks("smoke")


def test_study_task_matrix_has_exact_frozen_denominators(
    prospective_contracts,
) -> None:
    config, contract = prospective_contracts
    banks = load_configured_potential_flow_case_banks("study")
    assert len(banks) == 17

    field_count = 0
    first_field = None
    last_field = None
    for _arm, spec in iter_potential_flow_field_specs(
        banks,
        scope="study",
        config=config,
        contract=contract,
    ):
        first_field = spec if first_field is None else first_field
        last_field = spec
        field_count += 1
    assert field_count == 24_786
    assert first_field is not None and last_field is not None
    assert first_field.grid_index == (0, 0)
    assert first_field.potential_id == "phi_q"
    assert first_field.mechanism_id == "fourbar"
    assert first_field.policy_id == "q_euclidean"
    assert last_field.grid_index == (32, 32)
    assert last_field.potential_id == "phi_x"
    assert last_field.mechanism_id == "identity_on_shared_q"
    assert last_field.policy_id == "u_covariant_q_control"

    run_ids: set[str] = set()
    primary = 0
    refinement = 0
    for _arm, spec in iter_potential_flow_run_specs(
        banks,
        scope="study",
        config=config,
        contract=contract,
    ):
        assert spec.run_id not in run_ids
        run_ids.add(spec.run_id)
        if spec.source_identity["run_kind"] == "primary":
            primary += 1
        else:
            assert spec.source_identity["run_kind"] == "retained_refinement"
            assert any(
                spec.dt == pytest.approx(value, abs=1e-15) for value in (0.005, 0.0025)
            )
            refinement += 1
    assert primary == 2_754
    assert refinement == 612
    assert len(run_ids) == 3_366


def test_field_rows_share_physical_target_and_preserve_arm_u(
    prospective_contracts,
    smoke_banks,
) -> None:
    config, contract = prospective_contracts
    rows = iter_potential_flow_field_specs(
        smoke_banks,
        scope="smoke",
        config=config,
        contract=contract,
    )
    selected = []
    for arm, spec in rows:
        if (
            spec.case_id == smoke_banks[0].case_id
            and spec.grid_index == (8, 8)
            and spec.potential_id == "phi_q"
            and spec.policy_id == "q_euclidean"
        ):
            selected.append((arm, spec))
            if len(selected) == 3:
                break
    assert [spec.mechanism_id for _arm, spec in selected] == [
        "fourbar",
        "span_matched_gearbox",
        "identity_on_shared_q",
    ]
    assert all(
        np.allclose(selected[0][1].q, spec.q, rtol=0.0, atol=1e-9)
        for _arm, spec in selected[1:]
    )
    assert all(
        np.allclose(selected[0][1].x, spec.x, rtol=0.0, atol=1e-9)
        for _arm, spec in selected[1:]
    )
    assert len({spec.q_goal for _arm, spec in selected}) == 1
    assert len({spec.x_goal for _arm, spec in selected}) == 1
    assert len({spec.u for _arm, spec in selected}) == 3
    result = evaluate_potential_flow_field(*selected[-1])
    assert result.status == "available"
    assert result.policy is not None
    assert result.policy.integration_coordinate == "q"


def test_zero_motion_control_and_short_nonzero_run_are_typed(
    prospective_contracts,
    smoke_banks,
) -> None:
    config, contract = prospective_contracts
    specs = list(
        iter_potential_flow_run_specs(
            smoke_banks,
            scope="smoke",
            config=config,
            contract=contract,
        )
    )
    case_id = smoke_banks[0].case_id
    live = resolve_potential_flow_arms((case_id,))[case_id]

    retained, zero = next(
        (arm, spec)
        for arm, spec in specs
        if spec.case_id == case_id
        and spec.start_id == smoke_banks[0].target.q_sample_id
        and spec.mechanism_id == "identity_on_shared_q"
        and spec.potential_id == "phi_q"
        and spec.policy_id == "q_euclidean"
    )
    zero_result = run_retained_potential_flow(live[zero.mechanism_id], retained, zero)
    assert zero_result.terminal_code == "success"
    assert len(zero_result.states) == 1
    assert zero_result.steps == ()
    assert zero_result.metrics.elapsed_policy_time == 0.0
    assert zero_result.metrics.path_length_u == 0.0
    assert zero_result.metrics.path_length_q == 0.0
    assert zero_result.metrics.path_length_x == 0.0

    retained, nonzero = next(
        (arm, spec)
        for arm, spec in specs
        if spec.case_id == case_id
        and arm.source.identity.grid_index == (16, 16)
        and spec.mechanism_id == "identity_on_shared_q"
        and spec.potential_id == "phi_q"
        and spec.policy_id == "q_euclidean"
    )
    short = replace(nonzero, horizon=2.0 * nonzero.dt)
    result = run_retained_potential_flow(live[short.mechanism_id], retained, short)
    assert result.terminal_code == "timeout"
    assert len(result.states) == 3
    assert len(result.steps) == 2
    assert not np.allclose(result.final_q, result.spec.start_q)
    assert result.metrics.path_length_q > 0.0


def test_live_start_replay_tolerates_only_diagnostic_rank_drift(
    smoke_banks,
) -> None:
    retained = smoke_banks[0].target.arms["fourbar"]
    live_case = resolve_potential_flow_arms((smoke_banks[0].case_id,))[
        smoke_banks[0].case_id
    ]
    plant = OperatingBranchFlowPlant(live_case["fourbar"].robot)
    live = plant.snapshot_at_u(retained.snapshot.u)
    diagnostic_drift = replace(
        live,
        rank_u_to_q=replace(
            live.rank_u_to_q,
            singular_values=tuple(
                value * (1.0 + 1e-12) for value in live.rank_u_to_q.singular_values
            ),
            condition_number=(
                None
                if live.rank_u_to_q.condition_number is None
                else live.rank_u_to_q.condition_number * (1.0 + 1e-12)
            ),
        ),
    )
    assert_flow_start_matches(_ConstantSnapshotPlant(diagnostic_drift), retained)

    changed_rank = replace(
        live,
        rank_u_to_q=replace(live.rank_u_to_q, rank=1, full_rank=False),
    )
    with pytest.raises(PotentialFlowExperimentError, match="rank decision"):
        assert_flow_start_matches(_ConstantSnapshotPlant(changed_rank), retained)


class _ConstantSnapshotPlant:
    def __init__(self, snapshot: object) -> None:
        self.snapshot = snapshot

    def snapshot_at_u(self, _u: object):
        return self.snapshot
