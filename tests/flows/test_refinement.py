"""First-order, retained, and coordinate-control refinement tests."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from tests.flows._fixtures import IDENTITY_PLANT, LinearFlowPlant, make_spec

from inequality_mechanisms.flows import (
    FlowResult,
    FlowTerminalEvent,
    assess_coordinate_control_discrepancy,
    assess_flow_refinement,
    run_potential_flow,
)


def _triplet(
    policy_id: str = "u_euclidean",
) -> tuple[FlowResult, FlowResult, FlowResult]:
    results: list[FlowResult] = []
    for suffix, dt in (("coarse", 0.1), ("half", 0.05), ("quarter", 0.025)):
        spec = make_spec(
            IDENTITY_PLANT,
            policy_id=policy_id,
            dt=dt,
            horizon=1.0,
            success_tolerance=1e-30,
            run_id=f"identity_{suffix}",
        )
        results.append(run_potential_flow(IDENTITY_PLANT, spec))
    return results[0], results[1], results[2]


def test_identity_control_exhibits_first_order_euler_reduction() -> None:
    coarse, half, quarter = _triplet()
    report = assess_flow_refinement(
        coarse,
        half,
        quarter,
        expected_first_order=True,
    )
    assert report.terminal_status_stable is True
    assert report.event_sensitive is False
    assert report.first_order_pass is True
    assert report.classification == "first_order_control_pass"
    assert report.q_successive_error_ratio == pytest.approx(2.0, rel=0.12)
    assert report.x_successive_error_ratio == pytest.approx(2.0, rel=0.12)
    assert report.endpoint_q_half_quarter < report.endpoint_q_coarse_half
    assert report.endpoint_x_normalized_half_quarter < (
        report.endpoint_x_normalized_coarse_half
    )
    assert report.potential_increase_counts == (0, 0, 0)
    exact = np.exp(-1.0) * np.asarray(coarse.spec.start_q)
    errors = [
        float(np.linalg.norm(np.asarray(result.final_q) - exact))
        for result in (coarse, half, quarter)
    ]
    assert errors[2] < errors[1] < errors[0]


def test_anisotropic_u_flow_refines_toward_matrix_exponential() -> None:
    a = np.asarray(((1.4, -0.2), (0.3, 0.7)))
    plant = LinearFlowPlant(
        a=tuple(tuple(float(value) for value in row) for row in a),
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    results = []
    for dt in (0.1, 0.05, 0.025):
        spec = make_spec(
            plant,
            policy_id="u_euclidean",
            start_u=(0.5, -0.4),
            q_goal=(0.0, 0.0),
            dt=dt,
            horizon=1.0,
            success_tolerance=1e-30,
            run_id=f"anisotropic_{dt:g}",
        )
        results.append(run_potential_flow(plant, spec))
    mobility = a @ a.T
    eigenvalues, eigenvectors = np.linalg.eigh(mobility)
    exponential = (
        eigenvectors @ np.diag(np.exp(-eigenvalues)) @ eigenvectors.T
    )
    exact = exponential @ np.asarray(results[0].spec.start_q)
    errors = [
        float(np.linalg.norm(np.asarray(result.final_q) - exact))
        for result in results
    ]
    assert errors[2] < errors[1] < errors[0]
    report = assess_flow_refinement(
        results[0], results[1], results[2], expected_first_order=True
    )
    assert report.first_order_pass is True


def test_refinement_rejects_changed_identity_and_nonhalving_dt() -> None:
    coarse, half, quarter = _triplet()
    changed_spec = replace(half.spec, goal_id="different_goal")
    with pytest.raises(ValueError, match="scientific contract"):
        assess_flow_refinement(coarse, replace(half, spec=changed_spec), quarter)

    wrong_dt_spec = replace(half.spec, dt=0.04)
    with pytest.raises(ValueError, match="successive halvings"):
        assess_flow_refinement(coarse, replace(half, spec=wrong_dt_spec), quarter)

    changed_source = replace(
        half.spec,
        source_identity={"source_revision": "unexpected"},
    )
    with pytest.raises(ValueError, match="scientific contract"):
        assess_flow_refinement(coarse, replace(half, spec=changed_source), quarter)


def test_refinement_allows_only_run_kind_to_differ_in_source_identity() -> None:
    coarse, half, quarter = _triplet()
    common = {"source_revision": "abc", "target_grid_index": [16, 24]}
    coarse = replace(
        coarse,
        spec=replace(
            coarse.spec,
            source_identity={**common, "run_kind": "primary"},
        ),
    )
    half = replace(
        half,
        spec=replace(
            half.spec,
            source_identity={**common, "run_kind": "retained_refinement"},
        ),
    )
    quarter = replace(
        quarter,
        spec=replace(
            quarter.spec,
            source_identity={**common, "run_kind": "retained_refinement"},
        ),
    )
    report = assess_flow_refinement(coarse, half, quarter)
    assert report.terminal_status_stable is True


def test_changed_terminal_label_is_classified_event_sensitive() -> None:
    coarse, half, quarter = _triplet()
    event = FlowTerminalEvent(
        code="success",
        time=quarter.final_t,
        message="synthetic threshold crossing",
        accepted_u=quarter.final_u,
        accepted_q=quarter.final_q,
    )
    changed = replace(
        quarter,
        terminal_code="success",
        terminal_message="synthetic threshold crossing",
        terminal_event=event,
    )
    report = assess_flow_refinement(coarse, half, changed)
    assert report.event_sensitive is True
    assert report.retained_convergence_pass is None
    assert report.classification == "event_sensitive"


def test_regular_q_and_covariant_coordinate_controls_agree() -> None:
    plant = LinearFlowPlant(
        a=((-1.4, 0.3), (0.1, 0.6)),
        c=((0.8, -0.2), (0.4, 1.3)),
    )
    q_result = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="q_euclidean",
            run_id="q_control",
            start_u=(0.4, -0.7),
            q_goal=(0.2, 0.1),
            dt=0.025,
            horizon=0.5,
            success_tolerance=1e-30,
        ),
    )
    covariant = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="u_covariant_q_control",
            run_id="covariant_control",
            start_u=(0.4, -0.7),
            q_goal=(0.2, 0.1),
            dt=0.025,
            horizon=0.5,
            success_tolerance=1e-30,
        ),
    )
    report = assess_coordinate_control_discrepancy(q_result, covariant)
    assert report["terminal_status_match"] is True
    assert report["endpoint_q_discrepancy"] == pytest.approx(0.0, abs=4e-15)
    assert report["endpoint_x_normalized_discrepancy"] == pytest.approx(
        0.0, abs=4e-15
    )


def test_coordinate_control_comparison_rejects_wrong_policy_roles() -> None:
    q_result, _, _ = _triplet("q_euclidean")
    u_result, _, _ = _triplet("u_euclidean")
    with pytest.raises(ValueError, match="covariant_control"):
        assess_coordinate_control_discrepancy(q_result, u_result)
