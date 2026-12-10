"""One four-column query for V4.6 deterministic cases and V4.7 pairs."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    IDENTITY_ARM,
    TRACKING_SPEED_FACTOR,
    IntegratedMotionTask,
    boundary_scope,
    load_integrated_tracking_reference,
    run_integrated_flow,
    run_integrated_tracking,
    snapshot_at_shared_q,
    terminal_force,
    terminal_velocity,
)
from inequality_mechanisms.experiments.v4.integrated_planning import (
    IntegratedPlanningLattice,
    solve_integrated_planning,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.flows.records import PolicyId

_COLUMN_POLICY = {
    "planning": ("dijkstra", "astar"),
    "tracking": ("dls_0_05_uniform_scale",),
    "force": ("unit_task_direction",),
    "flow": ("u_euclidean", "q_euclidean", "u_covariant_q_control"),
}
REQUIRED_POLICY_CELLS = tuple(
    (column, policy)
    for column, policies in _COLUMN_POLICY.items()
    for policy in policies
)
_FLOW_POLICY_IDS: tuple[PolicyId, ...] = (
    "u_euclidean",
    "q_euclidean",
    "u_covariant_q_control",
)


class IntegratedApplicationError(ValueError):
    """A case, task, policy, or retained result cannot be joined exactly."""


@dataclass(frozen=True, slots=True)
class TrialKey:
    """Stable identity shared between child records and the joined envelope."""

    bank_digest: str
    task_id: str
    case_or_pair_id: str
    arm_id: str
    column_id: str
    policy_id: str
    config_digest: str

    def to_dict(self) -> dict[str, str]:
        return {
            "bank_digest": self.bank_digest,
            "task_id": self.task_id,
            "case_or_pair_id": self.case_or_pair_id,
            "arm_id": self.arm_id,
            "column_id": self.column_id,
            "policy_id": self.policy_id,
            "config_digest": self.config_digest,
        }

    @property
    def trial_id(self) -> str:
        return hashlib.sha256(
            strict_json(self.to_dict(), indent=None).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class IntegratedAttempt:
    key: TrialKey
    status: str
    result: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "v4.6.integrated_trial.v1",
            "trial_id": self.key.trial_id,
            **self.key.to_dict(),
            "status": self.status,
            "result": dict(self.result),
        }


@dataclass(frozen=True, slots=True)
class ArmTaskEnvelope:
    """All seven required policy attempts and the direct planning reference."""

    bank_id: str
    task_weight: float
    attempts: tuple[IntegratedAttempt, ...]
    direct_reference: Mapping[str, Any]

    def __post_init__(self) -> None:
        expected = {
            (column, policy)
            for column, policies in _COLUMN_POLICY.items()
            for policy in policies
        }
        actual = {(child.key.column_id, child.key.policy_id) for child in self.attempts}
        if len(self.attempts) != len(expected) or actual != expected:
            raise IntegratedApplicationError("missing or duplicate column/policy cell")
        prefix = {
            (
                key.bank_digest,
                key.task_id,
                key.case_or_pair_id,
                key.arm_id,
                key.config_digest,
            )
            for key in (child.key for child in self.attempts)
        }
        if len(prefix) != 1:
            raise IntegratedApplicationError(
                "policy cells mix bank, task, case, arm, or config"
            )

    def to_dict(self) -> dict[str, Any]:
        key = self.attempts[0].key
        return {
            "schema_version": "v4.6.integrated_envelope.v1",
            "bank_digest": key.bank_digest,
            "bank_id": self.bank_id,
            "task_weight": self.task_weight,
            "task_id": key.task_id,
            "case_or_pair_id": key.case_or_pair_id,
            "arm_id": key.arm_id,
            "config_digest": key.config_digest,
            "direct_planning_reference": dict(self.direct_reference),
            "columns": {
                column: [
                    {
                        "trial_id": attempt.key.trial_id,
                        "policy_id": attempt.key.policy_id,
                        "status": attempt.status,
                    }
                    for attempt in self.attempts
                    if attempt.key.column_id == column
                ]
                for column in _COLUMN_POLICY
            },
        }


@dataclass(frozen=True, slots=True)
class IntegratedCaseEvaluator:
    """Reuse case geometry and planning lattice across task queries."""

    case_or_pair_id: str
    arms: Mapping[str, AtlasArm]
    planning: IntegratedPlanningLattice
    bank_digest: str
    config_digest: str
    flow_dt: float
    tracking_dt: float = 0.01

    def __post_init__(self) -> None:
        if set(self.arms) != set(FROZEN_MECHANISM_IDS):
            raise IntegratedApplicationError("expected all three named arms")
        for digest in (self.bank_digest, self.config_digest):
            if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise IntegratedApplicationError(
                    "expected a full semantic SHA-256 digest"
                )
        if not self.case_or_pair_id:
            raise IntegratedApplicationError("case or pair identity is required")

    def _key(
        self, task_id: str, arm_id: str, column_id: str, policy_id: str
    ) -> TrialKey:
        return TrialKey(
            self.bank_digest,
            task_id,
            self.case_or_pair_id,
            arm_id,
            column_id,
            policy_id,
            self.config_digest,
        )

    def evaluate(
        self, task_row: Mapping[str, Any], *, include_step_records: bool = True
    ) -> Iterator[ArmTaskEnvelope]:
        """Run all required cells for a validated physical bank task."""
        task = IntegratedMotionTask.from_bank_row(task_row)
        planning = solve_integrated_planning(self.arms, self.planning, task)
        reference = load_integrated_tracking_reference()
        identity_goal = snapshot_at_shared_q(
            self.arms[IDENTITY_ARM].robot, q=task.q_goal, x=task.x_goal
        )
        identity_velocity = terminal_velocity(task, identity_goal)
        identity_iso = float(identity_velocity["capability"]["isotropic_speed"])
        for arm_id in FROZEN_MECHANISM_IDS:
            arm = self.arms[arm_id]
            arm_plan = planning["arms"][arm_id]
            attempts = [
                IntegratedAttempt(
                    self._key(task.task_id, arm_id, "planning", policy),
                    arm_plan[policy]["status"],
                    {
                        **arm_plan[policy],
                        "grid_n": planning["grid_n"],
                        "edge_n_samples": planning["edge_n_samples"],
                        "base_candidate_topology_digest": planning[
                            "base_candidate_topology_digest"
                        ],
                        "base_admitted_topology_digest": planning[
                            "base_admitted_topology_digest"
                        ],
                        "shared_attachments": planning["shared_attachments"],
                        "rejected_query_attachments": planning[
                            "rejected_query_attachments"
                        ],
                    },
                )
                for policy in _COLUMN_POLICY["planning"]
            ]
            goal = (
                identity_goal
                if arm_id == IDENTITY_ARM
                else snapshot_at_shared_q(arm.robot, q=task.q_goal, x=task.x_goal)
            )
            tracking_key = self._key(
                task.task_id, arm_id, "tracking", _COLUMN_POLICY["tracking"][0]
            )
            tracking = run_integrated_tracking(
                arm.robot,
                task,
                goal,
                arm_id=arm_id,
                case_id=self.case_or_pair_id,
                run_id=tracking_key.trial_id,
                identity_isotropic_speed=identity_iso,
                reference=reference,
                dt=self.tracking_dt,
            )
            attempts.append(
                IntegratedAttempt(
                    tracking_key,
                    tracking.failure_code,
                    {
                        "terminal_velocity": identity_velocity
                        if arm_id == IDENTITY_ARM
                        else terminal_velocity(task, goal),
                        "reference_speed_factor": TRACKING_SPEED_FACTOR,
                        "boundary_scope": boundary_scope(
                            tracking.failure_code, tracking.failure_message
                        ),
                        "tracking": tracking.to_dict(
                            include_steps=include_step_records
                        ),
                    },
                )
            )
            force = {
                **terminal_force(task, goal),
                "witness_identity": {
                    "case_or_pair_id": self.case_or_pair_id,
                    "task_id": task.task_id,
                    "arm_id": arm_id,
                    "branch_id": arm.branch.branch_id,
                },
            }
            attempts.append(
                IntegratedAttempt(
                    self._key(
                        task.task_id, arm_id, "force", _COLUMN_POLICY["force"][0]
                    ),
                    str(force["directional_capacity"]["status"]),
                    force,
                )
            )
            start = snapshot_at_shared_q(arm.robot, q=task.q_start, x=task.x_start)
            for policy in _FLOW_POLICY_IDS:
                flow_key = self._key(task.task_id, arm_id, "flow", policy)
                flow = run_integrated_flow(
                    arm.robot,
                    task,
                    start,
                    arm_id=arm_id,
                    case_id=self.case_or_pair_id,
                    run_id=flow_key.trial_id,
                    policy_id=policy,
                    source_identity=flow_key.to_dict(),
                    dt=self.flow_dt,
                )
                attempts.append(
                    IntegratedAttempt(
                        flow_key,
                        flow.terminal_code,
                        {
                            **flow.to_dict(
                                include_states=include_step_records,
                                include_steps=include_step_records,
                            ),
                            "boundary_scope": boundary_scope(
                                flow.terminal_code, flow.terminal_message
                            ),
                        },
                    )
                )
            yield ArmTaskEnvelope(
                str(task_row["bank_id"]),
                float(task_row["weight"]),
                tuple(attempts),
                arm_plan["direct_output_linear"],
            )
