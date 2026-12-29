#!/usr/bin/env python3
"""Read-only admission inventory and predecessor verification for planar P00."""

from __future__ import annotations

import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_paths import inspect_planar_run
from inequality_mechanisms.audits.v4_production_guard import (
    FINITE_MISSION_REL,
    load_mission_registry,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    PLANAR_PROTOCOL_REL,
    load_planar_protocol,
)

REPO = Path(__file__).resolve().parents[1]
PACKET = Path("docs/software/planning/codex/PLANAR_PATHS")
EXPECTED_STAGES = tuple(f"P{number:02}" for number in range(6))


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _read(repo: Path, relative: Path | str) -> dict[str, Any]:
    value = json.loads((repo / relative).read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {relative}")
    return value


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _verify_review_branch(repo: Path, original: str) -> None:
    """Read-only custody review on the original or its pinned continuation."""
    _require(original == "codex/planar-load-paths", "Unexpected original branch")
    branch = _git(repo, "branch", "--show-current")
    if branch == original:
        return
    _require(branch == "codex/planar-2r-finite-closeout", "Unknown review branch")
    continuation = load_mission_registry(repo, mission_path=FINITE_MISSION_REL)
    _require(
        continuation.branch == branch
        and _git(repo, "merge-base", continuation.base_commit, "HEAD")
        == continuation.base_commit,
        "Review requires the registered Study A ancestry",
    )
    verify_mission_locks(repo, continuation)


def check_planar_paths(repo: Path) -> dict[str, Any]:
    """Verify the authorized scope and input custody without creating result roots."""
    mission_path = PACKET / "mission.json"
    registry = load_mission_registry(repo, mission_path=mission_path)
    mission = _read(repo, mission_path)
    consent = mission["owner_authorization"]
    progress = _read(repo, PACKET / "progress.json")
    stages = tuple(stage["id"] for stage in mission["stages"])
    _verify_review_branch(repo, registry.branch)
    _require(
        stages == tuple(consent["activated_stages"]) == EXPECTED_STAGES
        and set(progress["stages"]) == set(EXPECTED_STAGES)
        and progress["mission_id"] == registry.mission_id,
        "P00–P05 scope and progress disagree",
    )
    _require(
        consent["owner_review"] == progress["owner_review"] == "pending",
        "P00 activation does not confer owner acceptance",
    )
    locks = verify_mission_locks(repo, registry)
    attached = mission["source_inputs"]["attached_sha256"]
    for relative in mission["source_inputs"]["local_text_snapshots"]:
        path = repo / relative
        _require(
            sha256(path.read_bytes()).hexdigest() == attached[path.name],
            f"Original proposal snapshot changed: {relative}",
        )
    historical = _read(repo, "docs/software/planning/codex/PLANAR_P05/readback.json")
    _require(
        historical["baseline_revision"] == mission["roadmap_baseline"]
        and historical["force_atlas"]["html"]["sha256"]
        == attached["Force_Atlas_2R.html"],
        "Historical baseline does not authenticate the supplied force projection",
    )

    prior = mission["frozen_v47_state"]
    population = _read(repo, prior["progress_path"])
    _require(
        population["status"] == prior["state"] == "incomplete_execution"
        and prior["resource_gate"] == "insufficient_profile"
        and population["exact_blocker"] == "resource_projection_insufficient_profile"
        and population["selected_numerical_config_digest"] is None
        and population["frozen_fine_cells_outstanding"]
        == prior["fine_calibration_cells_outstanding"]
        and population["active_profiling"]["c4_authorized"] is prior["C4_authorized"]
        and prior["C4_authorized"] is False
        and prior["budget_transfer_cpu_seconds"] == 0,
        "Inherited V4.7 resource and calibration disposition changed",
    )

    protocol = load_planar_protocol(repo)
    runs = mission["run_admissions"]
    resources = _read(repo, PACKET / "resource_plan.json")
    smoke = resources["smoke"]
    smoke_cpu = smoke["cpu_seconds"]
    smoke_setup = protocol.config["numerics"]["smoke_resolution"]
    run_statuses = {name: inspect_planar_run(repo, name).status for name in runs}
    _require(
        mission["protocol"]
        == {"path": PLANAR_PROTOCOL_REL.as_posix(), "sha256": protocol.digest},
        "The active mission must name the exact frozen study protocol",
    )
    _require(
        protocol.config["study_id"] == mission["study_id"] == resources["study_id"]
        and {Path(root).name for root in registry.result_roots} == set(runs)
        and resources["inherited_v47_budget_transfer_cpu_seconds"] == 0
        and smoke["run_id"] == "p03_load_smoke_v1"
        and smoke["grid_n"] == smoke_setup["grid_n"]
        and smoke["edge_n_samples"] == smoke_setup["edge_samples"]
        and smoke["worker_count"] == smoke["blas_threads_per_worker"] == 1
        and 0 < smoke["retained_max_bytes"] <= smoke["combined_peak_max_bytes"]
        and 0 < smoke["rss_host_fraction_max"] <= 0.5
        and all(type(value) is int and value > 0 for value in smoke_cpu.values())
        and smoke_cpu["aggregate"]
        == smoke_cpu["primary"]
        + smoke_cpu["independent_replay"]
        + smoke_cpu["supervisor_and_settlement"],
        "Planar registry or resource allocation does not match the protocol",
    )
    return {
        "mission": registry.mission_id,
        "owner_review": progress["owner_review"],
        "current_stage": progress["current_stage"],
        "activated_stages": stages,
        "audited_revision": _git(repo, "rev-parse", "HEAD"),
        "roadmap_baseline": mission["roadmap_baseline"],
        "historical_audit_revision": registry.base_commit,
        "protected_git_objects_verified": len(locks),
        "protocol_sha256": protocol.digest,
        "roster": protocol.config["matrix"]["scopes"],
        "registered_run_statuses": run_statuses,
        "p03_smoke_cpu_ceiling": smoke_cpu["aggregate"],
        "scientific_runs_started": progress["scientific_runs_started"],
        "v47": prior,
    }


def main() -> None:
    result = check_planar_paths(REPO)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
