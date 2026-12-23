"""Read only the historical attachment records and proposed resource plan.

This is a count of possible work. It cannot qualify resources or launch a run.
Run at the P05A.3 repository root with src on PYTHONPATH.
"""

from __future__ import annotations

import json
from pathlib import Path

from inequality_mechanisms.audits.p05a_memory import (
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
    verified_historical_dimensions,
)
from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run


def summarize(repo: Path) -> dict:
    plan = repo / "docs/software/planning/codex/PLANAR_P05A/resource_plan.json"
    setup = json.loads(plan.read_text(encoding="utf-8"))
    if (
        setup["authorization"] != "software_only"
        or setup["registered_budget"] is not None
        or setup["replay_and_retry_allowance"] is not None
    ):
        raise ValueError("This worksheet is for the unfunded proposal only.")
    expected = {
        "p05a_probe_timing_v1": (65, 32, 512),
        "p05a_probe_spatial_v1": (129, 32, 256),
    }
    records = {}
    for spec in setup["proposed_probes"]:
        name = spec["run_id"]
        shape = spec["grid_n"], spec["edge_samples"], spec["ticks"]
        if (
            name in records
            or expected.get(name) != shape
            or inspect_p05a_run(repo, name).status != "reserved"
        ):
            raise ValueError("Proposal or registration differs")
        evidence = verified_historical_dimensions(repo, name)
        n, e, h = evidence.nodes, evidence.directed_edges, spec["ticks"]
        records[name] = {
            "shape": list(shape),
            "historical_manifest_sha256": evidence.source_sha256,
            "historical_nodes": n,
            "historical_directed_edges": e,
            "one_binary64_label_table_bytes": 8 * n * (h + 1),
            "possible_edge_duration_pairs": e * h,
            "two_dense_binary64_costs_bytes": 16 * e * h,
            "unpruned_move_arcs_per_pass": e * h * (h + 1) // 2,
            "unpruned_optional_hold_arcs_per_pass": n * h,
        }
    if records.keys() != expected.keys():
        raise ValueError("Missing proposed diagnostic")
    return {
        "scope": "Historical geometry at proposed clocks, no production estimates",
        "tree_ceiling_bytes": PROCESS_TREE_CEILING,
        "watchdog_reserve_bytes": WATCHDOG_RESERVE,
        "preflight_limit_bytes": PROCESS_TREE_CEILING - WATCHDOG_RESERVE,
        "proposals": records,
    }


if __name__ == "__main__":
    print(json.dumps(summarize(Path.cwd()), indent=2, sort_keys=True))
