"""Real certified controls for the V4.6 common-witness adapters."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_motion import (
    IDENTITY_ARM,
    CommonQDomain,
    IntegratedMotionTask,
    boundary_scope,
    load_integrated_tracking_reference,
    run_integrated_flow,
    run_integrated_tracking,
    snapshot_at_shared_q,
    terminal_force,
    terminal_velocity,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    load_effective_tracking_contract,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R


@pytest.fixture(scope="module")
def case_arms():
    case = realize_mounted_cases(load_frozen_v3_6d_registry())[0]
    return case.case.case_id, arms_for_realized(case, L1=1.0, L2=1.0)


def _task(q_start=(0.21, 0.26), q_goal=(0.21, 0.25)):
    fk = Planar2R()
    return IntegratedMotionTask.from_bank_row(
        {
            "task_id": "fixture_000",
            "q_start": list(q_start),
            "q_goal": list(q_goal),
            "x_start": fk.forward(q_start).tolist(),
            "x_goal": fk.forward(q_goal).tolist(),
            "direction": [0.0, 1.0],
            "path_id": "circle_ccw",
            "length_scale": 2.0,
            "required_q_domain": {"lower": [-0.66, -0.66], "upper": [0.66, 0.66]},
        }
    )


def test_same_physical_reference_and_distinct_u_realizations(case_arms):
    case_id, arms = case_arms
    task = _task()
    goals = {
        name: snapshot_at_shared_q(arm.robot, q=task.q_goal, x=task.x_goal)
        for name, arm in arms.items()
    }
    iso = terminal_velocity(task, goals[IDENTITY_ARM])["capability"]["isotropic_speed"]
    ref = load_integrated_tracking_reference()
    assert (
        load_effective_tracking_contract()["v4_406"]["scaling"]["common_physical"][
            "factor"
        ]
        == 1.0
    )
    runs = {
        name: run_integrated_tracking(
            arm.robot,
            task,
            goals[name],
            arm_id=name,
            case_id=case_id,
            run_id=f"track/{name}",
            identity_isotropic_speed=iso,
            reference=ref,
        )
        for name, arm in arms.items()
    }
    assert len({item.spec.start_u for item in runs.values()}) > 1
    for item in runs.values():
        assert item.reference_provenance["reference_speed"] == 0.25 * iso
        assert item.reference_provenance["reference_isotropic_speed"] == iso
        assert item.steps[0].x_ref == task.x_goal
        assert item.steps[0].tracking_error == pytest.approx((0.0, 0.0), abs=1e-9)
    assert len({item.steps[1].x_ref for item in runs.values()}) == 1


def test_force_capacity_and_raw_demand_at_rank_loss(case_arms):
    _, arms = case_arms
    robot = arms[IDENTITY_ARM].robot
    task = replace(_task(q_goal=(0.0, 0.0)), direction=(1.0, 0.0))
    snapshot = snapshot_at_shared_q(robot, q=task.q_goal, x=task.x_goal)
    force = terminal_force(task, snapshot)
    velocity = terminal_velocity(task, snapshot)
    assert force["directional_capacity"]["status"] == "unbounded"
    assert force["unit_force_actuator_effort"] == [0.0, 0.0]
    assert velocity["raw_unit_velocity_demand"]["status"] == "exact_unavailable"
    strict_json({"force": force, "velocity": velocity})


def test_flow_shared_boundary_is_distinct_from_certified_branch(case_arms):
    case_id, arms = case_arms
    task = replace(
        _task(q_start=(0.22, 0.25), q_goal=(0.20, 0.0)),
        domain=CommonQDomain((0.20, 0.0), (0.23, 0.26)),
    )
    robot = arms[IDENTITY_ARM].robot
    start = snapshot_at_shared_q(robot, q=task.q_start, x=task.x_start)
    result = run_integrated_flow(
        robot,
        task,
        start,
        arm_id=IDENTITY_ARM,
        case_id=case_id,
        run_id="flow/identity",
        policy_id="q_euclidean",
        source_identity={"fixture": True},
        dt=0.01,
    )
    assert result.terminal_code == "domain_boundary_exit"
    assert (
        boundary_scope(result.terminal_code, result.terminal_message)
        == "common_q_domain"
    )
    assert task.domain.contains(result.final_q)
    assert result.terminal_event.attempted_q is not None
    assert not task.domain.contains(result.terminal_event.attempted_q)
    lo, hi = (
        robot.branch.certificate.output_lower,
        robot.branch.certificate.output_upper,
    )
    assert np.all(np.asarray(lo) < result.terminal_event.attempted_q)
    assert np.all(np.asarray(hi) > result.terminal_event.attempted_q)
