"""Supplementary V4.6 OMPL demonstration on the fixed physical task subset."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.benchmarks.ompl_process_worker_v4_2c import (
    PROBLEM_SOURCE_V4_6,
    invoke_ompl_worker,
    request_digest,
)
from inequality_mechanisms.core.constraints import ConstraintSet
from inequality_mechanisms.core.goals import ExactOutputGoal
from inequality_mechanisms.core.local_motion import InputLinearMotion, LocalMotion
from inequality_mechanisms.core.objectives import ActuatorTravelObjective
from inequality_mechanisms.core.problem import PlanningProblem
from inequality_mechanisms.core.scene import FreeSpaceScene
from inequality_mechanisms.core.state import PhysicalState
from inequality_mechanisms.experiments.span_cases import (
    generate_span_cases,
    realize_mounted_span_case,
)
from inequality_mechanisms.experiments.v4.integrated_calibration import (
    calibration_case_ids,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.ompl_planner_portfolio import (
    assert_calibration_selection,
    worker_request_for_row,
)
from inequality_mechanisms.experiments.v4.ompl_planner_portfolio_config import (
    CONTROL_PLANNER_IDS,
    DEFAULT_AUDIT_CONFIG_REL,
    load_ompl_portfolio_config,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized

DEMONSTRATION_TASKS_PER_BANK = 8


@dataclass(frozen=True, slots=True)
class _CommonQScene:
    free: FreeSpaceScene
    domain: CommonQDomain

    def state_is_valid(self, state: PhysicalState) -> bool:
        return self.domain.contains(state.q) and self.free.state_is_valid(state)

    def motion_is_valid(self, motion: LocalMotion) -> bool:
        if not (
            self.state_is_valid(motion.start)
            and self.state_is_valid(motion.end)
            and self.free.motion_is_valid(motion)
        ):
            return False
        return all(
            self.domain.contains(q) for q in motion.parameters.get("sample_q", ())
        )


def _demo_task_ids(bank: Mapping[str, Any]) -> tuple[str, ...]:
    result = tuple(
        task["task_id"]
        for corpus in bank["banks"]
        for task in corpus["tasks"][:DEMONSTRATION_TASKS_PER_BANK]
    )
    if result != tuple(
        f"{tag}_{i:03d}"
        for tag in ("neutral", "application")
        for i in range(DEMONSTRATION_TASKS_PER_BANK)
    ):
        raise ValueError("OMPL demonstration task subset differs from the frozen banks")
    return result


def iter_integrated_ompl_requests(
    task_bank: Mapping[str, Any], *, repo_root: Path = CANONICAL_REPO_ROOT
) -> Iterator[dict[str, Any]]:
    """Use inherited families, budgets, roles and repetitions on the new exact goals."""
    portfolio = load_ompl_portfolio_config(repo_root / DEFAULT_AUDIT_CONFIG_REL)
    assert_calibration_selection(portfolio, repo_root=repo_root)
    index = 0
    for case in calibration_case_ids(task_bank["geometry"]["case_ids"]):
        for task in _demo_task_ids(task_bank):
            for arm in FROZEN_MECHANISM_IDS:
                for spec in portfolio.enabled_required_planners():
                    control = (
                        spec.role == "control" or spec.planner_id in CONTROL_PLANNER_IDS
                    )
                    repetitions = 1 if control else int(portfolio.repetitions)
                    for repetition in range(repetitions):
                        request = worker_request_for_row(
                            portfolio,
                            case_id=case,
                            task_id=task,
                            mechanism=arm,
                            spec=spec,
                            repetition=repetition,
                            seed=int(portfolio.seed_base) + index,
                        )
                        request.update(
                            {
                                "problem_source": PROBLEM_SOURCE_V4_6,
                                "task_bank_digest": task_bank["sha256"],
                                "portfolio_config_digest": portfolio.digest(),
                            }
                        )
                        yield request
                        index += 1


def build_integrated_ompl_problem(request: Mapping[str, Any]) -> PlanningProblem:
    """Resolve the same certified start, exact Q goal and closed B inside the child."""
    bank = load_integrated_task_bank()
    if request.get("task_bank_digest") != bank["sha256"]:
        raise ValueError("OMPL request references another task bank")
    task_id = request.get("task_id")
    case_id = request.get("case_id")
    arm_id = request.get("mechanism")
    if (
        task_id not in _demo_task_ids(bank)
        or case_id not in calibration_case_ids(bank["geometry"]["case_ids"])
        or arm_id not in FROZEN_MECHANISM_IDS
    ):
        raise ValueError("OMPL request is outside the frozen demonstration subset")
    task = IntegratedMotionTask.from_bank_row(
        next(
            row
            for group in bank["banks"]
            for row in group["tasks"]
            if row["task_id"] == task_id
        )
    )
    registry = load_frozen_v3_6d_registry()
    case = next(row for row in generate_span_cases() if row.case_id == case_id)
    realized = realize_mounted_span_case(case, registry)
    arm = arms_for_realized(realized, L1=1.0, L2=1.0)[arm_id]
    robot = arm.robot
    candidates = robot.states_from_output(task.q_start)
    if len(candidates) != 1:
        raise ValueError("OMPL start has no unique certified realization")
    scene = _CommonQScene(FreeSpaceScene(robot), task.domain)
    start = candidates[0].state
    if not scene.state_is_valid(start):
        raise ValueError("OMPL start is outside the common Q domain")
    return PlanningProblem(
        robot=robot,
        scene=scene,
        start=start,
        goal=ExactOutputGoal(np.asarray(task.q_goal, dtype=np.float64)),
        path_constraints=ConstraintSet.empty(),
        local_motion=InputLinearMotion(robot),
        objective=ActuatorTravelObjective(),
    )


def run_integrated_ompl_request(
    request: Mapping[str, Any], *, repo_root: Path = CANONICAL_REPO_ROOT
) -> dict[str, Any]:
    """Isolate each native planner and retain a typed infrastructure disposition."""
    portfolio = load_ompl_portfolio_config(repo_root / DEFAULT_AUDIT_CONFIG_REL)
    if (
        request.get("problem_source") != PROBLEM_SOURCE_V4_6
        or request.get("portfolio_config_digest") != portfolio.digest()
    ):
        raise ValueError("OMPL request source or inherited portfolio mismatch")
    with TemporaryDirectory(prefix="v4-6-ompl-") as scratch:
        worker = invoke_ompl_worker(
            request,
            timeout_s=portfolio.child_timeout_s,
            work_dir=Path(scratch),
            cwd=repo_root,
        )
    return {
        "schema_version": "v4.6.integrated_ompl_demonstration.v1",
        "request_digest": request_digest(request),
        "request": dict(request),
        "worker": worker,
    }
