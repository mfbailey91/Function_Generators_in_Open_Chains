"""The v3 diagnostic budget requires independent evidence for both phases."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_memory import (
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
    verified_historical_dimensions,
    verify_runtime_dimensions,
)
from inequality_mechanisms.audits.p05a_qualification import (
    PHASES,
    SUPPLEMENTS,
    DiagnosticDesign,
    component_reservations,
    derive_memory_proof,
    verify_diagnostic_memory,
)
from inequality_mechanisms.audits.planar_p05a import _reviewed_memory_inputs
from inequality_mechanisms.audits.planar_paths import RunAdmissionError

REPO = Path(__file__).resolve().parents[2]
LIMIT = PROCESS_TREE_CEILING - WATCHDOG_RESERVE
TIMING = "p05a_probe_timing_v1"
SPATIAL = "p05a_probe_spatial_v1"


def _design(name=TIMING):
    return DiagnosticDesign(
        name,
        verified_historical_dimensions(REPO, name),
        (65, 32, 512) if name == TIMING else (129, 32, 256),
        source_revision="a" * 40,
        workload_sha256="b" * 64,
        execution_sha256="c" * 64,
    )


def _basis(design):
    # Deliberately synthetic residuals. Production needs a separate reviewed
    # record for each phase, independently of the run's memory quotation.
    return {
        name: {
            "phase": name,
            "design_sha256": design.digest,
            "residual_upper_bytes": dict.fromkeys(SUPPLEMENTS, 1024 * (i + 1)),
            "poll_growth_bytes": WATCHDOG_RESERVE // 2,
            "cleanup_growth_bytes": WATCHDOG_RESERVE // 2,
        }
        for i, name in enumerate(PHASES)
    }


@pytest.mark.parametrize("name", [TIMING, SPATIAL])
def test_bound_includes_concurrent_graph_cache_and_verifier(name):
    design = _design(name)
    charges = component_reservations(design)
    n, e = design.graph.nodes, design.graph.directed_edges
    h = design.settings[-1]
    assert charges["arrival_proof"]["proof_labels"] == 8 * n * (h + 1)
    assert charges["arrival_proof"]["proof_cache"] == 4 * 1024**2
    assert charges["arrival_proof"]["proof_cache_overlap"] >= 2048 * 16
    assert charges["topology"]["proof_topology"] >= 128 * (n + e)
    assert charges["sealed_readback"]["force_arrays"] >= 2 * 3 * (24 * (n + e))
    assert charges["fixed_controls"]["direct_and_matched"] > 0
    assert charges["retry"]["producer_arrays"] > 0
    assert charges["retry"]["proof_labels"] > 0
    assert {"startup", "publication", "finalization"} <= charges.keys()
    basis = _basis(design)
    proof = derive_memory_proof(design, basis)
    peaks = verify_diagnostic_memory(design, basis, proof)
    assert peaks["generation"] < peaks["independent_replay"]
    assert peaks["generation"] >= max(sum(row.values()) for row in charges.values())


@pytest.mark.parametrize("phase", PHASES)
def test_per_phase_exact_boundary_and_one_byte_over(phase):
    design = _design()
    basis = _basis(design)
    quote = derive_memory_proof(design, basis)
    peaks = verify_diagnostic_memory(design, basis, quote)
    residual = basis[phase]["residual_upper_bytes"]
    residual["python_and_allocator"] += LIMIT - peaks[phase]
    quote = derive_memory_proof(design, basis)
    assert verify_diagnostic_memory(design, basis, quote)[phase] == LIMIT
    residual["python_and_allocator"] += 1
    with pytest.raises(ValueError, match=phase + ".*watchdog"):
        derive_memory_proof(design, basis)


@pytest.mark.parametrize("item", ["phase", "residual", "bool", "growth", "swap"])
def test_missing_or_stale_independent_bounds_hold(item):
    design = _design()
    basis = _basis(design)
    replay = basis["independent_replay"]
    if item == "phase":
        del basis["independent_replay"]
    if item == "residual":
        del replay["residual_upper_bytes"]["both_phase_inventories"]
    if item == "bool":
        replay["residual_upper_bytes"]["python_and_allocator"] = True
    if item == "growth":
        replay["poll_growth_bytes"] += 1
    if item == "swap":
        basis["independent_replay"] = basis["generation"]
    with pytest.raises(ValueError):
        derive_memory_proof(design, basis)


@pytest.mark.parametrize(
    "change",
    [
        {"source_revision": "d" * 40},
        {"execution_sha256": "e" * 64},
        {"workload_sha256": "f" * 64},
        {"proof_block_cells": 8192},
        {"proof_cache_bytes": 0},
        {"edge_block_size": 128},
        {"cost_cache_bytes": 0},
    ],
)
def test_qualification_bound_to_runtime_design(change):
    design = _design()
    with pytest.raises(ValueError, match="design"):
        derive_memory_proof(replace(design, **change), _basis(design))


def test_proposal_cannot_certify_its_own_numbers():
    design = _design()
    basis = _basis(design)
    proof = derive_memory_proof(design, basis)
    wrong = deepcopy(proof)
    wrong["phase_live_bytes"]["generation"]["arrival_proof"]["proof_labels"] -= 1
    with pytest.raises(ValueError, match="independent"):
        verify_diagnostic_memory(design, basis, wrong)
    proof["workers"] = True
    with pytest.raises(ValueError, match="independent"):
        verify_diagnostic_memory(design, basis, proof)
    with pytest.raises(RunAdmissionError, match="independent"):
        _reviewed_memory_inputs(REPO, TIMING)


@pytest.mark.parametrize("wrong", ["nodes", "edges", "float", "bool"])
def test_runtime_shape_checked_exactly(wrong):
    graph = _design().graph
    verify_runtime_dimensions(graph, nodes=22203, directed_edges=159456)
    with pytest.raises(ValueError, match="dimensions"):
        verify_runtime_dimensions(
            graph,
            nodes={"nodes": 22202, "float": 22203.0, "bool": True}.get(wrong, 22203),
            directed_edges=159457 if wrong == "edges" else 159456,
        )
