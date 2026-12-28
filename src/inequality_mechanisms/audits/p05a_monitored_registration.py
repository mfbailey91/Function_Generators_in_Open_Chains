"""Stage the spatial admission from clean S, with no launch or claim."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory_monitored import (
    derive_monitored_record,
    verify_monitored_record,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    RESOURCE_PLAN,
    SPATIAL_BASELINE,
    SPATIAL_GEOMETRY,
    SPATIAL_ID,
    SPATIAL_QUALIFICATION,
    _registered_resources,
    authorization,
    authorization_path,
    clock_path,
    config_body,
    memory_path,
    pointer,
    validate_workload,
)
from inequality_mechanisms.audits.p05a_spatial_admission import (
    SPATIAL_CONFIG,
    SPATIAL_RECORDS,
    check_spatial_source,
    spatial_budget,
    spatial_registry,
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
from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
    worker_source_revision,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget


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
        require_spatial_location,
    )

    require_spatial_location(repo)
    if os.path.lexists(job_path(run_id)):
        raise RunAdmissionError("P05A external spatial job already exists")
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
        raise RunAdmissionError("P05A spatial destination is not fresh and reserved")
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
) -> tuple[dict[str, Any], dict[str, Any], tuple[tuple[str, str], ...]]:
    """Recompute the execution fingerprint and monitored memory record on source S."""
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
    config["memory_preflight"] = pointer(memory_file, memory)
    validate_workload(config, spec)
    verify_monitored_record(design, config, repo, memory)
    if workload != diagnostic_workload_digest(config, shards):
        raise RunAdmissionError("P05A registered workload changed with derived fields")

    return config, memory, shards


def _check_unchanged_source(repo: Path, source: str) -> None:
    if (
        _git(repo, "rev-parse", "HEAD").strip() != source
        or _git(repo, "status", "--porcelain").strip()
    ):
        raise RunAdmissionError("P05A source changed during registration")


def successor_registration_files(repo: Path) -> dict[Path, dict[str, Any]]:
    """Never prepare another timing run from the previous CLI."""
    raise RunAdmissionError("P05A timing successor registration is retired")


def spatial_registration_files(
    repo: Path, geometry_file: Path, qualification_file: Path
) -> dict[Path, dict[str, Any]]:
    """Authenticate the two independent preparations before writing any output."""
    repo = repo.resolve(strict=True)
    geometry = _duplicate_safe_json(geometry_file)
    qualification = _duplicate_safe_json(qualification_file)
    if not isinstance(geometry, dict) or not isinstance(qualification, dict):
        raise RunAdmissionError("P05A spatial registration needs both records")
    spec = spatial_budget(repo, geometry=geometry, qualification=qualification)
    source = _source(
        repo, SPATIAL_BASELINE, spec["destination"], SPATIAL_ID, SPATIAL_RECORDS
    )
    check_spatial_source(repo, source)
    if (
        source != spec["source_revision"]
        or spec["expected_shards"] != P05A_DIAGNOSTIC_SHARDS
    ):
        raise RunAdmissionError("P05A spatial preparation source or shards differ")

    # The spatial config already exists on S as a reservation without limits.
    # No prior admission file may be replaced.
    _verified_input_file(
        repo,
        RunInput(
            str(SPATIAL_CONFIG),
            "5ddf0a4b2971d0b7f176c75cfb0116192ffc1b96e6b5095a66678f39476f35fa",
        ),
    )
    config, memory, _ = _derive_workload(repo, spec, source, memory_path(SPATIAL_ID))
    mission = spatial_registry(repo, config)
    inputs = mission["run_admissions"][SPATIAL_ID]["inputs"]
    for role in ("bank", "task"):
        _verified_input_file(repo, RunInput(**inputs[role]))
    resources = _registered_resources(repo, config, inputs["config"])
    _check_unchanged_source(repo, source)
    return {
        P05A_MISSION_REL: mission,
        RESOURCE_PLAN: resources,
        SPATIAL_CONFIG: config,
        clock_path(SPATIAL_ID): spec["clock_record_on_adoption"],
        authorization_path(SPATIAL_ID): authorization(source, SPATIAL_ID),
        memory_path(SPATIAL_ID): memory,
        SPATIAL_GEOMETRY: geometry,
        SPATIAL_QUALIFICATION: qualification,
    }
