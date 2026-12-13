"""Prospectively frozen V4.5 potential-flow contract and experiment bank.

This module validates source/configuration only. It does not evaluate fields,
integrate trajectories, create result roots, or write scientific evidence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from inequality_mechanisms.audits.v4_2b_artifact import expected_case_ids
from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
    FROZEN_V3_6D_REGISTRY_DIGEST,
    FROZEN_V4_2B_CONFIG_DIGEST,
    FROZEN_V4_2B_FILES_DIGEST,
    FROZEN_V4_2B_SOURCE_REVISION,
    SourceLock,
)

CANONICAL_REPO_ROOT = Path(__file__).resolve().parents[4]
POTENTIAL_FLOW_CONTRACT_SCHEMA: Final = "v4.5.potential_flow.contract.v1"
POTENTIAL_FLOW_EXPERIMENT_SCHEMA: Final = "v4.5.potential_flow.experiment.v1"
POTENTIAL_FLOW_CONTRACT_REL = Path("configs/v4/potential_flow_contract_v1.json")
POTENTIAL_FLOW_EXPERIMENT_REL = Path("configs/v4/potential_flow_experiment_v1.json")
POTENTIAL_FLOW_SMOKE_ROOT = Path("results/v4_review/v4_5_potential_flow_smoke")
POTENTIAL_FLOW_STUDY_ROOT = Path("results/v4_review/v4_5_potential_flow")

POTENTIAL_IDS = ("phi_q", "phi_x")
POLICY_IDS = ("q_euclidean", "u_euclidean", "u_covariant_q_control")
FIELD_AXIS_INDICES = (0, 4, 8, 12, 16, 20, 24, 28, 32)
TARGET_GRID_INDEX = (16, 24)
TRAJECTORY_AXIS_INDICES = (8, 16, 24)
REFINEMENT_START_INDEX = (8, 24)
SMOKE_CASE_IDS = (
    "span_j1_095_j2_095",
    "span_j1_095_j2_175",
    "span_j1_175_j2_095",
    "span_j1_175_j2_175",
)

GAIN = 1.0
ACTUATOR_WEIGHT = ((1.0, 0.0), (0.0, 1.0))
RATE_LIMITS = (1.0, 1.0)
HORIZON = 20.0
BASE_DT = 0.01
REFINEMENT_DT = (0.005, 0.0025)
ADAPTIVE_NUMERICAL_FAILURE_CODES = (
    "snapshot_invalid",
    "inverse_unavailable",
    "integration_nonfinite",
)
ADAPTIVE_EVENT_SENSITIVE_CODES = ("domain_boundary_exit",)
ADAPTIVE_RUN_KIND = "adaptive_refinement"
Q_SUCCESS_TOLERANCE_RAD = 1e-3
X_SUCCESS_TOLERANCE_NORMALIZED = 1e-3
STATIONARY_GRADIENT_TOLERANCE = 1e-10
STALL_WINDOW_DURATION = 1.0
STALL_POTENTIAL_RELATIVE_TOLERANCE = 1e-8
REFINEMENT_ROUNDOFF_FLOOR = 1e-12
REFINEMENT_FIRST_ORDER_RATIO_RANGE = (1.5, 2.5)
NEAR_SINGULAR_CONDITION = 1e6

FAILURE_CODES = (
    "success",
    "stationary_non_goal",
    "stalled",
    "timeout",
    "start_unavailable",
    "snapshot_invalid",
    "inverse_unavailable",
    "integration_nonfinite",
    "domain_boundary_exit",
)
FIELD_STATUS_CODES = (
    "available",
    "actuator_rate_unavailable",
    "covariance_unavailable",
    "unsupported_covariance_shape",
    "snapshot_invalid",
)
MAX_CONFIG_BYTES = 5_000_000
_HASH_CHUNK_BYTES = 1024 * 1024


class V4_5ContractError(ValueError):
    """Raised when the prospective V4.5 contract or bank is changed."""

    failure_code = "v4_5_potential_flow_contract_invalid"


def default_potential_flow_contract() -> dict[str, Any]:
    """Return the exact prospective ADR-035 scientific contract."""
    return {
        "schema_version": POTENTIAL_FLOW_CONTRACT_SCHEMA,
        "adr": "ADR-035",
        "source": SourceLock().model_dump(mode="json"),
        "reserved_outputs": {
            "smoke": POTENTIAL_FLOW_SMOKE_ROOT.as_posix(),
            "study": POTENTIAL_FLOW_STUDY_ROOT.as_posix(),
        },
        "geometry": {
            "robot": "planar_2r",
            "map": "certified_mounted_u_to_q_to_x",
            "q_coordinate": "mounted_joint_radians",
            "x_coordinate": "planar_cartesian_length",
            "link_length_normalization": "L_equals_L1_plus_L2",
            "geometry_kernel": "transmission_geometry",
            "diagnostic_near_singular_condition": NEAR_SINGULAR_CONDITION,
            "rank_tolerance_policy": {
                "mode": "default_scale_aware",
                "factor": 1.0,
                "inherit_source_decisions": True,
                "retune_for_flow": False,
            },
        },
        "common": {
            "gain_k": GAIN,
            "time_units": "normalized_policy_time",
            "actuator_weight": [list(row) for row in ACTUATOR_WEIGHT],
            "potential_gradient_coordinate": "mounted_q",
            "target_rule": "same_retained_physical_q_goal_for_every_arm_and_policy",
            "x_goal_rule": "forward_kinematics_of_q_goal",
            "mechanism_dependent_potential_normalization": False,
        },
        "potentials": {
            "ids": list(POTENTIAL_IDS),
            "definitions": {
                "phi_q": {
                    "coordinate": "mounted_q",
                    "value": "0.5 * dot(q - q_goal, q - q_goal)",
                    "gradient_q": "q - q_goal",
                    "success_measure": "norm(q - q_goal)",
                    "success_tolerance": Q_SUCCESS_TOLERANCE_RAD,
                    "success_units": "radians",
                },
                "phi_x": {
                    "coordinate": "mounted_x_pulled_back_to_q",
                    "value": "dot(x - x_goal, x - x_goal) / (2 * L^2)",
                    "gradient_q": "J_f^T * (x - x_goal) / L^2",
                    "success_measure": "norm(x - x_goal) / L",
                    "success_tolerance": X_SUCCESS_TOLERANCE_NORMALIZED,
                    "success_units": "dimensionless",
                },
            },
        },
        "policies": {
            "ids": list(POLICY_IDS),
            "definitions": {
                "q_euclidean": {
                    "integration_coordinates": "mounted_q",
                    "evolution": "q_dot = -k * h",
                    "state_realization": "unique_certified_u_inverse_for_records",
                    "actuator_rate_diagnostic": "solve J_g * u_dot = q_dot",
                    "rank_behavior": (
                        "q_field_remains_available_when_unique_finite_u_dot_is_unavailable"
                    ),
                },
                "u_euclidean": {
                    "integration_coordinates": "actuator_u",
                    "evolution": "solve W_u * u_dot = -k * J_g^T * h",
                    "q_evolution": "q_dot = -k * B_Q * h",
                    "cartesian_phi_x_evolution": (
                        "x_dot = -k * J_xu * W_u^-1 * J_xu^T * (x - x_goal) / L^2"
                    ),
                    "rank_behavior": "forward_field_available_at_inherited_rank_loss",
                },
                "u_covariant_q_control": {
                    "integration_coordinates": "actuator_u",
                    "evolution": "solve J_g * u_dot = -k * h",
                    "continuous_q_evolution": "q_dot = -k * h",
                    "rank_requirement": "inherited_full_rank_square_J_g",
                    "rank_failure": "inverse_unavailable",
                    "pseudoinverse_fallback": False,
                    "damped_fallback": False,
                },
            },
            "linear_system_solve_required": True,
            "explicit_matrix_inverse_required": False,
        },
        "rate_reporting": {
            "primary_command": "unscaled_raw_policy_rate",
            "comparison_box": list(RATE_LIMITS),
            "peak_demand": "max_abs_u_dot",
            "units": "normalized_actuator_coordinate_rate",
            "hardware_motor_claim": False,
            "supplementary_uniform_scale": {
                "enabled_in_primary_bank": False,
                "requires_separate_policy_id": True,
                "must_record": [
                    "raw_demand",
                    "scale",
                    "achieved_field",
                    "changed_time_parameterization",
                ],
                "pool_with_primary_time": False,
            },
        },
        "timing": {
            "integrator": "fixed_step_explicit_euler",
            "horizon": HORIZON,
            "base_dt": BASE_DT,
            "refinement_dt": list(REFINEMENT_DT),
            "evaluate_fresh_certified_geometry_each_step": True,
            "nearest_field_cell_lookup": False,
        },
        "terminal_rules": {
            "initial_success": {
                "duration": 0.0,
                "invent_command": False,
                "path_lengths": [0.0, 0.0, 0.0],
            },
            "stationary_non_goal_gradient_norm_max": (STATIONARY_GRADIENT_TOLERANCE),
            "stall": {
                "window_duration": STALL_WINDOW_DURATION,
                "potential_change_rule": "1e-8 * max(1, Phi_initial)",
                "relative_tolerance": STALL_POTENTIAL_RELATIVE_TOLERANCE,
                "requires_goal_not_reached": True,
            },
            "otherwise_at_horizon": "timeout",
            "boundary_exit": {
                "retain_first_attempted_exit": True,
                "retain_time_state_bracket": True,
                "clip": False,
                "wrap_nonperiodic": False,
                "rebranch": False,
            },
        },
        "failure_codes": list(FAILURE_CODES),
        "field_status_codes": list(FIELD_STATUS_CODES),
        "convergence": {
            "freeze_report_before_full_run": True,
            "compare": [
                "endpoint_q",
                "endpoint_x_over_L",
                "path_lengths_u_q_x",
                "event_time",
                "potential_increase",
                "state_realization_residual",
            ],
            "analytic_first_order_ratio_expected": 2.0,
            "analytic_first_order_ratio_range": list(
                REFINEMENT_FIRST_ORDER_RATIO_RANGE
            ),
            "roundoff_floor": REFINEMENT_ROUNDOFF_FLOOR,
            "retained_successive_discrepancies_must_decrease": True,
            "finest_q_discrepancy_max": 1e-3,
            "finest_x_over_L_discrepancy_max": 1e-3,
            "event_sensitive_exception_requires_explicit_classification": True,
            "success_label_discontinuity_is_not_ode_failure": True,
            "unstable_default_action": "globally_refine_affected_policy_family",
            "per_arm_tuning": False,
        },
        "record_requirements": [
            "source_case_arm_task_ids",
            "potential_and_policy_ids",
            "configuration_digest",
            "integration_coordinates",
            "exact_physical_start_and_goal",
            "u_q_x_states",
            "raw_and_commanded_rates",
            "geometry_or_reproducible_snapshot_reference",
            "inherited_rank",
            "potential_and_derivative",
            "rate_utilization",
            "event_failure_and_numerical_validity",
            "time_length_and_error_metrics",
        ],
        "no_inference_statement": (
            "This prospective planar-2R contract defines normalized potential-flow "
            "policies and deterministic task banks. It is not evidence, a motor "
            "model, a continuous basin-volume estimate, or a global convergence "
            "theorem."
        ),
    }


def _bounded_bytes(path: Path, *, label: str) -> bytes:
    try:
        if not path.is_file() or path.is_symlink():
            raise V4_5ContractError(f"{label} is not a regular file")
        declared_size = path.stat().st_size
    except OSError as exc:
        raise V4_5ContractError(f"unable to stat {label}") from exc
    if declared_size > MAX_CONFIG_BYTES:
        raise V4_5ContractError(f"{label} exceeds the config byte ceiling")
    try:
        with path.open("rb") as stream:
            payload = stream.read(MAX_CONFIG_BYTES + 1)
    except OSError as exc:
        raise V4_5ContractError(f"unable to read {label}") from exc
    if len(payload) > MAX_CONFIG_BYTES:
        raise V4_5ContractError(f"{label} exceeds the config byte ceiling")
    if len(payload) != declared_size:
        raise V4_5ContractError(f"{label} changed while it was being read")
    return payload


def _bounded_text(path: Path, *, label: str) -> str:
    try:
        return _bounded_bytes(path, label=label).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise V4_5ContractError(f"{label} is not valid UTF-8") from exc


def _file_sha256(path: Path, *, label: str) -> str:
    try:
        if not path.is_file() or path.is_symlink():
            raise V4_5ContractError(f"{label} is not a regular file")
        declared_size = path.stat().st_size
    except OSError as exc:
        raise V4_5ContractError(f"unable to stat {label}") from exc
    if declared_size > MAX_CONFIG_BYTES:
        raise V4_5ContractError(f"{label} exceeds the config byte ceiling")
    digest = hashlib.sha256()
    observed_size = 0
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(_HASH_CHUNK_BYTES):
                observed_size += len(chunk)
                if observed_size > MAX_CONFIG_BYTES:
                    raise V4_5ContractError(f"{label} exceeds the config byte ceiling")
                digest.update(chunk)
    except OSError as exc:
        raise V4_5ContractError(f"unable to hash {label}") from exc
    if observed_size != declared_size:
        raise V4_5ContractError(f"{label} changed while it was being hashed")
    return digest.hexdigest()


def validate_potential_flow_contract(contract: Mapping[str, Any]) -> None:
    """Require exact agreement with ADR-035's prospective defaults."""
    if strict_json(contract) != strict_json(default_potential_flow_contract()):
        raise V4_5ContractError(
            "V4.5 potential-flow contract differs from the frozen ADR-035 contract"
        )


def load_potential_flow_contract(
    path: Path | None = None,
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Load the canonical contract with duplicate/nonfinite rejection."""
    root = CANONICAL_REPO_ROOT if repo_root is None else Path(repo_root)
    source = root / POTENTIAL_FLOW_CONTRACT_REL if path is None else Path(path)
    payload = read_json_text(_bounded_text(source, label="potential-flow contract"))
    if not isinstance(payload, dict):
        raise V4_5ContractError("potential-flow contract must be an object")
    validate_potential_flow_contract(payload)
    return payload


def potential_flow_contract_digest(
    contract: Mapping[str, Any] | None = None,
) -> str:
    """Return the stable semantic identity of the scientific contract."""
    payload = default_potential_flow_contract() if contract is None else contract
    validate_potential_flow_contract(payload)
    return hashlib.sha256(strict_json(payload, indent=None).encode()).hexdigest()


def _expected_source_lock() -> dict[str, str]:
    return {
        "package": "v4_2b_span_controlled_corrective_closeout",
        "source_revision": FROZEN_V4_2B_SOURCE_REVISION,
        "files_digest": FROZEN_V4_2B_FILES_DIGEST,
        "config_digest": FROZEN_V4_2B_CONFIG_DIGEST,
        "registry_digest": FROZEN_V3_6D_REGISTRY_DIGEST,
    }


def _scope_record(config: Mapping[str, Any], scope: str) -> Mapping[str, Any]:
    if scope not in {"smoke", "study"}:
        raise V4_5ContractError("potential-flow scope must be 'smoke' or 'study'")
    record = config.get(scope)
    if not isinstance(record, Mapping):
        raise V4_5ContractError(f"potential-flow {scope} selection is missing")
    return record


def _integer_axis(value: Any, *, label: str) -> tuple[int, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise V4_5ContractError(f"{label} must be an integer sequence")
    if any(not isinstance(item, int) or isinstance(item, bool) for item in value):
        raise V4_5ContractError(f"{label} must contain integers, not booleans")
    result = tuple(int(item) for item in value)
    if len(result) != len(set(result)) or any(item < 0 or item > 32 for item in result):
        raise V4_5ContractError(f"{label} is not a unique retained-grid axis")
    return result


def _grid_pair(value: Any, *, label: str) -> tuple[int, int]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
        or any(not isinstance(item, int) or isinstance(item, bool) for item in value)
    ):
        raise V4_5ContractError(f"{label} must be one integer grid pair")
    return int(value[0]), int(value[1])


def field_grid_indices(config: Mapping[str, Any]) -> tuple[tuple[int, int], ...]:
    """Expand the frozen 9x9 field axes in deterministic Cartesian order."""
    common = config.get("common")
    if not isinstance(common, Mapping):
        raise V4_5ContractError("potential-flow common bank is missing")
    axis = _integer_axis(common.get("field_axis_indices"), label="field axis")
    return tuple((i, j) for i in axis for j in axis)


def trajectory_start_indices(
    config: Mapping[str, Any],
) -> tuple[tuple[int, int], ...]:
    """Expand the frozen 3x3 start axes in deterministic Cartesian order."""
    common = config.get("common")
    if not isinstance(common, Mapping):
        raise V4_5ContractError("potential-flow common bank is missing")
    axis = _integer_axis(common.get("trajectory_axis_indices"), label="trajectory axis")
    return tuple((i, j) for i in axis for j in axis)


def flow_case_ids(config: Mapping[str, Any], scope: str) -> tuple[str, ...]:
    """Return the frozen retained case order for one scope."""
    raw = _scope_record(config, scope).get("case_ids")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise V4_5ContractError(f"potential-flow {scope} case ids are missing")
    result = tuple(str(item) for item in raw)
    if not result or len(result) != len(set(result)):
        raise V4_5ContractError(f"potential-flow {scope} case ids are not unique")
    return result


def potential_ids(config: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the frozen potential order from an experiment config."""
    common = config.get("common")
    if not isinstance(common, Mapping):
        raise V4_5ContractError("potential-flow common bank is missing")
    return tuple(str(item) for item in common.get("potentials") or ())


def policy_ids(config: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the frozen policy order from an experiment config."""
    common = config.get("common")
    if not isinstance(common, Mapping):
        raise V4_5ContractError("potential-flow common bank is missing")
    return tuple(str(item) for item in common.get("policies") or ())


def expected_field_rows(config: Mapping[str, Any], scope: str) -> int:
    """Recompute the required field-row denominator for one scope."""
    return (
        len(flow_case_ids(config, scope))
        * len(field_grid_indices(config))
        * len(potential_ids(config))
        * len(FROZEN_MECHANISM_IDS)
        * len(policy_ids(config))
    )


def expected_primary_trajectory_attempts(config: Mapping[str, Any], scope: str) -> int:
    """Recompute the required primary trajectory-attempt denominator."""
    return (
        len(flow_case_ids(config, scope))
        * len(trajectory_start_indices(config))
        * len(potential_ids(config))
        * len(FROZEN_MECHANISM_IDS)
        * len(policy_ids(config))
    )


def expected_retained_refinement_attempts(config: Mapping[str, Any], scope: str) -> int:
    """Return fixed extra retained-source refinements, excluding adaptive runs."""
    refinement = _scope_record(config, scope).get("refinement")
    if refinement is None:
        return 0
    if not isinstance(refinement, Mapping):
        raise V4_5ContractError("potential-flow refinement selection is invalid")
    return int(refinement.get("expected_additional_attempts", -1))


def _validate_experiment(config: Mapping[str, Any], *, root: Path) -> None:
    if config.get("schema_version") != POTENTIAL_FLOW_EXPERIMENT_SCHEMA:
        raise V4_5ContractError("potential-flow experiment schema mismatch")
    contract_lock = config.get("contract")
    if not isinstance(contract_lock, Mapping):
        raise V4_5ContractError("potential-flow contract lock is missing")
    if contract_lock.get("path") != POTENTIAL_FLOW_CONTRACT_REL.as_posix():
        raise V4_5ContractError("potential-flow contract path changed")
    contract_path = root / POTENTIAL_FLOW_CONTRACT_REL
    if contract_lock.get("sha256") != _file_sha256(
        contract_path, label="potential-flow contract lock"
    ):
        raise V4_5ContractError("potential-flow contract digest mismatch")
    load_potential_flow_contract(contract_path, repo_root=root)

    if strict_json(config.get("source")) != strict_json(_expected_source_lock()):
        raise V4_5ContractError("potential-flow frozen source lock mismatch")
    if config.get("outputs") != {
        "smoke": POTENTIAL_FLOW_SMOKE_ROOT.as_posix(),
        "study": POTENTIAL_FLOW_STUDY_ROOT.as_posix(),
    }:
        raise V4_5ContractError("potential-flow registered roots changed")

    common = config.get("common")
    if not isinstance(common, Mapping):
        raise V4_5ContractError("potential-flow common bank is missing")
    if tuple(common.get("mechanisms") or ()) != FROZEN_MECHANISM_IDS:
        raise V4_5ContractError("potential-flow mechanism order changed")
    if potential_ids(config) != POTENTIAL_IDS:
        raise V4_5ContractError("potential-flow potential order changed")
    if policy_ids(config) != POLICY_IDS:
        raise V4_5ContractError("potential-flow policy order changed")
    if (
        _integer_axis(common.get("field_axis_indices"), label="field axis")
        != FIELD_AXIS_INDICES
    ):
        raise V4_5ContractError("potential-flow field grid changed")
    if (
        _grid_pair(common.get("target_grid_index"), label="target grid index")
        != TARGET_GRID_INDEX
    ):
        raise V4_5ContractError("potential-flow target changed")
    if (
        _integer_axis(common.get("trajectory_axis_indices"), label="trajectory axis")
        != TRAJECTORY_AXIS_INDICES
    ):
        raise V4_5ContractError("potential-flow trajectory starts changed")
    if float(common.get("base_dt", -1.0)) != BASE_DT:
        raise V4_5ContractError("potential-flow base timestep changed")
    if tuple(common.get("refinement_dt") or ()) != REFINEMENT_DT:
        raise V4_5ContractError("potential-flow refinement timesteps changed")
    if float(common.get("horizon", -1.0)) != HORIZON:
        raise V4_5ContractError("potential-flow horizon changed")
    if common.get("field_bank_label") != ("declared_9x9_subset_not_full_33x33_atlas"):
        raise V4_5ContractError("potential-flow field bank label changed")
    if common.get("field_source") != "recompute_from_exact_retained_snapshot":
        raise V4_5ContractError("potential-flow field source policy changed")
    if common.get("trajectory_geometry") != (
        "fresh_certified_geometry_each_evaluation"
    ):
        raise V4_5ContractError("potential-flow trajectory geometry policy changed")

    if flow_case_ids(config, "smoke") != SMOKE_CASE_IDS:
        raise V4_5ContractError("potential-flow smoke case selection changed")
    if flow_case_ids(config, "study") != expected_case_ids():
        raise V4_5ContractError("potential-flow full case order changed")
    for scope in ("smoke", "study"):
        record = _scope_record(config, scope)
        if int(record.get("expected_field_rows", -1)) != expected_field_rows(
            config, scope
        ):
            raise V4_5ContractError(f"potential-flow {scope} field count mismatch")
        if int(
            record.get("expected_primary_trajectory_attempts", -1)
        ) != expected_primary_trajectory_attempts(config, scope):
            raise V4_5ContractError(f"potential-flow {scope} trajectory count mismatch")

    study_refinement = _scope_record(config, "study").get("refinement")
    if not isinstance(study_refinement, Mapping):
        raise V4_5ContractError("potential-flow retained refinement is missing")
    if (
        _grid_pair(
            study_refinement.get("start_grid_index"),
            label="refinement start grid index",
        )
        != REFINEMENT_START_INDEX
    ):
        raise V4_5ContractError("potential-flow refinement start changed")
    if tuple(study_refinement.get("dt") or ()) != REFINEMENT_DT:
        raise V4_5ContractError("potential-flow refinement timesteps changed")
    for field in ("potential_ids", "policy_ids", "mechanism_ids"):
        if study_refinement.get(field) != "all":
            raise V4_5ContractError(
                f"potential-flow refinement {field} must retain the full bank"
            )
    attempts_per_dt = (
        len(expected_case_ids())
        * len(POTENTIAL_IDS)
        * len(FROZEN_MECHANISM_IDS)
        * len(POLICY_IDS)
    )
    if int(study_refinement.get("expected_attempts_per_timestep", -1)) != (
        attempts_per_dt
    ):
        raise V4_5ContractError("potential-flow refinement per-dt count mismatch")
    if expected_retained_refinement_attempts(config, "study") != (
        attempts_per_dt * len(REFINEMENT_DT)
    ):
        raise V4_5ContractError("potential-flow additional refinement count mismatch")
    adaptive = study_refinement.get("adaptive_selection")
    if not isinstance(adaptive, Mapping):
        raise V4_5ContractError("potential-flow adaptive selection is missing")
    if tuple(adaptive.get("numerical_failure_codes") or ()) != (
        ADAPTIVE_NUMERICAL_FAILURE_CODES
    ):
        raise V4_5ContractError("potential-flow adaptive numerical failures changed")
    if tuple(adaptive.get("event_sensitive_codes") or ()) != (
        ADAPTIVE_EVENT_SENSITIVE_CODES
    ):
        raise V4_5ContractError("potential-flow adaptive event outcomes changed")
    disagreement = adaptive.get("coordinate_disagreement")
    if not isinstance(disagreement, Mapping):
        raise V4_5ContractError("potential-flow coordinate disagreement is missing")
    if disagreement.get("terminal_status_mismatch") is not True:
        raise V4_5ContractError("potential-flow terminal disagreement rule changed")
    if float(disagreement.get("endpoint_q_max", -1.0)) != 1e-3:
        raise V4_5ContractError("potential-flow endpoint Q threshold changed")
    if float(disagreement.get("endpoint_x_over_l_max", -1.0)) != 1e-3:
        raise V4_5ContractError("potential-flow endpoint X/L threshold changed")
    if adaptive.get("select_both_coordinate_pair_members") is not True:
        raise V4_5ContractError("potential-flow coordinate pair selection changed")
    if tuple(adaptive.get("successor_dt") or ()) != REFINEMENT_DT:
        raise V4_5ContractError("potential-flow adaptive timesteps changed")
    if adaptive.get("run_kind") != ADAPTIVE_RUN_KIND:
        raise V4_5ContractError("potential-flow adaptive run kind changed")
    if study_refinement.get("adaptive_attempt_count_is_not_predeclared") is not True:
        raise V4_5ContractError("potential-flow adaptive denominator rule changed")

    expected_storage = {
        "field_transport": "gzip_jsonl",
        "trajectory_transport": "gzip_jsonl",
        "strict_finite_json": True,
        "retain_every_accepted_step": True,
        "retain_failed_attempts": True,
        "fresh_generation_rejects_occupied_root": True,
        "resume_appends_only_missing_verified_shards": True,
    }
    if strict_json(config.get("storage")) != strict_json(expected_storage):
        raise V4_5ContractError("potential-flow storage/evidence policy changed")


def load_potential_flow_experiment(
    path: Path | None = None,
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Load and fail closed on the prospective smoke/full bank."""
    root = CANONICAL_REPO_ROOT if repo_root is None else Path(repo_root)
    source = root / POTENTIAL_FLOW_EXPERIMENT_REL if path is None else Path(path)
    payload = read_json_text(_bounded_text(source, label="potential-flow experiment"))
    if not isinstance(payload, dict):
        raise V4_5ContractError("potential-flow experiment must be an object")
    _validate_experiment(payload, root=root)

    canonical_path = root / POTENTIAL_FLOW_EXPERIMENT_REL
    canonical = read_json_text(
        _bounded_text(canonical_path, label="canonical potential-flow experiment")
    )
    if strict_json(payload) != strict_json(canonical):
        raise V4_5ContractError(
            "potential-flow experiment must match the committed canonical config"
        )
    return payload


def potential_flow_experiment_digest(config: Mapping[str, Any]) -> str:
    """Return the stable semantic identity of a validated experiment bank."""
    return hashlib.sha256(strict_json(config, indent=None).encode()).hexdigest()


__all__ = [
    "ACTUATOR_WEIGHT",
    "ADAPTIVE_EVENT_SENSITIVE_CODES",
    "ADAPTIVE_NUMERICAL_FAILURE_CODES",
    "ADAPTIVE_RUN_KIND",
    "BASE_DT",
    "CANONICAL_REPO_ROOT",
    "FAILURE_CODES",
    "FIELD_AXIS_INDICES",
    "FIELD_STATUS_CODES",
    "GAIN",
    "HORIZON",
    "MAX_CONFIG_BYTES",
    "NEAR_SINGULAR_CONDITION",
    "POLICY_IDS",
    "POTENTIAL_FLOW_CONTRACT_REL",
    "POTENTIAL_FLOW_CONTRACT_SCHEMA",
    "POTENTIAL_FLOW_EXPERIMENT_REL",
    "POTENTIAL_FLOW_EXPERIMENT_SCHEMA",
    "POTENTIAL_FLOW_SMOKE_ROOT",
    "POTENTIAL_FLOW_STUDY_ROOT",
    "POTENTIAL_IDS",
    "Q_SUCCESS_TOLERANCE_RAD",
    "RATE_LIMITS",
    "REFINEMENT_DT",
    "REFINEMENT_FIRST_ORDER_RATIO_RANGE",
    "REFINEMENT_ROUNDOFF_FLOOR",
    "REFINEMENT_START_INDEX",
    "SMOKE_CASE_IDS",
    "STATIONARY_GRADIENT_TOLERANCE",
    "STALL_POTENTIAL_RELATIVE_TOLERANCE",
    "STALL_WINDOW_DURATION",
    "TARGET_GRID_INDEX",
    "TRAJECTORY_AXIS_INDICES",
    "V4_5ContractError",
    "X_SUCCESS_TOLERANCE_NORMALIZED",
    "default_potential_flow_contract",
    "expected_field_rows",
    "expected_primary_trajectory_attempts",
    "expected_retained_refinement_attempts",
    "field_grid_indices",
    "flow_case_ids",
    "load_potential_flow_contract",
    "load_potential_flow_experiment",
    "policy_ids",
    "potential_flow_contract_digest",
    "potential_flow_experiment_digest",
    "potential_ids",
    "trajectory_start_indices",
    "validate_potential_flow_contract",
]
