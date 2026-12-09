"""Fail-closed joins and paired contrasts for the four V4.6 columns."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from inequality_mechanisms.experiments.v4.integrated_application import TrialKey
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)

FOURBAR = "fourbar"
GEARBOX = "span_matched_gearbox"
_POLICIES = (
    ("planning", "dijkstra"),
    ("planning", "astar"),
    ("tracking", "dls_0_05_uniform_scale"),
    ("force", "unit_task_direction"),
    ("flow", "u_euclidean"),
    ("flow", "q_euclidean"),
    ("flow", "u_covariant_q_control"),
)


class IntegratedJoinError(ValueError):
    """A result is missing, duplicated or bound to the wrong physical task."""


def _number(value: Any, label: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise IntegratedJoinError(f"{label} must be finite")
    return float(value)


def _key(record: Mapping[str, Any]) -> TrialKey:
    fields = (
        "bank_digest",
        "task_id",
        "case_or_pair_id",
        "arm_id",
        "column_id",
        "policy_id",
        "config_digest",
    )
    values: list[str] = []
    for field in fields:
        value = record.get(field)
        if not isinstance(value, str) or not value:
            raise IntegratedJoinError("trial identity is incomplete")
        values.append(value)
    return TrialKey(*values)


def _index(
    records: Sequence[Mapping[str, Any]],
    *,
    bank_digest: str,
    config_digest: str,
    task_id: str,
    case_or_pair_id: str,
) -> dict[tuple[str, str, str], Mapping[str, Any]]:
    indexed: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for record in records:
        key = _key(record)
        identity = (
            key.bank_digest,
            key.config_digest,
            key.task_id,
            key.case_or_pair_id,
        )
        if identity != (bank_digest, config_digest, task_id, case_or_pair_id):
            raise IntegratedJoinError(
                "wrong bank, task, case or configuration in paired result"
            )
        if (
            record.get("schema_version") != "v4.6.integrated_trial.v1"
            or record.get("trial_id") != key.trial_id
        ):
            raise IntegratedJoinError(
                "trial schema or digest does not bind the retained result"
            )
        selector = (key.arm_id, key.column_id, key.policy_id)
        if selector in indexed:
            raise IntegratedJoinError("duplicate arm/column/policy attempt")
        indexed[selector] = record
    if set(indexed) != {
        (arm, column, policy)
        for arm in FROZEN_MECHANISM_IDS
        for column, policy in _POLICIES
    }:
        raise IntegratedJoinError(
            "the exact three-arm seven-policy matrix is incomplete"
        )
    return indexed


def _check_witness(
    *, task: IntegratedMotionTask, record: Mapping[str, Any], arm_id: str, column: str
) -> None:
    result = record["result"]
    if column == "planning":
        if record["status"] == "success":
            q_start = result["trajectory"]["q"][0]
            q_goal = result["reached_q"]
        else:
            return
    elif column == "tracking":
        tracking = result["tracking"]
        if tracking["mechanism_id"] != arm_id or tracking["path_id"] != task.path_id:
            raise IntegratedJoinError("tracking arm or common path changed")
        if tracking["start_identity"]["physical_task_id"] != task.task_id:
            raise IntegratedJoinError("tracking task provenance changed")
        velocity = result["terminal_velocity"]["capability"]
        q_start = q_goal = velocity["q"]
        if math.dist(task.x_goal, tracking["start_x"]) > 1e-9:
            raise IntegratedJoinError("tracking starts at the wrong physical witness")
        if math.dist(task.direction, velocity["directions"]["task"]) > 1e-12:
            raise IntegratedJoinError("terminal velocity direction changed")
    elif column == "force":
        q_start = q_goal = result["q"]
        identity = result["witness_identity"]
        if (
            identity["case_or_pair_id"] != record["case_or_pair_id"]
            or identity["task_id"] != task.task_id
            or identity["arm_id"] != arm_id
        ):
            raise IntegratedJoinError(
                "force witness belongs to another case, task or arm"
            )
        if math.dist(task.direction, result["direction"]) > 1e-12:
            raise IntegratedJoinError("force direction changed")
    else:
        specification = result["spec"]
        if specification["source_identity"] != _key(record).to_dict():
            raise IntegratedJoinError("flow source identity changed")
        if math.dist(task.x_goal, specification["x_goal"]) > 1e-9:
            raise IntegratedJoinError("flow goal is not the common Cartesian target")
        q_start, q_goal = specification["start_q"], specification["q_goal"]
    expected_start = task.q_goal if column in ("tracking", "force") else task.q_start
    if (
        math.dist(expected_start, q_start) > 1e-9
        or math.dist(task.q_goal, q_goal) > 1e-9
    ):
        raise IntegratedJoinError("column record references the wrong mounted Q")


def _metric(
    record: Mapping[str, Any], *, task: IntegratedMotionTask, column: str
) -> tuple[float | None, bool]:
    status = record["status"]
    result = record["result"]
    if column == "planning":
        succeeded = status == "success"
        diagonal = math.dist(task.domain.lower, task.domain.upper)
        return (
            _number(result["objective_cost"], "planning actuator cost") / diagonal
            if succeeded
            else None,
            succeeded,
        )
    if column == "tracking":
        succeeded = status == "ok"
        rms = result["tracking"]["metrics"]["rms_cartesian_error"]
        return _number(
            rms, "tracking RMS"
        ) / task.length_scale if succeeded else None, succeeded
    if column == "force":
        capacity = result["directional_capacity"]
        utilization = _number(
            result["unit_force_peak_effort_utilization"], "unit-force effort"
        )
        defined = capacity["status"] in ("finite", "unbounded")
        feasible = defined and utilization <= 1.0
        value = (
            _number(capacity["value"], "finite force capacity")
            if status == "finite"
            else None
        )
        return math.log(value) if value is not None and value > 0.0 else None, feasible
    succeeded = status == "success"
    horizon = _number(result["spec"]["horizon"], "flow horizon")
    if horizon <= 0.0:
        raise IntegratedJoinError("flow horizon must be positive")
    return (
        _number(result["final_t"], "flow convergence time") / horizon
        if succeeded
        else None,
        succeeded,
    )


def join_integrated_task(
    records: Sequence[Mapping[str, Any]],
    *,
    task_row: Mapping[str, Any],
    bank_digest: str,
    config_digest: str,
    case_or_pair_id: str,
) -> dict[str, Any]:
    """Join one physical task's full policy inventory and retain discordance."""
    task = IntegratedMotionTask.from_bank_row(task_row)
    indexed = _index(
        records,
        bank_digest=bank_digest,
        config_digest=config_digest,
        task_id=task.task_id,
        case_or_pair_id=case_or_pair_id,
    )
    per_policy: list[dict[str, Any]] = []
    for column, policy in _POLICIES:
        per_arm: dict[str, Any] = {}
        for arm in FROZEN_MECHANISM_IDS:
            record = indexed[arm, column, policy]
            _check_witness(task=task, record=record, arm_id=arm, column=column)
            value, success = _metric(record, task=task, column=column)
            per_arm[arm] = {
                "trial_id": record["trial_id"],
                "status": record["status"],
                "value": value,
                "success": success,
            }
        left, right = per_arm[FOURBAR], per_arm[GEARBOX]
        continuous = (
            None
            if left["value"] is None or right["value"] is None
            else left["value"] - right["value"]
        )
        per_policy.append(
            {
                "column_id": column,
                "policy_id": policy,
                "arms": per_arm,
                "paired_continuous_contrast": continuous,
                "paired_success_contrast": int(left["success"]) - int(right["success"]),
            }
        )
    tracking = [
        indexed[arm, "tracking", "dls_0_05_uniform_scale"]["result"]["tracking"]
        for arm in FROZEN_MECHANISM_IDS
    ]
    reference_ids = (
        "scale_anchor_mechanism",
        "scaling_mode",
        "reference_isotropic_speed",
        "reference_speed",
        "path_id",
        "duration",
    )
    reference = {name: tracking[0][name] for name in reference_ids}
    if (
        reference["scale_anchor_mechanism"] != "identity_on_shared_q"
        or reference["scaling_mode"] != "common_physical"
        or any(
            {name: result[name] for name in reference_ids} != reference
            for result in tracking
        )
    ):
        raise IntegratedJoinError("tracking physical reference differs across arms")
    return {
        "schema_version": "v4.6.integrated_paired_task.v1",
        "bank_id": task_row["bank_id"],
        "bank_digest": bank_digest,
        "config_digest": config_digest,
        "case_or_pair_id": case_or_pair_id,
        "task_id": task.task_id,
        "task_weight": task_row["weight"],
        "policies": per_policy,
    }


def summarize_integrated_bank(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Report policy strata with separate status and defined-pair populations."""
    if not rows:
        raise IntegratedJoinError("cannot summarize an empty bank")
    scopes = {
        (row["bank_id"], row["bank_digest"], row["config_digest"]) for row in rows
    }
    if len(scopes) != 1:
        raise IntegratedJoinError(
            "comparative summaries cannot pool banks or configurations"
        )
    unique = {(row["case_or_pair_id"], row["task_id"]) for row in rows}
    if len(unique) != len(rows):
        raise IntegratedJoinError("duplicate paired case/task")
    output: list[dict[str, Any]] = []
    for index, (column, policy) in enumerate(_POLICIES):
        retained = [row["policies"][index] for row in rows]
        if any(
            (row["column_id"], row["policy_id"]) != (column, policy) for row in retained
        ):
            raise IntegratedJoinError(
                "policy sequence differs from the required matrix"
            )
        defined = [
            row["paired_continuous_contrast"]
            for row in retained
            if row["paired_continuous_contrast"] is not None
        ]
        outcomes = Counter(
            f"{int(row['arms'][FOURBAR]['success'])}{int(row['arms'][GEARBOX]['success'])}"
            for row in retained
        )
        output.append(
            {
                "column_id": column,
                "policy_id": policy,
                "n_attempted_pairs": len(retained),
                "n_defined_pairs": len(defined),
                "n_joint_success": outcomes["11"],
                "n_fourbar_only_success": outcomes["10"],
                "n_gearbox_only_success": outcomes["01"],
                "n_joint_failure": outcomes["00"],
                "conditional_mean_contrast": math.fsum(defined) / len(defined)
                if defined
                else None,
                "unconditional_success_contrast": math.fsum(
                    row["paired_success_contrast"] for row in retained
                )
                / len(retained),
                "per_arm_status_counts": {
                    arm: dict(
                        sorted(
                            Counter(
                                row["arms"][arm]["status"] for row in retained
                            ).items()
                        )
                    )
                    for arm in FROZEN_MECHANISM_IDS
                },
            }
        )
    return {
        "schema_version": "v4.6.integrated_bank_summary.v1",
        "bank_id": rows[0]["bank_id"],
        "bank_digest": rows[0]["bank_digest"],
        "config_digest": rows[0]["config_digest"],
        "policies": output,
    }
