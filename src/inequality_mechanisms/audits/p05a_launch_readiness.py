"""Read-only P05A launch readiness, independent of a worker or output package."""

from __future__ import annotations

import os
import resource
import subprocess
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_monitored_admission import (
    SPATIAL_ID,
    SUCCESSOR_ID,
    TIMING_ID,
    TIMING_IDS,
    V3_ID,
    V4_ID,
    V5_ID,
    V6_ID,
    _approved_budget,
    mode_for,
    monitored_registry,
)
from inequality_mechanisms.audits.p05a_qualification import DIAGNOSTIC_SHAPES, digest
from inequality_mechanisms.audits.planar_p05a import (
    P05A_SOFTWARE_QUALIFICATION_ID,
    P05A_SOFTWARE_QUALIFICATION_SHAPE,
    inspect_p05a_run,
    verify_p05a_admitted_inputs,
)
from inequality_mechanisms.audits.planar_paths import (
    PLANAR_MISSION_BRANCH,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    MissionRegistryError,
    ProductionPathError,
    ProductionResumeError,
    ProductionSourceError,
    _assert_no_symlink_components,
    _duplicate_safe_json,
    load_mission_registry,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    monitored_timing_caps,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocolError
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)

_STAGE_REQUIREMENTS = {
    "p05a_calibration_v1": ("verified_diagnostics", "150_exact_resource_keys"),
    "p05a_deterministic_v1": ("accepted_calibration", "102_exact_resource_keys"),
    "p05a_review_v1": ("verified_deterministic_results", "derived_review_admission"),
}


def launch_readiness(repo_root: Path, run_id: str) -> dict[str, Any]:
    """Inspect an exact registered candidate and collect independent blockers."""
    repo = repo_root.resolve(strict=True)
    run = inspect_p05a_run(repo, run_id)
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    dirty = bool(
        subprocess.check_output(
            ["git", "--no-optional-locks", "status", "--porcelain"], cwd=repo
        ).strip()
    )
    blockers = []

    def add(key: str, message: str) -> None:
        blockers.append({"key": key, "detail": message})

    branch = subprocess.check_output(
        ["git", "branch", "--show-current"], cwd=repo, text=True
    ).strip()
    if branch != PLANAR_MISSION_BRANCH:
        add("source_branch", "The candidate is outside its registered branch.")
    if dirty:
        add("source_cleanliness", "The worktree has uncommitted changes.")
    protocol_digest = None
    try:
        protocol_digest = load_p05a_protocol(repo).digest
    except (OSError, PlanarProtocolError, ProductionSourceError) as exc:
        add("frozen_protocol", str(exc))
    lock_count = 0
    try:
        lock_count = len(
            verify_mission_locks(
                repo, load_mission_registry(repo, mission_path=P05A_MISSION_REL)
            )
        )
    except (OSError, MissionRegistryError, ProductionSourceError) as exc:
        add("predecessor_locks", str(exc))
    root = repo / run.registered_root
    shape = (
        P05A_SOFTWARE_QUALIFICATION_SHAPE
        if run_id == P05A_SOFTWARE_QUALIFICATION_ID
        else DIAGNOSTIC_SHAPES.get(run_id)
    )
    mission = _duplicate_safe_json(repo / P05A_MISSION_REL)
    monitored = (
        monitored_registry(mission) and run_id in mission["monitored_admissions"]
    )
    live_monitor = None
    if monitored and run_id == TIMING_ID:
        add(
            "historical_interruption",
            "The original timing attempt is retained for custody.",
        )
    elif monitored and run_id in (SUCCESSOR_ID, V3_ID):
        add(
            "historical_failure",
            "This failed timing attempt has spent its only generation start.",
        )
    elif monitored and run_id in (V4_ID, V5_ID):
        add("historical_censor", f"The {run_id} attempt is retained for custody.")
    elif monitored and run_id == V6_ID:
        add("historical_completion", "The verified v6 timing start is spent.")
    try:
        _assert_no_symlink_components(repo, root, label="P05A registered root")
        if root.exists():
            add("fresh_destination", "The exact fresh root is occupied.")
        if monitored:
            from inequality_mechanisms.audits.p05a_memory_monitored import (
                capture_monitored_environment,
            )
            from inequality_mechanisms.experiments.planar_paths import (
                p05a_bounded_timing,
            )

            if run_id == SPATIAL_ID:
                from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
                    HEADER,
                    MAX_CONTROL_BYTES,
                    MAX_FRAME_BYTES,
                )

                caps = monitored_timing_caps(run_id)
                for name, resource_id, minimum in (
                    (
                        "inherited_cpu_limit",
                        resource.RLIMIT_CPU,
                        caps.verify.aggregate_cpu_seconds,
                    ),
                    (
                        "inherited_file_limit",
                        resource.RLIMIT_FSIZE,
                        MAX_FRAME_BYTES + MAX_CONTROL_BYTES + HEADER.size,
                    ),
                ):
                    if any(
                        limit != resource.RLIM_INFINITY and limit < minimum
                        for limit in resource.getrlimit(resource_id)
                    ):
                        add(
                            name,
                            "An inherited host limit cannot fund the largest phase.",
                        )
                if os.path.lexists(p05a_bounded_timing.job_path(run_id)):
                    add(
                        "existing_authority",
                        "The one-shot external job already exists.",
                    )
                else:
                    live_monitor = p05a_bounded_timing.probe_monitor()
            environment = capture_monitored_environment(repo, run_id)
        else:
            environment = capture_population_environment(archive_root=root)
    except (
        OSError,
        ValueError,
        ProductionPathError,
        MissionRegistryError,
        subprocess.SubprocessError,
    ) as exc:
        add("runtime_or_destination", str(exc))
        environment = capture_population_environment()
    identity = resource_execution_identity(
        environment,
        source_revision=revision,
        design_digest=digest(
            {"run_id": run_id, "protocol": protocol_digest, "shape": shape}
        ),
        workers=1,
        cache_regime="read_only_launch_inspection",
    )
    for issue in execution_identity_issues(identity, workers=1, require_storage=True):
        add(issue, "The current runtime or archive volume has not been attested.")
    pools = environment.get("numerical_runtime", {}).get("pools", ())
    if any(item.get("num_threads") != 1 for item in pools):
        add("numerical_threads", "The active libraries must use one numerical thread.")
    if run.status == "reserved":
        add("registered_admission", run.reason)
        add(
            "phase_allowances",
            "Generation, independent replay and retry limits are absent.",
        )
        if shape is not None:
            add("clock_adoption", "The proposed clock has no registered adoption.")
            add(
                "whole_process_bounds",
                "Both phases need independently reviewed deployment bounds.",
            )
        for requirement in _STAGE_REQUIREMENTS.get(run_id, ()):
            add(requirement, "This prerequisite has no admitted verification receipt.")
    else:
        try:
            verify_p05a_admitted_inputs(
                repo,
                run,
                read_only=run_id in TIMING_IDS,
            )
        except (
            OSError,
            MissionRegistryError,
            ProductionSourceError,
            ProductionPathError,
            ProductionResumeError,
        ) as exc:
            add("admitted_inputs", str(exc))
    if shape is None:
        add("deployed_execution", "This stage requires a campaign or review adapter.")
    return {
        "schema_version": "planar.paths.p05a.launch_readiness.v1",
        "run_id": run_id,
        "registry_status": run.status,
        "registered_root": run.registered_root,
        "source_revision": revision,
        "verified_predecessor_locks": lock_count,
        "processor": environment.get("processor"),
        **(
            {"resource_mode": mode_for(run_id), "static_v3_qualified": False}
            if monitored
            else {}
        ),
        **(
            {"live_monitor": live_monitor, "approved_budget": _approved_budget(run_id)}
            if monitored and run_id in (V6_ID, SPATIAL_ID)
            else {}
        ),
        "shape": shape,
        "execution_adapter": "diagnostic" if shape is not None else None,
        "decision": "held" if blockers else "ready",
        "blockers": blockers,
    }
