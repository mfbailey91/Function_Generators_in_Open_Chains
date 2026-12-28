"""Authenticate measured P05A graph identity and exact directed route witnesses."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.load_lattice import (
    NestedLattice,
    TaskLattice,
    attach_task,
    build_nested_lattice,
)
from inequality_mechanisms.experiments.planar_paths.load_study import (
    Arrays,
    _bound_block,
    build_task_force_arrays,
    task_geometry_arrays,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    PlanarProtocol,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.metrics.edge_force_bounds import EdgeEffortBounds

P05A_SAMPLED_INTERPOLATION = "mounted_q_output_linear"


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


@dataclass(frozen=True, slots=True)
class GraphGeometry:
    """Loaded mounted case, upstream identities, and ordered arm realizations."""

    case_id: str
    registry_sha256: str
    geometry_sha256: str
    realized_case_sha256: str
    task_bank_sha256: str
    arms: dict[str, AtlasArm]


def realize_graph_geometry(
    repo: Path, protocol: PlanarProtocol, case_id: str
) -> GraphGeometry:
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    realized = next(
        (
            item
            for item in realize_mounted_cases(registry)
            if item.case.case_id == case_id
        ),
        None,
    )
    if realized is None:
        raise ValueError("P05A measured case is absent from the frozen registry")
    l1, l2 = protocol.config["robot"]["links"]
    named = arms_for_realized(realized, L1=l1, L2=l2)
    return GraphGeometry(
        case_id=realized.case.case_id,
        registry_sha256=registry.sha256,
        geometry_sha256=protocol.task_bank["geometry_digest"],
        realized_case_sha256=hashlib.sha256(
            _canonical_bytes({"case": realized.to_dict(), "links": [l1, l2]})
        ).hexdigest(),
        task_bank_sha256=protocol.task_bank["sha256"],
        arms={name: named[name] for name in protocol.config["matrix"]["arm_ids"]},
    )


def graph_identity(
    geometry: GraphGeometry,
    arrays: Arrays,
    *,
    bank_id: str,
    task: IntegratedMotionTask,
    grid_n: int,
    edge_samples: int,
) -> dict[str, Any]:
    """Hash the actual graph arrays in canonical labeled binary64 order."""
    start, goal = map(int, arrays["endpoints"])
    identity = {
        "case_id": geometry.case_id,
        "registry_sha256": geometry.registry_sha256,
        "geometry_sha256": geometry.geometry_sha256,
        "realized_case_sha256": geometry.realized_case_sha256,
        "task_bank_sha256": geometry.task_bank_sha256,
        "arm_ids": list(geometry.arms),
        "bank_id": bank_id,
        "task_id": task.task_id,
        "q_start": list(task.q_start),
        "q_goal": list(task.q_goal),
        "direction": list(task.direction),
        "grid_n": grid_n,
        "edge_samples": edge_samples,
        "node_count": len(arrays["q"]),
        "edge_count": len(arrays["directed_edges"]),
        "start": start,
        "goal": goal,
    }
    digest = hashlib.sha256(_canonical_bytes(identity))
    for label, dtype in (
        ("q", "<f8"),
        ("directed_edges", "<i8"),
        ("node_valid", "?"),
        ("b_nodes", "?"),
        ("b_edges", "?"),
        ("axial_edges", "?"),
        ("endpoints", "<i8"),
        ("travel", "<f8"),
    ):
        array = arrays[label]
        if array.dtype.newbyteorder("<") != np.dtype(dtype):
            raise ValueError(
                f"P05A measured graph array {label} has an incompatible dtype"
            )
        data = np.ascontiguousarray(array, dtype=dtype)
        digest.update(_canonical_bytes((label, data.dtype.str, data.shape)))
        digest.update(memoryview(data).cast("B") if data.size else b"")
    return {**identity, "sha256": digest.hexdigest()}


def measured_graph(
    geometry: GraphGeometry,
    lattice: NestedLattice,
    arrays: Arrays,
    *,
    bank_id: str,
    task: IntegratedMotionTask,
) -> dict[str, Any]:
    """Bind the graph built by the solver, using realized rather than requested IDs."""
    if lattice.arm_ids != tuple(geometry.arms):
        raise ValueError("P05A measured graph has a foreign arm column order")
    return graph_identity(
        geometry,
        arrays,
        bank_id=bank_id,
        task=task,
        grid_n=lattice.historical.n,
        edge_samples=lattice.edge_n_samples,
    )


def _index(vertex: object, size: int, label: str) -> int:
    if type(vertex) is not int or not 0 <= vertex < size:
        raise ValueError(f"P05A {label} is outside the expected measured graph")
    return vertex


def _sequence(value: Any, label: str) -> Sequence[Any]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"P05A measured graph witness requires ordered {label}")
    return value


@dataclass(frozen=True, slots=True)
class ExpectedGraph:
    """Expected graph and arm data supplied by a trusted phase-local resolver."""

    identity: Mapping[str, Any]
    arrays: Arrays
    arms: Mapping[str, AtlasArm]

    def check_identity(self, measured: Mapping[str, Any]) -> None:
        try:
            matches = _canonical_bytes(dict(measured)) == _canonical_bytes(
                dict(self.identity)
            )
        except (ValueError, TypeError):
            matches = False
        if not matches:
            raise ValueError(
                "P05A measured graph identity differs from the expected graph"
            )

    def arm_index(self, arm_id: str) -> int:
        arm_ids = tuple(self.arms)
        if list(arm_ids) != self.identity["arm_ids"] or arm_id not in self.arms:
            raise ValueError("P05A measured graph has a foreign arm column")
        return arm_ids.index(arm_id)

    def node_eligible(self, vertex: int, domain_id: str) -> bool:
        if domain_id not in {HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID}:
            raise ValueError("P05A measured graph has a foreign domain")
        return bool(
            self.arrays["node_valid"][vertex]
            and (domain_id == FULL_DOMAIN_ID or self.arrays["b_nodes"][vertex])
        )

    def _point(self, vertex: object, point: Any, domain_id: str) -> int:
        q = self.arrays["q"]
        index = _index(vertex, len(q), "witness vertex")
        if not self.node_eligible(index, domain_id):
            raise ValueError("P05A witness vertex is outside the expected graph domain")
        coords = _sequence(point, "mounted coordinates")
        if (
            len(coords) != 2
            or any(type(value) not in {int, float} for value in coords)
            or not np.array_equal(q[index], coords)
        ):
            raise ValueError(
                "P05A witness vertex coordinates differ from the expected graph"
            )
        return index

    def _edge(self, source: int, target: int, raw: Any, domain_id: str) -> None:
        directed = self.arrays["directed_edges"]
        edge = _index(raw, len(directed), "witness edge")
        if tuple(directed[edge]) != (source, target):
            raise ValueError("P05A witness has a foreign directed edge index")
        if domain_id == HISTORICAL_DOMAIN_ID and not self.arrays["b_edges"][edge]:
            raise ValueError("P05A witness edge is outside the expected graph domain")

    def check_witness(self, key: AttemptKey, row: Mapping[str, Any]) -> None:
        """Check any selected primary or timed path against measured graph indices."""
        self.arm_index(key.arm_id)
        if key.domain_id not in {HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID}:
            raise ValueError("P05A measured graph has a foreign domain")
        nodes: Sequence[Any]
        sources: Sequence[Any]
        edges: Sequence[Any]
        if key.timed:
            points = _sequence(row.get("q_vertices"), "vertices")
            steps = _sequence(row.get("steps"), "timed steps")
            if not points and not steps:
                return
            if len(points) != len(steps) + 1:
                raise ValueError("P05A timed graph witness does not match its vertices")
            if any(not isinstance(step, Mapping) for step in steps):
                raise ValueError("P05A timed graph witness has a malformed step")
            nodes = [self.identity["start"], *(step.get("target") for step in steps)]
            sources = [step.get("source") for step in steps]
            edges = [step.get("edge_index") for step in steps]
        else:
            path = row.get("route_witness")
            if path is None:
                return
            if not isinstance(path, Mapping):
                raise ValueError("P05A primary graph witness is malformed")
            if (
                key.objective in {"travel", "load"}
                and path.get("interpolation") != P05A_SAMPLED_INTERPOLATION
            ):
                raise ValueError(
                    "P05A sampled witness has the wrong physical interpolation"
                )
            points = _sequence(path.get("q_vertices"), "vertices")
            required, alias = (
                ("path", "nodes") if key.objective == "loss" else ("nodes", "path")
            )
            if required not in path or alias in path:
                raise ValueError(
                    f"P05A {key.objective} witness requires the objective-specific "
                    f"route field {required!r} without the {alias!r} alias"
                )
            nodes = _sequence(path[required], "node indices")
            edges = _sequence(path.get("edge_indices"), "edge indices")
            sources = nodes[:-1]
        if not nodes or len(nodes) != len(points) or len(edges) != len(nodes) - 1:
            raise ValueError(
                "P05A ordered graph witness has inconsistent node and edge counts"
            )
        visited = [
            self._point(vertex, point, key.domain_id)
            for vertex, point in zip(nodes, points, strict=True)
        ]
        if (visited[0], visited[-1]) != (self.identity["start"], self.identity["goal"]):
            raise ValueError(
                "P05A witness endpoints differ from expected graph indices"
            )
        for from_node, to_node, stated_source, edge in zip(
            visited[:-1], visited[1:], sources, edges, strict=True
        ):
            source = _index(stated_source, len(self.arrays["q"]), "witness source")
            if source != from_node:
                raise ValueError(
                    "P05A timed witness source differs from the previous vertex"
                )
            if key.timed and edge is None:
                if source != to_node or key.objective != "timed_loss":
                    raise ValueError("P05A witness has an invalid graph wait")
            else:
                self._edge(source, to_node, edge, key.domain_id)


ResolveExpectedGraph = Callable[[AttemptKey, RefinementSetting], ExpectedGraph]


class ExpectedGraphCache:
    """Rebuild an independently sourced lattice and overlay once per ordered group.

    Process rows grouped by case, spatial setting and task. Each phase uses
    its own cache and retains at most one case, one lattice and one overlay.
    """

    def __init__(self, repo: Path, protocol: PlanarProtocol) -> None:
        self._repo = repo
        self._protocol = protocol
        self._tasks = {
            (bank["bank_id"], task["task_id"]): IntegratedMotionTask.from_bank_row(task)
            for bank in protocol.task_bank["banks"]
            for task in bank["tasks"]
        }
        self._geometry: GraphGeometry | None = None
        self._lattice: NestedLattice | None = None
        self._attached: TaskLattice | None = None
        self._overlay: ExpectedGraph | None = None
        self._bounds: dict[str, EdgeEffortBounds] = {}
        self._direction: tuple[float, float] | None = None
        self._task_key: tuple[str, str] | None = None

    def __call__(self, key: AttemptKey, setting: RefinementSetting) -> ExpectedGraph:
        task_key = (key.bank_id, key.task_id)
        task = self._tasks.get(task_key)
        if task is None:
            raise ValueError("P05A task is absent from the expected graph registry")

        if self._geometry is None or self._geometry.case_id != key.case_id:
            self._attached = None
            self._overlay = self._lattice = None
            self._geometry = realize_graph_geometry(
                self._repo, self._protocol, key.case_id
            )
        geometry = self._geometry
        lattice = self._lattice
        if lattice is None or (lattice.historical.n, lattice.edge_n_samples) != (
            setting.grid_n,
            setting.edge_samples,
        ):
            self._attached = None
            self._overlay = self._lattice = lattice = None
            self._bounds = {}
            self._direction = None
            lattice = build_nested_lattice(
                geometry.arms,
                self._protocol.historical_domain,
                self._protocol.domain(geometry.case_id, FULL_DOMAIN_ID),
                n=setting.grid_n,
                edge_n_samples=setting.edge_samples,
            )
            self._lattice = lattice
        if self._attached is None or self._task_key != task_key:
            self._overlay = None
            self._attached = attach_task(lattice, geometry.arms, task)
            self._task_key = task_key

        # Fixed-feed replay also verifies its matched travel and load paths.
        primary_force = key.objective in {"travel", "load", "loss"}
        if (
            self._overlay is None
            or primary_force
            and "nominal" not in self._overlay.arrays
        ):
            arrays = (
                self._force_arrays(geometry, lattice, self._attached, task)
                if primary_force
                else task_geometry_arrays(
                    self._attached, n_base_nodes=len(lattice.q_nodes)
                )
            )
            self._overlay = ExpectedGraph(
                measured_graph(
                    geometry, lattice, arrays, bank_id=key.bank_id, task=task
                ),
                arrays,
                geometry.arms,
            )
        return self._overlay

    def _force_arrays(
        self,
        geometry: GraphGeometry,
        lattice: NestedLattice,
        attached: TaskLattice,
        task: IntegratedMotionTask,
    ) -> Arrays:
        direction = np.asarray([task.direction], dtype=np.float64)
        if self._direction != task.direction:
            self._bounds = {
                name: _bound_block(
                    arm,
                    lattice.q_nodes,
                    lattice.edge_ids,
                    direction,
                    lattice.edge_n_samples,
                )
                for name, arm in geometry.arms.items()
            }
            self._direction = task.direction
        return build_task_force_arrays(
            attached,
            geometry.arms,
            self._bounds,
            0,
            direction,
            n_base_edges=len(lattice.edge_ids),
            n_base_nodes=len(lattice.q_nodes),
            n=lattice.edge_n_samples,
        )
