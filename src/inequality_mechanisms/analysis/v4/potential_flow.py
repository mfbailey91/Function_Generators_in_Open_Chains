"""Failure-preserving paired summaries for the V4.5 flow experiment."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from inequality_mechanisms.experiments.v4.potential_flow import (
    PotentialFlowFieldResult,
)
from inequality_mechanisms.flows.records import (
    POLICY_Q_EUCLIDEAN,
    POLICY_U_COVARIANT_Q_CONTROL,
    TERMINAL_SUCCESS,
    FlowResult,
)
from inequality_mechanisms.flows.refinement import (
    assess_coordinate_control_discrepancy,
    assess_flow_refinement,
)

FLOW_ATTEMPT_SUMMARY_SCHEMA = "v4.5.potential_flow.attempt_summary.v1"
FLOW_FIELD_SUMMARY_SCHEMA = "v4.5.potential_flow.field_summary.v1"
FLOW_MECHANISM_PAIR_SCHEMA = "v4.5.potential_flow.mechanism_pair.v1"
FLOW_COORDINATE_PAIR_SCHEMA = "v4.5.potential_flow.coordinate_pair.v1"


class PotentialFlowAnalysisError(ValueError):
    """A flow analysis input is incomplete, duplicated, or inconsistently paired."""


def _count_map(values: Sequence[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def summarize_flow_attempts(
    results: Sequence[FlowResult],
    *,
    expected_attempts: int | None = None,
) -> dict[str, Any]:
    """Account for every attempted trajectory without dropping failures."""
    run_ids = [result.spec.run_id for result in results]
    if len(run_ids) != len(set(run_ids)):
        raise PotentialFlowAnalysisError("duplicate potential-flow run_id")
    if expected_attempts is not None and len(results) != expected_attempts:
        raise PotentialFlowAnalysisError(
            "trajectory attempt count mismatch: "
            f"expected {expected_attempts}, got {len(results)}"
        )
    successful = sum(result.terminal_code == TERMINAL_SUCCESS for result in results)
    zero_motion = sum(
        result.terminal_code == TERMINAL_SUCCESS
        and result.completed_steps == 0
        and result.metrics.path_length_u == 0.0
        and result.metrics.path_length_q == 0.0
        and result.metrics.path_length_x == 0.0
        for result in results
    )
    return {
        "schema_version": FLOW_ATTEMPT_SUMMARY_SCHEMA,
        "attempted": len(results),
        "successful": successful,
        "non_successful": len(results) - successful,
        "zero_motion_successes": zero_motion,
        "terminal_counts": _count_map([result.terminal_code for result in results]),
        "potential_counts": _count_map(
            [result.spec.potential_id for result in results]
        ),
        "policy_counts": _count_map([result.spec.policy_id for result in results]),
        "mechanism_counts": _count_map(
            [result.spec.mechanism_id for result in results]
        ),
        "timestep_counts": {
            format(dt, ".17g"): count
            for dt, count in sorted(
                Counter(result.spec.dt for result in results).items()
            )
        },
    }


def summarize_flow_fields(
    rows: Sequence[PotentialFlowFieldResult],
    *,
    expected_rows: int | None = None,
) -> dict[str, Any]:
    """Account for available and unavailable field rows by declared stratum."""
    field_ids = [row.spec.field_id for row in rows]
    if len(field_ids) != len(set(field_ids)):
        raise PotentialFlowAnalysisError("duplicate potential-flow field_id")
    if expected_rows is not None and len(rows) != expected_rows:
        raise PotentialFlowAnalysisError(
            f"field row count mismatch: expected {expected_rows}, got {len(rows)}"
        )
    available = sum(row.policy is not None and row.policy.available for row in rows)
    return {
        "schema_version": FLOW_FIELD_SUMMARY_SCHEMA,
        "attempted": len(rows),
        "available": available,
        "unavailable": len(rows) - available,
        "status_counts": _count_map([row.status for row in rows]),
        "potential_counts": _count_map([row.spec.potential_id for row in rows]),
        "policy_counts": _count_map([row.spec.policy_id for row in rows]),
        "mechanism_counts": _count_map([row.spec.mechanism_id for row in rows]),
    }


def _result_metrics(result: FlowResult) -> dict[str, Any]:
    return {
        "run_id": result.spec.run_id,
        "terminal_code": result.terminal_code,
        "final_t": result.final_t,
        "terminal_error": result.metrics.terminal_error,
        "normalized_terminal_error": result.metrics.normalized_terminal_error,
        "path_length_u": result.metrics.path_length_u,
        "path_length_q": result.metrics.path_length_q,
        "path_length_x": result.metrics.path_length_x,
        "peak_rate_utilization": result.metrics.peak_rate_utilization,
        "potential_decrease": result.metrics.potential_decrease,
        "potential_increase_count": result.metrics.potential_increase_count,
        "max_coordinate_realization_residual": (
            result.metrics.max_coordinate_realization_residual
        ),
    }


def _mechanism_pair_key(result: FlowResult) -> tuple[Any, ...]:
    spec = result.spec
    return (
        spec.case_id,
        spec.start_id,
        spec.goal_id,
        spec.potential_id,
        spec.policy_id,
        spec.dt,
    )


def pair_mechanism_flow_outcomes(
    results: Sequence[FlowResult],
) -> list[dict[str, Any]]:
    """Pair four-bar and span-matched gearbox outcomes, including failures."""
    grouped: dict[tuple[Any, ...], dict[str, FlowResult]] = defaultdict(dict)
    for result in results:
        mechanism = result.spec.mechanism_id
        if mechanism not in ("fourbar", "span_matched_gearbox"):
            continue
        key = _mechanism_pair_key(result)
        if mechanism in grouped[key]:
            raise PotentialFlowAnalysisError(
                f"duplicate mechanism outcome for {key}/{mechanism}"
            )
        grouped[key][mechanism] = result

    rows: list[dict[str, Any]] = []
    for key, arms in sorted(grouped.items(), key=lambda item: str(item[0])):
        missing = [
            mechanism
            for mechanism in ("fourbar", "span_matched_gearbox")
            if mechanism not in arms
        ]
        if missing:
            raise PotentialFlowAnalysisError(
                f"unpaired mechanism flow outcome for {key}: missing {missing}"
            )
        fourbar = arms["fourbar"]
        gearbox = arms["span_matched_gearbox"]
        paired_success = (
            fourbar.terminal_code == TERMINAL_SUCCESS
            and gearbox.terminal_code == TERMINAL_SUCCESS
        )
        differences = None
        if paired_success:
            differences = {
                "elapsed_policy_time": fourbar.final_t - gearbox.final_t,
                "terminal_error": (
                    fourbar.metrics.terminal_error - gearbox.metrics.terminal_error
                ),
                "path_length_u": (
                    fourbar.metrics.path_length_u - gearbox.metrics.path_length_u
                ),
                "path_length_q": (
                    fourbar.metrics.path_length_q - gearbox.metrics.path_length_q
                ),
                "path_length_x": (
                    fourbar.metrics.path_length_x - gearbox.metrics.path_length_x
                ),
            }
        rows.append(
            {
                "schema_version": FLOW_MECHANISM_PAIR_SCHEMA,
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "potential_id": key[3],
                "policy_id": key[4],
                "dt": key[5],
                "pair_status": (
                    "paired_success" if paired_success else "paired_non_success"
                ),
                "paired_success_denominator_eligible": paired_success,
                "fourbar": _result_metrics(fourbar),
                "span_matched_gearbox": _result_metrics(gearbox),
                "fourbar_minus_gearbox": differences,
            }
        )
    return rows


def _coordinate_key(result: FlowResult) -> tuple[Any, ...]:
    spec = result.spec
    return (
        spec.case_id,
        spec.start_id,
        spec.goal_id,
        spec.mechanism_id,
        spec.potential_id,
        spec.dt,
    )


def pair_coordinate_control_outcomes(
    results: Sequence[FlowResult],
) -> list[dict[str, Any]]:
    """Pair Q baseline and covariant control without hiding unavailable rows."""
    grouped: dict[tuple[Any, ...], dict[str, FlowResult]] = defaultdict(dict)
    for result in results:
        policy = result.spec.policy_id
        if policy not in (POLICY_Q_EUCLIDEAN, POLICY_U_COVARIANT_Q_CONTROL):
            continue
        key = _coordinate_key(result)
        if policy in grouped[key]:
            raise PotentialFlowAnalysisError(
                f"duplicate coordinate-control outcome for {key}/{policy}"
            )
        grouped[key][policy] = result

    rows: list[dict[str, Any]] = []
    for key, policies in sorted(grouped.items(), key=lambda item: str(item[0])):
        if POLICY_Q_EUCLIDEAN not in policies or (
            POLICY_U_COVARIANT_Q_CONTROL not in policies
        ):
            raise PotentialFlowAnalysisError(
                f"unpaired coordinate-control outcome for {key}"
            )
        q_control = policies[POLICY_Q_EUCLIDEAN]
        covariant = policies[POLICY_U_COVARIANT_Q_CONTROL]
        comparison = assess_coordinate_control_discrepancy(q_control, covariant)
        both_success = (
            q_control.terminal_code == TERMINAL_SUCCESS
            and covariant.terminal_code == TERMINAL_SUCCESS
        )
        rows.append(
            {
                "schema_version": FLOW_COORDINATE_PAIR_SCHEMA,
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "mechanism_id": key[3],
                "potential_id": key[4],
                "dt": key[5],
                "both_success": both_success,
                "q_control": _result_metrics(q_control),
                "covariant_control": _result_metrics(covariant),
                "discrepancy": comparison,
            }
        )
    return rows


def _refinement_key(result: FlowResult) -> tuple[Any, ...]:
    spec = result.spec
    return (
        spec.case_id,
        spec.start_id,
        spec.goal_id,
        spec.mechanism_id,
        spec.potential_id,
        spec.policy_id,
    )


def assess_retained_refinements(
    results: Sequence[FlowResult],
    *,
    roundoff_floor: float = 1e-12,
    q_tolerance: float = 1e-3,
    x_normalized_tolerance: float = 1e-3,
) -> list[dict[str, Any]]:
    """Assess only groups with the complete predeclared three-timestep matrix."""
    grouped: dict[tuple[Any, ...], dict[float, FlowResult]] = defaultdict(dict)
    for result in results:
        key = _refinement_key(result)
        if result.spec.dt in grouped[key]:
            raise PotentialFlowAnalysisError(
                f"duplicate refinement timestep for {key}/{result.spec.dt}"
            )
        grouped[key][result.spec.dt] = result

    rows: list[dict[str, Any]] = []
    for key, by_dt in sorted(grouped.items(), key=lambda item: str(item[0])):
        if len(by_dt) == 1:
            continue
        if set(by_dt) != {0.01, 0.005, 0.0025}:
            raise PotentialFlowAnalysisError(
                f"partial retained refinement matrix for {key}: {sorted(by_dt)}"
            )
        assessment = assess_flow_refinement(
            by_dt[0.01],
            by_dt[0.005],
            by_dt[0.0025],
            roundoff_floor=roundoff_floor,
            q_tolerance=q_tolerance,
            x_normalized_tolerance=x_normalized_tolerance,
        )
        rows.append(
            {
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "mechanism_id": key[3],
                "potential_id": key[4],
                "policy_id": key[5],
                **assessment.to_dict(),
            }
        )
    return rows


def successful_pair_denominator(rows: Sequence[Mapping[str, Any]]) -> int:
    """Return the explicit paired-success denominator for a paired readout."""
    return sum(bool(row.get("paired_success_denominator_eligible")) for row in rows)


__all__ = [
    "FLOW_ATTEMPT_SUMMARY_SCHEMA",
    "FLOW_COORDINATE_PAIR_SCHEMA",
    "FLOW_FIELD_SUMMARY_SCHEMA",
    "FLOW_MECHANISM_PAIR_SCHEMA",
    "PotentialFlowAnalysisError",
    "assess_retained_refinements",
    "pair_coordinate_control_outcomes",
    "pair_mechanism_flow_outcomes",
    "successful_pair_denominator",
    "summarize_flow_attempts",
    "summarize_flow_fields",
]
