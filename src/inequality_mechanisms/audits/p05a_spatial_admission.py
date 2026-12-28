"""Bind the spatial diagnostic to its own approval, preparation and source.

The timing admissions are immutable history. Neither the timing authority nor
any timing work may be borrowed by Study A.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_monitored_admission import (
    ADMISSIONS,
    PLAN,
    RESOURCE_PLAN,
    SPATIAL_BASELINE,
    SPATIAL_BUDGET,
    SPATIAL_GEOMETRY,
    SPATIAL_ID,
    SPATIAL_MODE,
    SPATIAL_QUALIFICATION,
    V6_ID,
    _admission_at,
    _approved_budget,
    _registered_resources,
    authorization,
    authorization_path,
    clock_path,
    memory_path,
    mission_pin,
    pointer,
    validate_selector,
    validate_workload,
)
from inequality_mechanisms.audits.p05a_qualification import PHASES, digest
from inequality_mechanisms.audits.planar_paths import (
    RunAdmissionError,
    RunInput,
    _committed_file,
    _verified_input_file,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    _duplicate_safe_json,
    _git,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_REL,
    P05A_PROTOCOL_SHA256,
)

SPATIAL_CONFIG = P05A_PROTOCOL_REL.parent / f"{SPATIAL_ID}.json"
SPATIAL_RECORDS = (
    SPATIAL_GEOMETRY,
    SPATIAL_QUALIFICATION,
    authorization_path(SPATIAL_ID),
    clock_path(SPATIAL_ID),
    memory_path(SPATIAL_ID),
)
_SPATIAL_PATHS = (P05A_MISSION_REL, RESOURCE_PLAN, SPATIAL_CONFIG, *SPATIAL_RECORDS)


def _verify_receipts(
    repo: Path,
    spec: dict[str, Any],
    geometry: Mapping[str, Any],
    qualification: Mapping[str, Any],
) -> None:
    source = geometry.get("revision")
    if (
        not isinstance(source, str)
        or not re.fullmatch("[0-9a-f]{40}", source)
        or geometry.get("dirty") is not False
        or digest(geometry.get("shape")) != digest(spec["run"]["settings"])
        or qualification.get("source_revision") != source
        or qualification.get("run_id") != SPATIAL_ID
        or qualification.get("status") != "pass"
        or type(qualification.get("tests_passed")) is not int
        or qualification["tests_passed"] <= 0
        or any(
            type(qualification.get(key)) is not int or qualification[key] != value
            for key, value in {
                "verified_disposable_rows": 30,
                "numerical_retries": 0,
                "tests_failed": 0,
                "tests_skipped": 0,
            }.items()
        )
    ):
        raise RunAdmissionError(
            "P05A spatial receipts require a qualified clean source"
        )

    # Compare the physical task and mounted geometry to the original pinned
    # task. Only the grid, overlay dimensions, endpoints and array hash change.
    prior = json.loads(
        _git(
            repo,
            "show",
            f"{SPATIAL_BASELINE}:{PLAN}/timing_diagnostic/verification/verified-graph.json",
        )
    )["graph_identity"]
    graph = geometry.get("graph_identity")
    if not isinstance(graph, Mapping):
        raise RunAdmissionError("P05A spatial graph identity missing")
    sha = graph.get("sha256")
    b_count = geometry.get("historical_b_directed_edges")
    counts = spec["expected_graph_counts"]
    n, e = counts["nodes"], counts["directed_edges"]
    expected = dict(
        prior,
        grid_n=129,
        node_count=n,
        edge_count=e,
        start=n - 2,
        goal=n - 1,
        sha256=sha,
    )
    if (
        not isinstance(sha, str)
        or not re.fullmatch("[0-9a-f]{64}", sha)
        or sha == prior["sha256"]
        or digest(graph) != digest(expected)
        or digest({k: geometry.get(k) for k in counts}) != digest(counts)
        or type(b_count) is not int
        or not 66_048 <= b_count <= 66_064
    ):
        raise RunAdmissionError("P05A spatial graph or physical task differs")

    charges = {}
    for kind in ("cpu", "wall"):
        key = f"aggregate_{kind}_seconds"
        value = geometry.get(key)
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not 0 < value < spec["lifecycle"][f"handoff_{kind}_seconds"]
            or not math.isfinite(value)
        ):
            raise RunAdmissionError("P05A spatial preparation charge differs")
        charges[key] = value
    rss = geometry.get("self_peak_rss_bytes_darwin")
    if (
        type(rss) is not int
        or not 0 < rss < spec["lifecycle"]["observed_early_stop_bytes"]
    ):
        raise RunAdmissionError("P05A spatial preparation RSS differs")
    counts["historical_b_directed_edges"] = b_count
    spec.update(
        graph_sha256=sha,
        source_revision=source,
        geometry=pointer(SPATIAL_GEOMETRY, geometry),
        qualification=pointer(SPATIAL_QUALIFICATION, qualification),
        preparation=charges,
    )


def spatial_budget(
    repo: Path,
    *,
    geometry: Mapping[str, Any] | None = None,
    qualification: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Read only pinned limits before preparation, bind both receipts afterwards."""
    draft = _duplicate_safe_json(_verified_input_file(repo, SPATIAL_BUDGET))
    lifecycle = draft["proposed_lifecycle"]
    approved = _approved_budget(SPATIAL_ID)
    if digest({k: lifecycle[k] for k in approved}) != digest(approved):
        raise RunAdmissionError("P05A spatial runtime differs from approved limits")
    phases = lifecycle["phase_budgets"]
    clock = dict(
        draft["proposed_clock"],
        status="adopted",
        schema_version="planar.paths.p05a.timing_clock.v1",
    )
    del clock["physical_deadline_seconds"]
    spec = {
        "baseline": SPATIAL_BASELINE,
        "resource_mode": SPATIAL_MODE,
        "static_v3_qualified": False,
        "protocol": {
            "path": P05A_PROTOCOL_REL.as_posix(),
            "sha256": P05A_PROTOCOL_SHA256,
        },
        "clock_record_on_adoption": clock,
        "credit": draft["required_credit"],
        **{
            k: draft[k]
            for k in (
                "branch",
                "run",
                "destination",
                "expected_graph_counts",
                "nominal_model_sha256",
                "other_run_ids_must_stay_reserved",
                "expected_shards",
                "per_phase_work_template",
                "reader_proof_work_across_both_phases",
            )
        },
        **{
            k: draft[f"proposed_{k}"]
            for k in (
                "allowance",
                "recovery_limits",
                "sealed_verification",
                "transport",
                "lifecycle",
            )
        },
        "limits": {
            **draft["proposed_storage"],
            **{k: v for k, v in phases["generation"].items() if k != "wall_seconds"},
            "peak_rss_bytes": lifecycle["observed_ceiling_bytes"],
        },
        "worker_wall_seconds": {r: phases[r]["wall_seconds"] for r in PHASES},
    }
    if geometry is None and qualification is None:
        mission = _duplicate_safe_json(_committed_file(repo, str(P05A_MISSION_REL)))
        if SPATIAL_ID not in mission["monitored_admissions"]:
            return spec
        geometry = _duplicate_safe_json(_committed_file(repo, str(SPATIAL_GEOMETRY)))
        qualification = _duplicate_safe_json(
            _committed_file(repo, str(SPATIAL_QUALIFICATION))
        )
    if not isinstance(geometry, Mapping) or not isinstance(qualification, Mapping):
        raise RunAdmissionError("P05A spatial admission requires both receipts")
    _verify_receipts(repo, spec, geometry, qualification)
    return spec


def spatial_registry(repo: Path, config: Mapping[str, Any]) -> dict[str, Any]:
    """Rebuild the whole registry, changing only the reserved spatial entry."""
    mission = _admission_at(repo, SPATIAL_BASELINE)
    previous = mission["run_admissions"][V6_ID]
    mission["run_admissions"][SPATIAL_ID] = {
        "status": "admitted",
        "reason": (
            "Study A only. One 129/32/256 spatial attempt with 80 CPU-hours, "
            "100 elapsed hours, 4 GiB observed memory and zero retries."
        ),
        "inputs": {**previous["inputs"], "config": pointer(SPATIAL_CONFIG, config)},
        "expected_shards": previous["expected_shards"],
    }
    mission["monitored_admissions"][SPATIAL_ID] = mission_pin(config)
    validate_selector(mission, config)
    return mission


def check_spatial_source(repo: Path, source: str) -> None:
    """Keep all reviewed timing inputs and the original reservation intact at S."""
    if _git(
        repo, "merge-base", SPATIAL_BASELINE, source
    ).strip() != SPATIAL_BASELINE or _git(
        repo,
        "diff",
        "--name-only",
        SPATIAL_BASELINE,
        source,
        "--",
        str(ADMISSIONS),
        str(P05A_MISSION_REL),
        str(RESOURCE_PLAN),
        str(P05A_PROTOCOL_REL.parent),
        SPATIAL_BUDGET.path,
        str(PLAN / "timing_v6"),
    ):
        raise RunAdmissionError("P05A spatial source differs from historical inputs")


def verify_spatial_scope(
    repo: Path,
    mission: Mapping[str, Any],
    config: Mapping[str, Any],
    *,
    read_only: bool,
) -> None:
    """Require the exact registration on S and reject later changes to any pin."""
    spec = spatial_budget(repo)
    source = validate_workload(config, spec)
    check_spatial_source(repo, source)
    commits = _git(
        repo, "rev-list", "--first-parent", "--reverse", f"{source}..HEAD"
    ).splitlines()
    if (
        not commits
        or (not read_only and len(commits) != 1)
        or _git(repo, "show", "-s", "--format=%P", commits[0]).strip() != source
        or set(_git(repo, "diff", "--name-only", source, commits[0]).splitlines())
        != {str(path) for path in _SPATIAL_PATHS}
        or _git(
            repo,
            "diff",
            "--name-only",
            commits[0],
            "HEAD",
            "--",
            *map(str, _SPATIAL_PATHS),
        )
    ):
        raise RunAdmissionError(
            "P05A spatial registration must be a separate commit over S"
        )
    expected = spatial_registry(repo, config)
    if digest(mission) != digest(expected):
        raise RunAdmissionError(
            "P05A spatial mission or underlying timing history differs"
        )
    inputs = expected["run_admissions"][SPATIAL_ID]["inputs"]
    resources = _registered_resources(repo, dict(config), inputs["config"])
    for pin in (
        pointer(P05A_MISSION_REL, expected),
        pointer(RESOURCE_PLAN, resources),
        pointer(authorization_path(SPATIAL_ID), authorization(source, SPATIAL_ID)),
        inputs["config"],
        config["geometry"],
        config["qualification"],
        config["clock_adoption"],
    ):
        _verified_input_file(repo, RunInput(**pin))
