"""Produce candidate files for a separate timing admission commit, never a run."""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory_monitored import (
    derive_monitored_record,
    verify_monitored_record,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    ADMISSIONS,
    BUDGET,
    MODE,
    PLAN,
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ADMISSION,
    V3_ID,
    V4_ID,
    V4_PREDECESSOR,
    authorization,
    authorization_path,
    budget,
    clock_path,
    config_body,
    memory_path,
    mission_pin,
    pointer,
    v3_admission,
    validate_selector,
    validate_workload,
)
from inequality_mechanisms.audits.planar_p05a import (
    P05A_DIAGNOSTIC_SHARDS,
    _candidate_shards,
    _execution_digest,
    _memory_design,
    _verify_diagnostic_capacity,
    diagnostic_workload_digest,
    inspect_p05a_run,
)
from inequality_mechanisms.audits.planar_paths import (
    PLANAR_MISSION_BRANCH,
    RunAdmissionError,
    RunInput,
    _committed_file,
    _verified_input_file,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    _assert_no_symlink_components,
    _duplicate_safe_json,
    _git,
    load_mission_registry,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_REL,
)
from inequality_mechanisms.experiments.planar_paths.p05a_successor_custody import (
    v3_failed_predecessor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
    worker_source_revision,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget

RESOURCE_PLAN = PLAN / "resource_plan.json"
_DRIVER_OBSERVER_REPAIR = "f3c40e1a726560fa227dfb0e424777854f2966e3"


def _source(
    repo: Path, baseline: str, destination: str, run_id: str, records: tuple[Path, ...]
) -> str:
    if (
        _git(repo, "branch", "--show-current").strip() != PLANAR_MISSION_BRANCH
        or _git(repo, "status", "--porcelain").strip()
        or _git(repo, "merge-base", baseline, "HEAD").strip() != baseline
    ):
        raise RunAdmissionError(
            "P05A registration needs a clean, descended planar source"
        )
    from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import (
        job_path,
    )

    if os.path.lexists(job_path(run_id)):
        raise RunAdmissionError("P05A external timing job already exists")
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    if len(verify_mission_locks(repo, registry)) != 36:
        raise RunAdmissionError("P05A registration requires all 36 predecessor locks")
    run = inspect_p05a_run(repo, run_id)
    target = repo / destination
    _assert_no_symlink_components(repo, target, label="P05A registered root")
    if (
        run.status != "reserved"
        or run.registered_root != destination
        or os.path.lexists(target)
    ):
        raise RunAdmissionError("P05A timing destination is not fresh and reserved")
    for path in records:
        _assert_no_symlink_components(repo, repo / path, label="P05A admission record")
        if os.path.lexists(repo / path):
            raise RunAdmissionError(
                f"P05A registration record already exists at {path}"
            )
    return worker_source_revision(repo)


def registration_files(repo: Path) -> dict[Path, dict[str, Any]]:
    """Keep historical callers from preparing a spent timing registration."""
    raise RunAdmissionError("P05A original timing registration is retired")


def _derive_workload(
    repo: Path,
    spec: dict[str, Any],
    source: str,
    memory_file: Path,
    predecessor: dict[str, str],
) -> tuple[dict[str, Any], dict[str, Any], tuple[tuple[str, str], ...]]:
    """Recompute the execution fingerprint and monitored memory record on source S."""
    shards = _candidate_shards(spec["expected_shards"])
    config = config_body(spec, source, predecessor=predecessor)
    _verify_diagnostic_capacity(
        config,
        config["allowance"],
        PhaseBBudget(**config["limits"]),
        config["recovery_limits"],
    )
    workload = diagnostic_workload_digest(config, shards)
    execution = _execution_digest(repo, config, source, workload)
    for row in config["timing_work"].values():
        row["execution_sha256"] = execution
    design = _memory_design(repo, config, proposed_shards=shards)
    memory = derive_monitored_record(design, config, repo)
    config["memory_preflight"] = pointer(memory_file, memory)
    validate_workload(config, spec)
    verify_monitored_record(design, config, repo, memory)
    if workload != diagnostic_workload_digest(config, shards):
        raise RunAdmissionError("P05A registered workload changed with derived fields")

    return config, memory, shards


def _registered_resources(
    repo: Path, config: dict[str, Any], config_lock: dict[str, str]
) -> dict[str, Any]:
    resources = _duplicate_safe_json(_committed_file(repo, RESOURCE_PLAN.as_posix()))
    if not isinstance(resources, dict):
        raise RunAdmissionError("P05A resource plan is malformed")
    run_id = config["run_id"]
    if run_id != V4_ID or resources["registered_budget"]["run_id"] != V3_ID:
        raise RunAdmissionError("P05A requires the spent v3 timing registration")
    resources["v3_spent_timing_registration"] = resources["registered_budget"]
    predecessor = next(
        row for row in resources["proposed_probes"] if row["run_id"] == V3_ID
    )
    resources["proposed_probes"].append({**predecessor, "run_id": run_id})
    resources.update(
        authorization="explicit_registered_admissions",
        registered_budget={
            "run_id": run_id,
            "resource_mode": MODE,
            "config": config_lock,
            "bounded_attempt": asdict(BUDGET),
            "static_v3_qualified": False,
            "allowance": config["allowance"],
            "lifecycle": config["lifecycle"],
            "sealed_verification": config["sealed_verification"],
        },
        replay_and_retry_allowance={
            "run_id": run_id,
            "replay_cpu_seconds": config["allowance"]["replay_cpu_seconds"],
            "retry_cpu_seconds": config["allowance"]["retry_cpu_seconds"],
        },
    )
    return resources


def _check_unchanged_source(repo: Path, source: str) -> None:
    if (
        _git(repo, "rev-parse", "HEAD").strip() != source
        or _git(repo, "status", "--porcelain").strip()
    ):
        raise RunAdmissionError("P05A source changed during registration")


def successor_registration_files(repo: Path) -> dict[Path, dict[str, Any]]:
    """Prepare v4 after all three spent predecessors and their inputs authenticate."""
    repo = repo.resolve(strict=True)
    run_id = V4_ID
    spec = budget(repo, run_id)
    config_file = P05A_PROTOCOL_REL.parent / f"{run_id}.json"
    clock_file, auth_file, memory_file = (
        clock_path(run_id),
        authorization_path(run_id),
        memory_path(run_id),
    )
    source = _source(
        repo,
        _DRIVER_OBSERVER_REPAIR,
        spec["destination"],
        run_id,
        (config_file, clock_file, auth_file, memory_file, V4_PREDECESSOR),
    )
    mission = _duplicate_safe_json(_committed_file(repo, P05A_MISSION_REL.as_posix()))
    previous = v3_admission(repo)
    if (
        mission["monitored_admissions"] != previous["monitored_admissions"]
        or {
            name: row
            for name, row in mission["run_admissions"].items()
            if name != run_id
        }
        != previous["run_admissions"]
        or spec["expected_shards"] != P05A_DIAGNOSTIC_SHARDS
    ):
        raise RunAdmissionError("P05A source changed previously registered admissions")
    # The reservation belongs in the mission alone. No new config, admission
    # receipt or budget may be present at S, and all historical pins must stand.
    for path in (
        ADMISSIONS,
        RESOURCE_PLAN,
        P05A_PROTOCOL_REL.parent / f"{TIMING_ID}.json",
        P05A_PROTOCOL_REL.parent / f"{SUCCESSOR_ID}.json",
        P05A_PROTOCOL_REL.parent / f"{V3_ID}.json",
    ):
        if _git(repo, "rev-parse", f"{source}:{path}") != _git(
            repo, "rev-parse", f"{V3_ADMISSION}:{path}"
        ):
            raise RunAdmissionError(f"P05A predecessor inputs changed at {path}")

    predecessor = v3_failed_predecessor(repo)
    predecessor_input = pointer(V4_PREDECESSOR, predecessor)
    config, memory, shards = _derive_workload(
        repo, spec, source, memory_file, predecessor_input
    )
    previous_inputs = previous["run_admissions"][V3_ID]["inputs"]
    inputs = {
        "config": pointer(config_file, config),
        "bank": previous_inputs["bank"],
        "task": previous_inputs["task"],
    }
    for role in ("bank", "task"):
        _verified_input_file(repo, RunInput(**inputs[role]))
    mission["monitored_admissions"][run_id] = mission_pin(config)
    mission["run_admissions"][run_id] = {
        "status": "admitted",
        "reason": (
            "One 65/32/512 timing attempt after v3 with the driver heartbeat "
            "repair and zero retries."
        ),
        "inputs": inputs,
        "expected_shards": dict(shards),
    }
    validate_selector(mission, config)
    resources = _registered_resources(repo, config, inputs["config"])
    if v3_failed_predecessor(repo) != predecessor:
        raise RunAdmissionError("P05A predecessor changed during registration")
    _check_unchanged_source(repo, source)
    return {
        P05A_MISSION_REL: mission,
        RESOURCE_PLAN: resources,
        config_file: config,
        clock_file: spec["clock_record_on_adoption"],
        auth_file: authorization(source, run_id, predecessor=predecessor_input),
        memory_file: memory,
        V4_PREDECESSOR: predecessor,
    }
