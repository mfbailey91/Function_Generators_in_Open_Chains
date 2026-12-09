"""V4-406 stateful runner, boundary, rank, and Euler controls."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pytest
from numpy.typing import ArrayLike

from inequality_mechanisms.experiments.v4.velocity_tracking import (
    iter_tracking_run_specs,
    load_tracking_starts,
    run_tracking_scope,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    load_velocity_tracking_experiment,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    PRIMARY_MODE,
    load_effective_tracking_contract,
)
from inequality_mechanisms.tracking.cartesian import (
    TrackingBoundaryExit,
    TrackingPolicy,
    TrackingRunSpec,
    assess_tracking_refinement,
    documented_tracking_policies,
    run_cartesian_tracking,
)
from inequality_mechanisms.transmission_geometry.differential import rank_report
from inequality_mechanisms.transmission_geometry.snapshot import (
    METRIC_STATUS_AVAILABLE,
    KinematicGeometrySnapshot,
)


def _snapshot(u: ArrayLike, jacobian: ArrayLike) -> KinematicGeometrySnapshot:
    u_arr = np.asarray(u, dtype=np.float64)
    j = np.asarray(jacobian, dtype=np.float64)
    identity = np.eye(2, dtype=np.float64)
    x = j @ u_arr
    return KinematicGeometrySnapshot(
        u=tuple(float(v) for v in u_arr),
        q=tuple(float(v) for v in u_arr),
        x=tuple(float(v) for v in x),
        j_u_to_q=((1.0, 0.0), (0.0, 1.0)),
        j_q_to_x=tuple(tuple(float(v) for v in row) for row in j),
        j_u_to_x=tuple(tuple(float(v) for v in row) for row in j),
        rank_u_to_q=rank_report(identity),
        rank_q_to_x=rank_report(j),
        rank_u_to_x=rank_report(j),
        actuator_weight=((1.0, 0.0), (0.0, 1.0)),
        actuator_metric_on_q=((1.0, 0.0), (0.0, 1.0)),
        mobility_on_q=((1.0, 0.0), (0.0, 1.0)),
        mobility_on_x=tuple(tuple(float(v) for v in row) for row in j @ j.T),
        metric_status=METRIC_STATUS_AVAILABLE,
        provenance={"fixture": "constant_linear"},
    )


@dataclass(frozen=True)
class LinearPlant:
    jacobian: tuple[tuple[float, float], tuple[float, float]]
    bound: float | None = None

    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        u_arr = np.asarray(u, dtype=np.float64)
        if self.bound is not None and np.any(np.abs(u_arr) > self.bound + 1e-14):
            raise TrackingBoundaryExit(
                "synthetic mounted box exit",
                attempted_u=u_arr.tolist(),
                attempted_q=u_arr.tolist(),
            )
        return _snapshot(u_arr, self.jacobian)


@dataclass(frozen=True)
class NonlinearPlant:
    """x=(u0+u0^2/2,u1), so the raw current Jacobian must change."""

    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        u_arr = np.asarray(u, dtype=np.float64)
        j = np.asarray([[1.0 + u_arr[0], 0.0], [0.0, 1.0]])
        snap = _snapshot(u_arr, j)
        x = (float(u_arr[0] + 0.5 * u_arr[0] ** 2), float(u_arr[1]))
        return replace(
            snap,
            x=x,
            provenance={"fixture": "nonlinear_current_jacobian"},
        )


def _spec(
    *,
    policy: TrackingPolicy | None = None,
    path_id: str = "axis_x",
    speed: float = 0.2,
    dt: float = 0.01,
    start_x: tuple[float, float] = (0.0, 0.0),
    run_id: str = "fixture",
) -> TrackingRunSpec:
    return TrackingRunSpec(
        run_id=run_id,
        mechanism_id="identity_on_shared_q",
        mode=PRIMARY_MODE,
        path_id=path_id,
        start_identity={
            "case_id": "fixture_case",
            "q_sample_id": "fixture_q",
            "grid_index": [1, 2],
        },
        start_u=(0.0, 0.0),
        start_x=start_x,
        isotropic_speeds={"identity_on_shared_q": speed},
        policy=policy
        or TrackingPolicy(ik_policy="exact", rate_policy="report_only", damping=None),
        dt=dt,
    )


def _run(plant: object, spec: TrackingRunSpec):
    return run_cartesian_tracking(
        plant,  # type: ignore[arg-type]
        spec,
        load_effective_tracking_contract(),
    )


def test_documented_factorial_has_ten_unique_policy_rows() -> None:
    policies = documented_tracking_policies()
    assert len(policies) == 10
    assert len({policy.policy_id for policy in policies}) == 10
    assert sum(policy.ik_policy == "damped_least_squares" for policy in policies) == 6


@pytest.mark.parametrize(
    "jacobian",
    [
        ((1.0, 0.0), (0.0, 1.0)),
        ((2.0, 0.0), (0.0, 0.5)),
        ((0.0, -1.0), (1.0, 0.0)),
    ],
)
def test_exact_segment_tracks_constant_full_rank_maps(
    jacobian: tuple[tuple[float, float], tuple[float, float]],
) -> None:
    result = _run(LinearPlant(jacobian), _spec())
    assert result.failure_code == "ok"
    assert result.completed_steps == 100
    assert result.final_x == pytest.approx((0.2, 0.0), abs=2e-12)
    assert result.peak_cartesian_error < 2e-12
    assert result.initial_command_jump > 0.0
    assert result.command_continuity_max_delta_u_dot >= result.initial_command_jump


def test_every_result_retains_required_reference_provenance() -> None:
    plant = LinearPlant(((1.0, 0.0), (0.0, 1.0)))
    segment = _run(plant, _spec(speed=0.2)).to_dict()
    assert segment["scale_anchor_mechanism"] == "identity_on_shared_q"
    assert segment["reference_isotropic_speed"] == pytest.approx(0.2)
    assert segment["reference_speed"] == pytest.approx(0.2)
    assert segment["path_length"] == pytest.approx(0.2)
    assert segment["circle_radius"] is None

    circle = _run(plant, _spec(path_id="circle_ccw", speed=0.2)).to_dict()
    assert circle["circle_radius"] == pytest.approx(0.2 / (2.0 * np.pi))

    unavailable = _run(plant, _spec(speed=0.0)).to_dict()
    assert unavailable["failure_code"] == "path_undefined"
    assert unavailable["scale_anchor_mechanism"] == "identity_on_shared_q"
    for key in (
        "reference_isotropic_speed",
        "reference_speed",
        "path_length",
        "circle_radius",
    ):
        assert unavailable[key] is None


def test_circle_refinement_has_first_order_euler_behavior() -> None:
    plant = LinearPlant(((1.0, 0.0), (0.0, 1.0)))
    coarse = _run(plant, _spec(path_id="circle_ccw", dt=0.01, run_id="c"))
    half = _run(plant, _spec(path_id="circle_ccw", dt=0.005, run_id="h"))
    quarter = _run(plant, _spec(path_id="circle_ccw", dt=0.0025, run_id="q"))
    check = assess_tracking_refinement(coarse, half, quarter, expected_first_order=True)
    assert check["failure_status_stable"] is True
    assert check["first_order_pass"] is True
    assert 1.5 <= check["successive_error_ratio"] <= 2.5


def test_refinement_rejects_cross_start_and_cross_reference_triplets() -> None:
    plant = LinearPlant(((1.0, 0.0), (0.0, 1.0)))
    coarse = _run(plant, _spec(path_id="circle_ccw", dt=0.01, run_id="c"))
    half = _run(plant, _spec(path_id="circle_ccw", dt=0.005, run_id="h"))
    quarter = _run(plant, _spec(path_id="circle_ccw", dt=0.0025, run_id="q"))

    changed_start = replace(
        half,
        spec=replace(
            half.spec,
            start_identity={
                "case_id": "other_case",
                "q_sample_id": "fixture_q",
                "grid_index": [1, 2],
            },
        ),
    )
    with pytest.raises(ValueError, match="same retained task"):
        assess_tracking_refinement(coarse, changed_start, quarter)

    changed_reference = replace(
        half,
        reference_provenance={**half.reference_provenance, "reference_speed": 999.0},
    )
    with pytest.raises(ValueError, match="same retained task"):
        assess_tracking_refinement(coarse, changed_reference, quarter)


def test_dls_has_nonzero_feedback_and_residual_controls() -> None:
    result = _run(
        LinearPlant(((1.0, 0.0), (0.0, 1.0))),
        _spec(
            policy=TrackingPolicy(
                ik_policy="damped_least_squares",
                rate_policy="report_only",
                damping=0.2,
            )
        ),
    )
    assert result.failure_code == "ok"
    assert result.residual_norm_before_scale > 0.0
    assert result.peak_cartesian_error > 0.0
    assert any(np.linalg.norm(step.tracking_error) > 0.0 for step in result.steps[1:])


def test_rate_infeasible_report_and_uniform_scaling_remain_distinct() -> None:
    plant = LinearPlant(((1.0, 0.0), (0.0, 1.0)))
    report = _run(plant, _spec(speed=2.0))
    scaled = _run(
        plant,
        _spec(
            speed=2.0,
            policy=TrackingPolicy(
                ik_policy="exact", rate_policy="uniform_scale", damping=None
            ),
        ),
    )
    assert report.failure_code == "ok"
    assert report.diagnostic_counts["rate_infeasible_report_only"] > 0
    assert report.peak_rate_utilization_commanded > 1.0
    assert scaled.failure_code == "ok"
    assert scaled.peak_rate_utilization_commanded <= 1.0 + 1e-12
    assert scaled.residual_norm_after_scale > 0.0
    assert scaled.peak_cartesian_error > report.peak_cartesian_error


def test_rank_loss_is_typed_for_exact_and_projected_for_minimum_norm() -> None:
    plant = LinearPlant(((1.0, 0.0), (0.0, 0.0)))
    exact = _run(plant, _spec())
    minimum_norm = _run(
        plant,
        _spec(
            policy=TrackingPolicy(
                ik_policy="minimum_norm", rate_policy="report_only", damping=None
            )
        ),
    )
    assert exact.failure_code == "exact_unavailable"
    assert exact.completed_steps == 0
    assert minimum_norm.failure_code == "ok"
    assert minimum_norm.final_x == pytest.approx((0.2, 0.0), abs=2e-12)


def test_boundary_exit_retains_rejected_step_without_clipping() -> None:
    result = _run(
        LinearPlant(((1.0, 0.0), (0.0, 1.0)), bound=0.055),
        _spec(speed=0.2),
    )
    assert result.failure_code == "domain_boundary_exit"
    assert result.terminal_event is not None
    attempted = result.terminal_event["attempted_u"]
    assert attempted[0] > 0.055
    assert result.final_u[0] <= 0.055
    assert result.completed_steps < result.attempted_steps
    assert result.final_t == pytest.approx(result.completed_steps * result.spec.dt)


def test_runner_recomputes_current_jacobian_every_step() -> None:
    result = _run(NonlinearPlant(), _spec(speed=0.1))
    assert result.failure_code == "ok"
    first = result.steps[0].j_xu[0][0]
    last = result.steps[-1].j_xu[0][0]
    assert first == pytest.approx(1.0)
    assert last > first
    assert len({round(step.j_xu[0][0], 12) for step in result.steps}) > 90


def test_nonintegral_timestep_is_rejected() -> None:
    with pytest.raises(ValueError, match="integral number"):
        _spec(dt=0.03)


def test_mechanism_filtered_execution_preserves_the_frozen_run_identity() -> None:
    config = load_velocity_tracking_experiment()
    case_id = str(config["smoke"]["case_ids"][0])
    grid_indices = tuple(
        (int(item[0]), int(item[1])) for item in config["smoke"]["grid_indices"]
    )
    starts = load_tracking_starts((case_id,), grid_indices)
    mechanism_id = "identity_on_shared_q"
    expected = next(
        spec
        for _start, spec in iter_tracking_run_specs(
            config, scope="smoke", starts=starts
        )
        if spec.mechanism_id == mechanism_id
    )

    observed = next(
        run_tracking_scope(
            scope="smoke",
            case_ids=(case_id,),
            mechanism_ids=(mechanism_id,),
            limit=1,
        )
    )
    assert observed.spec.run_id == expected.run_id
    assert observed.spec.mechanism_id == mechanism_id
    assert observed.spec.start_identity == expected.start_identity
    assert observed.spec.policy == expected.policy
    assert observed.spec.mode == expected.mode
    assert observed.spec.path_id == expected.path_id
    assert observed.spec.dt == expected.dt


@pytest.mark.parametrize(
    "mechanism_ids",
    [(), ("not_a_declared_mechanism",), ("fourbar", "fourbar")],
)
def test_mechanism_filter_rejects_empty_unknown_and_duplicate_ids(
    mechanism_ids: tuple[str, ...],
) -> None:
    with pytest.raises(ValueError, match="mechanism filter"):
        next(
            run_tracking_scope(
                scope="smoke",
                mechanism_ids=mechanism_ids,
                limit=1,
            )
        )
