"""Failure-preserving paired summaries for the V4.5 flow experiment."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.potential_flow import (
    PotentialFlowFieldResult,
)
from inequality_mechanisms.flows.records import (
    POLICY_Q_EUCLIDEAN,
    POLICY_U_COVARIANT_Q_CONTROL,
    TERMINAL_CODES,
    TERMINAL_SUCCESS,
    FlowResult,
)
from inequality_mechanisms.flows.refinement import (
    FLOW_REFINEMENT_SCHEMA,
    assess_coordinate_control_discrepancy,
    assess_flow_refinement,
)

FLOW_ATTEMPT_SUMMARY_SCHEMA = "v4.5.potential_flow.attempt_summary.v1"
FLOW_FIELD_SUMMARY_SCHEMA = "v4.5.potential_flow.field_summary.v1"
FLOW_MECHANISM_PAIR_SCHEMA = "v4.5.potential_flow.mechanism_pair.v1"
FLOW_COORDINATE_PAIR_SCHEMA = "v4.5.potential_flow.coordinate_pair.v1"
FLOW_STOPPING_EVENT_AUDIT_SCHEMA = "v4.5.potential_flow.stopping_event_audit.v1"
_CALIBRATION_TIME_ATOL = 1e-12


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


_ADAPTIVE_SOURCE_KEYS = (
    "run_kind",
    "predecessor_run_id",
    "adaptive_reason_codes",
    "adaptive_coordinate_pair_run_ids",
    "adaptive_selection_schema",
)


def _stored_summary_parts(
    summary: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], str, float]:
    spec = summary.get("spec")
    metrics = summary.get("metrics")
    run_id = summary.get("run_id")
    terminal_code = summary.get("terminal_code")
    if (
        not isinstance(spec, Mapping)
        or not isinstance(metrics, Mapping)
        or not isinstance(run_id, str)
        or not run_id
        or spec.get("run_id") != run_id
        or terminal_code not in TERMINAL_CODES
    ):
        raise PotentialFlowAnalysisError("stored refinement summary is invalid")
    try:
        dt = float(spec["dt"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PotentialFlowAnalysisError(
            "stored refinement timestep is invalid"
        ) from exc
    if not math.isfinite(dt) or dt <= 0.0:
        raise PotentialFlowAnalysisError("stored refinement timestep is invalid")
    return dict(spec), dict(metrics), str(terminal_code), dt


def _stored_vector(value: Any, *, label: str) -> np.ndarray[Any, Any]:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise PotentialFlowAnalysisError(f"{label} is invalid") from exc
    if result.ndim != 1 or result.size == 0 or not np.all(np.isfinite(result)):
        raise PotentialFlowAnalysisError(f"{label} must be finite and nonempty")
    return result


def _stored_float(mapping: Mapping[str, Any], key: str, *, label: str) -> float:
    try:
        value = float(mapping[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise PotentialFlowAnalysisError(f"{label} is invalid") from exc
    if not math.isfinite(value):
        raise PotentialFlowAnalysisError(f"{label} must be finite")
    return value


def _stored_refinement_contract(
    spec: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    normalized = dict(spec)
    normalized.pop("run_id", None)
    normalized.pop("dt", None)
    source = normalized.get("source_identity")
    if not isinstance(source, Mapping):
        raise PotentialFlowAnalysisError("stored refinement source identity is missing")
    normalized_source = dict(source)
    provenance = {
        key: normalized_source.pop(key)
        for key in _ADAPTIVE_SOURCE_KEYS
        if key in normalized_source
    }
    normalized["source_identity"] = normalized_source
    return normalized, provenance


def assess_stored_flow_refinement_summaries(
    coarse: Mapping[str, Any],
    half: Mapping[str, Any],
    quarter: Mapping[str, Any],
    *,
    expected_first_order: bool = False,
    roundoff_floor: float = 1e-12,
    q_tolerance: float = 1e-3,
    x_normalized_tolerance: float = 1e-3,
) -> dict[str, Any]:
    """Assess stored summary rows without rerunning or trusting pass flags."""
    if not math.isfinite(roundoff_floor) or roundoff_floor < 0.0:
        raise PotentialFlowAnalysisError("roundoff floor is invalid")
    if q_tolerance <= 0.0 or x_normalized_tolerance <= 0.0:
        raise PotentialFlowAnalysisError("refinement tolerances must be positive")
    c_spec, c_metrics, c_terminal, c_dt = _stored_summary_parts(coarse)
    h_spec, h_metrics, h_terminal, h_dt = _stored_summary_parts(half)
    q_spec, q_metrics, q_terminal, q_dt = _stored_summary_parts(quarter)
    c_contract, c_provenance = _stored_refinement_contract(c_spec)
    h_contract, h_provenance = _stored_refinement_contract(h_spec)
    q_contract, q_provenance = _stored_refinement_contract(q_spec)
    if not (
        strict_json(c_contract, indent=None)
        == strict_json(h_contract, indent=None)
        == strict_json(q_contract, indent=None)
    ):
        raise PotentialFlowAnalysisError(
            "stored refinements do not share one scientific contract"
        )
    coarse_run_id = str(coarse["run_id"])
    if c_provenance.get("run_kind") != "primary":
        raise PotentialFlowAnalysisError("stored coarse refinement is not primary")
    finer_kinds = {
        str(h_provenance.get("run_kind")),
        str(q_provenance.get("run_kind")),
    }
    if len(finer_kinds) != 1 or not finer_kinds.issubset(
        {"retained_refinement", "adaptive_refinement"}
    ):
        raise PotentialFlowAnalysisError("stored finer refinement roles changed")
    if "adaptive_refinement" in finer_kinds:
        for provenance in (h_provenance, q_provenance):
            if provenance.get("predecessor_run_id") != coarse_run_id:
                raise PotentialFlowAnalysisError(
                    "adaptive refinement predecessor identity changed"
                )
        if strict_json(h_provenance, indent=None) != strict_json(
            q_provenance, indent=None
        ):
            raise PotentialFlowAnalysisError(
                "adaptive refinement provenance changed across timesteps"
            )
    if not (
        math.isclose(c_dt / 2.0, h_dt, rel_tol=0.0, abs_tol=1e-15)
        and math.isclose(h_dt / 2.0, q_dt, rel_tol=0.0, abs_tol=1e-15)
    ):
        raise PotentialFlowAnalysisError(
            "stored refinement timesteps are not successive halvings"
        )
    c_q = _stored_vector(coarse.get("final_q"), label="coarse final Q")
    h_q = _stored_vector(half.get("final_q"), label="half final Q")
    q_q = _stored_vector(quarter.get("final_q"), label="quarter final Q")
    c_x = _stored_vector(coarse.get("final_x"), label="coarse final X")
    h_x = _stored_vector(half.get("final_x"), label="half final X")
    q_x = _stored_vector(quarter.get("final_x"), label="quarter final X")
    if c_q.shape != h_q.shape or h_q.shape != q_q.shape:
        raise PotentialFlowAnalysisError("stored refinement Q dimensions changed")
    if c_x.shape != h_x.shape or h_x.shape != q_x.shape:
        raise PotentialFlowAnalysisError("stored refinement X dimensions changed")
    length_scale = _stored_float(c_spec, "length_scale", label="length scale")
    if length_scale <= 0.0:
        raise PotentialFlowAnalysisError("length scale must be positive")
    q_ch = float(np.linalg.norm(c_q - h_q))
    q_hq = float(np.linalg.norm(h_q - q_q))
    x_ch = float(np.linalg.norm(c_x - h_x) / length_scale)
    x_hq = float(np.linalg.norm(h_x - q_x) / length_scale)

    def ratio(coarse_half: float, half_quarter: float) -> float | None:
        return None if half_quarter <= roundoff_floor else coarse_half / half_quarter

    def first_order_pass(
        coarse_half: float, half_quarter: float, value: float | None
    ) -> bool:
        if coarse_half <= roundoff_floor and half_quarter <= roundoff_floor:
            return True
        return value is not None and 1.5 <= value <= 2.5

    q_ratio = ratio(q_ch, q_hq)
    x_ratio = ratio(x_ch, x_hq)
    stable = len({c_terminal, h_terminal, q_terminal}) == 1
    event_sensitive = not stable
    q_decreased = q_hq <= q_ch + roundoff_floor
    x_decreased = x_hq <= x_ch + roundoff_floor
    q_within = q_hq <= q_tolerance
    x_within = x_hq <= x_normalized_tolerance
    order_pass = first_order_pass(q_ch, q_hq, q_ratio) and first_order_pass(
        x_ch, x_hq, x_ratio
    )
    if event_sensitive:
        retained_pass: bool | None = None
        classification = "event_sensitive"
    else:
        retained_pass = q_decreased and x_decreased and q_within and x_within
        if expected_first_order:
            classification = (
                "first_order_control_pass"
                if order_pass
                else "first_order_control_failed"
            )
        else:
            classification = "converged" if retained_pass else "refinement_diverged"

    def metric_triplet(key: str, *, label: str) -> tuple[float, float, float]:
        return (
            _stored_float(c_metrics, key, label=label),
            _stored_float(h_metrics, key, label=label),
            _stored_float(q_metrics, key, label=label),
        )

    path_u = metric_triplet("path_length_u", label="path length U")
    path_q = metric_triplet("path_length_q", label="path length Q")
    path_x = metric_triplet("path_length_x", label="path length X")
    potential_counts = tuple(
        int(metrics.get("potential_increase_count", -1))
        for metrics in (c_metrics, h_metrics, q_metrics)
    )
    if any(count < 0 for count in potential_counts):
        raise PotentialFlowAnalysisError("potential-increase count is invalid")
    residuals = metric_triplet(
        "max_coordinate_realization_residual",
        label="coordinate realization residual",
    )
    return {
        "schema_version": FLOW_REFINEMENT_SCHEMA,
        "run_ids": [coarse_run_id, str(half["run_id"]), str(quarter["run_id"])],
        "dt": [c_dt, h_dt, q_dt],
        "terminal_codes": [c_terminal, h_terminal, q_terminal],
        "terminal_status_stable": stable,
        "event_sensitive": event_sensitive,
        "endpoint_q_coarse_half": q_ch,
        "endpoint_q_half_quarter": q_hq,
        "endpoint_x_normalized_coarse_half": x_ch,
        "endpoint_x_normalized_half_quarter": x_hq,
        "q_successive_error_ratio": q_ratio,
        "x_successive_error_ratio": x_ratio,
        "terminal_time_coarse_half": abs(
            _stored_float(coarse, "final_t", label="final time")
            - _stored_float(half, "final_t", label="final time")
        ),
        "terminal_time_half_quarter": abs(
            _stored_float(half, "final_t", label="final time")
            - _stored_float(quarter, "final_t", label="final time")
        ),
        "path_differences_coarse_half": [
            abs(path_u[0] - path_u[1]),
            abs(path_q[0] - path_q[1]),
            abs(path_x[0] - path_x[1]),
        ],
        "path_differences_half_quarter": [
            abs(path_u[1] - path_u[2]),
            abs(path_q[1] - path_q[2]),
            abs(path_x[1] - path_x[2]),
        ],
        "potential_increase_counts": list(potential_counts),
        "max_realization_residuals": list(residuals),
        "successive_q_discrepancy_decreased": q_decreased,
        "successive_x_discrepancy_decreased": x_decreased,
        "finest_q_within_tolerance": q_within,
        "finest_x_within_tolerance": x_within,
        "expected_first_order": expected_first_order,
        "first_order_pass": (not expected_first_order) or order_pass,
        "retained_convergence_pass": retained_pass,
        "classification": classification,
    }


@dataclass(slots=True)
class _CalibrationTrace:
    stride: int
    coarse_dt: float
    stop_time: float | None = None
    length_scale: float | None = None
    states: list[tuple[float, float, float, float]] = field(default_factory=list)

    def add_summary(self, summary: Mapping[str, Any]) -> None:
        spec, _metrics, code, dt = _stored_summary_parts(summary)
        if (
            self.stop_time is not None
            or code != TERMINAL_SUCCESS
            or not math.isclose(
                dt * self.stride, self.coarse_dt, abs_tol=1e-15, rel_tol=0
            )
        ):
            raise PotentialFlowAnalysisError(
                "calibration stopping trace identity changed"
            )
        self.stop_time = _stored_float(
            summary, "final_t", label="calibration stop time"
        )
        self.length_scale = _stored_float(
            spec, "length_scale", label="calibration reach"
        )

    def add_state(self, state: Mapping[str, Any]) -> None:
        index = state.get("index")
        if self.stop_time is None or type(index) is not int or index < 0:
            raise PotentialFlowAnalysisError("invalid retained calibration state index")
        if index % self.stride:
            return
        time = _stored_float(state, "t", label="calibration state time")
        if index != len(self.states) * self.stride or not math.isclose(
            time,
            len(self.states) * self.coarse_dt,
            abs_tol=_CALIBRATION_TIME_ATOL,
            rel_tol=0,
        ):
            raise PotentialFlowAnalysisError(
                "calibration trajectories lack aligned samples"
            )
        q = _stored_vector(state.get("q"), label="aligned calibration Q")
        x = _stored_vector(state.get("x"), label="aligned calibration X")
        if q.shape != (2,) or x.shape != (2,):
            raise PotentialFlowAnalysisError(
                "aligned calibration geometry must be planar"
            )
        self.states.append((float(q[0]), float(q[1]), float(x[0]), float(x[1])))


def _stopping_event_witness(
    traces: Sequence[_CalibrationTrace],
    *,
    roundoff_floor: float,
    q_tolerance: float,
    x_normalized_tolerance: float,
) -> dict[str, Any]:
    stop_times = [trace.stop_time for trace in traces if trace.stop_time is not None]
    reach = traces[0].length_scale
    if (
        len(stop_times) != 3
        or reach is None
        or reach <= 0.0
        or any(trace.length_scale != reach or not trace.states for trace in traces)
    ):
        raise PotentialFlowAnalysisError("incomplete calibration stopping traces")
    coarse_dt = traces[0].coarse_dt
    if any(
        len(trace.states)
        != 1 + math.floor((stop_time + _CALIBRATION_TIME_ATOL) / coarse_dt)
        for trace, stop_time in zip(traces, stop_times, strict=True)
    ):
        raise PotentialFlowAnalysisError(
            "calibration trace coverage disagrees with stop time"
        )
    sample_count = min(len(trace.states) for trace in traces)
    if (sample_count - 1) * coarse_dt >= min(stop_times) - _CALIBRATION_TIME_ATOL:
        sample_count -= 1
    witness: dict[str, Any] = {
        "schema_version": FLOW_STOPPING_EVENT_AUDIT_SCHEMA,
        "terminal_times": stop_times,
        "aligned_sample_count": sample_count,
        "last_aligned_time": (sample_count - 1) * coarse_dt if sample_count else None,
    }
    if sample_count < 2:
        return {**witness, "status": "insufficient_common_pre_event_samples"}
    coarse, half, fine = (np.asarray(trace.states[:sample_count]) for trace in traces)
    q_coarse = np.linalg.norm(coarse[:, :2] - half[:, :2], axis=1)
    q_fine = np.linalg.norm(half[:, :2] - fine[:, :2], axis=1)
    x_coarse = np.linalg.norm(coarse[:, 2:] - half[:, 2:], axis=1) / reach
    x_fine = np.linalg.norm(half[:, 2:] - fine[:, 2:], axis=1) / reach
    checks = {
        "q_fine_max_within_tolerance": bool(np.max(q_fine) <= q_tolerance),
        "x_fine_max_within_tolerance": bool(np.max(x_fine) <= x_normalized_tolerance),
        "q_refinement_decreased_at_aligned_samples": bool(
            np.all(q_fine <= q_coarse + roundoff_floor)
        ),
        "x_refinement_decreased_at_aligned_samples": bool(
            np.all(x_fine <= x_coarse + roundoff_floor)
        ),
    }
    return {
        **witness,
        **checks,
        "maximum_aligned_q_discrepancy": [
            float(np.max(q_coarse)),
            float(np.max(q_fine)),
        ],
        "maximum_aligned_x_over_l_discrepancy": [
            float(np.max(x_coarse)),
            float(np.max(x_fine)),
        ],
        "status": "success_stop_time_sensitive"
        if all(checks.values())
        else "unresolved",
    }


def classify_retained_success_stopping_events(
    assessments: Sequence[dict[str, Any]],
    *,
    calibration_records: Callable[[str, str], Iterable[Mapping[str, Any]]],
    roundoff_floor: float,
    q_tolerance: float,
    x_normalized_tolerance: float,
) -> None:
    """Resolve stop-time sensitivity only with verified common-time trajectories."""
    candidates: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in assessments:
        if (
            row["classification"] == "refinement_diverged"
            and row["terminal_codes"] == [TERMINAL_SUCCESS] * 3
            and row["finest_q_within_tolerance"]
            and row["finest_x_within_tolerance"]
            and row["potential_increase_counts"] == [0, 0, 0]
            and max(row["terminal_time_coarse_half"], row["terminal_time_half_quarter"])
            > _CALIBRATION_TIME_ATOL
        ):
            candidates[(row["case_id"], row["mechanism_id"])].append(row)

    for (case_id, mechanism_id), rows in candidates.items():
        traces = {
            run_id: _CalibrationTrace(stride, row["dt"][0])
            for row in rows
            for stride, run_id in zip((1, 2, 4), row["run_ids"], strict=True)
        }
        for envelope in calibration_records(case_id, mechanism_id):
            trace = traces.get(envelope["run_id"])
            if trace is None:
                continue
            payload = envelope["payload"]
            if envelope["record_kind"] == "attempt_summary":
                trace.add_summary(payload)
            elif envelope["record_kind"] == "state":
                trace.add_state(payload)
        for row in rows:
            witness = _stopping_event_witness(
                [traces[run_id] for run_id in row["run_ids"]],
                roundoff_floor=roundoff_floor,
                q_tolerance=q_tolerance,
                x_normalized_tolerance=x_normalized_tolerance,
            )
            row["stopping_event_audit"] = witness
            if witness["status"] == "success_stop_time_sensitive":
                row["classification"] = "event_sensitive"
                row["event_sensitive"] = True
                row["retained_convergence_pass"] = None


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
    "assess_stored_flow_refinement_summaries",
    "assess_retained_refinements",
    "pair_coordinate_control_outcomes",
    "pair_mechanism_flow_outcomes",
    "successful_pair_denominator",
    "summarize_flow_attempts",
    "summarize_flow_fields",
]
