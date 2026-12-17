#!/usr/bin/env python3
"""Read-only verification of the software-only P05A candidate and its holds."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from inequality_mechanisms.audits.p05a_calibration import (
    calibration_shards,
)
from inequality_mechanisms.audits.planar_p05a import (
    inspect_p05a_run,
    preflight_p05a_fresh,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
    load_mission_registry,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.acceptance import (
    RefinementSetting,
    evaluate_refinement,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    build_resource_workload,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    calibration_workload_sha256,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.search.timed_paths_streaming import streaming_memory


def verify_candidate(repo: Path) -> dict[str, object]:
    protocol = load_p05a_protocol(repo)
    mission = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    locks = verify_mission_locks(repo, mission)
    statuses = {}
    for root in mission.result_roots:
        run = inspect_p05a_run(repo, Path(root).name)
        if run.status != "reserved" or (repo / root).exists():
            raise ValueError(
                "P05A software-only candidate has an opened scientific scope"
            )
        try:
            preflight_p05a_fresh(repo, run.run_id)
        except RunAdmissionError as exc:
            if "reserved" not in str(exc):
                raise
        else:
            raise ValueError("P05A reserved root passed generation preflight")
        statuses[run.run_id] = run.status
    if (repo / P05A_RESULT_PARENT).exists():
        raise ValueError("P05A software-only result parent has been created")
    calibration = build_resource_workload(protocol.config, scope="calibration")
    deterministic = build_resource_workload(
        protocol.config,
        scope="deterministic",
        deterministic_setting=RefinementSetting(65, 32),
    )
    inventory = evaluate_refinement((), frozen_input_digests(protocol), protocol.config)
    memory = {
        name: asdict(
            streaming_memory(
                nodes, edges, ticks, edge_block_size=1024, cache_bytes=2**24
            )
        )
        for name, (nodes, edges, ticks) in {
            "fine_spatial_old_observed_dimensions": (88_211, 636_592, 256),
            "fine_timing_old_observed_dimensions": (22_203, 159_456, 512),
        }.items()
    }
    return {
        "schema_version": "planar.paths.p05a.software_readback.v1",
        "status": "pass",
        "scientific_status": "incomplete_execution",
        "owner_review": "pending",
        "verified_predecessor_locks": len(locks),
        "protocol_sha256": protocol.digest,
        "candidate_clocks": protocol.config["numerics"]["timed_ticks_ladder"],
        "runs": statuses,
        "whole_process_memory_bound": "not_qualified",
        "conditional_solver_array_memory_bytes": memory,
        "calibration_workload_sha256": calibration_workload_sha256(protocol),
        "calibration_resource_keys": len(calibration),
        "deterministic_resource_keys": len(deterministic),
        "registered_resource_keys_verified": 0,
        "expected_calibration_shards": len(calibration_shards(protocol)),
        "expected_calibration_primary_attempts": inventory["expected_primary_attempts"],
        "expected_calibration_timed_attempts": inventory["expected_timed_attempts"],
        "expected_deterministic_attempts": sum(
            len(key.attempts) for key in deterministic
        ),
        "verified_probe_rows": 0,
        "verified_calibration_attempts": 0,
        "verified_deterministic_attempts": 0,
        "numerical_gate": inventory["status"],
    }


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    print(json.dumps(verify_candidate(repo), indent=2, sort_keys=True))
