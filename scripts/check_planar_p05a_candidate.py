#!/usr/bin/env python3
"""Read-only P05A software and registry checks. No numerical evidence credit."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from inequality_mechanisms.audits.p05a_calibration import (
    calibration_shards,
)
from inequality_mechanisms.audits.p05a_memory_monitored import MONITORED_MEMORY_SCHEMA
from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    MONITORED_IDS,
    SPATIAL_ID,
    SPATIAL_MODE,
    memory_path,
    mode_for,
    monitored_registry,
)
from inequality_mechanisms.audits.planar_p05a import (
    _verify_admitted_contract,
    diagnostic_workload_digest,
    inspect_p05a_run,
    preflight_p05a_fresh,
)
from inequality_mechanisms.audits.planar_paths import (
    RunAdmissionError,
    _committed_file,
    _input_lock,
    _verified_input_file,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
    _assert_no_symlink_components,
    _duplicate_safe_json,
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


def _timing_roots_present(
    repo: Path, admitted_timings: frozenset[str]
) -> dict[str, bool]:
    """Allow only explicitly monitored destinations, including spent runs."""
    if not admitted_timings.issubset(MONITORED_IDS):
        raise ValueError("P05A has an unknown timing admission")
    parent = repo / P05A_RESULT_PARENT
    _assert_no_symlink_components(repo, parent, label="P05A results parent")
    for run_id in admitted_timings:
        _assert_no_symlink_components(
            repo, parent / run_id, label="P05A timing destination"
        )
    if not parent.exists():
        return dict.fromkeys(admitted_timings, False)
    if (
        not admitted_timings
        or not parent.is_dir()
        or any(
            entry.name not in admitted_timings or not entry.is_dir()
            for entry in parent.iterdir()
        )
    ):
        raise ValueError("P05A has an unexpected scientific output")
    return {run_id: (parent / run_id).is_dir() for run_id in sorted(admitted_timings)}


def verify_candidate(repo: Path) -> dict[str, object]:
    repo = repo.resolve(strict=True)
    protocol = load_p05a_protocol(repo)
    mission = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    locks = verify_mission_locks(repo, mission)
    if len(locks) != 36:
        raise ValueError("P05A requires all 36 predecessor locks")
    registry = _duplicate_safe_json(_committed_file(repo, P05A_MISSION_REL.as_posix()))
    monitored = monitored_registry(registry)
    if not monitored and registry.get("launch_authorization") != "software_only":
        raise ValueError("P05A has an unexpected scientific authorization")
    admitted_timings: set[str] = set()
    statuses = {}
    for root in mission.result_roots:
        run = inspect_p05a_run(repo, Path(root).name)
        statuses[run.run_id] = run.status
        if monitored and run.run_id in MONITORED_IDS and run.status == "admitted":
            _, config, _ = _verify_admitted_contract(repo, run, read_only=True)
            pin = _input_lock(config["memory_preflight"], label="monitored record")
            if pin.path != memory_path(run.run_id).as_posix():
                raise ValueError("P05A monitored memory record has the wrong path")
            record = _duplicate_safe_json(_verified_input_file(repo, pin))
            if (
                record.get("schema_version") != MONITORED_MEMORY_SCHEMA
                or record.get("resource_mode") != mode_for(run.run_id)
                or record.get("static_v3_qualified") is not False
                or record.get("run_id") != run.run_id
                or record.get("protocol_sha256") != protocol.digest
                or record["design"]["settings"] != config["settings"]
                or record["design"]["source_revision"]
                != config["timing_work"]["generation"]["source_revision"]
                or record["design"]["execution_sha256"]
                != config["timing_work"]["generation"]["execution_sha256"]
                or record["design"]["workload_sha256"]
                != diagnostic_workload_digest(config, run.expected_shards)
            ):
                raise ValueError("P05A monitored record differs from the admission")
            admitted_timings.add(run.run_id)
            continue
        if run.status != "reserved" or (repo / root).exists():
            raise ValueError("P05A has an unexpected open scientific scope")
        try:
            preflight_p05a_fresh(repo, run.run_id)
        except RunAdmissionError as exc:
            if "reserved" not in str(exc):
                raise
        else:
            raise ValueError("P05A reserved root passed generation preflight")
    occupied = _timing_roots_present(repo, frozenset(admitted_timings))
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
    spatial_present = occupied.pop(SPATIAL_ID, False)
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
        "check_scope": "software_and_registry_only",
        "timing_root_present": any(occupied.values()),
        "timing_roots_present": occupied,
        "timing_resource_mode": MODE if monitored else None,
        "spatial_resource_mode": SPATIAL_MODE
        if SPATIAL_ID in admitted_timings
        else None,
        "spatial_root_present": spatial_present,
        "verified_probe_rows": None if spatial_present or any(occupied.values()) else 0,
        "verified_calibration_attempts": 0,
        "verified_deterministic_attempts": 0,
        "numerical_gate": inventory["status"],
    }


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    print(json.dumps(verify_candidate(repo), indent=2, sort_keys=True))
