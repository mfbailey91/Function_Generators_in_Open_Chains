"""Prospective P05A diagnostic memory reservations and reviewed residuals.

A proposal cannot establish its own peak. Charge countable arrays even if
allocator reuse would reduce RSS. Every other live cost requires a positive
separate machine-specific upper bound in each phase. No historical RSS or
timing measurement supplies such a bound.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from typing import Any

from inequality_mechanisms.audits.p05a_memory import (
    DIAGNOSTIC_MEMORY_SCHEMA,
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
    VerifiedGraphDimensions,
    _allocation_minima,
    verify_runtime_dimensions,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_SHA256,
    P05A_STUDY_ID,
)

PHASES = ("generation", "independent_replay")
SUPPLEMENTS = (
    "python_and_allocator",
    "interpreter_and_numeric_libraries",
    "supervisor_meter_and_live_children",
    "lattice_rejections_and_graph_heap",
    "native_temporaries_and_model_excess",
    "both_phase_inventories",
    "serialization_and_archive_scratch",
    "retained_retry_and_cleanup",
)
DIAGNOSTIC_SHAPES = {
    "p05a_probe_timing_v1": (65, 32, 512),
    "p05a_probe_timing_v2": (65, 32, 512),
    "p05a_probe_timing_v3": (65, 32, 512),
    "p05a_probe_timing_v4": (65, 32, 512),
    "p05a_probe_timing_v5": (65, 32, 512),
    "p05a_probe_timing_v6": (65, 32, 512),
    "p05a_probe_spatial_v1": (129, 32, 256),
}


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


@dataclass(frozen=True, slots=True)
class DiagnosticDesign:
    """Workload includes the contracts, fixed banks and ordered shard roster."""

    run_id: str
    graph: VerifiedGraphDimensions
    settings: tuple[int, int, int]
    source_revision: str
    workload_sha256: str
    execution_sha256: str
    edge_block_size: int = 1024
    cost_cache_bytes: int = 16 * 1024**2
    proof_block_cells: int = 2048
    proof_cache_bytes: int = 4 * 1024**2
    replay_blocks: tuple[int, int, int, int] | None = None

    def __post_init__(self) -> None:
        verify_runtime_dimensions(
            self.graph, nodes=self.graph.nodes, directed_edges=self.graph.directed_edges
        )
        if (
            type(self.run_id) is not str
            or type(self.settings) is not tuple
            or self.settings != DIAGNOSTIC_SHAPES.get(self.run_id)
            or (
                self.replay_blocks is not None
                and (
                    type(self.replay_blocks) is not tuple
                    or len(self.replay_blocks) != 4
                    or any(
                        type(value) is not int or value < minimum
                        for value, minimum in zip(
                            self.replay_blocks, (1, 0, 1, 0), strict=True
                        )
                    )
                )
            )
            or any(type(x) is not int for x in self.settings)
            or any(
                type(value) is not int or value < minimum
                for value, minimum in (
                    (self.edge_block_size, 1),
                    (self.cost_cache_bytes, 0),
                    (self.proof_block_cells, 1),
                    (self.proof_cache_bytes, 0),
                )
            )
            or any(
                not isinstance(item, str)
                or not re.fullmatch(f"[0-9a-f]{{{size}}}", item)
                for item, size in (
                    (self.source_revision, 40),
                    (self.workload_sha256, 64),
                    (self.execution_sha256, 64),
                    (self.graph.source_sha256, 64),
                )
            )
        ):
            raise ValueError("P05A invalid diagnostic design or block settings")

    @property
    def digest(self) -> str:
        return digest(asdict(self))


def component_reservations(design: DiagnosticDesign) -> dict[str, dict[str, int]]:
    """Count allocations independently from the proposed or measured peak.

    Multiple epochs of large arrays are deliberately charged together where
    retained references can overlap. Coefficients and graph masks below cover
    a full task. Python graph objects, retained exceptions, native workspaces,
    and unenumerated allocations require reviewed supplements even at startup.
    """
    g = design.graph
    n, e = g.nodes, g.directed_edges
    _, samples, h = design.settings
    labels, solver, coeff, _ = _allocation_minima(
        g,
        horizon=h,
        edge_block_size=design.edge_block_size,
        cache_bytes=design.cost_cache_bytes,
    )
    # Three resident lattices (base, attached and graph rebuild) with two
    # coordinates, two node masks, two edge indices, two edge masks and
    # three travel columns. Charge two overlay copies of endpoint coordinates.
    # Force reservations include diagnostic conflict copies, edge and vertex
    # statuses, node bounds, and both caches at sealed readback.
    graphs = {
        "lattices_and_tasks": 3 * (18 * n + 42 * e) + 2 * (16 * n + 48),
        "force_arrays": 2 * 3 * (48 * e + 48 * n),
    }
    preparation = {
        "force_construction": 3 * (48 * e + 48 * n),
        "edge_index_sort": 24 * e,
    }
    fixed = {
        "loss_coefficients": coeff,
        "fixed_duration_and_evaluation": (8 + 90) * e,
        # Matched travel and load witnesses, demand labels, one direct
        # edge. Python adjacency lists and heaps need a separate bound.
        "direct_and_matched": 2 * (32 * n + 32 * e) + 185 + 90 + 16 * samples,
    }
    producer = {
        "producer_arrays": solver + coeff + 9 * n,
        "producer_model_block": 2048 * min(max(n, e), design.edge_block_size),
        # A freshly evaluated block coexists with the previous cache contents.
        "producer_cache_overlap": 17 * min(e, design.edge_block_size) + 768,
    }
    b = design.proof_block_cells
    edge_step = min(64, b)
    runs = (e + edge_step - 1) // edge_step
    dt = b // edge_step
    tiles = runs * ((h + dt - 1) // dt)
    topology = {"proof_topology": 128 * (n + e)}
    # Use the full graph as the eligible set. The certified and optimistic
    # labels are serialized, while both cached cost arrays remain live.
    arrival = topology | {
        "proof_labels": labels,
        "proof_coefficients": 512 * (e + n),
        "proof_quadrature": min(256, max(n, e)) * (samples * 256 + 2048),
        "proof_scratch": b * 2048,
        "proof_cache": design.proof_cache_bytes,
        "proof_cache_overlap": 16 * b + 512,
        "proof_tile_bitmap": (tiles + 7) // 8,
    }
    joint = graphs | fixed | producer | arrival
    return {
        "startup": {},
        "graph_and_force": graphs | preparation,
        "fixed_controls": graphs | fixed,
        "timed_search": graphs | fixed | producer,
        "topology": graphs | topology,
        "arrival_proof": graphs | arrival,
        "publication": graphs,
        "retry": dict(joint),
        "sealed_readback": dict(joint),
        "finalization": {},
    }


def _live_bytes(
    phase: str,
    design: DiagnosticDesign,
    basis: Mapping[str, Any],
) -> dict[str, dict[str, int]]:
    if (
        not isinstance(basis, Mapping)
        or set(basis)
        != {
            "phase",
            "design_sha256",
            "residual_upper_bytes",
            "poll_growth_bytes",
            "cleanup_growth_bytes",
        }
        or basis.get("phase") != phase
        or basis.get("design_sha256") != design.digest
    ):
        raise ValueError(f"P05A {phase} independent memory design differs")
    extra = basis["residual_upper_bytes"]
    if not isinstance(extra, Mapping) or set(extra) != set(SUPPLEMENTS):
        raise ValueError(f"P05A {phase} incomplete residual upper bounds")
    headroom = [basis["poll_growth_bytes"], basis["cleanup_growth_bytes"]]
    if any(type(v) is not int or v <= 0 for v in [*extra.values(), *headroom]):
        raise ValueError(f"P05A {phase} unverified residual or growth bound")
    if sum(headroom) > WATCHDOG_RESERVE:
        raise ValueError(f"P05A {phase} polling and cleanup exceed watchdog reserve")
    # A smaller proof block increases the tile bitmap even as scratch drops.
    # Use each actual layout rather than maximizing the individual inputs.
    if phase == "independent_replay" and design.replay_blocks is not None:
        edge, cost, cells, cache = design.replay_blocks
        design = replace(
            design,
            edge_block_size=edge,
            cost_cache_bytes=cost,
            proof_block_cells=cells,
            proof_cache_bytes=cache,
            replay_blocks=None,
        )
    live = {
        stage: charge | dict(extra)
        for stage, charge in component_reservations(design).items()
    }
    if max(sum(row.values()) for row in live.values()) > (
        PROCESS_TREE_CEILING - WATCHDOG_RESERVE
    ):
        raise ValueError(f"P05A {phase} live memory exceeds watchdog margin")
    return live


def derive_memory_proof(
    design: DiagnosticDesign, reviewed: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Derive both bounds exclusively from source and reviewed deployment data."""
    if not isinstance(reviewed, Mapping) or set(reviewed) != set(PHASES):
        raise ValueError("P05A needs independent generation and replay memory bounds")
    return {
        "schema_version": DIAGNOSTIC_MEMORY_SCHEMA,
        "run_id": design.run_id,
        "study_id": P05A_STUDY_ID,
        "protocol_sha256": P05A_PROTOCOL_SHA256,
        "design": asdict(design),
        "workers": 1,
        "numeric_threads_per_worker": 1,
        "process_tree_rss_bytes": PROCESS_TREE_CEILING,
        "watchdog_reserve_bytes": WATCHDOG_RESERVE,
        "reviewed_sha256": digest(reviewed),
        "phase_live_bytes": {
            name: _live_bytes(name, design, reviewed[name]) for name in PHASES
        },
    }


def verify_diagnostic_memory(
    design: DiagnosticDesign,
    reviewed: Mapping[str, Mapping[str, Any]],
    proposal: Mapping[str, Any],
) -> dict[str, int]:
    expected = derive_memory_proof(design, reviewed)
    if _canonical(proposal) != _canonical(expected):
        raise ValueError("P05A memory quotation differs from independent stage bounds")
    return {
        name: max(sum(row.values()) for row in stages.values())
        for name, stages in expected["phase_live_bytes"].items()
    }
