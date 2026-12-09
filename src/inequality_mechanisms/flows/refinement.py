"""Independent timestep and coordinate-control comparisons for V4.5 flow."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from inequality_mechanisms.flows.records import (
    POLICY_Q_EUCLIDEAN,
    POLICY_U_COVARIANT_Q_CONTROL,
    FlowResult,
    FlowRunSpec,
)

FLOW_REFINEMENT_SCHEMA = "v4.5.potential_flow.refinement.v1"
FLOW_COORDINATE_CONTROL_SCHEMA = "v4.5.potential_flow.coordinate_control.v1"


def _ratio(coarse_half: float, half_quarter: float, floor: float) -> float | None:
    return None if half_quarter <= floor else coarse_half / half_quarter


def _first_order_metric_pass(
    coarse_half: float,
    half_quarter: float,
    ratio: float | None,
    floor: float,
) -> bool:
    if coarse_half <= floor and half_quarter <= floor:
        return True
    return ratio is not None and 1.5 <= ratio <= 2.5


def _same_contract(left: FlowRunSpec, right: FlowRunSpec) -> bool:
    left_source = dict(left.source_identity)
    right_source = dict(right.source_identity)
    left_source.pop("run_kind", None)
    right_source.pop("run_kind", None)
    return (
        left.mechanism_id == right.mechanism_id
        and left.arm_id == right.arm_id
        and left.case_id == right.case_id
        and left.start_id == right.start_id
        and left.goal_id == right.goal_id
        and left.potential_id == right.potential_id
        and left.policy_id == right.policy_id
        and left.start_u == right.start_u
        and left.start_q == right.start_q
        and left.start_x == right.start_x
        and left.q_goal == right.q_goal
        and left.x_goal == right.x_goal
        and left.length_scale == right.length_scale
        and left.horizon == right.horizon
        and left.gain == right.gain
        and left.actuator_weight == right.actuator_weight
        and left.rate_limits == right.rate_limits
        and left.success_tolerance == right.success_tolerance
        and left.stationary_gradient_tolerance
        == right.stationary_gradient_tolerance
        and left.stall_window == right.stall_window
        and left.stall_relative_tolerance == right.stall_relative_tolerance
        and left.state_match_tolerance == right.state_match_tolerance
        and left_source == right_source
    )


@dataclass(frozen=True, slots=True)
class FlowRefinementAssessment:
    """Successive-halving convergence evidence for one declared trajectory."""

    run_ids: tuple[str, str, str]
    dt: tuple[float, float, float]
    terminal_codes: tuple[str, str, str]
    terminal_status_stable: bool
    event_sensitive: bool
    endpoint_q_coarse_half: float
    endpoint_q_half_quarter: float
    endpoint_x_normalized_coarse_half: float
    endpoint_x_normalized_half_quarter: float
    q_successive_error_ratio: float | None
    x_successive_error_ratio: float | None
    terminal_time_coarse_half: float
    terminal_time_half_quarter: float
    path_differences_coarse_half: tuple[float, float, float]
    path_differences_half_quarter: tuple[float, float, float]
    potential_increase_counts: tuple[int, int, int]
    max_realization_residuals: tuple[float, float, float]
    successive_q_discrepancy_decreased: bool
    successive_x_discrepancy_decreased: bool
    finest_q_within_tolerance: bool
    finest_x_within_tolerance: bool
    expected_first_order: bool
    first_order_pass: bool
    retained_convergence_pass: bool | None
    classification: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FLOW_REFINEMENT_SCHEMA,
            "run_ids": list(self.run_ids),
            "dt": list(self.dt),
            "terminal_codes": list(self.terminal_codes),
            "terminal_status_stable": self.terminal_status_stable,
            "event_sensitive": self.event_sensitive,
            "endpoint_q_coarse_half": self.endpoint_q_coarse_half,
            "endpoint_q_half_quarter": self.endpoint_q_half_quarter,
            "endpoint_x_normalized_coarse_half": (
                self.endpoint_x_normalized_coarse_half
            ),
            "endpoint_x_normalized_half_quarter": (
                self.endpoint_x_normalized_half_quarter
            ),
            "q_successive_error_ratio": self.q_successive_error_ratio,
            "x_successive_error_ratio": self.x_successive_error_ratio,
            "terminal_time_coarse_half": self.terminal_time_coarse_half,
            "terminal_time_half_quarter": self.terminal_time_half_quarter,
            "path_differences_coarse_half": list(
                self.path_differences_coarse_half
            ),
            "path_differences_half_quarter": list(
                self.path_differences_half_quarter
            ),
            "potential_increase_counts": list(self.potential_increase_counts),
            "max_realization_residuals": list(self.max_realization_residuals),
            "successive_q_discrepancy_decreased": (
                self.successive_q_discrepancy_decreased
            ),
            "successive_x_discrepancy_decreased": (
                self.successive_x_discrepancy_decreased
            ),
            "finest_q_within_tolerance": self.finest_q_within_tolerance,
            "finest_x_within_tolerance": self.finest_x_within_tolerance,
            "expected_first_order": self.expected_first_order,
            "first_order_pass": self.first_order_pass,
            "retained_convergence_pass": self.retained_convergence_pass,
            "classification": self.classification,
        }


def assess_flow_refinement(
    coarse: FlowResult,
    half: FlowResult,
    quarter: FlowResult,
    *,
    expected_first_order: bool = False,
    roundoff_floor: float = 1e-12,
    q_tolerance: float = 1e-3,
    x_normalized_tolerance: float = 1e-3,
) -> FlowRefinementAssessment:
    """Assess successive explicit-Euler halvings without forcing common labels."""
    if not math.isfinite(roundoff_floor) or roundoff_floor < 0.0:
        raise ValueError("roundoff_floor must be finite and nonnegative")
    if q_tolerance <= 0.0 or x_normalized_tolerance <= 0.0:
        raise ValueError("refinement tolerances must be positive")
    if not _same_contract(coarse.spec, half.spec) or not _same_contract(
        coarse.spec, quarter.spec
    ):
        raise ValueError("refinement results must share one scientific contract")
    if not (
        math.isclose(
            coarse.spec.dt / 2.0,
            half.spec.dt,
            rel_tol=0.0,
            abs_tol=1e-15,
        )
        and math.isclose(
            half.spec.dt / 2.0,
            quarter.spec.dt,
            rel_tol=0.0,
            abs_tol=1e-15,
        )
    ):
        raise ValueError("refinement timesteps must be successive halvings")

    c_q = np.asarray(coarse.final_q, dtype=np.float64)
    h_q = np.asarray(half.final_q, dtype=np.float64)
    q_q = np.asarray(quarter.final_q, dtype=np.float64)
    c_x = np.asarray(coarse.final_x, dtype=np.float64)
    h_x = np.asarray(half.final_x, dtype=np.float64)
    q_x = np.asarray(quarter.final_x, dtype=np.float64)
    q_ch = float(np.linalg.norm(c_q - h_q))
    q_hq = float(np.linalg.norm(h_q - q_q))
    x_ch = float(np.linalg.norm(c_x - h_x) / coarse.spec.length_scale)
    x_hq = float(np.linalg.norm(h_x - q_x) / coarse.spec.length_scale)
    q_ratio = _ratio(q_ch, q_hq, roundoff_floor)
    x_ratio = _ratio(x_ch, x_hq, roundoff_floor)
    stable = len({coarse.terminal_code, half.terminal_code, quarter.terminal_code}) == 1
    event_sensitive = not stable
    q_decreased = q_hq <= q_ch + roundoff_floor
    x_decreased = x_hq <= x_ch + roundoff_floor
    q_within = q_hq <= q_tolerance
    x_within = x_hq <= x_normalized_tolerance
    first_order_pass = (
        _first_order_metric_pass(q_ch, q_hq, q_ratio, roundoff_floor)
        and _first_order_metric_pass(x_ch, x_hq, x_ratio, roundoff_floor)
    )
    if event_sensitive:
        retained_pass: bool | None = None
        classification = "event_sensitive"
    else:
        retained_pass = q_decreased and x_decreased and q_within and x_within
        if expected_first_order:
            classification = (
                "first_order_control_pass"
                if first_order_pass
                else "first_order_control_failed"
            )
        elif retained_pass:
            classification = "converged"
        else:
            classification = "refinement_diverged"

    coarse_paths = np.asarray(
        (
            coarse.metrics.path_length_u,
            coarse.metrics.path_length_q,
            coarse.metrics.path_length_x,
        )
    )
    half_paths = np.asarray(
        (
            half.metrics.path_length_u,
            half.metrics.path_length_q,
            half.metrics.path_length_x,
        )
    )
    quarter_paths = np.asarray(
        (
            quarter.metrics.path_length_u,
            quarter.metrics.path_length_q,
            quarter.metrics.path_length_x,
        )
    )
    return FlowRefinementAssessment(
        run_ids=(coarse.spec.run_id, half.spec.run_id, quarter.spec.run_id),
        dt=(coarse.spec.dt, half.spec.dt, quarter.spec.dt),
        terminal_codes=(
            coarse.terminal_code,
            half.terminal_code,
            quarter.terminal_code,
        ),
        terminal_status_stable=stable,
        event_sensitive=event_sensitive,
        endpoint_q_coarse_half=q_ch,
        endpoint_q_half_quarter=q_hq,
        endpoint_x_normalized_coarse_half=x_ch,
        endpoint_x_normalized_half_quarter=x_hq,
        q_successive_error_ratio=q_ratio,
        x_successive_error_ratio=x_ratio,
        terminal_time_coarse_half=abs(coarse.final_t - half.final_t),
        terminal_time_half_quarter=abs(half.final_t - quarter.final_t),
        path_differences_coarse_half=(
            float(abs(coarse_paths[0] - half_paths[0])),
            float(abs(coarse_paths[1] - half_paths[1])),
            float(abs(coarse_paths[2] - half_paths[2])),
        ),
        path_differences_half_quarter=(
            float(abs(half_paths[0] - quarter_paths[0])),
            float(abs(half_paths[1] - quarter_paths[1])),
            float(abs(half_paths[2] - quarter_paths[2])),
        ),
        potential_increase_counts=(
            coarse.metrics.potential_increase_count,
            half.metrics.potential_increase_count,
            quarter.metrics.potential_increase_count,
        ),
        max_realization_residuals=(
            coarse.metrics.max_coordinate_realization_residual,
            half.metrics.max_coordinate_realization_residual,
            quarter.metrics.max_coordinate_realization_residual,
        ),
        successive_q_discrepancy_decreased=q_decreased,
        successive_x_discrepancy_decreased=x_decreased,
        finest_q_within_tolerance=q_within,
        finest_x_within_tolerance=x_within,
        expected_first_order=expected_first_order,
        first_order_pass=(not expected_first_order) or first_order_pass,
        retained_convergence_pass=retained_pass,
        classification=classification,
    )


def assess_coordinate_control_discrepancy(
    q_control: FlowResult,
    covariant_control: FlowResult,
) -> dict[str, Any]:
    """Compare the Q baseline with its regular covariant coordinate control."""
    if q_control.spec.policy_id != POLICY_Q_EUCLIDEAN:
        raise ValueError("q_control must use q_euclidean")
    if covariant_control.spec.policy_id != POLICY_U_COVARIANT_Q_CONTROL:
        raise ValueError("covariant_control must use u_covariant_q_control")
    q_spec = q_control.spec
    c_spec = covariant_control.spec
    if not (
        q_spec.mechanism_id == c_spec.mechanism_id
        and q_spec.arm_id == c_spec.arm_id
        and q_spec.case_id == c_spec.case_id
        and q_spec.start_id == c_spec.start_id
        and q_spec.goal_id == c_spec.goal_id
        and q_spec.potential_id == c_spec.potential_id
        and q_spec.start_u == c_spec.start_u
        and q_spec.start_q == c_spec.start_q
        and q_spec.start_x == c_spec.start_x
        and q_spec.q_goal == c_spec.q_goal
        and q_spec.x_goal == c_spec.x_goal
        and q_spec.length_scale == c_spec.length_scale
        and q_spec.dt == c_spec.dt
        and q_spec.horizon == c_spec.horizon
        and q_spec.gain == c_spec.gain
    ):
        raise ValueError("coordinate controls must share one physical task")
    return {
        "schema_version": FLOW_COORDINATE_CONTROL_SCHEMA,
        "run_ids": [q_spec.run_id, c_spec.run_id],
        "terminal_codes": [
            q_control.terminal_code,
            covariant_control.terminal_code,
        ],
        "terminal_status_match": (
            q_control.terminal_code == covariant_control.terminal_code
        ),
        "endpoint_q_discrepancy": float(
            np.linalg.norm(
                np.asarray(q_control.final_q) - np.asarray(covariant_control.final_q)
            )
        ),
        "endpoint_x_normalized_discrepancy": float(
            np.linalg.norm(
                np.asarray(q_control.final_x) - np.asarray(covariant_control.final_x)
            )
            / q_spec.length_scale
        ),
        "terminal_time_discrepancy": abs(q_control.final_t - covariant_control.final_t),
        "path_length_q_discrepancy": abs(
            q_control.metrics.path_length_q - covariant_control.metrics.path_length_q
        ),
        "path_length_x_discrepancy": abs(
            q_control.metrics.path_length_x - covariant_control.metrics.path_length_x
        ),
    }


__all__ = [
    "FLOW_COORDINATE_CONTROL_SCHEMA",
    "FLOW_REFINEMENT_SCHEMA",
    "FlowRefinementAssessment",
    "assess_coordinate_control_discrepancy",
    "assess_flow_refinement",
]
