"""Evaluate and verify exactly scheduled V4.7 population policy cells."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
    IntegratedCaseEvaluator,
    IntegratedTaskEvaluation,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    restore_population_arms,
)
from inequality_mechanisms.experiments.v4.population_cell_records import (
    pack_population_result,
    unpack_population_result,
)
from inequality_mechanisms.experiments.v4.population_measurement import (
    StageObserver,
    measure_stage,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_contract import (
    FAILURE_CODES,
)
from inequality_mechanisms.flows.records import TERMINAL_CODES
from inequality_mechanisms.mechanisms.operating_branch import OperatingBranch

_OUTCOME_SCHEMA = "v4.7.population_cell_outcome.v1"
_VALID_STATUS = {
    "planning": frozenset(("success", "unsolved")),
    "tracking": frozenset(FAILURE_CODES),
    "force": frozenset(("finite", "unbounded", "undefined", "invalid")),
    "flow": frozenset(TERMINAL_CODES),
}


class PopulationEvaluationError(ValueError):
    """A result is inconsistent with its frozen physical policy cell."""


class PopulationEvaluator:
    """Keep one live population pair and task in memory."""

    def __init__(
        self,
        bank: Mapping[str, Any],
        task_bank: Mapping[str, Any],
        *,
        config_digest: str,
        planning_enabled: bool,
        observer: StageObserver | None = None,
    ):
        self._pair_rows = {row["pair_id"]: row for row in bank["pairs"]}
        self.task_rows = {
            row["task_id"]: row
            for corpus in task_bank["banks"]
            for row in corpus["tasks"]
        }
        domain = bank["required_q_domain"]
        self._domain = CommonQDomain(tuple(domain["lower"]), tuple(domain["upper"]))
        self._bank_digest = str(task_bank["sha256"])
        self._config_digest = config_digest
        self._planning_enabled = planning_enabled
        self._observer = observer
        self._branch_ids: dict[tuple[str, str], str] = {}
        self._active_pair: tuple[str, PopulationLevel] | None = None
        self._case: IntegratedCaseEvaluator | None = None
        self._query: IntegratedTaskEvaluation | None = None

    def _prepare(self, cell: PopulationCell) -> IntegratedTaskEvaluation:
        identity = cell.pair_id, cell.level
        if self._active_pair != identity:
            self._query = None
            self._case = None
            with measure_stage(self._observer, "restore_pair_geometry"):
                arms = restore_population_arms(
                    self._pair_rows[cell.pair_id], domain=self._domain
                )
            self._branch_ids.update(
                {
                    (cell.pair_id, arm_id): arm.branch.branch_id
                    for arm_id, arm in arms.items()
                }
            )
            level = cell.level
            planning = None
            if self._planning_enabled:
                with measure_stage(
                    self._observer,
                    "cold_planning_lattice",
                    grid_n=level.planning_n,
                    edge_n_samples=level.edge_n_samples,
                ):
                    planning = build_integrated_planning_lattice(
                        arms,
                        self._domain,
                        n=level.planning_n,
                        edge_n_samples=level.edge_n_samples,
                        observer=self._observer,
                    )
            self._case = IntegratedCaseEvaluator(
                cell.pair_id,
                arms,
                planning,
                self._bank_digest,
                self._config_digest,
                tracking_dt=level.tracking_dt,
                flow_dt=level.flow_dt,
                observer=self._observer,
            )
            self._active_pair = identity
        if self._case is None:
            raise PopulationEvaluationError("the pair evaluator was not initialized")
        if self._query is None or self._query.task.task_id != cell.task_id:
            with measure_stage(self._observer, "prepare_physical_task"):
                self._query = self._case.prepare(self.task_rows[cell.task_id])
        return self._query

    def evaluate(self, cell: PopulationCell) -> tuple[dict[str, Any], dict[str, bytes]]:
        """Run the requested policy through the shared V4.6 numerical adapters."""
        query = self._prepare(cell)
        cell_id = cell.cell_id
        with measure_stage(self._observer, "evaluate_policy", policy_id=cell.policy_id):
            status, result = query.evaluate_cell(
                cell.arm_id,
                cell.column_id,
                cell.policy_id,
                run_id=cell_id,
                source_identity=cell.to_dict(),
            )
        with measure_stage(self._observer, "encode_cell_trajectory"):
            summary, inventory, blobs = pack_population_result(
                result, column=cell.column_id, cell_id=cell_id
            )
        return {
            "schema_version": _OUTCOME_SCHEMA,
            "cell_id": cell_id,
            "cell": cell.to_dict(),
            "status": status,
            "result": {**summary, "trajectory_inventory": inventory},
        }, blobs

    def validate(
        self,
        cell: PopulationCell,
        outcome: Mapping[str, Any],
        blobs: Mapping[str, bytes],
    ) -> None:
        witness = None
        if cell.column_id == "force":
            key = cell.pair_id, cell.arm_id
            if key not in self._branch_ids:
                definition = self._pair_rows[cell.pair_id]["branches"][cell.arm_id]
                self._branch_ids[key] = OperatingBranch.from_dict(definition).branch_id
            witness = self._branch_ids[key]
        load_population_result(
            cell,
            outcome,
            blobs,
            task_row=self.task_rows[cell.task_id],
            branch_id=witness,
        )


def _same_point(a: Sequence[float], b: Sequence[float]) -> bool:
    return len(a) == len(b) == 2 and math.dist(a, b) <= 1e-9


def _sample_times(samples: Sequence[Mapping[str, Any]], *, step: float) -> None:
    for index, sample in enumerate(samples):
        if sample["index"] != index or not math.isclose(
            sample["t"], index * step, rel_tol=0.0, abs_tol=1e-12
        ):
            raise PopulationEvaluationError("sample indices or time grid changed")


def _validate_plan(
    cell: PopulationCell,
    status: str,
    result: Mapping[str, Any],
    task: IntegratedMotionTask,
) -> None:
    if (
        status != result["status"]
        or result["grid_n"] != cell.level.planning_n
        or result["edge_n_samples"] != cell.level.edge_n_samples
    ):
        raise PopulationEvaluationError("planning status or resolution changed")
    trajectory = result["trajectory"]
    if status == "success":
        if (
            not trajectory["u"]
            or not _same_point(task.q_start, trajectory["q"][0])
            or not _same_point(task.q_goal, trajectory["q"][-1])
            or not _same_point(task.q_goal, result["reached_q"])
            or not math.isclose(
                math.fsum(
                    math.dist(a, b)
                    for a, b in zip(
                        trajectory["u"][:-1], trajectory["u"][1:], strict=True
                    )
                ),
                result["objective_cost"],
                rel_tol=1e-8,
                abs_tol=1e-8,
            )
        ):
            raise PopulationEvaluationError(
                "planning endpoints or actuator length changed"
            )
    elif trajectory is not None or result["objective_cost"] is not None:
        raise PopulationEvaluationError("failed planning has a retained optimum")


def _validate_tracking(
    cell: PopulationCell,
    status: str,
    result: Mapping[str, Any],
    task: IntegratedMotionTask,
) -> None:
    tracking = result["tracking"]
    identity = tracking["start_identity"]
    capability = result["terminal_velocity"]["capability"]
    if (
        tracking["run_id"] != cell.cell_id
        or tracking["mechanism_id"] != cell.arm_id
        or tracking["failure_code"] != status
        or tracking["dt"] != cell.level.tracking_dt
        or tracking["path_id"] != task.path_id
        or tracking["kp"] != 5.0
        or tracking["duration"] != 1.0
        or tracking["policy"]["damping"] != 0.05
        or tracking["policy"]["rate_policy"] != "uniform_scale"
        or identity["case_id"] != cell.pair_id
        or identity["physical_task_id"] != task.task_id
        or not _same_point(task.x_goal, tracking["start_x"])
        or not _same_point(task.q_goal, capability["q"])
        or not _same_point(task.direction, capability["directions"]["task"])
    ):
        raise PopulationEvaluationError(
            "tracking provenance or physical witness changed"
        )
    steps = tracking["steps"]
    _sample_times(steps, step=cell.level.tracking_dt)
    if not tracking["completed_steps"] <= len(steps) <= tracking["attempted_steps"]:
        raise PopulationEvaluationError("tracking sample count changed")
    if status == "ok" and (
        not steps
        or tracking["attempted_steps"] != tracking["completed_steps"]
        or tracking["final_t"] != tracking["duration"]
    ):
        raise PopulationEvaluationError("complete tracking outcome has a partial path")


def _validate_force(
    cell: PopulationCell,
    status: str,
    result: Mapping[str, Any],
    task: IntegratedMotionTask,
    branch_id: str | None,
) -> None:
    identity = result["witness_identity"]
    if (
        identity["case_or_pair_id"] != cell.pair_id
        or identity["task_id"] != cell.task_id
        or identity["arm_id"] != cell.arm_id
        or (branch_id is not None and identity["branch_id"] != branch_id)
        or result["directional_capacity"]["status"] != status
        or not _same_point(task.q_goal, result["q"])
        or not _same_point(task.x_goal, result["x"])
        or not _same_point(task.direction, result["direction"])
        or result["actuator_effort_limits"] != [1.0, 1.0]
    ):
        raise PopulationEvaluationError("force status or physical witness changed")


def _validate_flow(
    cell: PopulationCell,
    status: str,
    result: Mapping[str, Any],
    task: IntegratedMotionTask,
) -> None:
    spec = result["spec"]
    if (
        result["run_id"] != cell.cell_id
        or result["case_id"] != cell.pair_id
        or result["arm_id"] != cell.arm_id
        or status != result["terminal_code"]
        or result["policy_id"] != cell.policy_id
        or result["potential_id"] != "phi_x"
        or spec["source_identity"] != cell.to_dict()
        or spec["dt"] != cell.level.flow_dt
        or spec["horizon"] != 20.0
        or not _same_point(task.q_start, spec["start_q"])
        or not _same_point(task.q_goal, spec["q_goal"])
        or not _same_point(task.x_goal, spec["x_goal"])
    ):
        raise PopulationEvaluationError("flow provenance or physical witness changed")
    steps, states = result["steps"], result["states"]
    _sample_times(steps, step=cell.level.flow_dt)
    _sample_times(states, step=cell.level.flow_dt)
    if (
        len(steps) != result["attempted_steps"]
        or max(0, len(states) - 1) != result["completed_steps"]
        or (
            bool(states)
            and (
                states[-1]["t"] != result["final_t"]
                or states[-1]["x"] != result["final_x"]
            )
        )
    ):
        raise PopulationEvaluationError("flow path count or terminal position changed")


def load_population_result(
    cell: PopulationCell,
    outcome: Mapping[str, Any],
    blobs: Mapping[str, bytes],
    *,
    task_row: Mapping[str, Any],
    branch_id: str | None = None,
) -> dict[str, Any]:
    """Read and check a typed result against its frozen task and cell identity."""
    task = IntegratedMotionTask.from_bank_row(task_row)
    if (
        set(outcome) != {"schema_version", "cell_id", "cell", "status", "result"}
        or outcome["schema_version"] != _OUTCOME_SCHEMA
        or outcome["cell_id"] != cell.cell_id
        or outcome["cell"] != cell.to_dict()
        or task.task_id != cell.task_id
        or (cell.column_id, cell.policy_id) not in REQUIRED_POLICY_CELLS
        or outcome["status"] not in _VALID_STATUS[cell.column_id]
    ):
        raise PopulationEvaluationError("outcome does not match its frozen cell")
    status = outcome["status"]
    summary = dict(outcome["result"])
    inventory = summary.pop("trajectory_inventory")
    result = unpack_population_result(
        summary, inventory, blobs, column=cell.column_id, cell_id=cell.cell_id
    )
    if cell.column_id == "planning":
        _validate_plan(cell, status, result, task)
    elif cell.column_id == "tracking":
        _validate_tracking(cell, status, result, task)
    elif cell.column_id == "force":
        _validate_force(cell, status, result, task, branch_id)
    else:
        _validate_flow(cell, status, result, task)
    return result
