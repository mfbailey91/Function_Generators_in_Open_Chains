"""V4.6 exact mounted-Q planning over one jointly admitted topology."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.adapters.finite_search_edges import (
    ADMITTED_LOCAL_MOTION,
    classify_edge_weight,
)
from inequality_mechanisms.adapters.lattice_edge_cost import (
    integrated_actuator_edge_cost,
)
from inequality_mechanisms.adapters.operating_branch_robot import (
    OperatingBranchRobotModel,
)
from inequality_mechanisms.core.goals import ExactOutputGoal
from inequality_mechanisms.core.local_motion import OutputLinearMotion
from inequality_mechanisms.core.objectives import ActuatorTravelObjective
from inequality_mechanisms.core.scene import FreeSpaceScene
from inequality_mechanisms.core.state import PhysicalState
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    contains_closed_q_box,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.population_measurement import (
    StageObserver,
    measure_stage,
)
from inequality_mechanisms.graphs.embedded import (
    EmbeddedPlanningGraph,
    UniformOutputLattice,
)
from inequality_mechanisms.graphs.paired_edge_admission import (
    PairedCompiledSearchGraph,
    compile_paired_finite_neighbors,
)
from inequality_mechanisms.graphs.query_overlay import QueryOverlayGraph
from inequality_mechanisms.search.graph_solver import (
    AStarGraphSolver,
    DijkstraGraphSolver,
    GraphSolver,
)
from inequality_mechanisms.search.protocol import EdgeCost, Heuristic, SearchGraph
from inequality_mechanisms.search.v2_objectives import (
    V2PlanningObjective,
    input_euclidean_heuristic_v2,
    zero_heuristic_v2,
)
from inequality_mechanisms.spaces.output_space import (
    AxisTopology,
    OutputAxis,
    OutputSpace,
)

_OBJECTIVE_ATOL = 1e-8
_POSE_ATOL = 1e-9


class IntegratedPlanningError(ValueError):
    """The common lattice or exact query violated its planning contract."""


@dataclass(frozen=True, slots=True)
class IntegratedPlanningLattice:
    """One cached base topology for every task sharing B and an arm group."""

    domain: CommonQDomain
    n: int
    edge_n_samples: int
    embedded: Mapping[str, EmbeddedPlanningGraph]
    compiled: PairedCompiledSearchGraph


def build_integrated_planning_lattice(
    arms: Mapping[str, AtlasArm],
    domain: CommonQDomain,
    *,
    n: int,
    edge_n_samples: int,
    observer: StageObserver | None = None,
) -> IntegratedPlanningLattice:
    """Embed one uniform Q lattice, then admit each edge across all arms."""
    if set(arms) != set(FROZEN_MECHANISM_IDS):
        raise IntegratedPlanningError(
            "the integrated planner requires exactly three arms"
        )
    with measure_stage(observer, "common_q_lattice", grid_n=n):
        output_space = OutputSpace(
            tuple(
                OutputAxis(AxisTopology.BOUNDED_REVOLUTE, lower, upper)
                for lower, upper in zip(domain.lower, domain.upper, strict=True)
            )
        )
        shared = UniformOutputLattice.from_output_space(output_space, (n, n))
    embeddings: dict[str, EmbeddedPlanningGraph] = {}
    costs: dict[str, EdgeCost] = {}
    for arm_id in FROZEN_MECHANISM_IDS:
        with measure_stage(observer, "embed_certified_arm", arm_id=arm_id):
            arm = arms[arm_id]
            cert = arm.branch.certificate
            if not contains_closed_q_box(
                cert.output_lower, cert.output_upper, domain.lower, domain.upper
            ):
                raise IntegratedPlanningError(f"{arm_id} does not contain the entire B")
            embedded = EmbeddedPlanningGraph.from_output_lattice(shared, arm.branch)
            embeddings[arm_id] = embedded
            planning_robot = arm.robot
            if isinstance(planning_robot, OperatingBranchRobotModel):
                planning_robot = planning_robot.with_cached_inverse()
            midpoint_u = 0.5 * (
                np.asarray(cert.input_lower) + np.asarray(cert.input_upper)
            )
            assembly = planning_robot.state_from_input(midpoint_u).assembly_state
            costs[arm_id] = integrated_actuator_edge_cost(
                embedded,
                planning_robot,
                scene=FreeSpaceScene(planning_robot),
                n_samples=edge_n_samples,
                assembly_state=dict(assembly),
            )
    reference = embeddings[FROZEN_MECHANISM_IDS[0]]
    if any(
        not np.array_equal(reference.valid_nodes, graph.valid_nodes)
        for graph in embeddings.values()
    ):
        raise IntegratedPlanningError(
            "the common Q grid has different arm validity masks"
        )
    with measure_stage(
        observer, "compile_paired_lattice_edges", edge_n_samples=edge_n_samples
    ):
        compiled = compile_paired_finite_neighbors(reference, costs)
    return IntegratedPlanningLattice(domain, n, edge_n_samples, embeddings, compiled)


def _query_endpoints(
    arm: AtlasArm, task: IntegratedMotionTask
) -> tuple[PhysicalState, PhysicalState]:
    start = arm.robot.states_from_output(task.q_start)
    goal = arm.robot.states_from_output(task.q_goal)
    if len(start) != 1 or len(goal) != 1:
        raise IntegratedPlanningError(
            "a physical endpoint lacks unique certified realization"
        )
    return start[0].state, goal[0].state


@dataclass(frozen=True, slots=True)
class _QueryGraph:
    base: SearchGraph
    overlay: QueryOverlayGraph
    extra: Mapping[int, tuple[int, ...]]

    @property
    def node_count(self) -> int:
        return self.overlay.node_count

    def node_is_valid(self, node_id: int) -> bool:
        return self.overlay.node_is_valid(node_id)

    def neighbors(self, node_id: int) -> tuple[int, ...]:
        inherited = (
            self.base.neighbors(node_id) if node_id < self.base.node_count else ()
        )
        return (*inherited, *self.extra.get(node_id, ()))


def _candidate_attachments(overlay: QueryOverlayGraph) -> set[tuple[int, int]]:
    base_n = overlay.base.node_count
    return {
        (node_id, next_id)
        for query_id in range(base_n, overlay.node_count)
        for corner in overlay.neighbors(query_id)
        for node_id, next_id in ((query_id, corner), (corner, query_id))
    }


def _query_topology(
    *,
    lattice: IntegratedPlanningLattice,
    overlays: Mapping[str, QueryOverlayGraph],
    arms: Mapping[str, AtlasArm],
    starts: Mapping[str, PhysicalState],
) -> tuple[
    dict[int, tuple[int, ...]],
    dict[str, dict[tuple[int, int], float]],
    list[dict[str, Any]],
]:
    candidates = {
        name: _candidate_attachments(overlay) for name, overlay in overlays.items()
    }
    all_candidates = sorted(set().union(*candidates.values()))
    costs = {
        name: integrated_actuator_edge_cost(
            overlay,
            arms[name].robot,
            scene=FreeSpaceScene(arms[name].robot),
            assembly_state=dict(starts[name].assembly_state),
            n_samples=lattice.edge_n_samples,
        )
        for name, overlay in overlays.items()
    }
    extra: dict[int, list[int]] = {}
    available: dict[str, dict[tuple[int, int], float]] = {name: {} for name in overlays}
    rejected: list[dict[str, Any]] = []
    for a, b in all_candidates:
        edge = (a, b)
        weights = {
            name: cost(a, b) if edge in candidates[name] else math.inf
            for name, cost in costs.items()
        }
        decisions = {
            name: classify_edge_weight(weight, u=a, v=b)
            for name, weight in weights.items()
        }
        if any(status != ADMITTED_LOCAL_MOTION for status in decisions.values()):
            rejected.append(
                {
                    "edge": [a, b],
                    "arms": {
                        name: {
                            "status": status,
                            "cost": weights[name]
                            if math.isfinite(weights[name])
                            else None,
                        }
                        for name, status in decisions.items()
                    },
                }
            )
            continue
        extra.setdefault(a, []).append(b)
        for name, weight in weights.items():
            available[name][edge] = weight
    return (
        {node_id: tuple(neighbors) for node_id, neighbors in extra.items()},
        available,
        rejected,
    )


def _trace_arrays(
    arm: AtlasArm,
    sample_u: NDArray[np.float64],
    sample_q: NDArray[np.float64],
) -> dict[str, Any]:
    sample_x = np.asarray(
        [arm.robot.kinematic_model.forward(q) for q in sample_q], dtype=np.float64
    )
    traces = {"u": sample_u, "q": sample_q, "x": sample_x}
    return {
        **{key: arr.tolist() for key, arr in traces.items()},
        **{
            f"path_length_{key}": float(
                np.linalg.norm(np.diff(arr, axis=0), axis=1).sum()
            )
            for key, arr in traces.items()
        },
    }


def _direct_reference(
    arm: AtlasArm, start: PhysicalState, goal: PhysicalState, *, n_samples: int
) -> dict[str, Any]:
    lift = OutputLinearMotion(arm.robot, n_samples=n_samples).connect(start, goal)
    if lift is None or not FreeSpaceScene(arm.robot).motion_is_valid(lift):
        return {
            "status": "unavailable_local_motion",
            "objective_cost": None,
            "trajectory": None,
        }
    samples_u = np.asarray(lift.parameters["sample_u"], dtype=np.float64)
    samples_q = np.asarray(lift.parameters["sample_q"], dtype=np.float64)
    return {
        "status": "success",
        "objective_cost": ActuatorTravelObjective().motion_cost(lift),
        "trajectory": _trace_arrays(arm, samples_u, samples_q),
    }


def _path_trace(
    arm: AtlasArm, overlay: QueryOverlayGraph, path: tuple[int, ...], *, n_samples: int
) -> dict[str, Any]:
    if len(path) == 1:
        return _trace_arrays(
            arm, overlay.u_state(path[0])[None, :], overlay.q_state(path[0])[None, :]
        )
    u_parts: list[NDArray[np.float64]] = []
    q_parts: list[NDArray[np.float64]] = []
    for index, (a, b) in enumerate(zip(path[:-1], path[1:], strict=True)):
        trace = overlay.edge_trace(a, b, n_samples=n_samples)
        if not np.all(trace.branch_valid):
            raise IntegratedPlanningError(
                "a planned edge fails its stored connector replay"
            )
        start_index = 0 if index == 0 else 1
        u_parts.append(np.asarray(trace.u[start_index:], dtype=np.float64))
        q_parts.append(np.asarray(trace.q[start_index:], dtype=np.float64))
    return _trace_arrays(arm, np.concatenate(u_parts), np.concatenate(q_parts))


def _search(
    *,
    name: str,
    arm: AtlasArm,
    lattice: IntegratedPlanningLattice,
    graph: _QueryGraph,
    attachment_costs: Mapping[tuple[int, int], float],
    task: IntegratedMotionTask,
    algorithm: str,
) -> dict[str, Any]:
    overlay = graph.overlay
    start_id, goal_id = overlay.start_node_id, overlay.goal_node_id
    base_cost = lattice.compiled.edge_costs[name]
    n_base = graph.base.node_count

    def cost(a: int, b: int) -> float:
        return base_cost(a, b) if a < n_base and b < n_base else attachment_costs[a, b]

    backend: GraphSolver
    heuristic: Heuristic
    if algorithm == "dijkstra":
        backend = DijkstraGraphSolver()
        heuristic = zero_heuristic_v2
        heuristic_name = "zero"
    else:
        backend = AStarGraphSolver()
        # The inherited objective protocol declares mutable topology fields.
        # Its Euclidean heuristic only reads actuator states from the overlay.
        heuristic = input_euclidean_heuristic_v2(cast(Any, overlay), goal_id)
        heuristic_name = "input_euclidean"
    objective = V2PlanningObjective(
        edge_cost=cost,
        heuristic=heuristic,
        cost_name="actuator_travel_integrated",
        heuristic_name=heuristic_name,
    )
    result = backend.solve(graph, start_id, goal_id, objective)
    record: dict[str, Any] = {
        "status": "success" if result.found else "unsolved",
        "expanded": result.n_expanded,
        "generated": result.n_generated,
        "reopened_or_stale": result.n_stale,
        "objective_cost": float(result.cost) if result.found else None,
        "path_node_ids": list(result.path),
        "trajectory": None,
    }
    if result.found:
        reached_q = overlay.q_state(result.path[-1])
        exact_goal = ExactOutputGoal(np.asarray(task.q_goal, dtype=np.float64))
        residual = float(np.linalg.norm(reached_q - exact_goal.q_goal))
        if residual > exact_goal.tolerance:
            raise IntegratedPlanningError(
                "planned path did not reach the exact bank goal"
            )
        trajectory = _path_trace(
            arm, overlay, tuple(result.path), n_samples=lattice.edge_n_samples
        )
        if not math.isclose(
            trajectory["path_length_u"],
            result.cost,
            rel_tol=1e-8,
            abs_tol=_OBJECTIVE_ATOL,
        ):
            raise IntegratedPlanningError(
                "replayed actuator arc differs from represented optimum"
            )
        record.update(
            {
                "trajectory": trajectory,
                "reached_q": reached_q.tolist(),
                "q_goal_residual": residual,
            }
        )
    return record


def solve_integrated_planning(
    arms: Mapping[str, AtlasArm],
    lattice: IntegratedPlanningLattice,
    task: IntegratedMotionTask,
    *,
    observer: StageObserver | None = None,
) -> dict[str, Any]:
    """Run both native solvers and direct interpolation for the same 3-arm query."""
    if lattice.domain != task.domain:
        raise IntegratedPlanningError(
            "task domain differs from cached planning lattice"
        )
    with measure_stage(observer, "planning_query_attachments", task_id=task.task_id):
        endpoints = {name: _query_endpoints(arm, task) for name, arm in arms.items()}
        overlays = {
            name: QueryOverlayGraph(
                base=lattice.embedded[name],
                start_q=np.asarray(task.q_start),
                goal_q=np.asarray(task.q_goal),
                dedup_tol=_POSE_ATOL,
                edge_n_samples=lattice.edge_n_samples,
            )
            for name in FROZEN_MECHANISM_IDS
        }
        endpoint_ids = {
            (overlay.start_node_id, overlay.goal_node_id)
            for overlay in overlays.values()
        }
        if len(endpoint_ids) != 1:
            raise IntegratedPlanningError(
                "paired exact query endpoints attach to different node IDs"
            )
        extra, attachment_costs, rejected = _query_topology(
            lattice=lattice,
            overlays=overlays,
            arms=arms,
            starts={name: data[0] for name, data in endpoints.items()},
        )
    outputs: dict[str, Any] = {}
    for name, arm in arms.items():
        graph = _QueryGraph(lattice.compiled.graph, overlays[name], extra)
        runs = {}
        for algorithm in ("dijkstra", "astar"):
            with measure_stage(
                observer, "planning_search", arm_id=name, algorithm=algorithm
            ):
                runs[algorithm] = _search(
                    name=name,
                    arm=arm,
                    lattice=lattice,
                    graph=graph,
                    attachment_costs=attachment_costs[name],
                    task=task,
                    algorithm=algorithm,
                )
        dijkstra, astar = runs["dijkstra"], runs["astar"]
        d_cost, a_cost = dijkstra["objective_cost"], astar["objective_cost"]
        if dijkstra["status"] != astar["status"] or (
            d_cost is not None
            and not math.isclose(d_cost, a_cost, abs_tol=_OBJECTIVE_ATOL)
        ):
            raise IntegratedPlanningError(
                f"{name} native solvers disagree on represented optimum"
            )
        with measure_stage(observer, "planning_direct_reference", arm_id=name):
            direct = _direct_reference(
                arm, *endpoints[name], n_samples=lattice.edge_n_samples
            )
        outputs[name] = {**runs, "direct_output_linear": direct}
    return {
        "task_id": task.task_id,
        "grid_n": lattice.n,
        "edge_n_samples": lattice.edge_n_samples,
        "base_candidate_topology_digest": lattice.compiled.candidate_topology_digest,
        "base_admitted_topology_digest": lattice.compiled.admitted_topology_digest,
        "shared_attachments": [[a, b] for a in sorted(extra) for b in extra[a]],
        "rejected_query_attachments": rejected,
        "arms": outputs,
    }
