"""P03 shared mounted topology, preserving the exact historical B subgraph."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

from inequality_mechanisms.experiments.planar_paths.mounted_batch import (
    BatchStatus,
    lift_mounted_q,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    extend_axis,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_planning import (
    IntegratedPlanningLattice,
    _query_endpoints,
    _query_topology,
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.graphs.query_overlay import QueryOverlayGraph
from inequality_mechanisms.graphs.topology import (
    LatticeConnectivity,
    TensorGridTopology,
)

FloatArray = NDArray[np.float64]
IndexArray = NDArray[np.int64]
Flags = NDArray[np.bool_]
_POSE_ATOL = 1e-9
_EDGE_BATCH = 512


def _frozen(array: NDArray[Any]) -> NDArray[Any]:
    array.flags.writeable = False
    return array


def _interpolate(q: FloatArray, edges: IndexArray, n_samples: int) -> FloatArray:
    if n_samples < 2:
        raise ValueError("load edge quadrature needs at least two samples")
    t = np.linspace(0.0, 1.0, n_samples)[None, :, None]
    a, b = q[edges[:, 0], None], q[edges[:, 1], None]
    return (1 - t) * a + t * b


@dataclass(frozen=True, slots=True)
class LoadGraph:
    """One directed common graph with the original candidate decisions retained."""

    arm_ids: tuple[str, ...]
    q_nodes: FloatArray
    edge_ids: IndexArray
    travel: FloatArray
    node_valid: Flags
    b_nodes: Flags
    b_edges: Flags
    axial_only: Flags
    rejections: tuple[dict[str, Any], ...]
    edge_n_samples: int

    def __post_init__(self) -> None:
        for array in (
            self.q_nodes,
            self.edge_ids,
            self.travel,
            self.node_valid,
            self.b_nodes,
            self.b_edges,
            self.axial_only,
        ):
            _frozen(array)

    def domain_arrays(
        self, domain_id: str, *, axial_only: bool = False
    ) -> tuple[Flags, Flags]:
        """Return node validity and admitted-edge masks, aligned to stored rows."""
        if domain_id == HISTORICAL_DOMAIN_ID:
            return self.node_valid & self.b_nodes, self.b_edges
        if domain_id == FULL_DOMAIN_ID:
            selected = self.axial_only if axial_only else np.ones_like(self.b_edges)
            return self.node_valid, selected
        raise ValueError(f"unknown P03 domain {domain_id}")

    def edge_samples(
        self, indices: ArrayLike, n_samples: int | None = None
    ) -> FloatArray:
        """Uniform directed Q samples for the specified rows of the admitted graph."""
        requested = np.asarray(indices)
        if requested.ndim != 1 or not (
            np.issubdtype(requested.dtype, np.integer) or requested.dtype == np.bool_
        ):
            raise ValueError("load edge indices must be a 1-D mask or integer vector")
        if np.issubdtype(requested.dtype, np.integer) and np.any(requested < 0):
            raise ValueError("load edge row IDs must be nonnegative")
        selected: IndexArray = self.edge_ids[requested]
        return _interpolate(
            self.q_nodes,
            selected,
            self.edge_n_samples if n_samples is None else n_samples,
        )


@dataclass(frozen=True, slots=True)
class NestedLattice(LoadGraph):
    """The exact B subgraph with append-only exterior vertices and edges."""

    historical: IntegratedPlanningLattice
    full_domain: CommonQDomain
    axes: tuple[tuple[float, ...], tuple[float, ...]]
    b_candidate_edges: int
    exterior_candidate_edges: int
    exterior_node_status: NDArray[np.uint8]


@dataclass(frozen=True, slots=True)
class TaskLattice(LoadGraph):
    """A single task's unchanged B connectors shared across all graph views."""

    start: int
    goal: int
    requested_q: FloatArray
    historical_query_ids: tuple[int, int]
    base_edge_count: int
    candidate_attachment_count: int


def _array_edges(
    pairs: list[tuple[int, int]] | tuple[tuple[int, int], ...],
) -> IndexArray:
    return np.asarray(pairs, dtype=np.int64).reshape(-1, 2)


def _extended_grid(
    q_base: FloatArray,
    axes: tuple[tuple[float, ...], tuple[float, ...]],
    axes_b: tuple[tuple[float, ...], tuple[float, ...]],
) -> tuple[FloatArray, IndexArray, Flags]:
    """Keep B IDs; append exterior in row-major order and emit its stencil."""
    q_grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 2)
    ext = TensorGridTopology(
        tuple(map(len, axes)), connectivity=LatticeConnectivity.CHEBYSHEV_1
    )
    b_ids = np.arange(len(q_base), dtype=np.int64)
    left = [axis.index(base[0]) for axis, base in zip(axes, axes_b, strict=True)]
    b_indices = np.ravel_multi_index(
        np.indices((len(axes_b[0]), len(axes_b[1]))).reshape(2, -1)
        + np.asarray(left)[:, None],
        ext.shape,
    )
    if not np.array_equal(q_grid[b_indices], q_base):
        raise ValueError("extended tensor grid changed the historical B vertices")
    original_b = np.zeros(ext.node_count, dtype=np.bool_)
    original_b[b_indices] = True
    to_common = np.empty(ext.node_count, dtype=np.int64)
    to_common[b_indices] = b_ids
    to_common[~original_b] = np.arange(len(q_base), ext.node_count, dtype=np.int64)
    q = np.concatenate((q_base, q_grid[~original_b]))
    edge_flags: dict[tuple[int, int], bool] = {}
    for a in np.flatnonzero(~original_b):
        x, y = ext.index_from_id(int(a))
        for b in ext.neighbors(int(a)):
            bx, by = ext.index_from_id(b)
            first, second = int(to_common[a]), int(to_common[b])
            axial = bx == x or by == y
            edge_flags[(first, second)] = axial
            edge_flags[(second, first)] = axial
    ordered = sorted(edge_flags)
    return (
        q,
        _array_edges(ordered),
        np.asarray([edge_flags[edge] for edge in ordered], dtype=np.bool_),
    )


def _sampled_extension(
    arms: Mapping[str, AtlasArm],
    q_nodes: FloatArray,
    all_candidates: IndexArray,
    *,
    full_domain: CommonQDomain,
    n_samples: int,
) -> tuple[FloatArray, NDArray[np.uint8], IndexArray]:
    """Evaluate each geometric extension once and reuse the arc in both directions."""
    edges, inverse = np.unique(
        np.sort(all_candidates, axis=1), axis=0, return_inverse=True
    )
    shape = (len(arms), len(edges))
    weights = np.full(shape, np.inf)
    status = np.full(shape, BatchStatus.OUTSIDE_CERTIFIED_OUTPUT, dtype=np.uint8)
    first_invalid = np.full(shape, -1, dtype=np.int64)
    lower, upper = np.asarray(full_domain.lower), np.asarray(full_domain.upper)
    for start in range(0, len(edges), _EDGE_BATCH):
        stop = min(start + _EDGE_BATCH, len(edges))
        q = _interpolate(q_nodes, edges[start:stop], n_samples)
        in_box = np.all((q >= lower - _POSE_ATOL) & (q <= upper + _POSE_ATOL), axis=-1)
        for arm_index, arm in enumerate(arms.values()):
            lift = lift_mounted_q(arm.branch, q.reshape(-1, 2), pose_atol=_POSE_ATOL)
            statuses = lift.status.reshape(-1, n_samples).copy()
            statuses[~in_box] = BatchStatus.OUTSIDE_CERTIFIED_OUTPUT
            good = np.all(statuses == BatchStatus.VALID, axis=1)
            actuators = lift.u.reshape(-1, n_samples, 2)
            lengths = np.linalg.norm(np.diff(actuators[good], axis=1), axis=2).sum(
                axis=1
            )
            if not np.all(np.isfinite(lengths)):
                raise ValueError("finite mounted states gave nonfinite exterior travel")
            weights[arm_index, start:stop][good] = lengths
            status[arm_index, start:stop][good] = BatchStatus.VALID
            invalid = np.flatnonzero(~good)
            if len(invalid):
                left = np.argmax(statuses[invalid] != BatchStatus.VALID, axis=1)
                status[arm_index, start + invalid] = statuses[invalid, left]
                first_invalid[arm_index, start + invalid] = left
    return weights[:, inverse], status[:, inverse], first_invalid[:, inverse]


def _extension_rejections(
    arms: tuple[str, ...],
    edges: IndexArray,
    weights: FloatArray,
    statuses: NDArray[np.uint8],
    first_invalid: IndexArray,
    good: Flags,
    n_samples: int,
) -> tuple[dict[str, Any], ...]:
    rejected = []
    for index in np.flatnonzero(~good):
        arms_readout = {}
        for arm, name in enumerate(arms):
            table_index = int(first_invalid[arm, index])
            if table_index >= 0 and edges[index, 0] > edges[index, 1]:
                # Canonical ascending orientation is the deterministic sampled witness.
                witness = {"canonical_sample_index": table_index, "reversed_edge": True}
            else:
                witness = {
                    "canonical_sample_index": table_index,
                    "reversed_edge": False,
                }
            measured = float(weights[arm, index])
            arms_readout[name] = {
                "status": BatchStatus(statuses[arm, index]).name.lower(),
                "travel": measured if np.isfinite(measured) else None,
                "sample_count": n_samples,
                **witness,
            }
        rejected.append(
            {"edge": edges[index].tolist(), "stage": "exterior", "arms": arms_readout}
        )
    return tuple(rejected)


def build_nested_lattice(
    arms: Mapping[str, AtlasArm],
    historical_b: CommonQDomain,
    full_paired: CommonQDomain,
    *,
    n: int,
    edge_n_samples: int,
) -> NestedLattice:
    """Preserve scalar inherited B and pair the sampled exterior lift across arms."""
    arm_ids = FROZEN_MECHANISM_IDS
    if set(arms) != set(arm_ids):
        raise ValueError("P03 requires the three frozen mounted arms")
    ordered_arms = {name: arms[name] for name in arm_ids}
    historical = build_integrated_planning_lattice(
        ordered_arms, historical_b, n=n, edge_n_samples=edge_n_samples
    )
    reference = historical.embedded[arm_ids[0]]
    b_q = reference.q_nodes
    b_axes = (
        tuple(reference.axis_marginal(b_q, 0)),
        tuple(reference.axis_marginal(b_q, 1)),
    )
    axes = (
        extend_axis(b_axes[0], full_paired.lower[0], full_paired.upper[0]),
        extend_axis(b_axes[1], full_paired.lower[1], full_paired.upper[1]),
    )
    q, outer_pairs, outer_axial = _extended_grid(b_q, axes, b_axes)
    b_edges = _array_edges(historical.compiled.admitted_edge_ids)
    b_weights = np.asarray(
        [
            [historical.compiled.edge_costs[name](int(a), int(b)) for a, b in b_edges]
            for name in arm_ids
        ]
    )
    outer_weights, outer_status, first_invalid = _sampled_extension(
        ordered_arms, q, outer_pairs, full_domain=full_paired, n_samples=edge_n_samples
    )
    good_outer = np.all(outer_status == BatchStatus.VALID, axis=0)
    exterior_node_status = np.stack(
        [
            lift_mounted_q(arm.branch, q[len(b_q) :], pose_atol=_POSE_ATOL).status
            for arm in ordered_arms.values()
        ]
    )
    b_rejections = tuple(
        {
            "edge": list(edge),
            "stage": "historical_b",
            "arms": {
                name: {
                    "status": row.candidate_edge_status,
                    "travel": row.weight if np.isfinite(row.weight) else None,
                }
                for name, row in decisions.items()
            },
        }
        for edge, decisions in historical.compiled.rejected_candidates.items()
    )
    paired_rejections = _extension_rejections(
        arm_ids,
        outer_pairs,
        outer_weights,
        outer_status,
        first_invalid,
        good_outer,
        edge_n_samples,
    )
    edges = np.concatenate((b_edges, outer_pairs[good_outer]))
    admitted_b = np.arange(len(edges)) < len(b_edges)
    valid = np.concatenate(
        (
            reference.valid_nodes,
            np.all(exterior_node_status == BatchStatus.VALID, axis=0),
        )
    )
    if not np.all(valid[edges]):
        raise ValueError("shared admitted edge has an invalid endpoint")
    return NestedLattice(
        arm_ids=arm_ids,
        q_nodes=q,
        edge_ids=edges,
        travel=np.concatenate((b_weights, outer_weights[:, good_outer]), axis=1),
        node_valid=valid,
        b_nodes=np.arange(len(q)) < len(b_q),
        b_edges=admitted_b,
        axial_only=np.concatenate(
            (np.ones(len(b_edges), dtype=np.bool_), outer_axial[good_outer])
        ),
        rejections=(*b_rejections, *paired_rejections),
        edge_n_samples=edge_n_samples,
        historical=historical,
        full_domain=full_paired,
        axes=axes,
        b_candidate_edges=len(historical.compiled.candidate_edge_ids),
        exterior_candidate_edges=len(outer_pairs),
        exterior_node_status=_frozen(exterior_node_status),
    )


def attach_task(
    lattice: NestedLattice, arms: Mapping[str, AtlasArm], task: IntegratedMotionTask
) -> TaskLattice:
    """Attach only using the historical B cell/dedup algorithm and shared checks."""
    if task.domain != lattice.historical.domain:
        raise ValueError("P03 task must keep the original B physical domain")
    if set(arms) != set(lattice.arm_ids):
        raise ValueError("P03 task arm roster differs from its lattice")
    ordered = {name: arms[name] for name in lattice.arm_ids}
    for name, arm in ordered.items():
        if arm.branch is not lattice.historical.embedded[name].branch:
            raise ValueError(f"P03 task {name} branch differs from its lattice")
    q_start = np.asarray(task.q_start)
    q_goal = np.asarray(task.q_goal)
    overlays = {
        name: QueryOverlayGraph(
            base=lattice.historical.embedded[name],
            start_q=q_start,
            goal_q=q_goal,
            dedup_tol=_POSE_ATOL,
            edge_n_samples=lattice.edge_n_samples,
        )
        for name in ordered
    }
    reference = overlays[lattice.arm_ids[0]]
    base_node_count, full_nodes = reference.base.node_count, len(lattice.q_nodes)
    native_query = (reference.start_node_id, reference.goal_node_id)
    if any(
        (overlay.start_node_id, overlay.goal_node_id, overlay.node_count)
        != (*native_query, reference.node_count)
        for overlay in overlays.values()
    ):
        raise ValueError("P03 arms disagree on exact historical endpoint identities")
    extra, costs, rejected = _query_topology(
        lattice=lattice.historical,
        overlays=overlays,
        arms=ordered,
        starts={name: _query_endpoints(arm, task)[0] for name, arm in ordered.items()},
    )
    attachment_q = np.asarray(
        [
            reference.q_state(node)
            for node in range(base_node_count, reference.node_count)
        ]
    ).reshape(-1, 2)
    for overlay in overlays.values():
        compare = np.asarray(
            [
                overlay.q_state(node)
                for node in range(base_node_count, reference.node_count)
            ]
        ).reshape(-1, 2)
        if not np.allclose(compare, attachment_q, atol=_POSE_ATOL, rtol=0):
            raise ValueError("historical query coordinates differ across P03 arms")

    def remap(node: int) -> int:
        return node if node < base_node_count else node - base_node_count + full_nodes

    native_edges = [(a, b) for a in sorted(extra) for b in extra[a]]
    attached_edges = _array_edges([(remap(a), remap(b)) for a, b in native_edges])
    weights = np.asarray(
        [[costs[name][edge] for edge in native_edges] for name in ordered]
    )
    added = np.ones(len(attachment_q), dtype=np.bool_)
    mask = np.ones(len(attached_edges), dtype=np.bool_)
    rejected_rows = tuple(
        {
            **row,
            "edge": [remap(node) for node in row["edge"]],
            "historical_edge": row["edge"],
            "stage": "exact_query_attachment",
        }
        for row in rejected
    )
    return TaskLattice(
        arm_ids=lattice.arm_ids,
        q_nodes=np.concatenate((lattice.q_nodes, attachment_q)),
        edge_ids=np.concatenate((lattice.edge_ids, attached_edges)),
        travel=np.concatenate((lattice.travel, weights), axis=1),
        node_valid=np.concatenate((lattice.node_valid, added)),
        b_nodes=np.concatenate((lattice.b_nodes, added)),
        b_edges=np.concatenate((lattice.b_edges, mask)),
        axial_only=np.concatenate((lattice.axial_only, mask)),
        rejections=(*lattice.rejections, *rejected_rows),
        edge_n_samples=lattice.edge_n_samples,
        start=remap(native_query[0]),
        goal=remap(native_query[1]),
        requested_q=_frozen(np.stack((q_start, q_goal))),
        historical_query_ids=native_query,
        base_edge_count=len(lattice.edge_ids),
        candidate_attachment_count=len(native_edges) + len(rejected),
    )
