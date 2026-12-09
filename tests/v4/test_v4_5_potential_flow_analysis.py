"""Failure-preserving V4.5 paired-analysis controls."""

from __future__ import annotations

from dataclasses import replace

import pytest

from inequality_mechanisms.analysis.v4.potential_flow import (
    PotentialFlowAnalysisError,
    assess_retained_refinements,
    assess_stored_flow_refinement_summaries,
    pair_coordinate_control_outcomes,
    pair_mechanism_flow_outcomes,
    successful_pair_denominator,
    summarize_flow_attempts,
    summarize_flow_fields,
)
from inequality_mechanisms.experiments.v4.potential_flow import (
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
def retained_controls():
    config = load_potential_flow_experiment()
    contract = load_potential_flow_contract()
    banks = load_configured_potential_flow_case_banks("smoke")
    specs = list(
        iter_potential_flow_run_specs(
            banks,
            scope="smoke",
            config=config,
            contract=contract,
        )
    )
    case_id = banks[0].case_id
    live = resolve_potential_flow_arms((case_id,))[case_id]
    selected = {}
    for retained, spec in specs:
        if (
            spec.case_id == case_id
            and spec.start_id == banks[0].target.q_sample_id
            and spec.potential_id == "phi_q"
            and spec.policy_id in ("q_euclidean", "u_covariant_q_control")
        ):
            selected[(spec.mechanism_id, spec.policy_id)] = (
                retained,
                run_retained_potential_flow(live[spec.mechanism_id], retained, spec),
            )
    return config, contract, banks, live, selected


def test_attempt_and_mechanism_pair_summaries_preserve_failure(
    retained_controls,
) -> None:
    _config, _contract, _banks, _live, selected = retained_controls
    fourbar = selected[("fourbar", "q_euclidean")][1]
    gearbox = selected[("span_matched_gearbox", "q_euclidean")][1]
    failed_gearbox = replace(
        gearbox,
        terminal_code="timeout",
        terminal_message="synthetic typed outcome",
        terminal_event=replace(
            gearbox.terminal_event,
            code="timeout",
            message="synthetic typed outcome",
        ),
    )
    summary = summarize_flow_attempts((fourbar, failed_gearbox), expected_attempts=2)
    assert summary["attempted"] == 2
    assert summary["successful"] == 1
    assert summary["terminal_counts"] == {"success": 1, "timeout": 1}

    rows = pair_mechanism_flow_outcomes((fourbar, failed_gearbox))
    assert len(rows) == 1
    assert rows[0]["pair_status"] == "paired_non_success"
    assert rows[0]["fourbar_minus_gearbox"] is None
    assert rows[0]["span_matched_gearbox"]["terminal_code"] == "timeout"
    assert successful_pair_denominator(rows) == 0

    with pytest.raises(PotentialFlowAnalysisError, match="unpaired"):
        pair_mechanism_flow_outcomes((fourbar,))
    with pytest.raises(PotentialFlowAnalysisError, match="duplicate"):
        summarize_flow_attempts((fourbar, fourbar))


def test_coordinate_control_pairs_are_not_pooled_across_arms(
    retained_controls,
) -> None:
    _config, _contract, _banks, _live, selected = retained_controls
    inputs = tuple(result for _retained, result in selected.values())
    rows = pair_coordinate_control_outcomes(inputs)
    assert len(rows) == 3
    assert {row["mechanism_id"] for row in rows} == {
        "fourbar",
        "span_matched_gearbox",
        "identity_on_shared_q",
    }
    assert all(row["both_success"] for row in rows)
    assert all(row["discrepancy"]["endpoint_q_discrepancy"] == 0.0 for row in rows)


def test_retained_refinement_requires_complete_three_timestep_group(
    retained_controls,
) -> None:
    _config, _contract, _banks, live, selected = retained_controls
    retained, coarse = selected[("identity_on_shared_q", "q_euclidean")]
    refined = [coarse]
    for dt in (0.005, 0.0025):
        spec = replace(
            coarse.spec,
            run_id=f"{coarse.spec.run_id}-dt-{dt:g}",
            dt=dt,
            source_identity={
                **dict(coarse.spec.source_identity),
                "run_kind": "retained_refinement",
            },
        )
        refined.append(
            run_retained_potential_flow(live[spec.mechanism_id], retained, spec)
        )
    rows = assess_retained_refinements(tuple(refined))
    assert len(rows) == 1
    assert rows[0]["classification"] == "converged"
    assert rows[0]["terminal_codes"] == ["success", "success", "success"]

    summaries = [
        result.to_dict(include_states=False, include_steps=False) for result in refined
    ]
    stored = assess_stored_flow_refinement_summaries(*summaries)
    identity_keys = {
        "case_id",
        "start_id",
        "goal_id",
        "mechanism_id",
        "potential_id",
        "policy_id",
    }
    assert stored == {
        key: value for key, value in rows[0].items() if key not in identity_keys
    }

    with pytest.raises(PotentialFlowAnalysisError, match="partial"):
        assess_retained_refinements(tuple(refined[:2]))


def test_stored_refinement_accepts_bound_adaptive_provenance_and_rejects_drift(
    retained_controls,
) -> None:
    _config, _contract, _banks, live, selected = retained_controls
    retained, coarse = selected[("identity_on_shared_q", "q_euclidean")]
    refined = [coarse]
    for dt in (0.005, 0.0025):
        source = {
            **dict(coarse.spec.source_identity),
            "run_kind": "adaptive_refinement",
            "predecessor_run_id": coarse.spec.run_id,
            "adaptive_reason_codes": ["primary_numerical_failure"],
            "adaptive_coordinate_pair_run_ids": [],
            "adaptive_selection_schema": ("v4.5.potential_flow.adaptive_selection.v1"),
        }
        spec = replace(
            coarse.spec,
            run_id=f"adaptive-{dt:g}",
            dt=dt,
            source_identity=source,
        )
        refined.append(
            run_retained_potential_flow(live[spec.mechanism_id], retained, spec)
        )
    summaries = [
        result.to_dict(include_states=False, include_steps=False) for result in refined
    ]
    report = assess_stored_flow_refinement_summaries(*summaries)
    assert report["classification"] == "converged"
    assert report["run_ids"] == [
        coarse.spec.run_id,
        "adaptive-0.005",
        "adaptive-0.0025",
    ]

    changed = dict(summaries[1])
    changed_spec = dict(changed["spec"])
    changed_source = dict(changed_spec["source_identity"])
    changed_source["source_revision"] = "fabricated"
    changed_spec["source_identity"] = changed_source
    changed["spec"] = changed_spec
    with pytest.raises(PotentialFlowAnalysisError, match="scientific contract"):
        assess_stored_flow_refinement_summaries(summaries[0], changed, summaries[2])


def test_field_summary_counts_statuses_and_rejects_duplicates(
    retained_controls,
) -> None:
    config, contract, banks, _live, _selected = retained_controls
    iterator = iter_potential_flow_field_specs(
        banks,
        scope="smoke",
        config=config,
        contract=contract,
    )
    rows = tuple(evaluate_potential_flow_field(*next(iterator)) for _index in range(2))
    summary = summarize_flow_fields(rows, expected_rows=2)
    assert summary["attempted"] == 2
    assert summary["available"] == 2
    with pytest.raises(PotentialFlowAnalysisError, match="duplicate"):
        summarize_flow_fields((rows[0], rows[0]))
