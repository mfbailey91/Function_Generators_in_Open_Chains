"""Retained-source bank and pure experiment runner for Sprint V4.5.

This module binds the flow kernel to the immutable V4.2B mounted-coordinate
atlas.  It owns task identity, exact retained-row selection, live-arm replay,
and deterministic matrix order.  Artifact writing and command-line behavior
live outside this module.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.span_cases import (
    generate_span_cases,
    realize_mounted_span_case,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    ConsumedSourceRow,
    PairedPhysicalSample,
    assert_v4_2b_source_lock,
    evaluate_restored_row,
    iter_retained_atlas_rows,
    pair_physical_samples,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    ADAPTIVE_EVENT_SENSITIVE_CODES,
    ADAPTIVE_NUMERICAL_FAILURE_CODES,
    ADAPTIVE_RUN_KIND,
    expected_field_rows,
    expected_primary_trajectory_attempts,
    expected_retained_refinement_attempts,
    field_grid_indices,
    flow_case_ids,
    load_potential_flow_contract,
    load_potential_flow_experiment,
    policy_ids,
    potential_flow_contract_digest,
    potential_flow_experiment_digest,
    potential_ids,
    trajectory_start_indices,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
    arms_for_realized,
)
from inequality_mechanisms.flows.integration import (
    FlowBoundaryExit,
    FlowInverseUnavailable,
    run_potential_flow,
)
from inequality_mechanisms.flows.policies import evaluate_flow_policy
from inequality_mechanisms.flows.potentials import evaluate_potential
from inequality_mechanisms.flows.records import (
    POLICY_Q_EUCLIDEAN,
    POLICY_STATUS_SNAPSHOT_INVALID,
    POLICY_U_COVARIANT_Q_CONTROL,
    TERMINAL_CODES,
    TERMINAL_DOMAIN_BOUNDARY_EXIT,
    TERMINAL_INTEGRATION_NONFINITE,
    TERMINAL_INVERSE_UNAVAILABLE,
    TERMINAL_SNAPSHOT_INVALID,
    FlowPolicyEvaluation,
    FlowResult,
    FlowRunSpec,
    PolicyId,
    PotentialEvaluation,
    PotentialId,
)
from inequality_mechanisms.metrics.velocity import NEAR_SINGULAR_CONDITION
from inequality_mechanisms.transmission_geometry import RankReport, geometry_snapshot
from inequality_mechanisms.transmission_geometry.snapshot import (
    KinematicGeometrySnapshot,
)

POTENTIAL_FLOW_SELECTION_SCHEMA = "v4.5.potential_flow.selection.v1"
POTENTIAL_FLOW_SAMPLE_SCHEMA = "v4.5.potential_flow.sample.v1"
POTENTIAL_FLOW_FIELD_SPEC_SCHEMA = "v4.5.potential_flow.field_spec.v1"
POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA = "v4.5.potential_flow.run_envelope.v1"
POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA = "v4.5.potential_flow.adaptive_selection.v1"

ADAPTIVE_REASON_NUMERICAL_FAILURE = "primary_numerical_failure"
ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT = "primary_domain_boundary_exit"
ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH = "q_covariant_terminal_mismatch"
ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q = "q_covariant_endpoint_q_above_tolerance"
ADAPTIVE_REASON_COORDINATE_ENDPOINT_X = "q_covariant_endpoint_x_over_l_above_tolerance"
ADAPTIVE_REASON_ORDER = (
    ADAPTIVE_REASON_NUMERICAL_FAILURE,
    ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT,
    ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH,
    ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q,
    ADAPTIVE_REASON_COORDINATE_ENDPOINT_X,
)


class PotentialFlowExperimentError(ValueError):
    """A retained source, task identity, or execution contract is invalid."""


@dataclass(frozen=True, slots=True)
class AdaptiveFlowSelection:
    """One outcome-selected primary and its auditable adaptive triggers."""

    predecessor_run_id: str
    case_id: str
    start_id: str
    goal_id: str
    mechanism_id: str
    potential_id: str
    policy_id: str
    primary_dt: float
    terminal_code: str
    reason_codes: tuple[str, ...]
    coordinate_pair_run_ids: tuple[str, ...]
    trigger_diagnostics: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA,
            "predecessor_run_id": self.predecessor_run_id,
            "case_id": self.case_id,
            "start_id": self.start_id,
            "goal_id": self.goal_id,
            "mechanism_id": self.mechanism_id,
            "potential_id": self.potential_id,
            "policy_id": self.policy_id,
            "primary_dt": self.primary_dt,
            "terminal_code": self.terminal_code,
            "reason_codes": list(self.reason_codes),
            "coordinate_pair_run_ids": list(self.coordinate_pair_run_ids),
            "trigger_diagnostics": dict(self.trigger_diagnostics),
        }


@dataclass(frozen=True, slots=True)
class AdaptiveFlowRefinementPlan:
    """One frozen selection paired with deterministic successor run specs."""

    selection: AdaptiveFlowSelection
    successor_specs: tuple[FlowRunSpec, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.selection.to_dict(),
            "successor_run_ids": [spec.run_id for spec in self.successor_specs],
            "successor_dt": [spec.dt for spec in self.successor_specs],
            "successor_run_kind": "adaptive_refinement",
        }


@dataclass(frozen=True, slots=True)
class _AdaptiveRules:
    base_dt: float
    successor_dt: tuple[float, ...]
    numerical_failure_codes: tuple[str, ...]
    event_sensitive_codes: tuple[str, ...]
    endpoint_q_max: float
    endpoint_x_over_l_max: float
    run_kind: str


@dataclass(frozen=True, slots=True)
class _AdaptivePrimarySummary:
    run_id: str
    case_id: str
    start_id: str
    goal_id: str
    mechanism_id: str
    potential_id: str
    policy_id: str
    dt: float
    terminal_code: str
    final_q: tuple[float, ...]
    final_x: tuple[float, ...]
    length_scale: float
    physical_contract_sha256: str
    start_grid_index: tuple[int, int]


@dataclass(frozen=True, slots=True)
class RetainedFlowArm:
    """One arm of an exact retained physical sample."""

    mechanism_id: str
    source: ConsumedSourceRow

    @property
    def snapshot_or_none(self) -> KinematicGeometrySnapshot | None:
        return self.source.row.snapshot

    @property
    def snapshot(self) -> KinematicGeometrySnapshot:
        snapshot = self.snapshot_or_none
        if snapshot is None or self.source.source_failure_code is not None:
            raise PotentialFlowExperimentError(
                f"retained flow arm {self.mechanism_id!r} has no valid snapshot"
            )
        return snapshot

    def to_dict(self) -> dict[str, Any]:
        snapshot = self.snapshot_or_none
        return {
            "mechanism_id": self.mechanism_id,
            "source_relpath": self.source.identity.source_relpath,
            "source_revision": self.source.identity.source_revision,
            "source_config_digest": self.source.identity.config_digest,
            "source_failure_code": self.source.source_failure_code,
            "source_failure_message": self.source.source_failure_message,
            "u": None if snapshot is None else list(snapshot.u),
            "q": None if snapshot is None else list(snapshot.q),
            "x": None if snapshot is None else list(snapshot.x),
            "rank_reports": (
                None
                if snapshot is None
                else {
                    "u_to_q": snapshot.rank_u_to_q.to_dict(),
                    "q_to_x": snapshot.rank_q_to_x.to_dict(),
                    "u_to_x": snapshot.rank_u_to_x.to_dict(),
                }
            ),
        }


@dataclass(frozen=True, slots=True)
class RetainedFlowSample:
    """Three arms joined at one exact mounted-Q atlas identity."""

    case_id: str
    q_sample_id: str
    grid_index: tuple[int, int]
    arms: Mapping[str, RetainedFlowArm]

    @property
    def identity(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "q_sample_id": self.q_sample_id,
            "grid_index": list(self.grid_index),
        }

    def _shared(self, field: str) -> tuple[float, float]:
        values = [
            np.asarray(getattr(arm.snapshot, field), dtype=np.float64)
            for arm in self.arms.values()
            if arm.snapshot_or_none is not None
            and arm.source.source_failure_code is None
        ]
        if not values:
            raise PotentialFlowExperimentError(
                f"retained flow sample {self.case_id}/{self.q_sample_id} "
                "has no valid physical witness"
            )
        reference = values[0]
        if reference.shape != (2,) or not np.all(np.isfinite(reference)):
            raise PotentialFlowExperimentError("retained flow witness is not finite 2D")
        if any(
            value.shape != (2,)
            or not np.allclose(reference, value, atol=1e-9, rtol=0.0)
            for value in values[1:]
        ):
            raise PotentialFlowExperimentError(
                f"retained flow sample {self.case_id}/{self.q_sample_id} "
                f"does not share mounted {field.upper()}"
            )
        return (float(reference[0]), float(reference[1]))

    @property
    def shared_q(self) -> tuple[float, float]:
        return self._shared("q")

    @property
    def shared_x(self) -> tuple[float, float]:
        return self._shared("x")

    @property
    def length_scale(self) -> float:
        values: list[float] = []
        for arm in self.arms.values():
            snapshot = arm.snapshot_or_none
            if snapshot is None:
                continue
            params = snapshot.provenance.get("kinematic_model_params")
            if not isinstance(params, Mapping):
                raise PotentialFlowExperimentError(
                    "retained flow snapshot lacks kinematic length provenance"
                )
            try:
                length = float(params["L1"]) + float(params["L2"])
            except (KeyError, TypeError, ValueError) as exc:
                raise PotentialFlowExperimentError(
                    "retained flow snapshot has invalid kinematic lengths"
                ) from exc
            if not np.isfinite(length) or length <= 0.0:
                raise PotentialFlowExperimentError(
                    "retained flow length scale must be finite and positive"
                )
            values.append(length)
        if not values or not np.allclose(values, values[0], rtol=0.0, atol=1e-12):
            raise PotentialFlowExperimentError(
                "retained flow arms disagree on robot length scale"
            )
        return values[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": POTENTIAL_FLOW_SAMPLE_SCHEMA,
            **self.identity,
            "shared_q": list(self.shared_q),
            "shared_x": list(self.shared_x),
            "length_scale": self.length_scale,
            "arms": {
                mechanism_id: self.arms[mechanism_id].to_dict()
                for mechanism_id in FROZEN_MECHANISM_IDS
            },
        }


@dataclass(frozen=True, slots=True)
class PotentialFlowCaseBank:
    """Outcome-independent field, trajectory-start, and target bank for a case."""

    case_id: str
    field_samples: tuple[RetainedFlowSample, ...]
    trajectory_starts: tuple[RetainedFlowSample, ...]
    target: RetainedFlowSample

    def __post_init__(self) -> None:
        field = {sample.grid_index: sample for sample in self.field_samples}
        starts = {sample.grid_index: sample for sample in self.trajectory_starts}
        if len(field) != len(self.field_samples):
            raise PotentialFlowExperimentError("duplicate retained flow field grid")
        if len(starts) != len(self.trajectory_starts):
            raise PotentialFlowExperimentError("duplicate retained flow start grid")
        if not set(starts).issubset(field):
            raise PotentialFlowExperimentError(
                "trajectory starts must be exact members of the field bank"
            )
        if self.target.grid_index not in field:
            raise PotentialFlowExperimentError(
                "flow target must be an exact member of the field bank"
            )
        if any(sample.case_id != self.case_id for sample in self.field_samples):
            raise PotentialFlowExperimentError("flow case bank mixes case identities")

    def field_by_grid(self) -> dict[tuple[int, int], RetainedFlowSample]:
        return {sample.grid_index: sample for sample in self.field_samples}


@dataclass(frozen=True, slots=True)
class PotentialFlowFieldSpec:
    """Scientific identity and common physical goal for one field row."""

    field_id: str
    case_id: str
    mechanism_id: str
    arm_id: str
    sample_id: str
    goal_id: str
    grid_index: tuple[int, int]
    target_grid_index: tuple[int, int]
    potential_id: str
    policy_id: str
    u: tuple[float, ...]
    q: tuple[float, ...]
    x: tuple[float, ...]
    q_goal: tuple[float, ...]
    x_goal: tuple[float, ...]
    length_scale: float
    gain: float
    actuator_weight: tuple[tuple[float, ...], ...]
    rate_limits: tuple[float, ...]
    success_tolerance: float
    config_digest: str
    source_identity: Mapping[str, Any]

    def __post_init__(self) -> None:
        for name in (
            "field_id",
            "case_id",
            "mechanism_id",
            "arm_id",
            "sample_id",
            "goal_id",
            "potential_id",
            "policy_id",
            "config_digest",
        ):
            if not str(getattr(self, name)):
                raise PotentialFlowExperimentError(f"{name} must be nonempty")
        for name in ("u", "q", "x", "q_goal", "x_goal", "rate_limits"):
            values = np.asarray(getattr(self, name), dtype=np.float64)
            if values.ndim != 1 or values.size == 0 or not np.all(np.isfinite(values)):
                raise PotentialFlowExperimentError(f"{name} must be a finite vector")
            object.__setattr__(self, name, tuple(float(value) for value in values))
        weight = np.asarray(self.actuator_weight, dtype=np.float64)
        if weight.shape != (len(self.u), len(self.u)) or not np.all(
            np.isfinite(weight)
        ):
            raise PotentialFlowExperimentError(
                "actuator_weight must be finite and square on U"
            )
        object.__setattr__(
            self,
            "actuator_weight",
            tuple(tuple(float(value) for value in row) for row in weight),
        )
        if len(self.rate_limits) != len(self.u) or any(
            value <= 0.0 for value in self.rate_limits
        ):
            raise PotentialFlowExperimentError(
                "rate_limits must be positive and match U"
            )
        for name in ("length_scale", "gain", "success_tolerance"):
            value = float(getattr(self, name))
            if not math.isfinite(value) or value <= 0.0:
                raise PotentialFlowExperimentError(f"{name} must be positive")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "source_identity", dict(self.source_identity))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": POTENTIAL_FLOW_FIELD_SPEC_SCHEMA,
            "field_id": self.field_id,
            "case_id": self.case_id,
            "mechanism_id": self.mechanism_id,
            "arm_id": self.arm_id,
            "sample_id": self.sample_id,
            "goal_id": self.goal_id,
            "grid_index": list(self.grid_index),
            "target_grid_index": list(self.target_grid_index),
            "potential_id": self.potential_id,
            "policy_id": self.policy_id,
            "u": list(self.u),
            "q": list(self.q),
            "x": list(self.x),
            "q_goal": list(self.q_goal),
            "x_goal": list(self.x_goal),
            "length_scale": self.length_scale,
            "gain": self.gain,
            "actuator_weight": [list(row) for row in self.actuator_weight],
            "rate_limits": list(self.rate_limits),
            "success_tolerance": self.success_tolerance,
            "config_digest": self.config_digest,
            "source_identity": dict(self.source_identity),
        }


@dataclass(frozen=True, slots=True)
class PotentialFlowFieldResult:
    """One retained field evaluation, including typed unavailable rows."""

    spec: PotentialFlowFieldSpec
    status: str
    potential: PotentialEvaluation | None
    policy: FlowPolicyEvaluation | None
    snapshot: KinematicGeometrySnapshot | None
    failure_code: str | None = None
    failure_message: str | None = None

    def __post_init__(self) -> None:
        if self.snapshot is None:
            if self.status != POLICY_STATUS_SNAPSHOT_INVALID:
                raise PotentialFlowExperimentError(
                    "missing field snapshot must have snapshot_invalid status"
                )
            if self.potential is not None or self.policy is not None:
                raise PotentialFlowExperimentError(
                    "invalid field snapshot cannot retain evaluated values"
                )
        else:
            if self.potential is None or self.policy is None:
                raise PotentialFlowExperimentError(
                    "available field snapshot requires potential and policy records"
                )
            if self.status != self.policy.status:
                raise PotentialFlowExperimentError(
                    "field status must equal the evaluated policy status"
                )

    def to_dict(self) -> dict[str, Any]:
        snapshot = self.snapshot
        return {
            "schema_version": POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA,
            "record_kind": "field",
            "field_id": self.spec.field_id,
            "case_id": self.spec.case_id,
            "mechanism_id": self.spec.mechanism_id,
            "sample_id": self.spec.sample_id,
            "potential_id": self.spec.potential_id,
            "policy_id": self.spec.policy_id,
            "spec": self.spec.to_dict(),
            "status": self.status,
            "failure_code": self.failure_code,
            "failure_message": self.failure_message,
            "potential": None if self.potential is None else self.potential.to_dict(),
            "policy": None if self.policy is None else self.policy.to_dict(),
            "geometry": (
                None
                if snapshot is None
                else {
                    "j_u_to_q": [list(row) for row in snapshot.j_u_to_q],
                    "j_q_to_x": [list(row) for row in snapshot.j_q_to_x],
                    "j_u_to_x": [list(row) for row in snapshot.j_u_to_x],
                    "rank_reports": {
                        "u_to_q": snapshot.rank_u_to_q.to_dict(),
                        "q_to_x": snapshot.rank_q_to_x.to_dict(),
                        "u_to_x": snapshot.rank_u_to_x.to_dict(),
                    },
                    "provenance": dict(snapshot.provenance),
                }
            ),
        }


@dataclass(frozen=True, slots=True)
class OperatingBranchFlowPlant:
    """Fresh certified U/Q snapshot adapter for the V4.5 integrator."""

    robot: Any
    boundary_atol: float = 1e-12

    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        command = np.asarray(u, dtype=np.float64)
        if command.shape != (2,) or not np.all(np.isfinite(command)):
            raise ValueError("flow actuator state must be a finite planar vector")
        certificate = self.robot.branch.certificate
        lower = np.asarray(certificate.input_lower, dtype=np.float64)
        upper = np.asarray(certificate.input_upper, dtype=np.float64)
        if np.any(command < lower - self.boundary_atol) or np.any(
            command > upper + self.boundary_atol
        ):
            raise FlowBoundaryExit(
                "proposed actuator state left the certified input box",
                attempted_u=command,
            )
        try:
            state = self.robot.state_from_input(command)
        except (ValueError, ArithmeticError) as exc:
            raise FlowBoundaryExit(
                "proposed actuator state could not be realized on the branch",
                attempted_u=command,
            ) from exc
        q = np.asarray(state.q, dtype=np.float64)
        self._require_mounted_q(q, attempted_u=command)
        return geometry_snapshot(self.robot, state)

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        mounted_q = np.asarray(q, dtype=np.float64)
        if mounted_q.shape != (2,) or not np.all(np.isfinite(mounted_q)):
            raise ValueError("flow mounted-Q state must be a finite planar vector")
        self._require_mounted_q(mounted_q)
        candidates = tuple(self.robot.states_from_output(mounted_q))
        if len(candidates) != 1:
            raise FlowInverseUnavailable(
                "mounted-Q state has no unique certified U realization",
                attempted_q=mounted_q,
            )
        candidate = candidates[0]
        if not math.isfinite(float(candidate.residual)):
            raise FlowInverseUnavailable(
                "mounted-Q inverse realization has a nonfinite residual",
                attempted_q=mounted_q,
            )
        return geometry_snapshot(self.robot, candidate.state)

    def _require_mounted_q(
        self,
        q: np.ndarray,
        *,
        attempted_u: np.ndarray | None = None,
    ) -> None:
        certificate = self.robot.branch.certificate
        lower = np.asarray(certificate.output_lower, dtype=np.float64)
        upper = np.asarray(certificate.output_upper, dtype=np.float64)
        if q.shape != (2,) or not np.all(np.isfinite(q)):
            raise ValueError("realized mounted-Q state is nonfinite")
        if np.any(q < lower - self.boundary_atol) or np.any(
            q > upper + self.boundary_atol
        ):
            raise FlowBoundaryExit(
                "proposed state left the certified mounted-Q box",
                attempted_u=attempted_u,
                attempted_q=q,
            )


def _selected_consumed(
    case_ids: Sequence[str],
    grid_indices: Sequence[tuple[int, int]],
) -> list[ConsumedSourceRow]:
    wanted = set(grid_indices)
    selected: list[ConsumedSourceRow] = []
    for case_id in case_ids:
        for identity, row in iter_retained_atlas_rows(case_id):
            if identity.grid_index in wanted:
                selected.append(
                    evaluate_restored_row(identity, row, evaluate_wrench=False)
                )
    return selected


def _sample_from_pair(pair: PairedPhysicalSample) -> RetainedFlowSample:
    arms = {
        mechanism_id: RetainedFlowArm(
            mechanism_id=mechanism_id,
            source=pair.arms[mechanism_id],
        )
        for mechanism_id in FROZEN_MECHANISM_IDS
    }
    sample = RetainedFlowSample(
        case_id=pair.case_id,
        q_sample_id=pair.q_sample_id,
        grid_index=pair.grid_index,
        arms=arms,
    )
    # Force the shared physical invariants before a task can enter the bank.
    sample.shared_q
    sample.shared_x
    sample.length_scale
    return sample


def load_potential_flow_case_banks(
    case_ids: Sequence[str],
    *,
    field_grid_indices: Sequence[tuple[int, int]],
    trajectory_start_indices: Sequence[tuple[int, int]],
    target_grid_index: tuple[int, int],
    verify_source: bool = True,
) -> tuple[PotentialFlowCaseBank, ...]:
    """Resolve exact retained V4.2B samples without nearest-cell matching."""
    used_cases = tuple(str(value) for value in case_ids)
    fields = tuple((int(i), int(j)) for i, j in field_grid_indices)
    starts = tuple((int(i), int(j)) for i, j in trajectory_start_indices)
    target = (int(target_grid_index[0]), int(target_grid_index[1]))
    if not used_cases or len(set(used_cases)) != len(used_cases):
        raise PotentialFlowExperimentError(
            "flow case selection must be unique/nonempty"
        )
    if not fields or len(set(fields)) != len(fields):
        raise PotentialFlowExperimentError("flow field grid must be unique/nonempty")
    if not starts or len(set(starts)) != len(starts):
        raise PotentialFlowExperimentError("flow start grid must be unique/nonempty")
    if not set(starts).issubset(fields) or target not in set(fields):
        raise PotentialFlowExperimentError(
            "flow starts and target must be members of the retained field grid"
        )
    if verify_source:
        assert_v4_2b_source_lock()
    consumed = _selected_consumed(used_cases, fields)
    pairs = pair_physical_samples(consumed)
    if len(pairs) != len(used_cases) * len(fields):
        raise PotentialFlowExperimentError(
            "retained flow selection is incomplete: "
            f"expected {len(used_cases) * len(fields)}, got {len(pairs)}"
        )
    case_order = {case_id: index for index, case_id in enumerate(used_cases)}
    grid_order = {grid: index for index, grid in enumerate(fields)}
    pairs.sort(key=lambda pair: (case_order[pair.case_id], grid_order[pair.grid_index]))
    by_case: dict[str, dict[tuple[int, int], RetainedFlowSample]] = {
        case_id: {} for case_id in used_cases
    }
    for pair in pairs:
        if pair.case_id not in by_case or pair.grid_index not in grid_order:
            raise PotentialFlowExperimentError("retained flow source identity changed")
        by_case[pair.case_id][pair.grid_index] = _sample_from_pair(pair)
    banks: list[PotentialFlowCaseBank] = []
    for case_id in used_cases:
        samples = by_case[case_id]
        if set(samples) != set(fields):
            raise PotentialFlowExperimentError(
                f"retained flow case {case_id} has incomplete field coverage"
            )
        banks.append(
            PotentialFlowCaseBank(
                case_id=case_id,
                field_samples=tuple(samples[grid] for grid in fields),
                trajectory_starts=tuple(samples[grid] for grid in starts),
                target=samples[target],
            )
        )
    return tuple(banks)


def load_configured_potential_flow_case_banks(
    scope: str,
    *,
    config: Mapping[str, Any] | None = None,
    verify_source: bool = True,
) -> tuple[PotentialFlowCaseBank, ...]:
    """Load one exact prospective scope through its validated selectors."""
    resolved = load_potential_flow_experiment() if config is None else config
    common = resolved.get("common")
    if not isinstance(common, Mapping):
        raise PotentialFlowExperimentError("potential-flow common bank is missing")
    raw_target = common.get("target_grid_index")
    if (
        not isinstance(raw_target, Sequence)
        or isinstance(raw_target, (str, bytes))
        or len(raw_target) != 2
    ):
        raise PotentialFlowExperimentError("potential-flow target grid is invalid")
    target = (int(raw_target[0]), int(raw_target[1]))
    return load_potential_flow_case_banks(
        flow_case_ids(resolved, scope),
        field_grid_indices=field_grid_indices(resolved),
        trajectory_start_indices=trajectory_start_indices(resolved),
        target_grid_index=target,
        verify_source=verify_source,
    )


def _source_identity(
    *,
    arm: RetainedFlowArm,
    sample: RetainedFlowSample,
    target_arm: RetainedFlowArm,
    target: RetainedFlowSample,
    config_digest: str,
    contract_digest: str,
) -> dict[str, Any]:
    return {
        "source_revision": arm.source.identity.source_revision,
        "source_config_digest": arm.source.identity.config_digest,
        "source_relpath": arm.source.identity.source_relpath,
        "sample_grid_index": list(sample.grid_index),
        "target_grid_index": list(target.grid_index),
        "target_source_relpath": target_arm.source.identity.source_relpath,
        "experiment_config_digest": config_digest,
        "contract_digest": contract_digest,
    }


def _success_tolerance(contract: Mapping[str, Any], potential_id: str) -> float:
    potentials = contract.get("potentials")
    if not isinstance(potentials, Mapping):
        raise PotentialFlowExperimentError("potential definitions are missing")
    definitions = potentials.get("definitions")
    if not isinstance(definitions, Mapping):
        raise PotentialFlowExperimentError("potential definitions are missing")
    definition = definitions.get(potential_id)
    if not isinstance(definition, Mapping):
        raise PotentialFlowExperimentError(
            f"potential definition {potential_id!r} is missing"
        )
    tolerance = float(definition.get("success_tolerance", float("nan")))
    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise PotentialFlowExperimentError(
            f"potential {potential_id!r} success tolerance is invalid"
        )
    return tolerance


def _common_numerics(
    contract: Mapping[str, Any],
) -> tuple[
    float,
    tuple[tuple[float, ...], ...],
    tuple[float, ...],
    float,
    float,
    float,
    float,
]:
    common = contract.get("common")
    rate = contract.get("rate_reporting")
    timing = contract.get("timing")
    terminal = contract.get("terminal_rules")
    if not all(isinstance(item, Mapping) for item in (common, rate, timing, terminal)):
        raise PotentialFlowExperimentError(
            "potential-flow numerical contract is incomplete"
        )
    assert isinstance(common, Mapping)
    assert isinstance(rate, Mapping)
    assert isinstance(timing, Mapping)
    assert isinstance(terminal, Mapping)
    stall = terminal.get("stall")
    if not isinstance(stall, Mapping):
        raise PotentialFlowExperimentError("potential-flow stall contract is missing")
    try:
        weight = tuple(
            tuple(float(value) for value in row)
            for row in cast(Sequence[Sequence[Any]], common["actuator_weight"])
        )
        limits = tuple(
            float(value) for value in cast(Sequence[Any], rate["comparison_box"])
        )
        return (
            float(common["gain_k"]),
            weight,
            limits,
            float(timing["horizon"]),
            float(terminal["stationary_non_goal_gradient_norm_max"]),
            float(stall["window_duration"]),
            float(stall["relative_tolerance"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PotentialFlowExperimentError(
            "potential-flow numerical contract contains invalid values"
        ) from exc


def iter_potential_flow_field_specs(
    banks: Sequence[PotentialFlowCaseBank],
    *,
    scope: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> Iterator[tuple[RetainedFlowArm, PotentialFlowFieldSpec]]:
    """Yield every required retained field row in deterministic matrix order."""
    declared_cases = flow_case_ids(config, scope)
    if tuple(bank.case_id for bank in banks) != declared_cases:
        raise PotentialFlowExperimentError(
            "field runner requires the complete declared case order"
        )
    mechanisms = tuple(str(value) for value in config["common"]["mechanisms"])
    if mechanisms != FROZEN_MECHANISM_IDS:
        raise PotentialFlowExperimentError("potential-flow mechanism order changed")
    potentials = potential_ids(config)
    policies = policy_ids(config)
    config_digest = potential_flow_experiment_digest(config)
    contract_digest = potential_flow_contract_digest(contract)
    gain, weight, limits, _horizon, _stationary, _window, _stall = _common_numerics(
        contract
    )
    emitted = 0
    for bank in banks:
        for sample in bank.field_samples:
            for potential_id in potentials:
                tolerance = _success_tolerance(contract, potential_id)
                for mechanism_id in mechanisms:
                    arm = sample.arms[mechanism_id]
                    target_arm = bank.target.arms[mechanism_id]
                    snapshot = arm.snapshot
                    for policy_id in policies:
                        field_id = stable_flow_id(
                            "field",
                            config_digest,
                            contract_digest,
                            bank.case_id,
                            sample.q_sample_id,
                            bank.target.q_sample_id,
                            mechanism_id,
                            potential_id,
                            policy_id,
                        )
                        emitted += 1
                        yield (
                            arm,
                            PotentialFlowFieldSpec(
                                field_id=field_id,
                                case_id=bank.case_id,
                                mechanism_id=mechanism_id,
                                arm_id=mechanism_id,
                                sample_id=sample.q_sample_id,
                                goal_id=bank.target.q_sample_id,
                                grid_index=sample.grid_index,
                                target_grid_index=bank.target.grid_index,
                                potential_id=potential_id,
                                policy_id=policy_id,
                                u=tuple(float(value) for value in snapshot.u),
                                q=tuple(float(value) for value in snapshot.q),
                                x=tuple(float(value) for value in snapshot.x),
                                q_goal=bank.target.shared_q,
                                x_goal=bank.target.shared_x,
                                length_scale=sample.length_scale,
                                gain=gain,
                                actuator_weight=weight,
                                rate_limits=limits,
                                success_tolerance=tolerance,
                                config_digest=config_digest,
                                source_identity=_source_identity(
                                    arm=arm,
                                    sample=sample,
                                    target_arm=target_arm,
                                    target=bank.target,
                                    config_digest=config_digest,
                                    contract_digest=contract_digest,
                                ),
                            ),
                        )
    expected = expected_field_rows(config, scope)
    if emitted != expected:
        raise PotentialFlowExperimentError(
            f"field matrix count changed: expected {expected}, got {emitted}"
        )


def evaluate_potential_flow_field(
    arm: RetainedFlowArm,
    spec: PotentialFlowFieldSpec,
) -> PotentialFlowFieldResult:
    """Evaluate one field row from its exact retained snapshot."""
    snapshot = arm.snapshot_or_none
    if snapshot is None or arm.source.source_failure_code is not None:
        return PotentialFlowFieldResult(
            spec=spec,
            status=POLICY_STATUS_SNAPSHOT_INVALID,
            potential=None,
            policy=None,
            snapshot=None,
            failure_code=(
                arm.source.source_failure_code or POLICY_STATUS_SNAPSHOT_INVALID
            ),
            failure_message=arm.source.source_failure_message,
        )
    potential = evaluate_potential(
        snapshot,
        spec.potential_id,
        spec.q_goal,
        spec.x_goal,
        spec.length_scale,
        success_tolerance=spec.success_tolerance,
    )
    policy = evaluate_flow_policy(
        snapshot,
        potential,
        spec.policy_id,
        gain=spec.gain,
        actuator_weight=spec.actuator_weight,
        rate_limits=spec.rate_limits,
    )
    return PotentialFlowFieldResult(
        spec=spec,
        status=policy.status,
        potential=potential,
        policy=policy,
        snapshot=snapshot,
    )


def resolve_potential_flow_arms(
    case_ids: Sequence[str],
) -> dict[str, Mapping[str, Any]]:
    """Realize the live certified arms for declared retained cases."""
    registry = load_frozen_v3_6d_registry()
    cases = {case.case_id: case for case in generate_span_cases()}
    result: dict[str, Mapping[str, Any]] = {}
    for case_id in case_ids:
        if case_id not in cases:
            raise PotentialFlowExperimentError(f"unknown realized flow case {case_id}")
        realized = realize_mounted_span_case(cases[case_id], registry)
        result[case_id] = arms_for_realized(realized, L1=1.0, L2=1.0)
    return result


def _rank_status(report: RankReport) -> str:
    if report.rank == 0:
        return "bounded_zero_rank"
    if report.rank < report.required_full_rank:
        return "bounded_rank_deficient"
    if (
        report.condition_number is not None
        and report.condition_number >= NEAR_SINGULAR_CONDITION
    ):
        return "near_singular"
    return "regular"


def _assert_rank_replay_matches(
    retained: RankReport,
    live: RankReport,
    *,
    name: str,
) -> None:
    retained_decision = (
        retained.shape,
        retained.rank,
        retained.required_full_rank,
        retained.full_rank,
    )
    live_decision = (
        live.shape,
        live.rank,
        live.required_full_rank,
        live.full_rank,
    )
    if retained_decision != live_decision:
        raise PotentialFlowExperimentError(
            f"live flow start inherited {name} rank decision changed"
        )
    if not math.isclose(
        retained.tolerance,
        live.tolerance,
        rel_tol=1e-12,
        abs_tol=0.0,
    ):
        raise PotentialFlowExperimentError(
            f"live flow start inherited {name} rank tolerance changed"
        )
    if _rank_status(retained) != _rank_status(live):
        raise PotentialFlowExperimentError(
            f"live flow start inherited {name} physical rank status changed"
        )


def assert_flow_start_matches(
    plant: OperatingBranchFlowPlant,
    retained: RetainedFlowArm,
) -> None:
    """Require live geometry to replay inherited scientific decisions.

    SVD diagnostics may drift at machine precision.  The structural decision,
    numerical cutoff, rank class, and declared cutoff policy may not.
    """
    live = plant.snapshot_at_u(retained.snapshot.u)
    for name, left, right in (
        ("U", live.u, retained.snapshot.u),
        ("Q", live.q, retained.snapshot.q),
        ("X", live.x, retained.snapshot.x),
        ("J_g", live.j_u_to_q, retained.snapshot.j_u_to_q),
        ("J_f", live.j_q_to_x, retained.snapshot.j_q_to_x),
        ("J_xu", live.j_u_to_x, retained.snapshot.j_u_to_x),
    ):
        if not np.allclose(left, right, atol=1e-9, rtol=1e-12):
            raise PotentialFlowExperimentError(
                f"live flow start {name} disagrees with retained source"
            )
    for name, source_rank, live_rank in (
        ("U-to-Q", retained.snapshot.rank_u_to_q, live.rank_u_to_q),
        ("Q-to-X", retained.snapshot.rank_q_to_x, live.rank_q_to_x),
        ("U-to-X", retained.snapshot.rank_u_to_x, live.rank_u_to_x),
    ):
        _assert_rank_replay_matches(source_rank, live_rank, name=name)
    retained_policy = retained.snapshot.provenance.get("rank_tolerance_policy")
    live_policy = live.provenance.get("rank_tolerance_policy")
    if (
        not isinstance(retained_policy, Mapping)
        or not isinstance(live_policy, Mapping)
        or dict(retained_policy) != dict(live_policy)
    ):
        raise PotentialFlowExperimentError(
            "live flow start rank-tolerance policy changed"
        )


def _flow_run_spec(
    *,
    bank: PotentialFlowCaseBank,
    sample: RetainedFlowSample,
    mechanism_id: str,
    potential_id: str,
    policy_id: str,
    dt: float,
    contract: Mapping[str, Any],
    config_digest: str,
    contract_digest: str,
    run_kind: str,
) -> FlowRunSpec:
    arm = sample.arms[mechanism_id]
    target_arm = bank.target.arms[mechanism_id]
    snapshot = arm.snapshot
    gain, weight, limits, horizon, stationary, window, stall = _common_numerics(
        contract
    )
    return FlowRunSpec(
        run_id=stable_flow_id(
            "trajectory",
            config_digest,
            contract_digest,
            bank.case_id,
            sample.q_sample_id,
            bank.target.q_sample_id,
            mechanism_id,
            potential_id,
            policy_id,
            format(float(dt), ".17g"),
        ),
        mechanism_id=mechanism_id,
        arm_id=mechanism_id,
        case_id=bank.case_id,
        start_id=sample.q_sample_id,
        goal_id=bank.target.q_sample_id,
        potential_id=cast(PotentialId, potential_id),
        policy_id=cast(PolicyId, policy_id),
        start_u=tuple(float(value) for value in snapshot.u),
        start_q=tuple(float(value) for value in snapshot.q),
        start_x=tuple(float(value) for value in snapshot.x),
        q_goal=bank.target.shared_q,
        x_goal=bank.target.shared_x,
        length_scale=sample.length_scale,
        dt=float(dt),
        horizon=horizon,
        gain=gain,
        actuator_weight=weight,
        rate_limits=limits,
        success_tolerance=_success_tolerance(contract, potential_id),
        stationary_gradient_tolerance=stationary,
        stall_window=window,
        stall_relative_tolerance=stall,
        state_match_tolerance=1e-9,
        source_identity={
            **_source_identity(
                arm=arm,
                sample=sample,
                target_arm=target_arm,
                target=bank.target,
                config_digest=config_digest,
                contract_digest=contract_digest,
            ),
            "run_kind": run_kind,
        },
    )


def iter_potential_flow_run_specs(
    banks: Sequence[PotentialFlowCaseBank],
    *,
    scope: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    include_refinement: bool = True,
) -> Iterator[tuple[RetainedFlowArm, FlowRunSpec]]:
    """Yield the complete primary bank and fixed retained refinements."""
    declared_cases = flow_case_ids(config, scope)
    if tuple(bank.case_id for bank in banks) != declared_cases:
        raise PotentialFlowExperimentError(
            "trajectory runner requires the complete declared case order"
        )
    common = config.get("common")
    if not isinstance(common, Mapping):
        raise PotentialFlowExperimentError("potential-flow common bank is missing")
    mechanisms = tuple(str(value) for value in common.get("mechanisms") or ())
    if mechanisms != FROZEN_MECHANISM_IDS:
        raise PotentialFlowExperimentError("potential-flow mechanism order changed")
    potentials = potential_ids(config)
    policies = policy_ids(config)
    config_digest = potential_flow_experiment_digest(config)
    contract_digest = potential_flow_contract_digest(contract)
    timing = contract.get("timing")
    if not isinstance(timing, Mapping):
        raise PotentialFlowExperimentError("potential-flow timing contract is missing")
    base_dt = float(timing.get("base_dt", float("nan")))
    if not math.isfinite(base_dt) or base_dt <= 0.0:
        raise PotentialFlowExperimentError("potential-flow base timestep is invalid")
    primary_count = 0
    for bank in banks:
        for sample in bank.trajectory_starts:
            for potential_id in potentials:
                for mechanism_id in mechanisms:
                    arm = sample.arms[mechanism_id]
                    for policy_id in policies:
                        primary_count += 1
                        yield (
                            arm,
                            _flow_run_spec(
                                bank=bank,
                                sample=sample,
                                mechanism_id=mechanism_id,
                                potential_id=potential_id,
                                policy_id=policy_id,
                                dt=base_dt,
                                contract=contract,
                                config_digest=config_digest,
                                contract_digest=contract_digest,
                                run_kind="primary",
                            ),
                        )
    expected_primary = expected_primary_trajectory_attempts(config, scope)
    if primary_count != expected_primary:
        raise PotentialFlowExperimentError(
            "primary trajectory matrix count changed: "
            f"expected {expected_primary}, got {primary_count}"
        )

    expected_refinement = expected_retained_refinement_attempts(config, scope)
    if not include_refinement or expected_refinement == 0:
        return
    scope_record = config.get(scope)
    if not isinstance(scope_record, Mapping):
        raise PotentialFlowExperimentError(f"potential-flow {scope} scope is missing")
    refinement = scope_record.get("refinement")
    if not isinstance(refinement, Mapping):
        raise PotentialFlowExperimentError("retained refinement selection is missing")
    raw_start = refinement.get("start_grid_index")
    raw_dt = refinement.get("dt")
    if (
        not isinstance(raw_start, Sequence)
        or isinstance(raw_start, (str, bytes))
        or len(raw_start) != 2
        or not isinstance(raw_dt, Sequence)
        or isinstance(raw_dt, (str, bytes))
    ):
        raise PotentialFlowExperimentError("retained refinement selection is invalid")
    start_grid = (int(raw_start[0]), int(raw_start[1]))
    timesteps = tuple(float(value) for value in raw_dt)
    refinement_count = 0
    for bank in banks:
        selected = [
            sample
            for sample in bank.trajectory_starts
            if sample.grid_index == start_grid
        ]
        if len(selected) != 1:
            raise PotentialFlowExperimentError(
                f"case {bank.case_id} lacks the exact retained refinement start"
            )
        sample = selected[0]
        for potential_id in potentials:
            for mechanism_id in mechanisms:
                arm = sample.arms[mechanism_id]
                for policy_id in policies:
                    for dt in timesteps:
                        refinement_count += 1
                        yield (
                            arm,
                            _flow_run_spec(
                                bank=bank,
                                sample=sample,
                                mechanism_id=mechanism_id,
                                potential_id=potential_id,
                                policy_id=policy_id,
                                dt=dt,
                                contract=contract,
                                config_digest=config_digest,
                                contract_digest=contract_digest,
                                run_kind="retained_refinement",
                            ),
                        )
    if refinement_count != expected_refinement:
        raise PotentialFlowExperimentError(
            "retained refinement matrix count changed: "
            f"expected {expected_refinement}, got {refinement_count}"
        )


def _adaptive_rules(
    config: Mapping[str, Any], contract: Mapping[str, Any]
) -> _AdaptiveRules:
    study = config.get("study")
    refinement = study.get("refinement") if isinstance(study, Mapping) else None
    adaptive = (
        refinement.get("adaptive_selection")
        if isinstance(refinement, Mapping)
        else None
    )
    coordinate = (
        adaptive.get("coordinate_disagreement")
        if isinstance(adaptive, Mapping)
        else None
    )
    timing = contract.get("timing")
    convergence = contract.get("convergence")
    if not all(
        isinstance(item, Mapping)
        for item in (adaptive, coordinate, timing, convergence)
    ):
        raise PotentialFlowExperimentError("adaptive refinement contract is incomplete")
    assert isinstance(adaptive, Mapping)
    assert isinstance(coordinate, Mapping)
    assert isinstance(timing, Mapping)
    assert isinstance(convergence, Mapping)
    numerical = tuple(
        str(code) for code in adaptive.get("numerical_failure_codes") or ()
    )
    event_sensitive = tuple(
        str(code) for code in adaptive.get("event_sensitive_codes") or ()
    )
    if numerical != ADAPTIVE_NUMERICAL_FAILURE_CODES or numerical != (
        TERMINAL_SNAPSHOT_INVALID,
        TERMINAL_INVERSE_UNAVAILABLE,
        TERMINAL_INTEGRATION_NONFINITE,
    ):
        raise PotentialFlowExperimentError(
            "adaptive numerical-failure vocabulary changed"
        )
    if event_sensitive != ADAPTIVE_EVENT_SENSITIVE_CODES or event_sensitive != (
        TERMINAL_DOMAIN_BOUNDARY_EXIT,
    ):
        raise PotentialFlowExperimentError(
            "adaptive event-sensitive vocabulary changed"
        )
    if (
        coordinate.get("terminal_status_mismatch") is not True
        or adaptive.get("select_both_coordinate_pair_members") is not True
        or adaptive.get("run_kind") != ADAPTIVE_RUN_KIND
    ):
        raise PotentialFlowExperimentError("adaptive pair-selection rule changed")
    try:
        base_dt = float(timing["base_dt"])
        successor_dt = tuple(float(value) for value in adaptive["successor_dt"])
        contract_dt = tuple(float(value) for value in timing["refinement_dt"])
        endpoint_q_max = float(coordinate["endpoint_q_max"])
        endpoint_x_max = float(coordinate["endpoint_x_over_l_max"])
        contract_q_max = float(convergence["finest_q_discrepancy_max"])
        contract_x_max = float(convergence["finest_x_over_L_discrepancy_max"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PotentialFlowExperimentError(
            "adaptive numerical thresholds are invalid"
        ) from exc
    if (
        not math.isfinite(base_dt)
        or base_dt <= 0.0
        or successor_dt != contract_dt
        or len(successor_dt) != 2
        or any(not math.isfinite(dt) or dt <= 0.0 for dt in successor_dt)
        or not (successor_dt[0] < base_dt and successor_dt[1] < successor_dt[0])
        or endpoint_q_max != contract_q_max
        or endpoint_x_max != contract_x_max
        or endpoint_q_max <= 0.0
        or endpoint_x_max <= 0.0
    ):
        raise PotentialFlowExperimentError(
            "adaptive thresholds disagree with the accepted convergence contract"
        )
    return _AdaptiveRules(
        base_dt=base_dt,
        successor_dt=successor_dt,
        numerical_failure_codes=numerical,
        event_sensitive_codes=event_sensitive,
        endpoint_q_max=endpoint_q_max,
        endpoint_x_over_l_max=endpoint_x_max,
        run_kind=ADAPTIVE_RUN_KIND,
    )


def _summary_vector(value: Any, *, label: str) -> tuple[float, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise PotentialFlowExperimentError(f"{label} must be a vector")
    try:
        result = tuple(float(item) for item in value)
    except (TypeError, ValueError) as exc:
        raise PotentialFlowExperimentError(f"{label} is invalid") from exc
    if not result or any(not math.isfinite(item) for item in result):
        raise PotentialFlowExperimentError(f"{label} must be finite and nonempty")
    return result


def _adaptive_primary_summary(
    summary: Mapping[str, Any],
    *,
    rules: _AdaptiveRules,
    config: Mapping[str, Any],
) -> _AdaptivePrimarySummary:
    spec = summary.get("spec")
    if not isinstance(spec, Mapping):
        raise PotentialFlowExperimentError("primary summary lacks its run spec")
    source = spec.get("source_identity")
    if not isinstance(source, Mapping) or source.get("run_kind") != "primary":
        raise PotentialFlowExperimentError(
            "adaptive selection accepts primary summaries only"
        )
    raw_start_grid = source.get("sample_grid_index")
    raw_target_grid = source.get("target_grid_index")
    common = config.get("common")
    configured_target = (
        common.get("target_grid_index") if isinstance(common, Mapping) else None
    )
    if (
        not isinstance(raw_start_grid, Sequence)
        or isinstance(raw_start_grid, (str, bytes))
        or len(raw_start_grid) != 2
        or not isinstance(raw_target_grid, Sequence)
        or isinstance(raw_target_grid, (str, bytes))
        or len(raw_target_grid) != 2
        or list(raw_target_grid) != configured_target
    ):
        raise PotentialFlowExperimentError(
            "primary summary retained grid identity changed"
        )
    start_grid = (int(raw_start_grid[0]), int(raw_start_grid[1]))
    if start_grid not in trajectory_start_indices(config):
        raise PotentialFlowExperimentError(
            "primary summary start is outside the declared trajectory bank"
        )
    identity_names = (
        "run_id",
        "case_id",
        "start_id",
        "goal_id",
        "mechanism_id",
        "potential_id",
        "policy_id",
    )
    identity: dict[str, str] = {}
    for name in identity_names:
        value = summary.get(name)
        if not isinstance(value, str) or not value or spec.get(name) != value:
            raise PotentialFlowExperimentError(
                f"primary summary {name} identity changed"
            )
        identity[name] = value
    if identity["potential_id"] not in potential_ids(config) or (
        identity["policy_id"] not in policy_ids(config)
    ):
        raise PotentialFlowExperimentError("primary summary policy identity changed")
    terminal_code = summary.get("terminal_code")
    if terminal_code not in TERMINAL_CODES:
        raise PotentialFlowExperimentError("primary summary terminal code is invalid")
    try:
        dt = float(spec["dt"])
        length_scale = float(spec["length_scale"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PotentialFlowExperimentError(
            "primary summary numerical identity is invalid"
        ) from exc
    if (
        not math.isclose(dt, rules.base_dt, rel_tol=0.0, abs_tol=1e-15)
        or not math.isfinite(length_scale)
        or length_scale <= 0.0
    ):
        raise PotentialFlowExperimentError(
            "adaptive selection requires the accepted base timestep"
        )
    physical_contract = dict(spec)
    for name in ("run_id", "policy_id", "integration_coordinate"):
        physical_contract.pop(name, None)
    return _AdaptivePrimarySummary(
        run_id=identity["run_id"],
        case_id=identity["case_id"],
        start_id=identity["start_id"],
        goal_id=identity["goal_id"],
        mechanism_id=identity["mechanism_id"],
        potential_id=identity["potential_id"],
        policy_id=identity["policy_id"],
        dt=dt,
        terminal_code=str(terminal_code),
        final_q=_summary_vector(summary.get("final_q"), label="primary final Q"),
        final_x=_summary_vector(summary.get("final_x"), label="primary final X"),
        length_scale=length_scale,
        physical_contract_sha256=selection_digest(physical_contract),
        start_grid_index=start_grid,
    )


def _adaptive_coordinate_key(
    summary: _AdaptivePrimarySummary,
) -> tuple[Any, ...]:
    return (
        summary.case_id,
        summary.start_id,
        summary.goal_id,
        summary.mechanism_id,
        summary.potential_id,
        summary.dt,
    )


def _adaptive_primary_order_key(
    summary: _AdaptivePrimarySummary,
) -> tuple[str, ...]:
    return (
        summary.case_id,
        summary.start_id,
        summary.goal_id,
        summary.potential_id,
        summary.mechanism_id,
        summary.policy_id,
        summary.run_id,
    )


def select_adaptive_potential_flow_predecessors(
    primary_summaries: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    require_complete_bank: bool = True,
) -> tuple[AdaptiveFlowSelection, ...]:
    """Recompute the frozen post-primary adaptive selection from summaries."""
    rules = _adaptive_rules(config, contract)
    if require_complete_bank:
        expected = expected_primary_trajectory_attempts(config, "study")
        if len(primary_summaries) != expected:
            raise PotentialFlowExperimentError(
                "adaptive selector requires the complete study primary bank: "
                f"expected {expected}, got {len(primary_summaries)}"
            )
    primaries = tuple(
        _adaptive_primary_summary(
            summary,
            rules=rules,
            config=config,
        )
        for summary in primary_summaries
    )
    if require_complete_bank:
        common = config.get("common")
        mechanisms = (
            tuple(str(item) for item in common.get("mechanisms") or ())
            if isinstance(common, Mapping)
            else ()
        )
        if mechanisms != FROZEN_MECHANISM_IDS:
            raise PotentialFlowExperimentError(
                "adaptive primary mechanism order changed"
            )
        expected_identities = {
            (case_id, grid, potential_id, mechanism_id, policy_id)
            for case_id in flow_case_ids(config, "study")
            for grid in trajectory_start_indices(config)
            for potential_id in potential_ids(config)
            for mechanism_id in mechanisms
            for policy_id in policy_ids(config)
        }
        observed_identities = [
            (
                primary.case_id,
                primary.start_grid_index,
                primary.potential_id,
                primary.mechanism_id,
                primary.policy_id,
            )
            for primary in primaries
        ]
        if (
            len(observed_identities) != len(set(observed_identities))
            or set(observed_identities) != expected_identities
        ):
            raise PotentialFlowExperimentError(
                "adaptive selector primary matrix coverage changed"
            )
    by_id = {primary.run_id: primary for primary in primaries}
    if len(by_id) != len(primaries):
        raise PotentialFlowExperimentError("duplicate primary run ID")

    reasons: dict[str, set[str]] = defaultdict(set)
    pair_ids: dict[str, tuple[str, ...]] = {}
    diagnostics: dict[str, dict[str, Any]] = defaultdict(dict)
    for primary in primaries:
        if primary.terminal_code in rules.numerical_failure_codes:
            reasons[primary.run_id].add(ADAPTIVE_REASON_NUMERICAL_FAILURE)
            diagnostics[primary.run_id]["numerical_failure_terminal_code"] = (
                primary.terminal_code
            )
        if primary.terminal_code in rules.event_sensitive_codes:
            reasons[primary.run_id].add(ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT)
            diagnostics[primary.run_id]["event_sensitive_terminal_code"] = (
                primary.terminal_code
            )

    coordinate_groups: dict[tuple[Any, ...], dict[str, _AdaptivePrimarySummary]] = (
        defaultdict(dict)
    )
    for primary in sorted(primaries, key=_adaptive_primary_order_key):
        if primary.policy_id not in (
            POLICY_Q_EUCLIDEAN,
            POLICY_U_COVARIANT_Q_CONTROL,
        ):
            continue
        key = _adaptive_coordinate_key(primary)
        if primary.policy_id in coordinate_groups[key]:
            raise PotentialFlowExperimentError(
                f"duplicate coordinate-control primary for {key}"
            )
        coordinate_groups[key][primary.policy_id] = primary

    for key, policies in sorted(
        coordinate_groups.items(), key=lambda item: str(item[0])
    ):
        if set(policies) != {
            POLICY_Q_EUCLIDEAN,
            POLICY_U_COVARIANT_Q_CONTROL,
        }:
            raise PotentialFlowExperimentError(
                f"incomplete coordinate-control primary pair for {key}"
            )
        q_control = policies[POLICY_Q_EUCLIDEAN]
        covariant = policies[POLICY_U_COVARIANT_Q_CONTROL]
        if q_control.physical_contract_sha256 != covariant.physical_contract_sha256:
            raise PotentialFlowExperimentError(
                f"coordinate-control primary contract changed for {key}"
            )
        if len(q_control.final_q) != len(covariant.final_q) or len(
            q_control.final_x
        ) != len(covariant.final_x):
            raise PotentialFlowExperimentError(
                f"coordinate-control primary dimensions changed for {key}"
            )
        endpoint_q = float(
            np.linalg.norm(np.asarray(q_control.final_q) - covariant.final_q)
        )
        endpoint_x = float(
            np.linalg.norm(np.asarray(q_control.final_x) - covariant.final_x)
            / q_control.length_scale
        )
        pair_reasons: list[str] = []
        if q_control.terminal_code != covariant.terminal_code:
            pair_reasons.append(ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH)
        if endpoint_q > rules.endpoint_q_max:
            pair_reasons.append(ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q)
        if endpoint_x > rules.endpoint_x_over_l_max:
            pair_reasons.append(ADAPTIVE_REASON_COORDINATE_ENDPOINT_X)
        if not pair_reasons:
            continue
        ids = (q_control.run_id, covariant.run_id)
        comparison = {
            "q_run_id": q_control.run_id,
            "covariant_run_id": covariant.run_id,
            "terminal_codes": [
                q_control.terminal_code,
                covariant.terminal_code,
            ],
            "endpoint_q_discrepancy": endpoint_q,
            "endpoint_q_max": rules.endpoint_q_max,
            "endpoint_x_over_l_discrepancy": endpoint_x,
            "endpoint_x_over_l_max": rules.endpoint_x_over_l_max,
        }
        for primary in (q_control, covariant):
            reasons[primary.run_id].update(pair_reasons)
            pair_ids[primary.run_id] = ids
            diagnostics[primary.run_id]["coordinate_disagreement"] = dict(comparison)

    selected: list[AdaptiveFlowSelection] = []
    for primary in sorted(primaries, key=_adaptive_primary_order_key):
        selected_reasons = reasons.get(primary.run_id)
        if not selected_reasons:
            continue
        selected.append(
            AdaptiveFlowSelection(
                predecessor_run_id=primary.run_id,
                case_id=primary.case_id,
                start_id=primary.start_id,
                goal_id=primary.goal_id,
                mechanism_id=primary.mechanism_id,
                potential_id=primary.potential_id,
                policy_id=primary.policy_id,
                primary_dt=primary.dt,
                terminal_code=primary.terminal_code,
                reason_codes=tuple(
                    reason
                    for reason in ADAPTIVE_REASON_ORDER
                    if reason in selected_reasons
                ),
                coordinate_pair_run_ids=pair_ids.get(primary.run_id, ()),
                trigger_diagnostics=dict(diagnostics[primary.run_id]),
            )
        )
    return tuple(selected)


def _validate_adaptive_selection(
    selection: AdaptiveFlowSelection, rules: _AdaptiveRules
) -> None:
    reason_set = set(selection.reason_codes)
    canonical = tuple(
        reason for reason in ADAPTIVE_REASON_ORDER if reason in reason_set
    )
    if not reason_set or selection.reason_codes != canonical:
        raise PotentialFlowExperimentError(
            "adaptive selection reason vocabulary or order changed"
        )
    numerical = selection.terminal_code in rules.numerical_failure_codes
    event_sensitive = selection.terminal_code in rules.event_sensitive_codes
    if numerical != (ADAPTIVE_REASON_NUMERICAL_FAILURE in reason_set):
        raise PotentialFlowExperimentError("adaptive numerical-failure reason changed")
    if event_sensitive != (ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT in reason_set):
        raise PotentialFlowExperimentError("adaptive boundary-event reason changed")
    if (
        numerical
        and selection.trigger_diagnostics.get("numerical_failure_terminal_code")
        != selection.terminal_code
    ):
        raise PotentialFlowExperimentError(
            "adaptive numerical-failure diagnostic changed"
        )
    if (
        event_sensitive
        and selection.trigger_diagnostics.get("event_sensitive_terminal_code")
        != selection.terminal_code
    ):
        raise PotentialFlowExperimentError("adaptive boundary-event diagnostic changed")
    coordinate_reasons = reason_set.intersection(
        {
            ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH,
            ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q,
            ADAPTIVE_REASON_COORDINATE_ENDPOINT_X,
        }
    )
    comparison = selection.trigger_diagnostics.get("coordinate_disagreement")
    if not coordinate_reasons:
        if selection.coordinate_pair_run_ids or comparison is not None:
            raise PotentialFlowExperimentError(
                "adaptive coordinate-pair provenance is unexpected"
            )
        return
    if (
        selection.policy_id not in (POLICY_Q_EUCLIDEAN, POLICY_U_COVARIANT_Q_CONTROL)
        or len(selection.coordinate_pair_run_ids) != 2
        or selection.predecessor_run_id not in selection.coordinate_pair_run_ids
        or not isinstance(comparison, Mapping)
    ):
        raise PotentialFlowExperimentError(
            "adaptive coordinate-pair provenance changed"
        )
    pair = selection.coordinate_pair_run_ids
    terminal_codes = comparison.get("terminal_codes")
    try:
        endpoint_q = float(comparison["endpoint_q_discrepancy"])
        endpoint_x = float(comparison["endpoint_x_over_l_discrepancy"])
        q_max = float(comparison["endpoint_q_max"])
        x_max = float(comparison["endpoint_x_over_l_max"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PotentialFlowExperimentError(
            "adaptive coordinate diagnostic is invalid"
        ) from exc
    if (
        comparison.get("q_run_id") != pair[0]
        or comparison.get("covariant_run_id") != pair[1]
        or not isinstance(terminal_codes, Sequence)
        or isinstance(terminal_codes, (str, bytes))
        or len(terminal_codes) != 2
        or not all(code in TERMINAL_CODES for code in terminal_codes)
        or not math.isfinite(endpoint_q)
        or not math.isfinite(endpoint_x)
        or endpoint_q < 0.0
        or endpoint_x < 0.0
        or q_max != rules.endpoint_q_max
        or x_max != rules.endpoint_x_over_l_max
        or (terminal_codes[0] != terminal_codes[1])
        != (ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH in reason_set)
        or (endpoint_q > q_max) != (ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q in reason_set)
        or (endpoint_x > x_max) != (ADAPTIVE_REASON_COORDINATE_ENDPOINT_X in reason_set)
    ):
        raise PotentialFlowExperimentError(
            "adaptive coordinate disagreement reasons changed"
        )


def build_adaptive_potential_flow_refinement_plan(
    selections: Sequence[AdaptiveFlowSelection],
    *,
    primary_specs_by_run_id: Mapping[str, FlowRunSpec],
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> tuple[AdaptiveFlowRefinementPlan, ...]:
    """Create deterministic finer-step specs without changing predecessors."""
    rules = _adaptive_rules(config, contract)
    predecessor_ids = [selection.predecessor_run_id for selection in selections]
    if len(predecessor_ids) != len(set(predecessor_ids)):
        raise PotentialFlowExperimentError("duplicate adaptive predecessor")
    plans: list[AdaptiveFlowRefinementPlan] = []
    successor_ids: set[str] = set()
    for selection in selections:
        _validate_adaptive_selection(selection, rules)
        primary = primary_specs_by_run_id.get(selection.predecessor_run_id)
        if primary is None:
            raise PotentialFlowExperimentError(
                f"adaptive predecessor spec is missing: {selection.predecessor_run_id}"
            )
        if (
            primary.run_id != selection.predecessor_run_id
            or primary.case_id != selection.case_id
            or primary.start_id != selection.start_id
            or primary.goal_id != selection.goal_id
            or primary.mechanism_id != selection.mechanism_id
            or primary.potential_id != selection.potential_id
            or primary.policy_id != selection.policy_id
            or not math.isclose(
                primary.dt, selection.primary_dt, rel_tol=0.0, abs_tol=1e-15
            )
            or primary.source_identity.get("run_kind") != "primary"
        ):
            raise PotentialFlowExperimentError(
                "adaptive predecessor spec disagrees with the frozen selection"
            )
        successors: list[FlowRunSpec] = []
        for dt in rules.successor_dt:
            run_id = stable_flow_id(
                rules.run_kind,
                primary.run_id,
                format(dt, ".17g"),
            )
            if run_id in successor_ids:
                raise PotentialFlowExperimentError(
                    "duplicate adaptive successor run ID"
                )
            successor_ids.add(run_id)
            successors.append(
                replace(
                    primary,
                    run_id=run_id,
                    dt=dt,
                    source_identity={
                        **dict(primary.source_identity),
                        "run_kind": rules.run_kind,
                        "predecessor_run_id": primary.run_id,
                        "adaptive_reason_codes": list(selection.reason_codes),
                        "adaptive_coordinate_pair_run_ids": list(
                            selection.coordinate_pair_run_ids
                        ),
                        "adaptive_selection_schema": (
                            POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA
                        ),
                    },
                )
            )
        plans.append(
            AdaptiveFlowRefinementPlan(
                selection=selection,
                successor_specs=tuple(successors),
            )
        )
    return tuple(plans)


def iter_adaptive_potential_flow_run_specs(
    banks: Sequence[PotentialFlowCaseBank],
    plans: Sequence[AdaptiveFlowRefinementPlan],
) -> Iterator[tuple[RetainedFlowArm, FlowRunSpec]]:
    """Resolve frozen adaptive specs to exact retained starts without reselecting."""
    bank_by_id = {bank.case_id: bank for bank in banks}
    if len(bank_by_id) != len(banks):
        raise PotentialFlowExperimentError("duplicate adaptive case bank")
    seen: set[str] = set()
    for plan in plans:
        selection = plan.selection
        bank = bank_by_id.get(selection.case_id)
        if bank is None:
            raise PotentialFlowExperimentError(
                f"adaptive case bank is missing: {selection.case_id}"
            )
        starts = [
            sample
            for sample in bank.trajectory_starts
            if sample.q_sample_id == selection.start_id
        ]
        if len(starts) != 1:
            raise PotentialFlowExperimentError(
                "adaptive predecessor does not resolve to one retained start"
            )
        sample = starts[0]
        arm = sample.arms.get(selection.mechanism_id)
        if arm is None:
            raise PotentialFlowExperimentError(
                "adaptive predecessor mechanism is absent from retained start"
            )
        for spec in plan.successor_specs:
            if (
                spec.run_id in seen
                or spec.case_id != selection.case_id
                or spec.start_id != selection.start_id
                or spec.goal_id != selection.goal_id
                or spec.mechanism_id != selection.mechanism_id
                or spec.potential_id != selection.potential_id
                or spec.policy_id != selection.policy_id
                or spec.source_identity.get("predecessor_run_id")
                != selection.predecessor_run_id
                or spec.source_identity.get("run_kind") != ADAPTIVE_RUN_KIND
            ):
                raise PotentialFlowExperimentError(
                    "adaptive successor disagrees with retained selection"
                )
            seen.add(spec.run_id)
            yield arm, spec


def plan_adaptive_potential_flow_refinements(
    primary_results: Sequence[FlowResult],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    require_complete_bank: bool = True,
) -> tuple[AdaptiveFlowRefinementPlan, ...]:
    """Convenience wrapper for in-memory generation; selection remains replayable."""
    summaries = tuple(
        result.to_dict(include_states=False, include_steps=False)
        for result in primary_results
    )
    selections = select_adaptive_potential_flow_predecessors(
        summaries,
        config=config,
        contract=contract,
        require_complete_bank=require_complete_bank,
    )
    specs = {result.spec.run_id: result.spec for result in primary_results}
    if len(specs) != len(primary_results):
        raise PotentialFlowExperimentError("duplicate primary result run ID")
    return build_adaptive_potential_flow_refinement_plan(
        selections,
        primary_specs_by_run_id=specs,
        config=config,
        contract=contract,
    )


def run_retained_potential_flow(
    live_arm: Any,
    retained: RetainedFlowArm,
    spec: FlowRunSpec,
) -> FlowResult:
    """Replay the retained start, then execute one fresh-geometry trajectory."""
    if retained.mechanism_id != spec.mechanism_id:
        raise PotentialFlowExperimentError(
            "retained arm and flow specification mechanism disagree"
        )
    plant = OperatingBranchFlowPlant(live_arm.robot)
    assert_flow_start_matches(plant, retained)
    return run_potential_flow(plant, spec)


def run_potential_flow_scope(
    scope: str,
    *,
    config: Mapping[str, Any] | None = None,
    contract: Mapping[str, Any] | None = None,
    include_refinement: bool = True,
) -> Iterator[FlowResult]:
    """Execute a complete declared scope without artifact-writer side effects."""
    resolved_config = load_potential_flow_experiment() if config is None else config
    resolved_contract = load_potential_flow_contract() if contract is None else contract
    banks = load_configured_potential_flow_case_banks(
        scope,
        config=resolved_config,
    )
    live_arms = resolve_potential_flow_arms(tuple(bank.case_id for bank in banks))
    for retained, spec in iter_potential_flow_run_specs(
        banks,
        scope=scope,
        config=resolved_config,
        contract=resolved_contract,
        include_refinement=include_refinement,
    ):
        yield run_retained_potential_flow(
            live_arms[spec.case_id][spec.mechanism_id],
            retained,
            spec,
        )


def stable_flow_id(*parts: object) -> str:
    """Return the stable 24-hex identity used by field and trajectory rows."""
    text = "|".join(str(part) for part in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def selection_digest(payload: Mapping[str, Any]) -> str:
    """Hash one outcome-independent selection record canonically."""
    return hashlib.sha256(strict_json(payload, indent=None).encode("utf-8")).hexdigest()


__all__ = [
    "ADAPTIVE_REASON_COORDINATE_ENDPOINT_Q",
    "ADAPTIVE_REASON_COORDINATE_ENDPOINT_X",
    "ADAPTIVE_REASON_COORDINATE_TERMINAL_MISMATCH",
    "ADAPTIVE_REASON_DOMAIN_BOUNDARY_EVENT",
    "ADAPTIVE_REASON_NUMERICAL_FAILURE",
    "AdaptiveFlowRefinementPlan",
    "AdaptiveFlowSelection",
    "POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA",
    "POTENTIAL_FLOW_FIELD_SPEC_SCHEMA",
    "POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA",
    "POTENTIAL_FLOW_SAMPLE_SCHEMA",
    "POTENTIAL_FLOW_SELECTION_SCHEMA",
    "OperatingBranchFlowPlant",
    "PotentialFlowCaseBank",
    "PotentialFlowExperimentError",
    "PotentialFlowFieldResult",
    "PotentialFlowFieldSpec",
    "RetainedFlowArm",
    "RetainedFlowSample",
    "assert_flow_start_matches",
    "build_adaptive_potential_flow_refinement_plan",
    "evaluate_potential_flow_field",
    "iter_potential_flow_field_specs",
    "iter_adaptive_potential_flow_run_specs",
    "iter_potential_flow_run_specs",
    "load_configured_potential_flow_case_banks",
    "load_potential_flow_case_banks",
    "plan_adaptive_potential_flow_refinements",
    "run_potential_flow_scope",
    "run_retained_potential_flow",
    "resolve_potential_flow_arms",
    "selection_digest",
    "select_adaptive_potential_flow_predecessors",
    "stable_flow_id",
]
