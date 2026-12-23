"""Memory admission controls independently of any live run authorization."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_memory import (
    MEMORY_SCHEMA,
    PHASE_LIVE_COMPONENTS,
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
    VerifiedGraphDimensions,
    VerifiedPhaseMemory,
    verified_historical_dimensions,
    verify_memory_envelope,
)
from inequality_mechanisms.search.timed_paths_streaming import streaming_memory

SETTINGS = (129, 32, 256)
GRAPH = VerifiedGraphDimensions("a" * 64, 88211, 636592)
BLOCK = 1024
CACHE = 2**24
LIVE_LIMIT = PROCESS_TREE_CEILING - WATCHDOG_RESERVE


def _proof() -> dict:
    phases = {
        phase: {
            stage: dict.fromkeys(names, 50_000_000)
            for stage, names in PHASE_LIVE_COMPONENTS.items()
        }
        for phase in ("generation", "independent_replay")
    }
    for stage in phases.values():
        for name in ("preparation", "fixed_route_search"):
            stage[name]["loss_coefficients"] = 150_000_000
        stage["timed_search"]["timing_solver_and_coefficients"] = (
            LIVE_LIMIT - (len(stage["timed_search"]) - 1) * 50_000_000
        )
    return {
        "schema_version": MEMORY_SCHEMA,
        "settings": list(SETTINGS),
        "graph": asdict(GRAPH),
        "workers": 1,
        "numeric_threads_per_worker": 1,
        "watchdog_reserve_bytes": WATCHDOG_RESERVE,
        "process_tree_rss_bytes": PROCESS_TREE_CEILING,
        "solver": {
            "label_dtype": "float64",
            "index_dtype": "int64",
            "mask_dtype": "bool",
            "edge_block_size": BLOCK,
            "cost_cache_bytes": CACHE,
        },
        "phase_live_bytes": phases,
    }


def _verify(proof: dict, *, independent=True, ceiling=PROCESS_TREE_CEILING):
    verified = (
        {
            name: VerifiedPhaseMemory(GRAPH, SETTINGS, name, value)
            for name, value in proof["phase_live_bytes"].items()
        }
        if independent
        else None
    )
    return verify_memory_envelope(
        proof,
        settings=SETTINGS,
        graph=GRAPH,
        ceiling_bytes=ceiling,
        edge_block_size=BLOCK,
        cache_bytes=CACHE,
        verified_phase_bounds=verified,
    )


def test_exact_watchdog_boundary_and_one_byte_over() -> None:
    proof = _proof()
    envelope = _verify(proof)
    assert envelope.label_bytes == 8 * 88211 * 257 == 181361816
    assert (
        envelope.solver_bytes
        == streaming_memory(
            88211, 636592, 256, edge_block_size=BLOCK, cache_bytes=CACHE
        ).total_bytes
    )
    assert (
        envelope.generation_live_peak_bytes
        == envelope.replay_live_peak_bytes
        == LIVE_LIMIT
    )
    proof["phase_live_bytes"]["independent_replay"]["timed_search"][
        "archive_scratch"
    ] += 1
    with pytest.raises(ValueError, match="independent_replay.*watchdog margin"):
        _verify(proof)


def test_six_bytes_with_matching_design_cannot_cover_recomputed_array_floor() -> None:
    proof = _proof()
    proof["phase_live_bytes"]["generation"]["timed_search"][
        "timing_solver_and_coefficients"
    ] = 1
    with pytest.raises(ValueError, match="recomputed.*array minimum"):
        _verify(proof)


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ("stale", "verified graph dimensions"),
        ("dtype", "float64.*int64.*bool"),
        ("block", "block/cache"),
        ("threads", "one worker"),
        ("worker_bool", "one worker"),
        ("headroom", "watchdog reserve"),
        ("replay_phase", "generation and independent_replay"),
        ("missing_component", "live components"),
    ],
)
def test_memory_proof_rejects_unverified_execution_design(mutation, reason) -> None:
    proof = _proof()
    if mutation == "stale":
        proof["graph"]["nodes"] -= 1
    elif mutation == "dtype":
        proof["solver"]["label_dtype"] = "float32"
    elif mutation == "block":
        proof["solver"]["edge_block_size"] -= 1
    elif mutation == "threads":
        proof["numeric_threads_per_worker"] = 2
    elif mutation == "worker_bool":
        proof["workers"] = True
    elif mutation == "headroom":
        proof["watchdog_reserve_bytes"] -= 1
    elif mutation == "replay_phase":
        del proof["phase_live_bytes"]["independent_replay"]
    else:
        del proof["phase_live_bytes"]["generation"]["publication"]["archive_scratch"]

    with pytest.raises(ValueError, match=reason):
        _verify(proof)


def test_verified_independent_phase_live_bounds_are_required() -> None:
    proof = _proof()
    with pytest.raises(ValueError, match="independently verified live memory bounds"):
        _verify(proof, independent=False)
    verified = {
        name: VerifiedPhaseMemory(GRAPH, SETTINGS, name, value)
        for name, value in json.loads(json.dumps(proof["phase_live_bytes"])).items()
    }
    proof["phase_live_bytes"]["generation"]["timed_search"]["archive_scratch"] -= 1
    with pytest.raises(ValueError, match="generation.*independently verified"):
        verify_memory_envelope(
            proof,
            settings=SETTINGS,
            graph=GRAPH,
            ceiling_bytes=PROCESS_TREE_CEILING,
            edge_block_size=BLOCK,
            cache_bytes=CACHE,
            verified_phase_bounds=verified,
        )


@pytest.mark.parametrize(
    ("run", "old_id", "expected"),
    [
        ("p05a_probe_spatial_v1", "p05_probe_spatial_fine_v1", (88211, 636592)),
        ("p05a_probe_timing_v1", "p05_probe_timing_fine_v1", (22203, 159456)),
        ("p05a_probe_timing_v2", "p05_probe_timing_fine_v1", (22203, 159456)),
        ("p05a_probe_timing_v3", "p05_probe_timing_fine_v1", (22203, 159456)),
    ],
)
def test_historical_graph_dimensions_require_original_journal_bytes(
    tmp_path, run, old_id, expected
):
    relative = Path("results/planar_paths/planar_2r_v1") / old_id
    source = Path(__file__).resolve().parents[2] / relative
    target = tmp_path / relative
    target.mkdir(parents=True)
    for name in ("manifest.json", "resource.jsonl"):
        (target / name).write_bytes((source / name).read_bytes())
    verified = verified_historical_dimensions(tmp_path, run)
    assert (verified.nodes, verified.directed_edges) == expected
    journal = target / "resource.jsonl"
    journal.write_bytes(journal.read_bytes() + b" ")
    with pytest.raises(ValueError, match="evidence hash differs"):
        verified_historical_dimensions(tmp_path, run)
