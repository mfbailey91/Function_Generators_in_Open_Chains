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
    AUTHORIZATION,
    BUDGET,
    CLOCK,
    MEMORY,
    MODE,
    PLAN,
    TIMING_ID,
    authorization,
    budget,
    config_body,
    mission_pin,
    pointer,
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
from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
    worker_source_revision,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PLANAR_PROTOCOL_REL
from inequality_mechanisms.experiments.v4.integrated_task_bank import BANK_REL
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.span_controlled_atlas_config import (
    FROZEN_V3_6D_REGISTRY_REL,
)

CONFIG = P05A_PROTOCOL_REL.parent / f"{TIMING_ID}.json"
RESOURCE_PLAN = PLAN / "resource_plan.json"


def _source(repo: Path, baseline: str, destination: str) -> str:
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

    if os.path.lexists(job_path()):
        raise RunAdmissionError("P05A external timing job already exists")
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    if len(verify_mission_locks(repo, registry)) != 36:
        raise RunAdmissionError("P05A registration requires all 36 predecessor locks")
    run = inspect_p05a_run(repo, TIMING_ID)
    target = repo / destination
    _assert_no_symlink_components(repo, target, label="P05A registered root")
    if (
        run.status != "reserved"
        or run.registered_root != destination
        or target.exists()
    ):
        raise RunAdmissionError("P05A timing destination is not fresh and reserved")
    for path in (CLOCK, AUTHORIZATION, MEMORY):
        _assert_no_symlink_components(repo, repo / path, label="P05A admission record")
        if (repo / path).exists():
            raise RunAdmissionError(
                f"P05A registration record already exists at {path}"
            )
    return worker_source_revision(repo)


def registration_files(repo: Path) -> dict[Path, dict[str, Any]]:
    """Derive prospective files on clean source S, without creating a destination."""
    repo = repo.resolve(strict=True)
    spec = budget(repo)
    source = _source(repo, spec["baseline"], spec["destination"])
    mission = _duplicate_safe_json(_committed_file(repo, P05A_MISSION_REL.as_posix()))
    original = _duplicate_safe_json(_committed_file(repo, CONFIG.as_posix()))
    if (
        mission.get("launch_authorization") != "software_only"
        or "monitored_admissions" in mission
        or any(
            row.get("status") != "reserved"
            for row in mission["run_admissions"].values()
        )
        or set(mission["run_admissions"])
        != {TIMING_ID, *spec["other_run_ids_must_stay_reserved"]}
        or original.get("status") != "proposed"
        or any(original.get(k) != v for k, v in spec["run"].items())
        or spec["expected_shards"] != P05A_DIAGNOSTIC_SHARDS
    ):
        raise RunAdmissionError(
            "P05A source has a prior admission or differs from the proposal"
        )

    shards = _candidate_shards(spec["expected_shards"])
    config = config_body(spec, source)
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
    config["memory_preflight"] = pointer(MEMORY, memory)
    validate_workload(config, spec)
    verify_monitored_record(design, config, repo, memory)
    if workload != diagnostic_workload_digest(config, shards):
        raise RunAdmissionError("P05A registered workload changed with derived fields")

    upstream = _duplicate_safe_json(
        _committed_file(repo, PLANAR_PROTOCOL_REL.as_posix())
    )["upstream"]["file_sha256"]
    inputs = {"config": pointer(CONFIG, config)}
    for role, path in (("bank", FROZEN_V3_6D_REGISTRY_REL), ("task", BANK_REL)):
        lock = RunInput(path.as_posix(), upstream[path.as_posix()])
        _verified_input_file(repo, lock)
        inputs[role] = asdict(lock)

    mission["launch_authorization"] = "explicit_registered_admissions"
    mission["monitored_admissions"] = {TIMING_ID: mission_pin(config)}
    mission["run_admissions"][TIMING_ID] = {
        "status": "admitted",
        "reason": "One local monitored run at 65/32/512 with no retries.",
        "inputs": inputs,
        "expected_shards": dict(shards),
    }
    validate_selector(mission, config)
    resources = _duplicate_safe_json(_committed_file(repo, RESOURCE_PLAN.as_posix()))
    resources.update(
        authorization=mission["launch_authorization"],
        registered_budget={
            "run_id": TIMING_ID,
            "resource_mode": MODE,
            "config": inputs["config"],
            "bounded_attempt": asdict(BUDGET),
            "static_v3_qualified": False,
            "allowance": config["allowance"],
            "lifecycle": config["lifecycle"],
            "sealed_verification": config["sealed_verification"],
        },
        replay_and_retry_allowance={
            "run_id": TIMING_ID,
            "replay_cpu_seconds": config["allowance"]["replay_cpu_seconds"],
            "retry_cpu_seconds": config["allowance"]["retry_cpu_seconds"],
        },
    )
    if (
        _git(repo, "rev-parse", "HEAD").strip() != source
        or _git(repo, "status", "--porcelain").strip()
    ):
        raise RunAdmissionError("P05A source changed during registration")
    return {
        P05A_MISSION_REL: mission,
        RESOURCE_PLAN: resources,
        CONFIG: config,
        CLOCK: spec["clock_record_on_adoption"],
        AUTHORIZATION: authorization(source),
        MEMORY: memory,
    }
