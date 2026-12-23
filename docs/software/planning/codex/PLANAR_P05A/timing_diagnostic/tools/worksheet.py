"""Conditional arithmetic and an unapproved timing registration worksheet."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import subprocess
import sys
from pathlib import Path

repo, graph_path, target_path, runtime_path = (Path(value).resolve() for value in sys.argv[1:])
sys.path.insert(0, str(repo / "src"))

from inequality_mechanisms.audits.p05a_memory import (
    PROCESS_TREE_CEILING, WATCHDOG_RESERVE, verified_historical_dimensions,
)
from inequality_mechanisms.audits.p05a_qualification import (
    DiagnosticDesign, PHASES, SUPPLEMENTS, component_reservations, digest,
)
from inequality_mechanisms.audits.planar_p05a import (
    P05A_DIAGNOSTIC_SHARDS, P05A_MISSION_REL, P05A_PROTOCOL_REL, P05A_PROTOCOL_SHA256,
    diagnostic_workload_digest,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import load_p05a_protocol
from inequality_mechanisms.experiments.v4.population_execution_identity import resource_execution_identity

run = "p05a_probe_timing_v1"
target = json.loads(target_path.read_bytes())
graph = json.loads(graph_path.read_bytes())
runtime = json.loads(runtime_path.read_bytes())
history = verified_historical_dimensions(repo, run)
source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
assert source == graph["revision"] == runtime["source_revision"]
assert graph["dirty"] is False and runtime["attestation_issues"] == []
assert graph["nodes"] == history.nodes and graph["directed_edges"] == history.directed_edges
geometry = graph["graph_identity"]
protocol = load_p05a_protocol(repo)
loss_model = nominal_loss_model(protocol.config)
shape = tuple(graph["shape"])
shards = tuple(sorted(P05A_DIAGNOSTIC_SHARDS.items()))
config_file = repo / P05A_PROTOCOL_REL.parent / f"{run}.json"
config = json.loads(config_file.read_bytes())
horizon = shape[2]
nodes = graph["nodes"]
triangular = horizon * (horizon + 1) // 2
width = 64
tile_cells = 2048

def count(edge_count):
    # The two policies are repeated for three arms. Either policy can run two
    # passes. Only the wait-enabled policy contributes hold work.
    overhang = edge_count % width
    full = edge_count - overhang
    padded = sum(
        edges * sum(min(horizon, step * ((arrival + step - 1) // step)) for arrival in range(1, horizon + 1))
        for edges, step in ((full, tile_cells // width), (overhang, tile_cells // max(overhang, 1)))
        if edges
    )
    move = edge_count * triangular
    all_pass_moves = 12 * move
    hold = 6 * nodes * horizon
    trace = 6 * min(nodes - 1, edge_count) * triangular
    return {
        "edges": edge_count,
        "unpruned_move_arcs_per_pass": move,
        "phase_producer_move_cell_ceiling_with_traceback": all_pass_moves + trace,
        "phase_proof_duration_cell_ceiling_with_hold_setup": 12 * padded + 3 * nodes,
        "phase_producer_or_proof_relaxation_ceiling": all_pass_moves + hold,
    }

work = {domain: count(edges) for domain, edges in (
    ("historical_b", graph["historical_b_directed_edges"]), ("full_paired", history.directed_edges),
)}
work_totals = {key: sum(row[key] for row in work.values()) for key in (
    "phase_producer_move_cell_ceiling_with_traceback",
    "phase_proof_duration_cell_ceiling_with_hold_setup",
    "phase_producer_or_proof_relaxation_ceiling",
)}

# Only the measured shape and block options enter the component arithmetic.
# The worksheet workload and execution digests cannot qualify an admitted run.
measured_work = {
    phase: {
        "source_revision": source, "graph_sha256": geometry["sha256"],
        "producer_edge_block": 1024, "producer_cache_bytes": 16 * 1024**2,
        "proof_block_cells": tile_cells, "proof_cache_bytes": 4 * 1024**2,
    }
    for phase in PHASES
}
calculation = config | {
    "scope": "conditional_worksheet_only",
    "timing_work": measured_work,
}
workload = diagnostic_workload_digest(calculation, shards)
runtime_identity = resource_execution_identity(
    runtime["environment"], source_revision=source, design_digest=workload,
    workers=1, cache_regime="conditional_timing_worksheet_only",
)
layout = DiagnosticDesign(run, history, shape, source, workload, digest(runtime_identity))
charges = component_reservations(layout)
stage = {name: sum(parts.values()) for name, parts in charges.items()}
low_cache = component_reservations(dataclasses.replace(layout, cost_cache_bytes=0, proof_cache_bytes=0))
early = PROCESS_TREE_CEILING - WATCHDOG_RESERVE
assert max(stage.values()) == 534_046_300
assert target["target"]["settings"] == list(shape)
assert set(dict(shards)) == set(target["expected_shard_ids"])

print(json.dumps({
    "purpose": "held_before_launch_timing_only",
    "admission": None,
    "source_S": source,
    "admission_A": None,
    "scientific_evidence_E": None,
    "first_live_gate": "registered_admission",
    "protocol_sha256": P05A_PROTOCOL_SHA256,
    "frozen_proposed_config_sha256": hashlib.sha256(config_file.read_bytes()).hexdigest(),
    "frozen_registry_sha256": hashlib.sha256((repo / P05A_MISSION_REL).read_bytes()).hexdigest(),
    "request": target["target"],
    "destination": target["target_root"],
    "expected_rows_per_phase": target["expected_rows_per_phase"],
    "ordered_shards": shards,
    "exact_graph": geometry,
    "historical_dimensions_from": dataclasses.asdict(history),
    "nominal_model_sha256": digest(dataclasses.asdict(loss_model)),
    "clock_pending_owner_adoption": {
        "schema_version": "planar.paths.p05a.timing_clock.v1", "status": "proposed",
        "run_id": run, "protocol_sha256": P05A_PROTOCOL_SHA256,
        "ticks_ladder": [128, 256, 512], "reference_ticks": 256,
        "selected_ticks": 512, "straight_joint_speed": 0.10,
        "deadline_factor": 1.5, "owner_decision": None,
    },
    "work_counts_by_domain": work,
    "work_counts_per_phase": work_totals,
    "worksheet_identity_only": {
        "canonical_operands_sha256": workload,
        "runtime_fingerprint_sha256": digest(runtime_identity),
        "not_an_admission_fingerprint": True,
    },
    "prospective_layout_each_phase": {
        "producer_edge_block": layout.edge_block_size, "producer_cache_bytes": layout.cost_cache_bytes,
        "proof_block_cells": layout.proof_block_cells, "proof_cache_bytes": layout.proof_cache_bytes,
    },
    "memory": {
        "process_tree_ceiling_bytes": PROCESS_TREE_CEILING,
        "watchdog_reserve_bytes": WATCHDOG_RESERVE,
        "preflight_ceiling_bytes": early,
        "component_reservations_each_phase": charges,
        "stage_totals_each_phase": stage,
        "largest_enumerated_stage_bytes": max(stage.values()),
        "residual_headroom_bytes": early - max(stage.values()),
        "zero_cache_comparison_largest_stage_bytes": max(sum(parts.values()) for parts in low_cache.values()),
        "independent_required_residual_upper_bytes": {
            phase: dict.fromkeys(SUPPLEMENTS) for phase in PHASES
        },
        "independent_required_poll_growth_bytes": dict.fromkeys(PHASES),
        "independent_required_cleanup_growth_bytes": dict.fromkeys(PHASES),
        "reviewed_inputs": None,
    },
    "funding": {
        "registered_scientific_cpu_seconds": 0,
        "proposed_generation_cpu_seconds": None, "proposed_replay_cpu_seconds": None,
        "proposed_shared_retry_cpu_seconds": None, "proposed_one_use_reader_cpu_seconds": None,
        "proposed_wall_seconds_by_invocation": None, "proposed_archive_storage_limits": None,
        "credible_runtime_interval_seconds": None,
    },
    "enforcement_needed": [
        "Whole-tree resident peak including transient descendants with positive bounded polling growth and shutdown growth",
        "Outer startup, preparation, sealing and reap CPU and wall ceilings including supervisor use",
        "Combined four-shard and event input, encoded staging and output capture plus bounded authority history including one retry",
        "Exact canonical runtime agreement at launch and inside the isolated workers",
    ],
    "verified_unique_timing_rows": 0,
}, indent=2, sort_keys=True))
