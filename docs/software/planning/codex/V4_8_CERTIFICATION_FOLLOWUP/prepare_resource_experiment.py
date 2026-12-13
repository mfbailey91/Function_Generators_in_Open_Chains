"""Prepare the Phase B manifest by reading frozen inputs and the execution host."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_CACHE_REGIME,
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    REPRESENTATION,
)

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "V4_8_REVIEW_FIXES"
ORDER = (192, 193, 72, 73, 74)
CPU_LIMIT = 1800
REPLAY_RESERVE = 6200
CLOSEOUT_RESERVE = 1000
MAX_RETAINED_BYTES = 256 * 1024**2
MAX_TEMPORARY_BYTES = 256 * 1024**2
MAX_RSS_BYTES = 4 * 1024**3


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(repo: Path) -> dict:
    source = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    workload_path = PRIOR / "profile_workload.json"
    profile_path = PRIOR / "resource_profile.json"
    journal_path = PRIOR / "verification/diagnostic_profile.jsonl"
    old_workload = json.loads(workload_path.read_bytes())
    ledger = json.loads(profile_path.read_bytes())["actual_budget_accounting"]
    cells = [old_workload["cells"][index] for index in ORDER]
    for cell in cells:
        body = {key: value for key, value in cell.items() if key != "cell_id"}
        if population_digest(body) != cell["cell_id"]:
            raise ValueError("frozen scientific cell identity changed")
    if len({(r["pair_id"], r["task_id"], r["arm_id"]) for r in cells}) != 1:
        raise ValueError("resource comparison requires the same frozen physical tuple")
    if [r["policy_id"] for r in cells] != [
        "astar",
        "dijkstra",
        "q_euclidean",
        "u_covariant_q_control",
        "u_euclidean",
    ]:
        raise ValueError("frozen resource cell order changed")
    events = [json.loads(line) for line in journal_path.read_bytes().splitlines()]
    (censored,) = [
        event
        for event in events
        if event["event"] == "censored" and event["cell_id"] == cells[0]["cell_id"]
    ]
    argv = (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "BLIS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    )
    environment = capture_population_environment()
    identity = resource_execution_identity(
        environment,
        source_revision=source,
        design_digest=old_workload["design_digest"],
        workers=1,
        cache_regime=PRODUCTION_CACHE_REGIME,
    )
    issues = execution_identity_issues(identity, workers=1)
    if ledger["remaining_cpu_seconds"] - REPLAY_RESERVE - CLOSEOUT_RESERVE < CPU_LIMIT:
        raise ValueError("frozen resource snapshot cannot accommodate stated reserves")
    if ledger["remaining_artifact_bytes"] < MAX_RETAINED_BYTES + MAX_TEMPORARY_BYTES:
        raise ValueError(
            "frozen artifact snapshot cannot accommodate peak diagnostic bytes"
        )
    ram = int(os.sysconf("SC_PHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))
    if not 0 < MAX_RSS_BYTES <= ram // 2:
        raise ValueError("proposed aggregate RSS cap exceeds host allowance")
    frozen_configs = (
        "configs/v4/integrated_evaluation_v1.json",
        "configs/v4/integrated_task_bank_v1.json",
        "configs/v4/paired_population_geometry_bank_v1.json.gz",
    )
    return {
        "schema_version": "v4.8.phase_b_resource_experiment_manifest.v1",
        "status": "prepared_for_owner_review",
        "execution_authorized": False,
        "execution_status": "not_executed",
        "certification_source": source,
        "scientific_design_digest": old_workload["design_digest"],
        "frozen_configuration_sha256": {
            relative: _digest(repo / relative) for relative in frozen_configs
        },
        "prospective_root": "results/v4_review/v4_7_fine_resource_qualification",
        "production_representation": REPRESENTATION,
        "predecessors": {
            "old_diagnostic_workload_sha256": _digest(workload_path),
            "old_profile_sha256": _digest(profile_path),
            "old_diagnostic_journal_sha256": _digest(journal_path),
            "first_previously_censored_cell_id": censored["cell_id"],
            "prior_completion_cpu_lower_bound_seconds": censored[
                "completion_cpu_lower_bound"
            ],
            "prior_observations_qualify_future_bounds": False,
        },
        "observed_execution_identity": identity,
        "execution_identity_digest": population_digest(identity),
        "execution_identity_issues": list(issues),
        "machine_specific_qualification_possible_on_observed_configuration": not issues,
        "proposed_thread_controls": {key: "1" for key in argv},
        "ordered_cells": [
            {"ordinal": ordinal, "predecessor_ordinal_zero_based": index, **cell}
            for ordinal, (index, cell) in enumerate(zip(ORDER, cells, strict=True), 1)
        ],
        "ledger_snapshot": ledger,
        "caps": {
            "original_campaign_cpu_seconds": 86400,
            "original_campaign_artifact_bytes": 8 * 1024**3,
            "aggregate_diagnostic_cpu_seconds": CPU_LIMIT,
            "sequential_workers": 1,
            "worker_hard_cpu_seconds": 1650,
            "supervisor_hard_cpu_seconds": 120,
            "cpu_termination_margin_seconds": 30,
            "reserved_independent_replay_cpu_seconds": REPLAY_RESERVE,
            "reserved_closeout_cpu_seconds": CLOSEOUT_RESERVE,
            "additional_retained_bytes": MAX_RETAINED_BYTES,
            "additional_temporary_bytes": MAX_TEMPORARY_BYTES,
            "peak_additional_retained_plus_temporary_bytes": MAX_RETAINED_BYTES
            + MAX_TEMPORARY_BYTES,
            "aggregate_process_tree_peak_rss_bytes": MAX_RSS_BYTES,
            "observed_host_physical_ram_bytes": ram,
            "original_host_ram_fraction_ceiling": 0.5,
        },
        "startup_gates": [
            "Obtain owner authorization and register the guarded Phase B root.",
            "Reconcile live usage, prior attempts and reserves.",
            "Pin clean source and recapture a verified execution fingerprint.",
            "Verify the CPU, peak storage and RSS watchdogs.",
        ],
        "measurement_components": {
            "cold_planning": (
                "Build the first cell's 129×129 lattice at 32 edge samples. Capture "
                "the all-arm implementation and its peak resource use."
            ),
            "query_planning": (
                "Meter attachments, per-arm searches, result extraction and reuse. "
                "The first query may run both algorithms. Measure the cached lookup."
            ),
            "flow": "Run each of the three fine policies at dt=0.0025 with horizon 20. "
            "Record elapsed policy time and preserve any early termination outcomes.",
            "archive": "Use the production cell encoding, pair ZIP writer and its "
            "publication and inventory checks in the fresh guarded diagnostic package. "
            "Account for simultaneous temporary and retained bytes plus final bytes.",
            "validation_replay": (
                "Measure scientific validation and independent replay through native "
                "readback with a fresh evaluator and cache. Record archive readback "
                "and any independent execution separately."
            ),
        },
        "stop_conditions": [
            "A preflight condition, cap or reserved margin fails.",
            "Work cannot finish within the remaining cap. Retain its "
            "actual charge and censored lower bound. Leave later cells unstarted.",
            "The ordered work settles. A reliable bound still requires "
            "independent evidence of cold cost, reuse and archive overhead.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.repo.resolve()), indent=2, allow_nan=False))
