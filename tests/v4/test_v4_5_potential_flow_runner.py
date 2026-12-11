"""Exact V4.5 task matrix and retained/live runner controls."""

from __future__ import annotations

import copy
from dataclasses import replace

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.potential_flow import (
    ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q,
    ADAPTIVE_REASON_COORDINATE_ENDPOINT_X,
    ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH,
    ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT,
    ADAPTIVE_REASON_NUMERICAL_FAILURE,
    OperatingBranchFlowPlant,
    PotentialFlowExperimentError,
    assert_flow_start_matches,
    build_adaptive_potential_flow_refinement_plan,
    evaluate_potential_flow_field,
    iter_adaptive_potential_flow_run_specs,
    iter_potential_flow_field_specs,
    iter_potential_flow_run_specs,
    load_configured_potential_flow_case_banks,
    plan_adaptive_potential_flow_refinements,
    resolve_potential_flow_arms,
    run_retained_potential_flow,
    select_adaptive_potential_flow_predecessors,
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


@pytest.fixture(scope="module")
def adaptive_control_results(prospective_contracts, smoke_banks):
    config, contract = prospective_contracts
    case_id = smoke_banks[0].case_id
    target_id = smoke_banks[0].target.q_sample_id
    live = resolve_potential_flow_arms((case_id,))[case_id]
    selected = []
    for retained, spec in iter_potential_flow_run_specs(
        smoke_banks,
        scope="smoke",
        config=config,
        contract=contract,
    ):
        if (
            spec.case_id == case_id
            and spec.start_id == target_id
            and spec.mechanism_id == "identity_on_shared_q"
            and spec.potential_id == "phi_q"
        ):
            selected.append(
                run_retained_potential_flow(live[spec.mechanism_id], retained, spec)
            )
    assert [result.spec.policy_id for result in selected] == [
        "q_euclidean",
        "u_euclidean",
        "u_covariant_q_control",
    ]
    return tuple(selected)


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


def _with_terminal(result, code: str):
    return replace(
        result,
        terminal_code=code,
        terminal_message=f"synthetic {code}",
        terminal_event=replace(
            result.terminal_event,
            code=code,
            message=f"synthetic {code}",
        ),
    )


def test_adaptive_selector_is_empty_for_agreeing_success_controls(
    prospective_contracts,
    adaptive_control_results,
) -> None:
    config, contract = prospective_contracts
    plans = plan_adaptive_potential_flow_refinements(
        adaptive_control_results,
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    assert plans == ()
    with pytest.raises(PotentialFlowExperimentError, match="complete study"):
        plan_adaptive_potential_flow_refinements(
            adaptive_control_results,
            config=config,
            contract=contract,
        )


def test_adaptive_numerical_failure_selects_original_once_and_two_successors(
    prospective_contracts,
    adaptive_control_results,
    smoke_banks,
) -> None:
    config, contract = prospective_contracts
    results = list(adaptive_control_results)
    failed = _with_terminal(results[1], "integration_nonfinite")
    results[1] = failed
    plans = plan_adaptive_potential_flow_refinements(
        results,
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    assert len(plans) == 1
    plan = plans[0]
    assert plan.selection.predecessor_run_id == failed.spec.run_id
    assert plan.selection.reason_codes == (ADAPTIVE_REASON_NUMERICAL_FAILURE,)
    assert plan.selection.coordinate_pair_run_ids == ()
    assert [spec.dt for spec in plan.successor_specs] == [0.005, 0.0025]
    assert len({spec.run_id for spec in plan.successor_specs}) == 2
    for spec in plan.successor_specs:
        assert spec.source_identity["run_kind"] == "adaptive_refinement"
        assert spec.source_identity["predecessor_run_id"] == failed.spec.run_id
        assert spec.source_identity["adaptive_reason_codes"] == [
            ADAPTIVE_REASON_NUMERICAL_FAILURE
        ]
    record = plan.to_dict()
    assert "successor_specs" not in record
    assert record["successor_dt"] == [0.005, 0.0025]
    resolved = list(iter_adaptive_potential_flow_run_specs(smoke_banks, plans))
    assert [spec.run_id for _arm, spec in resolved] == record["successor_run_ids"]
    assert all(arm.mechanism_id == failed.spec.mechanism_id for arm, _spec in resolved)

    fabricated = replace(
        plan.selection,
        reason_codes=(
            ADAPTIVE_REASON_NUMERICAL_FAILURE,
            ADAPTIVE_REASON_NUMERICAL_FAILURE,
        ),
    )
    with pytest.raises(PotentialFlowExperimentError, match="reason vocabulary"):
        build_adaptive_potential_flow_refinement_plan(
            (fabricated,),
            primary_specs_by_run_id={failed.spec.run_id: failed.spec},
            config=config,
            contract=contract,
        )


def test_adaptive_coordinate_disagreement_selects_both_pair_members(
    prospective_contracts,
    adaptive_control_results,
) -> None:
    config, contract = prospective_contracts
    results = list(adaptive_control_results)
    q_result = results[0]
    final = q_result.states[-1]
    changed_q = (final.q[0] + 0.0011, *final.q[1:])
    results[0] = replace(q_result, states=(replace(final, q=changed_q),))
    plans = plan_adaptive_potential_flow_refinements(
        results,
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    assert len(plans) == 2
    assert {plan.selection.policy_id for plan in plans} == {
        "q_euclidean",
        "u_covariant_q_control",
    }
    pair = tuple(result.spec.run_id for result in (results[0], results[2]))
    for plan in plans:
        assert plan.selection.reason_codes == (ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q,)
        assert plan.selection.coordinate_pair_run_ids == pair
        comparison = plan.selection.trigger_diagnostics["coordinate_disagreement"]
        assert comparison["endpoint_q_discrepancy"] == pytest.approx(0.0011)
        assert comparison["endpoint_q_max"] == 0.001
    summaries = tuple(
        result.to_dict(include_states=False, include_steps=False) for result in results
    )
    forward = select_adaptive_potential_flow_predecessors(
        summaries,
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    reversed_input = select_adaptive_potential_flow_predecessors(
        tuple(reversed(summaries)),
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    assert [row.to_dict() for row in forward] == [
        row.to_dict() for row in reversed_input
    ]

    at_threshold = list(adaptive_control_results)
    threshold_q = (final.q[0] + 0.001, *final.q[1:])
    at_threshold[0] = replace(
        q_result,
        states=(replace(final, q=threshold_q),),
    )
    assert (
        plan_adaptive_potential_flow_refinements(
            at_threshold,
            config=config,
            contract=contract,
            require_complete_bank=False,
        )
        == ()
    )

    x_results = list(adaptive_control_results)
    changed_x = (
        final.x[0] + 0.0011 * q_result.spec.length_scale,
        *final.x[1:],
    )
    x_results[0] = replace(
        q_result,
        states=(replace(final, x=changed_x),),
    )
    x_plans = plan_adaptive_potential_flow_refinements(
        x_results,
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    assert len(x_plans) == 2
    assert all(
        plan.selection.reason_codes == (ADAPTIVE_REASON_COORDINATE_ENDPOINT_X,)
        for plan in x_plans
    )


def test_boundary_exit_is_event_sensitive_and_pair_reasons_are_deduplicated(
    prospective_contracts,
    adaptive_control_results,
) -> None:
    config, contract = prospective_contracts
    results = list(adaptive_control_results)
    boundary = _with_terminal(results[0], "domain_boundary_exit")
    results[0] = boundary
    plans = plan_adaptive_potential_flow_refinements(
        results,
        config=config,
        contract=contract,
        require_complete_bank=False,
    )
    assert len(plans) == 2
    by_policy = {plan.selection.policy_id: plan for plan in plans}
    assert by_policy["q_euclidean"].selection.reason_codes == (
        ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT,
        ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH,
    )
    assert by_policy["u_covariant_q_control"].selection.reason_codes == (
        ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH,
    )
    assert (
        ADAPTIVE_REASON_NUMERICAL_FAILURE
        not in by_policy["q_euclidean"].selection.reason_codes
    )


def test_adaptive_selector_rejects_partial_pairs_and_threshold_drift(
    prospective_contracts,
    adaptive_control_results,
) -> None:
    config, contract = prospective_contracts
    q_summary = adaptive_control_results[0].to_dict(
        include_states=False,
        include_steps=False,
    )
    with pytest.raises(PotentialFlowExperimentError, match="incomplete"):
        select_adaptive_potential_flow_predecessors(
            (q_summary,),
            config=config,
            contract=contract,
            require_complete_bank=False,
        )

    changed = copy.deepcopy(config)
    changed["study"]["refinement"]["adaptive_selection"]["coordinate_disagreement"][
        "endpoint_q_max"
    ] = 0.002
    with pytest.raises(PotentialFlowExperimentError, match="accepted convergence"):
        select_adaptive_potential_flow_predecessors(
            tuple(
                result.to_dict(include_states=False, include_steps=False)
                for result in adaptive_control_results
            ),
            config=changed,
            contract=contract,
            require_complete_bank=False,
        )


class _ConstantSnapshotPlant:
    def __init__(self, snapshot: object) -> None:
        self.snapshot = snapshot

    def snapshot_at_u(self, _u: object):
        return self.snapshot
