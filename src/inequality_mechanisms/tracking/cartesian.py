"""Transparent V4-406 Cartesian tracking in actuator coordinates.

The integrator deliberately mirrors ADR-034: evaluate the current physical
``U -> Q -> X`` state and raw Jacobian at every step, form feedforward plus
Cartesian proportional feedback, apply one explicit differential-IK and rate
policy, and advance actuator coordinates with explicit Euler.  A rejected
step is retained as a terminal event; it is never clipped or projected back
into a certified domain.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.experiments.v4.velocity_tracking_contract import (
    DAMPING_SWEEP,
    FAILURE_CODES,
    FEEDBACK_GAIN,
    INITIAL_ACTUATOR_RATE,
    TASK_DURATION,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    tracking_reference_at,
)
from inequality_mechanisms.metrics.velocity import (
    DifferentialIKPolicy,
    RatePolicy,
    differential_ik_from_snapshot,
)
from inequality_mechanisms.transmission_geometry import geometry_snapshot
from inequality_mechanisms.transmission_geometry.errors import (
    DifferentialSingularityError,
)
from inequality_mechanisms.transmission_geometry.snapshot import (
    KinematicGeometrySnapshot,
)

TRACKING_RESULT_SCHEMA = "v4.4.velocity.tracking.result.v1"
TRACKING_STEP_SCHEMA = "v4.4.velocity.tracking.step.v1"
TRACKING_REFINEMENT_SCHEMA = "v4.4.velocity.tracking.refinement.v1"


class TrackingPlant(Protocol):
    """Minimal current-state evaluator used by the tracking integrator."""

    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        """Return a fresh certified snapshot or raise a typed failure."""


class TrackingBoundaryExit(ValueError):
    """A proposed Euler state lies outside the certified mounted branch."""

    failure_code = "domain_boundary_exit"

    def __init__(
        self,
        message: str,
        *,
        attempted_u: Sequence[float],
        attempted_q: Sequence[float] | None = None,
    ) -> None:
        super().__init__(message)
        self.attempted_u = tuple(float(v) for v in attempted_u)
        self.attempted_q = (
            None if attempted_q is None else tuple(float(v) for v in attempted_q)
        )


@dataclass(frozen=True, slots=True)
class OperatingBranchTrackingPlant:
    """Certified production plant backed by ``OperatingBranchRobotModel``."""

    robot: Any
    boundary_atol: float = 1e-12

    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        command_state = np.asarray(u, dtype=np.float64)
        if command_state.shape != (2,) or not np.all(np.isfinite(command_state)):
            raise ValueError("actuator state must be a finite planar vector")
        cert = self.robot.branch.certificate
        u_lo = np.asarray(cert.input_lower, dtype=np.float64)
        u_hi = np.asarray(cert.input_upper, dtype=np.float64)
        if np.any(command_state < u_lo - self.boundary_atol) or np.any(
            command_state > u_hi + self.boundary_atol
        ):
            raise TrackingBoundaryExit(
                "proposed actuator state left the certified input box",
                attempted_u=command_state.tolist(),
            )
        try:
            state = self.robot.state_from_input(command_state)
        except (ValueError, ArithmeticError) as exc:
            raise TrackingBoundaryExit(
                "proposed actuator state could not be realized on the branch",
                attempted_u=command_state.tolist(),
            ) from exc
        q = np.asarray(state.q, dtype=np.float64)
        q_lo = np.asarray(cert.output_lower, dtype=np.float64)
        q_hi = np.asarray(cert.output_upper, dtype=np.float64)
        if q.shape != (2,) or not np.all(np.isfinite(q)):
            raise ValueError("realized mounted Q state is nonfinite")
        if np.any(q < q_lo - self.boundary_atol) or np.any(
            q > q_hi + self.boundary_atol
        ):
            raise TrackingBoundaryExit(
                "proposed state left the certified mounted-Q box",
                attempted_u=command_state.tolist(),
                attempted_q=q.tolist(),
            )
        return geometry_snapshot(self.robot, state)


@dataclass(frozen=True, slots=True)
class TrackingPolicy:
    """One unique ADR-034 IK/rate-policy combination."""

    ik_policy: str
    rate_policy: str
    damping: float | None = None

    def __post_init__(self) -> None:
        selected = DifferentialIKPolicy(self.ik_policy)
        RatePolicy(self.rate_policy)
        if selected == DifferentialIKPolicy.DAMPED_LEAST_SQUARES:
            if (
                self.damping is None
                or not math.isfinite(float(self.damping))
                or float(self.damping) <= 0.0
            ):
                raise ValueError("DLS tracking requires positive finite damping")
        elif self.damping is not None:
            raise ValueError("damping is only valid for DLS tracking")

    @property
    def policy_id(self) -> str:
        suffix = "none" if self.damping is None else f"{float(self.damping):g}"
        return f"{self.ik_policy}__{self.rate_policy}__damping_{suffix}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "ik_policy": self.ik_policy,
            "rate_policy": self.rate_policy,
            "damping": self.damping,
        }


def documented_tracking_policies() -> tuple[TrackingPolicy, ...]:
    """Return the ten nonduplicated combinations in the frozen factorial."""
    policies: list[TrackingPolicy] = []
    for ik_policy in (
        DifferentialIKPolicy.EXACT.value,
        DifferentialIKPolicy.MINIMUM_NORM.value,
        DifferentialIKPolicy.DAMPED_LEAST_SQUARES.value,
    ):
        dampings: Sequence[float | None] = (
            DAMPING_SWEEP
            if ik_policy == DifferentialIKPolicy.DAMPED_LEAST_SQUARES.value
            else (None,)
        )
        for damping in dampings:
            for rate_policy in (
                RatePolicy.REPORT_ONLY.value,
                RatePolicy.UNIFORM_SCALE.value,
            ):
                policies.append(
                    TrackingPolicy(
                        ik_policy=ik_policy,
                        rate_policy=rate_policy,
                        damping=damping,
                    )
                )
    return tuple(policies)


@dataclass(frozen=True, slots=True)
class TrackingRunSpec:
    """Resolved task, retained start, and controller policy for one run."""

    run_id: str
    mechanism_id: str
    mode: str
    path_id: str
    start_identity: Mapping[str, Any]
    start_u: tuple[float, float]
    start_x: tuple[float, float] | None
    isotropic_speeds: Mapping[str, float]
    policy: TrackingPolicy
    dt: float
    duration: float = TASK_DURATION
    kp: float = FEEDBACK_GAIN

    def __post_init__(self) -> None:
        if not self.run_id:
            raise ValueError("run_id must be nonempty")
        if len(self.start_u) != 2 or not np.all(np.isfinite(self.start_u)):
            raise ValueError("start_u must be a finite planar vector")
        if not math.isfinite(float(self.dt)) or float(self.dt) <= 0.0:
            raise ValueError("dt must be positive and finite")
        if not math.isfinite(float(self.duration)) or float(self.duration) <= 0.0:
            raise ValueError("duration must be positive and finite")
        steps = float(self.duration) / float(self.dt)
        if abs(steps - round(steps)) > 1e-12:
            raise ValueError("duration must contain an integral number of timesteps")
        if not math.isfinite(float(self.kp)) or float(self.kp) < 0.0:
            raise ValueError("kp must be finite and nonnegative")


def _float_list(values: ArrayLike) -> list[float]:
    array = np.asarray(values, dtype=np.float64).reshape(-1)
    if not np.all(np.isfinite(array)):
        raise ValueError("tracking transport values must be finite")
    return [float(value) for value in array]


def _matrix_list(values: ArrayLike) -> list[list[float]]:
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 2 or not np.all(np.isfinite(array)):
        raise ValueError("tracking transport matrices must be finite")
    return [[float(value) for value in row] for row in array]


@dataclass(frozen=True, slots=True)
class TrackingStep:
    """One accepted current-state command evaluation before Euler advance."""

    index: int
    t: float
    u: tuple[float, float]
    q: tuple[float, float]
    x: tuple[float, float]
    x_ref: tuple[float, float]
    v_ff: tuple[float, float]
    tracking_error: tuple[float, float]
    requested_velocity: tuple[float, float]
    requested_rates: tuple[float, float]
    commanded_rates: tuple[float, float]
    requested_achieved_velocity: tuple[float, float]
    achieved_velocity: tuple[float, float]
    requested_residual: tuple[float, float]
    residual: tuple[float, float]
    requested_residual_norm: float
    residual_norm: float
    requested_peak_utilization: float
    commanded_peak_utilization: float
    requested_feasible: bool
    commanded_feasible: bool
    applied_scale: float
    command_delta_norm: float
    diagnostic_codes: tuple[str, ...]
    physical_status: str
    solver_status: str
    command_status: str
    j_g: tuple[tuple[float, float], tuple[float, float]]
    j_f: tuple[tuple[float, float], tuple[float, float]]
    j_xu: tuple[tuple[float, float], tuple[float, float]]
    rank_reports: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": TRACKING_STEP_SCHEMA,
            "index": self.index,
            "t": self.t,
            "u": list(self.u),
            "q": list(self.q),
            "x": list(self.x),
            "x_ref": list(self.x_ref),
            "v_ff": list(self.v_ff),
            "tracking_error": list(self.tracking_error),
            "requested_velocity": list(self.requested_velocity),
            "requested_rates": list(self.requested_rates),
            "commanded_rates": list(self.commanded_rates),
            "requested_achieved_velocity": list(self.requested_achieved_velocity),
            "achieved_velocity": list(self.achieved_velocity),
            "requested_residual": list(self.requested_residual),
            "residual": list(self.residual),
            "requested_residual_norm": self.requested_residual_norm,
            "residual_norm": self.residual_norm,
            "requested_peak_utilization": self.requested_peak_utilization,
            "commanded_peak_utilization": self.commanded_peak_utilization,
            "requested_feasible": self.requested_feasible,
            "commanded_feasible": self.commanded_feasible,
            "applied_scale": self.applied_scale,
            "command_delta_norm": self.command_delta_norm,
            "diagnostic_codes": list(self.diagnostic_codes),
            "physical_status": self.physical_status,
            "solver_status": self.solver_status,
            "command_status": self.command_status,
            "j_g": [list(row) for row in self.j_g],
            "j_f": [list(row) for row in self.j_f],
            "j_xu": [list(row) for row in self.j_xu],
            "rank_reports": dict(self.rank_reports),
        }


@dataclass(frozen=True, slots=True)
class TrackingResult:
    """Complete outcome and raw accepted trajectory for one attempt."""

    spec: TrackingRunSpec
    reference_provenance: Mapping[str, Any]
    failure_code: str
    failure_message: str | None
    terminal_event: Mapping[str, Any] | None
    steps: tuple[TrackingStep, ...]
    final_t: float
    final_u: tuple[float, float]
    final_q: tuple[float, float]
    final_x: tuple[float, float]
    final_x_ref: tuple[float, float] | None
    completed_steps: int
    attempted_steps: int
    rms_cartesian_error: float
    peak_cartesian_error: float
    peak_rate_utilization_requested: float
    peak_rate_utilization_commanded: float
    residual_norm_before_scale: float
    residual_norm_after_scale: float
    command_continuity_max_delta_u_dot: float
    initial_command_jump: float
    path_length_u: float
    path_length_q: float
    path_length_x: float
    diagnostic_counts: Mapping[str, int]

    def to_dict(self, *, include_steps: bool = True) -> dict[str, Any]:
        record: dict[str, Any] = {
            "schema_version": TRACKING_RESULT_SCHEMA,
            "run_id": self.spec.run_id,
            "mechanism_id": self.spec.mechanism_id,
            "scaling_mode": self.spec.mode,
            "path_id": self.spec.path_id,
            "scale_anchor_mechanism": self.reference_provenance[
                "scale_anchor_mechanism"
            ],
            "reference_isotropic_speed": self.reference_provenance[
                "reference_isotropic_speed"
            ],
            "reference_speed": self.reference_provenance["reference_speed"],
            "path_length": self.reference_provenance["path_length"],
            "circle_radius": self.reference_provenance["circle_radius"],
            "start_identity": dict(self.spec.start_identity),
            "start_u": list(self.spec.start_u),
            "start_x": None if self.spec.start_x is None else list(self.spec.start_x),
            "isotropic_speeds": {
                str(key): float(value)
                for key, value in self.spec.isotropic_speeds.items()
            },
            "policy": self.spec.policy.to_dict(),
            "dt": self.spec.dt,
            "duration": self.spec.duration,
            "kp": self.spec.kp,
            "initial_actuator_rate": list(INITIAL_ACTUATOR_RATE),
            "failure_code": self.failure_code,
            "failure_message": self.failure_message,
            "terminal_event": None
            if self.terminal_event is None
            else dict(self.terminal_event),
            "final_t": self.final_t,
            "final_u": list(self.final_u),
            "final_q": list(self.final_q),
            "final_x": list(self.final_x),
            "final_x_ref": None if self.final_x_ref is None else list(self.final_x_ref),
            "completed_steps": self.completed_steps,
            "attempted_steps": self.attempted_steps,
            "metrics": {
                "rms_cartesian_error": self.rms_cartesian_error,
                "peak_cartesian_error": self.peak_cartesian_error,
                "peak_rate_utilization_requested": self.peak_rate_utilization_requested,
                "peak_rate_utilization_commanded": self.peak_rate_utilization_commanded,
                "residual_norm_before_scale": self.residual_norm_before_scale,
                "residual_norm_after_scale": self.residual_norm_after_scale,
                "command_continuity_max_delta_u_dot": (
                    self.command_continuity_max_delta_u_dot
                ),
                "initial_command_jump": self.initial_command_jump,
                "path_length_u": self.path_length_u,
                "path_length_q": self.path_length_q,
                "path_length_x": self.path_length_x,
            },
            "diagnostic_counts": dict(self.diagnostic_counts),
        }
        if include_steps:
            record["steps"] = [step.to_dict() for step in self.steps]
        return record


def _rank_records(snapshot: KinematicGeometrySnapshot) -> dict[str, Any]:
    return {
        "u_to_q": snapshot.rank_u_to_q.to_dict(),
        "q_to_x": snapshot.rank_q_to_x.to_dict(),
        "u_to_x": snapshot.rank_u_to_x.to_dict(),
    }


def _failure_result(
    spec: TrackingRunSpec,
    *,
    reference_provenance: Mapping[str, Any],
    failure_code: str,
    message: str,
    snapshot: KinematicGeometrySnapshot,
    terminal_event: Mapping[str, Any] | None = None,
) -> TrackingResult:
    if failure_code not in FAILURE_CODES:
        raise ValueError(f"unknown tracking failure code {failure_code!r}")
    return TrackingResult(
        spec=spec,
        reference_provenance=reference_provenance,
        failure_code=failure_code,
        failure_message=message,
        terminal_event=terminal_event,
        steps=(),
        final_t=0.0,
        final_u=tuple(float(v) for v in snapshot.u),  # type: ignore[arg-type]
        final_q=tuple(float(v) for v in snapshot.q),  # type: ignore[arg-type]
        final_x=tuple(float(v) for v in snapshot.x),  # type: ignore[arg-type]
        final_x_ref=None,
        completed_steps=0,
        attempted_steps=0,
        rms_cartesian_error=0.0,
        peak_cartesian_error=0.0,
        peak_rate_utilization_requested=0.0,
        peak_rate_utilization_commanded=0.0,
        residual_norm_before_scale=0.0,
        residual_norm_after_scale=0.0,
        command_continuity_max_delta_u_dot=0.0,
        initial_command_jump=0.0,
        path_length_u=0.0,
        path_length_q=0.0,
        path_length_x=0.0,
        diagnostic_counts={},
    )


def run_cartesian_tracking(
    plant: TrackingPlant,
    spec: TrackingRunSpec,
    effective_contract: Mapping[str, Any],
) -> TrackingResult:
    """Execute one ADR-034 run with a fresh physical snapshot every step."""
    try:
        snapshot = plant.snapshot_at(spec.start_u)
    except TrackingBoundaryExit as exc:
        raise ValueError("retained start lies outside the certified domain") from exc
    except (ValueError, ArithmeticError) as exc:
        raise ValueError("retained start snapshot is invalid") from exc

    reference_zero = tracking_reference_at(
        effective_contract,
        mode=spec.mode,
        mechanism_id=spec.mechanism_id,
        path_id=spec.path_id,
        start_x=spec.start_x,
        isotropic_speeds=spec.isotropic_speeds,
        start_identity=spec.start_identity,
        t=0.0,
    )
    if reference_zero["failure_code"] != "ok":
        return _failure_result(
            spec,
            reference_provenance=reference_zero,
            failure_code=str(reference_zero["failure_code"]),
            message="tracking reference is unavailable at the retained start",
            snapshot=snapshot,
            terminal_event={"reference": reference_zero},
        )
    start_x = np.asarray(reference_zero["x_ref"], dtype=np.float64)
    if not np.allclose(
        np.asarray(snapshot.x, dtype=np.float64),
        start_x,
        atol=1e-9,
        rtol=0.0,
    ):
        return _failure_result(
            spec,
            reference_provenance=reference_zero,
            failure_code="snapshot_invalid",
            message="live start X does not match the retained physical reference",
            snapshot=snapshot,
            terminal_event={
                "retained_x": start_x.tolist(),
                "live_x": list(snapshot.x),
            },
        )

    u = np.asarray(snapshot.u, dtype=np.float64)
    previous_command = np.asarray(INITIAL_ACTUATOR_RATE, dtype=np.float64)
    steps: list[TrackingStep] = []
    errors: list[float] = []
    requested_peaks: list[float] = []
    commanded_peaks: list[float] = []
    requested_residuals: list[float] = []
    residuals: list[float] = []
    command_deltas: list[float] = []
    diagnostic_counts: dict[str, int] = {}
    path_u = 0.0
    path_q = 0.0
    path_x = 0.0
    n_steps = int(round(spec.duration / spec.dt))
    failure_code = "ok"
    failure_message: str | None = None
    terminal_event: dict[str, Any] | None = None
    attempted_steps = 0
    completed_advances = 0

    for index in range(n_steps):
        t = float(index * spec.dt)
        reference = tracking_reference_at(
            effective_contract,
            mode=spec.mode,
            mechanism_id=spec.mechanism_id,
            path_id=spec.path_id,
            start_x=spec.start_x,
            isotropic_speeds=spec.isotropic_speeds,
            start_identity=spec.start_identity,
            t=t,
        )
        if reference["failure_code"] != "ok":
            failure_code = str(reference["failure_code"])
            failure_message = "tracking reference became unavailable"
            terminal_event = {"time": t, "reference": reference}
            break
        x = np.asarray(snapshot.x, dtype=np.float64)
        x_ref = np.asarray(reference["x_ref"], dtype=np.float64)
        v_ff = np.asarray(reference["v_ff"], dtype=np.float64)
        error = x_ref - x
        requested_velocity = v_ff + float(spec.kp) * error
        attempted_steps += 1
        try:
            ik = differential_ik_from_snapshot(
                snapshot,
                requested_velocity,
                policy=spec.policy.ik_policy,
                rate_policy=spec.policy.rate_policy,
                damping=spec.policy.damping,
                actuator_weight=np.eye(2),
                rate_limits=(1.0, 1.0),
            )
        except DifferentialSingularityError as exc:
            failure_code = (
                "transmission_rank_deficient"
                if not snapshot.rank_u_to_q.full_rank
                else "exact_unavailable"
            )
            failure_message = str(exc)
            terminal_event = {
                "time": t,
                "operation": exc.operation,
                "rank": exc.rank,
                "required_rank": exc.required_rank,
            }
            break
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
            failure_code = "integration_nonfinite"
            failure_message = str(exc)
            terminal_event = {"time": t, "phase": "inverse_policy"}
            break

        command = np.asarray(ik.commanded_rates, dtype=np.float64)
        delta = float(np.linalg.norm(command - previous_command))
        diagnostics: list[str] = []
        if (
            spec.policy.rate_policy == RatePolicy.REPORT_ONLY.value
            and not ik.requested_feasible
        ):
            diagnostics.append("rate_infeasible_report_only")
            diagnostic_counts["rate_infeasible_report_only"] = (
                diagnostic_counts.get("rate_infeasible_report_only", 0) + 1
            )
        step = TrackingStep(
            index=index,
            t=t,
            u=tuple(float(v) for v in snapshot.u),  # type: ignore[arg-type]
            q=tuple(float(v) for v in snapshot.q),  # type: ignore[arg-type]
            x=tuple(float(v) for v in snapshot.x),  # type: ignore[arg-type]
            x_ref=tuple(float(v) for v in x_ref),  # type: ignore[arg-type]
            v_ff=tuple(float(v) for v in v_ff),  # type: ignore[arg-type]
            tracking_error=tuple(float(v) for v in error),  # type: ignore[arg-type]
            requested_velocity=tuple(  # type: ignore[arg-type]
                float(v) for v in requested_velocity
            ),
            requested_rates=tuple(float(v) for v in ik.requested_rates),  # type: ignore[arg-type]
            commanded_rates=tuple(float(v) for v in ik.commanded_rates),  # type: ignore[arg-type]
            requested_achieved_velocity=tuple(  # type: ignore[arg-type]
                float(v) for v in ik.requested_achieved_velocity
            ),
            achieved_velocity=tuple(float(v) for v in ik.achieved_velocity),  # type: ignore[arg-type]
            requested_residual=tuple(float(v) for v in ik.requested_residual),  # type: ignore[arg-type]
            residual=tuple(float(v) for v in ik.residual),  # type: ignore[arg-type]
            requested_residual_norm=float(ik.requested_residual_norm),
            residual_norm=float(ik.residual_norm),
            requested_peak_utilization=float(ik.requested_peak_utilization),
            commanded_peak_utilization=float(ik.commanded_peak_utilization),
            requested_feasible=bool(ik.requested_feasible),
            commanded_feasible=bool(ik.commanded_feasible),
            applied_scale=float(ik.applied_scale),
            command_delta_norm=delta,
            diagnostic_codes=tuple(diagnostics),
            physical_status=str(ik.physical_status),
            solver_status=ik.solver_status,
            command_status=ik.command_status,
            j_g=tuple(tuple(float(v) for v in row) for row in snapshot.j_u_to_q),  # type: ignore[arg-type]
            j_f=tuple(tuple(float(v) for v in row) for row in snapshot.j_q_to_x),  # type: ignore[arg-type]
            j_xu=tuple(tuple(float(v) for v in row) for row in snapshot.j_u_to_x),  # type: ignore[arg-type]
            rank_reports=_rank_records(snapshot),
        )
        steps.append(step)
        errors.append(float(np.linalg.norm(error)))
        requested_peaks.append(float(ik.requested_peak_utilization))
        commanded_peaks.append(float(ik.commanded_peak_utilization))
        requested_residuals.append(float(ik.requested_residual_norm))
        residuals.append(float(ik.residual_norm))
        command_deltas.append(delta)

        candidate_u = u + float(spec.dt) * command
        try:
            candidate = plant.snapshot_at(candidate_u)
        except TrackingBoundaryExit as exc:
            failure_code = "domain_boundary_exit"
            failure_message = str(exc)
            terminal_event = {
                "time_bracket": [t, float(t + spec.dt)],
                "accepted_u": _float_list(u),
                "attempted_u": list(exc.attempted_u),
                "attempted_q": None
                if exc.attempted_q is None
                else list(exc.attempted_q),
            }
            break
        except (ValueError, ArithmeticError) as exc:
            failure_code = "integration_nonfinite"
            failure_message = str(exc)
            terminal_event = {
                "time_bracket": [t, float(t + spec.dt)],
                "accepted_u": _float_list(u),
                "attempted_u": _float_list(candidate_u),
            }
            break
        path_u += float(
            np.linalg.norm(np.asarray(candidate.u) - np.asarray(snapshot.u))
        )
        path_q += float(
            np.linalg.norm(np.asarray(candidate.q) - np.asarray(snapshot.q))
        )
        path_x += float(
            np.linalg.norm(np.asarray(candidate.x) - np.asarray(snapshot.x))
        )
        u = candidate_u
        snapshot = candidate
        previous_command = command
        completed_advances += 1

    final_t = float(completed_advances * spec.dt)
    final_reference = tracking_reference_at(
        effective_contract,
        mode=spec.mode,
        mechanism_id=spec.mechanism_id,
        path_id=spec.path_id,
        start_x=spec.start_x,
        isotropic_speeds=spec.isotropic_speeds,
        start_identity=spec.start_identity,
        t=min(final_t, spec.duration),
    )
    final_x_ref = (
        None
        if final_reference["failure_code"] != "ok"
        else tuple(float(v) for v in final_reference["x_ref"])
    )
    terminal_already_sampled = bool(steps) and math.isclose(
        steps[-1].t, final_t, rel_tol=0.0, abs_tol=1e-15
    )
    if final_x_ref is not None and not terminal_already_sampled:
        final_error = float(
            np.linalg.norm(
                np.asarray(final_x_ref, dtype=np.float64)
                - np.asarray(snapshot.x, dtype=np.float64)
            )
        )
        errors.append(final_error)
    rms = float(math.sqrt(float(np.mean(np.square(errors))))) if errors else 0.0
    return TrackingResult(
        spec=spec,
        reference_provenance=reference_zero,
        failure_code=failure_code,
        failure_message=failure_message,
        terminal_event=terminal_event,
        steps=tuple(steps),
        final_t=final_t,
        final_u=tuple(float(v) for v in snapshot.u),  # type: ignore[arg-type]
        final_q=tuple(float(v) for v in snapshot.q),  # type: ignore[arg-type]
        final_x=tuple(float(v) for v in snapshot.x),  # type: ignore[arg-type]
        final_x_ref=final_x_ref,  # type: ignore[arg-type]
        completed_steps=completed_advances,
        attempted_steps=attempted_steps,
        rms_cartesian_error=rms,
        peak_cartesian_error=max(errors, default=0.0),
        peak_rate_utilization_requested=max(requested_peaks, default=0.0),
        peak_rate_utilization_commanded=max(commanded_peaks, default=0.0),
        residual_norm_before_scale=max(requested_residuals, default=0.0),
        residual_norm_after_scale=max(residuals, default=0.0),
        command_continuity_max_delta_u_dot=max(command_deltas, default=0.0),
        initial_command_jump=command_deltas[0] if command_deltas else 0.0,
        path_length_u=path_u,
        path_length_q=path_q,
        path_length_x=path_x,
        diagnostic_counts=diagnostic_counts,
    )


def assess_tracking_refinement(
    coarse: TrackingResult,
    half: TrackingResult,
    quarter: TrackingResult,
    *,
    expected_first_order: bool = False,
    roundoff_floor: float = 1e-12,
) -> dict[str, Any]:
    """Compare declared Euler refinements without forcing common success."""
    baseline = coarse
    for item in (half, quarter):
        if not (
            item.spec.mechanism_id == baseline.spec.mechanism_id
            and item.spec.mode == baseline.spec.mode
            and item.spec.path_id == baseline.spec.path_id
            and item.spec.policy.to_dict() == baseline.spec.policy.to_dict()
            and dict(item.spec.start_identity) == dict(baseline.spec.start_identity)
            and item.spec.start_u == baseline.spec.start_u
            and item.spec.start_x == baseline.spec.start_x
            and dict(item.spec.isotropic_speeds) == dict(baseline.spec.isotropic_speeds)
            and item.spec.duration == baseline.spec.duration
            and item.spec.kp == baseline.spec.kp
            and dict(item.reference_provenance) == dict(baseline.reference_provenance)
        ):
            raise ValueError(
                "refinement results must describe the same retained task and contract"
            )
    if not (
        math.isclose(coarse.spec.dt / 2.0, half.spec.dt, rel_tol=0.0, abs_tol=1e-15)
        and math.isclose(
            half.spec.dt / 2.0, quarter.spec.dt, rel_tol=0.0, abs_tol=1e-15
        )
    ):
        raise ValueError("refinement timesteps must be successive halvings")
    c = np.asarray(coarse.final_x, dtype=np.float64)
    h = np.asarray(half.final_x, dtype=np.float64)
    q = np.asarray(quarter.final_x, dtype=np.float64)
    coarse_half = float(np.linalg.norm(c - h))
    half_quarter = float(np.linalg.norm(h - q))
    ratio = (
        None if half_quarter <= roundoff_floor else float(coarse_half / half_quarter)
    )
    status_stable = (
        len({coarse.failure_code, half.failure_code, quarter.failure_code}) == 1
    )
    first_order_pass = (
        True
        if not expected_first_order
        else coarse_half <= roundoff_floor
        and half_quarter <= roundoff_floor
        or ratio is not None
        and 1.5 <= ratio <= 2.5
    )
    return {
        "schema_version": TRACKING_REFINEMENT_SCHEMA,
        "run_ids": [coarse.spec.run_id, half.spec.run_id, quarter.spec.run_id],
        "dt": [coarse.spec.dt, half.spec.dt, quarter.spec.dt],
        "failure_codes": [
            coarse.failure_code,
            half.failure_code,
            quarter.failure_code,
        ],
        "failure_status_stable": status_stable,
        "endpoint_x_coarse_half": coarse_half,
        "endpoint_x_half_quarter": half_quarter,
        "successive_error_ratio": ratio,
        "expected_first_order": expected_first_order,
        "first_order_pass": first_order_pass,
        "rms_error": [
            coarse.rms_cartesian_error,
            half.rms_cartesian_error,
            quarter.rms_cartesian_error,
        ],
        "terminal_time": [coarse.final_t, half.final_t, quarter.final_t],
    }


__all__ = [
    "OperatingBranchTrackingPlant",
    "TRACKING_REFINEMENT_SCHEMA",
    "TRACKING_RESULT_SCHEMA",
    "TRACKING_STEP_SCHEMA",
    "TrackingBoundaryExit",
    "TrackingPlant",
    "TrackingPolicy",
    "TrackingResult",
    "TrackingRunSpec",
    "TrackingStep",
    "assess_tracking_refinement",
    "documented_tracking_policies",
    "run_cartesian_tracking",
]
