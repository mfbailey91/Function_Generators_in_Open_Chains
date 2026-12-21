"""Independent graph operands and phase-specific P05A memory admission math."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np

from inequality_mechanisms.search.timed_paths_streaming import streaming_memory

MEMORY_SCHEMA = "planar.paths.p05a.memory_preflight.v2"
PROCESS_TREE_CEILING = 2 * 1024**3
WATCHDOG_RESERVE = 256 * 1024**2
_F64 = np.dtype(np.float64).itemsize
_I64 = np.dtype(np.int64).itemsize
_BOOL = np.dtype(np.bool_).itemsize
_U8 = np.dtype(np.uint8).itemsize

_COMMON = {
    "lattice_and_connectors",
    "worker_and_library_baseline",
    "supervisor_and_publication",
    "archive_scratch",
}
PHASE_LIVE_COMPONENTS = {
    "preparation": _COMMON
    | {
        "static_and_fixed_route",
        "loss_coefficients",
        "native_preparation_temporaries",
    },
    "fixed_route_search": _COMMON | {"static_and_fixed_route", "loss_coefficients"},
    "timed_search": _COMMON
    | {
        "static_and_fixed_route",
        "timing_solver_and_coefficients",
        "native_duration_block",
    },
    "publication": _COMMON,
}
_PHASES = {"generation", "independent_replay"}
_HISTORICAL = {
    "p05a_probe_spatial_v1": (
        "p05_probe_spatial_fine_v1",
        "dc612b835811873a3c805be4ef8bfed525fe5ab3e071116deb9cc423ff4b52fa",
        (129, 32, 64),
    ),
    "p05a_probe_timing_v1": (
        "p05_probe_timing_fine_v1",
        "650f6babd0afac3d3705af604ed4ca10c9c03446cacebd85533b6bf9de0c618f",
        (65, 32, 128),
    ),
}


@dataclass(frozen=True, slots=True)
class VerifiedGraphDimensions:
    """Exact task overlay dimensions from independently authenticated evidence."""

    source_sha256: str
    nodes: int
    directed_edges: int


@dataclass(frozen=True, slots=True)
class VerifiedPhaseMemory:
    """Independent phase bound; the in-package proposed bytes alone prove nothing."""

    graph: VerifiedGraphDimensions
    settings: tuple[int, int, int]
    phase: Literal["generation", "independent_replay"]
    live_bytes: Mapping[str, Mapping[str, int]]


@dataclass(frozen=True, slots=True)
class MemoryEnvelope:
    """Checked peaks and separately visible allocation operands."""

    label_bytes: int
    solver_bytes: int
    loss_coefficient_bytes: int
    generation_live_peak_bytes: int
    replay_live_peak_bytes: int


def _pinned_bytes(path: Path, digest: str, *, max_bytes: int = 65_536) -> bytes:
    if not path.is_file() or path.resolve() != path:
        raise ValueError(
            f"historical graph evidence is missing or aliased: {path.name}"
        )
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"historical graph evidence hash differs: {path.name}")
    return raw


def verified_historical_dimensions(repo: Path, run_id: str) -> VerifiedGraphDimensions:
    """Verify the exact existing geometry witness without executing a probe.

    The amended clock leaves grid, edge order, physical case and task unchanged.
    The old timing resource measurements are not bounds on the new run.
    """
    if run_id in (
        "p05a_probe_timing_v2",
        "p05a_probe_timing_v3",
        "p05a_probe_timing_v4",
        "p05a_probe_timing_v5",
        "p05a_probe_timing_v6",
    ):
        run_id = "p05a_probe_timing_v1"
    try:
        historical_id, digest, settings = _HISTORICAL[run_id]
    except KeyError:
        raise ValueError("no verified historical graph evidence for this run") from None
    root = (
        repo.resolve(strict=True) / "results/planar_paths/planar_2r_v1" / historical_id
    )
    manifest = json.loads(_pinned_bytes(root / "manifest.json", digest))
    expected = manifest["files"]["resources"]
    if expected["path"] != "resource.jsonl":
        raise ValueError("historical graph journal path differs")
    journal = _pinned_bytes(root / "resource.jsonl", expected["sha256"])
    if len(journal) != expected["bytes"]:
        raise ValueError("historical graph journal size differs")
    shape = ".".join(str(value) for value in settings)
    stage = f"span_j1_175_j2_175/application/application_000/{shape}/exact_attachments"
    events = [
        row
        for line in journal.splitlines()
        if line
        for row in (json.loads(line),)
        if row.get("event") == "stage_completed"
        and row.get("stage_id") == stage
        and row.get("phase") == "exact_attachments"
    ]
    if len(events) != 1:
        raise ValueError(
            "historical graph lacks one verified attachment dimension record"
        )
    event = events[0]
    nodes, edges = event["nodes"], event["directed_edges"]
    if type(nodes) is not int or nodes < 1 or type(edges) is not int or edges < 0:
        raise ValueError("historical graph dimensions are invalid")
    return VerifiedGraphDimensions(digest, nodes, edges)


def _allocation_minima(
    graph: VerifiedGraphDimensions,
    *,
    horizon: int,
    edge_block_size: int,
    cache_bytes: int,
) -> tuple[int, int, int, dict[str, int]]:
    n, e = graph.nodes, graph.directed_edges
    # A directed edge stores two vertex indices. Each planar vertex has two
    # mounted coordinates. Other lattice and force arrays require their own bound.
    geometry = 2 * (n * _F64 + e * _I64)
    labels = n * (horizon + 1) * _F64
    solver = streaming_memory(
        n, e, horizon, edge_block_size=edge_block_size, cache_bytes=cache_bytes
    ).total_bytes
    # One nominal model per arm. LossMoments has four 2-axis arrays,
    # three scalar vectors and one uint8 branch status. LossConstraints adds
    # six scalar vectors and three 2-axis arrays. Both move and hold
    # coefficients are retained during timing search.
    coefficients = (n + e) * ((4 * 2 + 3 + 6 + 3 * 2) * _F64 + _U8)
    # Native evaluation returns seven scalar floats, two axis pairs and
    # two status arrays per element. Model temporaries beyond these output
    # arrays are separately established by the independent live bound.
    cells = min(edge_block_size, max(n, e))
    model_output = cells * ((7 + 2 * 2) * _F64 + 2 * _U8)
    # The streaming adapter masks the owned wait costs and flags per block.
    # Only one loss and one boolean per vertex survive into the timing search.
    solver_and_coefficients = solver + coefficients + n * (_F64 + _BOOL)
    return (
        labels,
        solver,
        coefficients,
        {
            "lattice_and_connectors": geometry,
            "loss_coefficients": coefficients,
            "timing_solver_and_coefficients": solver_and_coefficients,
            "native_duration_block": model_output,
        },
    )


def verify_memory_envelope(
    memory: Mapping[str, Any],
    *,
    settings: Sequence[int],
    graph: VerifiedGraphDimensions,
    ceiling_bytes: int,
    edge_block_size: int,
    cache_bytes: int,
    verified_phase_bounds: Mapping[str, VerifiedPhaseMemory] | None,
) -> MemoryEnvelope:
    """Recompute allocation floors and verify simultaneous phase peaks.

    `verified_phase_bounds` must come from an independent, committed verifier
    for the actual execution. An admission file may quote those values but
    cannot establish them, and coarse RSS observations cannot fill this input.
    """
    if memory.get("schema_version") != MEMORY_SCHEMA:
        raise ValueError("P05A needs a v2 memory proof with verified graph dimensions")
    if (
        len(settings) != 3
        or any(type(value) is not int or value < 1 for value in settings)
        or memory.get("settings") != list(settings)
    ):
        raise ValueError(
            "P05A memory proof has a different grid, quadrature or horizon"
        )
    if memory.get("graph") != asdict(graph):
        raise ValueError("P05A memory proof differs from verified graph dimensions")
    if any(
        type(memory.get(field)) is not int or memory[field] != 1
        for field in ("workers", "numeric_threads_per_worker")
    ):
        raise ValueError(
            "P05A memory proof requires one worker and one numerical thread"
        )
    if (
        type(ceiling_bytes) is not int
        or ceiling_bytes != PROCESS_TREE_CEILING
        or memory.get("process_tree_rss_bytes") != PROCESS_TREE_CEILING
    ):
        raise ValueError("P05A requires the fixed 2 GiB process-tree RSS ceiling")
    if memory.get("watchdog_reserve_bytes") != WATCHDOG_RESERVE:
        raise ValueError("P05A memory proof must retain the 256 MiB watchdog reserve")
    solver = memory.get("solver")
    if (
        not isinstance(solver, Mapping)
        or solver.get("label_dtype") != "float64"
        or solver.get("index_dtype") != "int64"
        or solver.get("mask_dtype") != "bool"
    ):
        raise ValueError(
            "P05A memory proof requires float64, int64 and bool solver arrays"
        )
    if (
        type(solver.get("edge_block_size")) is not int
        or type(solver.get("cost_cache_bytes")) is not int
        or solver["edge_block_size"] != edge_block_size
        or solver["cost_cache_bytes"] != cache_bytes
    ):
        raise ValueError(
            "P05A memory proof differs from the runtime block/cache limits"
        )
    labels, solver_bytes, coeff, minima = _allocation_minima(
        graph,
        horizon=settings[2],
        edge_block_size=edge_block_size,
        cache_bytes=cache_bytes,
    )
    phases = memory.get("phase_live_bytes")
    if not isinstance(phases, Mapping) or set(phases) != _PHASES:
        raise ValueError(
            "P05A memory proof needs both generation and independent_replay"
        )
    peaks = {}
    for phase, stages in phases.items():
        if (
            not isinstance(stages, Mapping)
            or set(stages) != PHASE_LIVE_COMPONENTS.keys()
        ):
            raise ValueError(f"P05A {phase} proof omits a live stage")
        peak = 0
        for stage, amounts in stages.items():
            if (
                not isinstance(amounts, Mapping)
                or set(amounts) != PHASE_LIVE_COMPONENTS[stage]
                or any(
                    type(value) is not int or value <= 0 for value in amounts.values()
                )
            ):
                raise ValueError(
                    f"P05A {phase}/{stage} proof has incomplete live components"
                )
            for component, amount in amounts.items():
                if amount < minima.get(component, 1):
                    raise ValueError(
                        f"P05A {phase}/{stage}/{component} "
                        "is below its recomputed array minimum"
                    )
            peak = max(peak, sum(amounts.values()))
        if peak + WATCHDOG_RESERVE > ceiling_bytes:
            raise ValueError(f"P05A {phase} peak exceeds the watchdog margin")
        peaks[phase] = peak
    if verified_phase_bounds is None or set(verified_phase_bounds) != _PHASES:
        raise ValueError("P05A requires independently verified live memory bounds")
    for phase, stages in phases.items():
        independent = verified_phase_bounds[phase]
        if (
            independent.phase != phase
            or independent.graph != graph
            or tuple(settings) != independent.settings
            or stages != independent.live_bytes
        ):
            raise ValueError(
                f"P05A {phase} differs from its independently verified bound"
            )
    return MemoryEnvelope(
        labels, solver_bytes, coeff, peaks["generation"], peaks["independent_replay"]
    )


# Keep MEMORY_SCHEMA and verify_memory_envelope available for archived v2
# readback. The monitored timing exception has a separate schema and selector.
DIAGNOSTIC_MEMORY_SCHEMA = "planar.paths.p05a.memory_preflight.v3"


def verify_runtime_dimensions(
    graph: VerifiedGraphDimensions, *, nodes: int, directed_edges: int
) -> None:
    """Check the measured attachment before any duration or search allocation."""
    if (
        type(nodes) is not int
        or type(directed_edges) is not int
        or type(graph.nodes) is not int
        or type(graph.directed_edges) is not int
        or nodes < 1
        or directed_edges < 0
        or (nodes, directed_edges) != (graph.nodes, graph.directed_edges)
    ):
        raise ValueError("P05A runtime graph differs from qualified dimensions")
