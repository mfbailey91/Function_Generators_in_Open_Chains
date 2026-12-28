"""Check the nested load topology and inherited B query contract."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.core.local_motion import OutputLinearMotion
from inequality_mechanisms.core.objectives import ActuatorTravelObjective
from inequality_mechanisms.core.scene import FreeSpaceScene
from inequality_mechanisms.experiments.planar_paths import load_lattice
from inequality_mechanisms.experiments.planar_paths.load_lattice import (
    NestedLattice,
    attach_task,
    build_nested_lattice,
)
from inequality_mechanisms.experiments.planar_paths.mounted_batch import BatchStatus
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_planning import (
    _query_endpoints,
    _query_topology,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.graphs.query_overlay import QueryOverlayGraph
from inequality_mechanisms.kinematics.planar_2r import Planar2R

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def pair() -> tuple[dict[str, AtlasArm], CommonQDomain, CommonQDomain]:
    cases = realize_mounted_cases(load_frozen_v3_6d_registry(repo_root=ROOT))
    case = cases[0]
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    b = CommonQDomain((-0.66, -0.66), (0.66, 0.66))
    certificate = case.fourbar.certificate
    full = CommonQDomain(
        tuple(certificate.output_lower), tuple(certificate.output_upper)
    )
    return arms, b, full


@pytest.fixture(scope="module")
def lattice(
    pair: tuple[dict[str, AtlasArm], CommonQDomain, CommonQDomain],
) -> NestedLattice:
    return build_nested_lattice(*pair, n=3, edge_n_samples=8)


def test_exact_b_and_exterior_stencils(lattice: NestedLattice) -> None:
    historical = lattice.historical
    b = historical.embedded[lattice.arm_ids[0]]
    n_b = 9
    n_b_edges = 24
    np.testing.assert_array_equal(lattice.q_nodes[:n_b], b.q_nodes)
    np.testing.assert_array_equal(lattice.node_valid[:n_b], b.valid_nodes)
    np.testing.assert_array_equal(
        lattice.edge_ids[:n_b_edges], historical.compiled.admitted_edge_ids
    )
    for i, arm in enumerate(lattice.arm_ids):
        expected = [
            historical.compiled.edge_costs[arm](*e)
            for e in historical.compiled.admitted_edge_ids
        ]
        np.testing.assert_array_equal(lattice.travel[i, :n_b_edges], expected)
    assert lattice.b_candidate_edges == n_b_edges
    assert lattice.exterior_candidate_edges == 104  # 5x5 Chebyshev minus 3x3 Chebyshev
    assert np.all(lattice.edge_ids[n_b_edges:].max(axis=1) >= n_b)
    assert not lattice.rejections
    assert np.count_nonzero(lattice.b_nodes) == n_b
    assert np.count_nonzero(lattice.b_edges) == n_b_edges
    assert np.count_nonzero(lattice.axial_only) == 80
    assert len(lattice.q_nodes) == 25
    b_nodes, b_edges = lattice.domain_arrays(HISTORICAL_DOMAIN_ID)
    assert b_nodes.sum() == 9 and b_edges.sum() == 24
    full_nodes, full_edges = lattice.domain_arrays(FULL_DOMAIN_ID)
    assert full_nodes.sum() == 25 and full_edges.sum() == 128
    _, axial = lattice.domain_arrays(FULL_DOMAIN_ID, axial_only=True)
    assert axial.sum() == 80 and np.all(axial[b_edges])
    for edge, allowed in zip(
        lattice.edge_ids[n_b_edges:], axial[n_b_edges:], strict=True
    ):
        assert allowed == (
            np.count_nonzero(lattice.q_nodes[edge[0]] != lattice.q_nodes[edge[1]]) == 1
        )
    assert not lattice.q_nodes.flags.writeable and not lattice.travel.flags.writeable


def test_exterior_travel_matches_scalar_scene(
    pair: tuple[dict[str, AtlasArm], CommonQDomain, CommonQDomain],
    lattice: NestedLattice,
) -> None:
    directed = {tuple(edge): i for i, edge in enumerate(lattice.edge_ids)}
    for index in np.flatnonzero(~lattice.b_edges)[::11]:
        edge = lattice.edge_ids[index]
        samples = lattice.edge_samples([index])
        np.testing.assert_array_equal(samples[0, [0, -1]], lattice.q_nodes[edge])
        reverse = directed[tuple(reversed(edge))]
        np.testing.assert_array_equal(
            lattice.travel[:, index], lattice.travel[:, reverse]
        )
        for i, arm in enumerate(pair[0].values()):
            connect = OutputLinearMotion(arm.robot, n_samples=lattice.edge_n_samples)
            a, b = (
                arm.robot.states_from_output(q)[0].state for q in lattice.q_nodes[edge]
            )
            motion = connect.connect(a, b)
            assert motion is not None and FreeSpaceScene(arm.robot).motion_is_valid(
                motion
            )
            expected = ActuatorTravelObjective().motion_cost(motion)
            assert lattice.travel[i, index] == pytest.approx(
                expected, abs=2e-9, rel=1e-9
            )


def _task(b: CommonQDomain) -> IntegratedMotionTask:
    q_start = (b.lower[0], 0.1)
    q_goal = (b.upper[0], -0.2)
    fk = Planar2R()
    return IntegratedMotionTask(
        task_id="boundary_attachment_fixture",
        q_start=q_start,
        x_start=tuple(fk.forward(q_start)),
        q_goal=q_goal,
        x_goal=tuple(fk.forward(q_goal)),
        direction=(0.0, 1.0),
        path_id="fixture",
        length_scale=1.0,
        domain=b,
    )


def test_exact_b_boundary_attachments_shared(
    pair: tuple[dict[str, AtlasArm], CommonQDomain, CommonQDomain],
    lattice: NestedLattice,
) -> None:
    arms, b, _ = pair
    task = _task(b)
    attached = attach_task(lattice, arms, task)
    old_n = lattice.historical.embedded[lattice.arm_ids[0]].node_count
    new_n = len(lattice.q_nodes)
    assert (attached.start, attached.goal) == (new_n, new_n + 1)
    assert attached.historical_query_ids == (old_n, old_n + 1)
    overlays = {
        name: QueryOverlayGraph(
            base=lattice.historical.embedded[name],
            start_q=np.asarray(task.q_start),
            goal_q=np.asarray(task.q_goal),
            dedup_tol=1e-9,
            edge_n_samples=lattice.edge_n_samples,
        )
        for name in lattice.arm_ids
    }
    inherited, costs, rejected = _query_topology(
        lattice=lattice.historical,
        overlays=overlays,
        arms=arms,
        starts={name: _query_endpoints(arm, task)[0] for name, arm in arms.items()},
    )
    assert not rejected
    rows = attached.edge_ids[attached.base_edge_count :]
    map_back = np.where(rows >= new_n, rows - new_n + old_n, rows)
    assert all(a < old_n or b < old_n for a, b in map_back)
    assert list(map(tuple, map_back)) == [
        (u, v) for u in sorted(inherited) for v in inherited[u]
    ]
    for i, name in enumerate(lattice.arm_ids):
        expected = [costs[name][tuple(edge)] for edge in map_back]
        np.testing.assert_array_equal(
            attached.travel[i, attached.base_edge_count :], expected
        )
    for domain, axial in [
        (HISTORICAL_DOMAIN_ID, False),
        (FULL_DOMAIN_ID, False),
        (FULL_DOMAIN_ID, True),
    ]:
        node_mask, edge_mask = attached.domain_arrays(domain, axial_only=axial)
        assert np.all(node_mask[[attached.start, attached.goal]])
        assert np.all(edge_mask[attached.base_edge_count :])


def test_paired_exterior_lift_failure_has_arm_and_witness(
    pair: tuple[dict[str, AtlasArm], CommonQDomain, CommonQDomain],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arms, b, full = pair
    original = load_lattice.lift_mounted_q

    def reject_selected(branch: Any, q: Any, *, pose_atol: float) -> Any:
        value = original(branch, q, pose_atol=pose_atol)
        q = np.asarray(q)
        if branch is arms["fourbar"].branch:
            entering_exterior = q[:, 0] < b.lower[0] - 1e-4
            value.status[entering_exterior] = BatchStatus.INVERSE_UNRESOLVED
        return value

    monkeypatch.setattr(load_lattice, "lift_mounted_q", reject_selected)
    result = build_nested_lattice(arms, b, full, n=3, edge_n_samples=8)
    assert result.b_edges.sum() == 24
    assert result.rejections
    for rejection in result.rejections:
        assert rejection["stage"] == "exterior"
        names: Mapping[str, Mapping[str, Any]] = rejection["arms"]
        assert names["fourbar"]["status"] == "inverse_unresolved"
        assert names["fourbar"]["travel"] is None
        assert 0 <= names["fourbar"]["canonical_sample_index"] < 8
        assert names["span_matched_gearbox"]["travel"] >= 0
