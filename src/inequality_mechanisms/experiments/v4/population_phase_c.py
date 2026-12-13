"""Preflight and settle one diagnostic-only mixed fine-calibration pair."""

from __future__ import annotations

import hashlib
import resource
import shutil
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    FreshGenerationPlan,
    preflight_fresh_generation,
    sha256_file,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_CACHE_REGIME,
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    PHASE_A_MANIFEST,
    _check_frozen_inputs,
    _effective_limits,
    _reconcile_prior_ledger,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    REGISTERED_ROOT as PHASE_B_ROOT,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    validate_phase_b_supervision,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
)

PACKET = Path("docs/software/planning/codex/V4_8_PHASE_B")
MANIFEST = PACKET / "phase_c_mixed_manifest.json"
REGISTRY = PACKET / "phase_c_mixed_mission.json"
REGISTERED_ROOT = "results/v4_review/v4_7_fine_mixed_qualification"
CAMPAIGN_ID = "v4.7_fine_mixed_qualification_v1"
_REHEARSAL = PACKET / "verification/phase_c_partial/fine_rehearsal.json"
_CLOSEOUT = PACKET / "verification/phase_c_partial/closeout_ledger.json"


class MixedDiagnosticError(ValueError):
    """The mixed-pair launch or accounting prerequisites did not hold."""


@dataclass(frozen=True, slots=True)
class MixedLaunch:
    plan: FreshGenerationPlan
    manifest: dict[str, Any]
    execution_identity: dict[str, Any]
    ledger: dict[str, Any]
    limits: PhaseBBudget

    def record(self) -> dict[str, Any]:
        return {
            "schema_version": "v4.8.phase_c_mixed_launch.v1",
            "mission_id": self.plan.mission_id,
            "registered_root": self.plan.registered_root,
            "source_revision": self.plan.identity.source_revision,
            "production_identity": asdict(self.plan.identity),
            "manifest_sha256": self.plan.identity.config_digest,
            "pair_id": self.manifest["pair_id"],
            "expected_cells": self.manifest["expected_cells"],
            "ordered_cell_ids_sha256": self.manifest["ordered_cell_ids_sha256"],
            "native_phase": self.manifest["native_phase"],
            "design_digest": self.manifest["design_digest"],
            "execution_identity": self.execution_identity,
            "execution_digest": population_digest(self.execution_identity),
            "reconciled_prior_ledger": self.ledger,
            "effective_limits": asdict(self.limits),
            "scope": self.manifest["scope"],
        }


def _check_mixed_roster(repo: Path, manifest: dict[str, Any]) -> None:
    if (
        manifest["schema_version"] != "v4.8.phase_c_mixed_manifest.v1"
        or manifest["native_phase"] != "mixed"
        or manifest["scope"] != "mixed_pair_qualification_diagnostic_only"
        or sha256_file(repo / _REHEARSAL) != manifest["fine_rehearsal_sha256"]
    ):
        raise MixedDiagnosticError("mixed manifest or locked rehearsal changed")
    inputs = load_mixed_inputs(repo)
    cells = inputs.cells
    roster = hashlib.sha256(
        "".join(f"{cell.cell_id}\n" for cell in cells).encode()
    ).hexdigest()
    if (
        len(cells) != manifest["expected_cells"]
        or {cell.pair_id for cell in cells} != {manifest["pair_id"]}
        or Counter(cell.column_id for cell in cells) != manifest["cells_by_column"]
        or len({cell.task_id for cell in cells}) != manifest["distinct_tasks"]
        or roster != manifest["ordered_cell_ids_sha256"]
        or inputs.design_digest != manifest["design_digest"]
    ):
        raise MixedDiagnosticError("native mixed roster differs from its authorization")


def _retained_bytes(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise MixedDiagnosticError(f"aliased mixed accounting path: {path.name}")
        if path.is_file():
            total += path.stat().st_size
    return total


def _reconcile_ledger(
    repo: Path, raw: Path, manifest: dict[str, Any], phase_a: dict[str, Any]
) -> dict[str, Any]:
    prior, design = _reconcile_prior_ledger(repo, raw, phase_a)
    phase_b_path = repo / PHASE_B_ROOT
    phase_b = read_population_json(phase_b_path / "settlement.json")
    readback = read_population_json(repo / PACKET / "verification/readback.json")
    closeout = read_population_json(repo / _CLOSEOUT)
    closeout_cpu = sum(row["charged_cpu_seconds"] for row in closeout["new_charges"])
    phase_b_cpu = phase_b["cpu_seconds_charged"]
    phase_b_bytes = _retained_bytes(phase_b_path)
    prior_cpu = prior["total_charged_cpu_seconds"] + phase_b_cpu + closeout_cpu
    prior_bytes = prior["total_retained_bytes"] + phase_b_bytes
    cpu_left = design["max_cpu_seconds"] - prior_cpu
    bytes_left = design["max_artifact_bytes"] - prior_bytes
    caps = manifest["caps"]
    if (
        phase_a["scientific_design_digest"] != manifest["design_digest"]
        or phase_b != readback["resource_settlement"]
        or sha256_file(phase_b_path / "launch.json") != readback["launch_sha256"]
        or sha256_file(phase_b_path / "supervisor.jsonl")
        != readback["supervisor_journal_sha256"]
        or phase_b_cpu <= 0
        or phase_b_bytes != phase_b["diagnostic_retained_bytes"]
        or phase_b["remaining_campaign_cpu_seconds"]
        != prior["remaining_cpu_seconds"] - phase_b_cpu
        or phase_b["remaining_campaign_artifact_bytes"] != bytes_left
        or closeout["status"] != "settled_read_only_checks"
        or closeout_cpu != closeout["cpu_seconds_charged_to_closeout"]
        or closeout["remaining_campaign_cpu_seconds"] != cpu_left
        or closeout["remaining_campaign_artifact_bytes"] != bytes_left
        or caps["reserved_independent_replay_cpu_seconds"]
        != closeout["reserved_independent_replay_cpu_seconds"]
        or caps["reserved_closeout_cpu_seconds"]
        != closeout["reserved_closeout_cpu_seconds"]
    ):
        raise MixedDiagnosticError(
            "mixed launch differs from the verified prior ledger"
        )
    return {
        **prior,
        "phase_b_charged_cpu_seconds": phase_b_cpu,
        "phase_c_closeout_cpu_seconds": closeout_cpu,
        "reserved_independent_replay_cpu_seconds": caps[
            "reserved_independent_replay_cpu_seconds"
        ],
        "reserved_closeout_cpu_seconds": caps["reserved_closeout_cpu_seconds"],
        "total_charged_cpu_seconds": prior_cpu,
        "total_retained_bytes": prior_bytes,
        "remaining_cpu_seconds": cpu_left,
        "remaining_artifact_bytes": bytes_left,
    }


def prepare_mixed_launch(repo: Path, raw: Path) -> MixedLaunch:
    """Authenticate source, charged custody and available host limits without writes."""
    manifest = read_population_json(repo / MANIFEST)
    phase_a = read_population_json(repo / PHASE_A_MANIFEST)
    _check_frozen_inputs(repo, phase_a)
    _check_mixed_roster(repo, manifest)
    plan = preflight_fresh_generation(
        repo,
        registered_root=REGISTERED_ROOT,
        mission_path=REGISTRY,
        inputs=CampaignInputs(
            config_digest=sha256_file(repo / MANIFEST),
            bank_digest=phase_a["frozen_configuration_sha256"][
                "configs/v4/paired_population_geometry_bank_v1.json.gz"
            ],
            task_digest=manifest["ordered_cell_ids_sha256"],
            campaign_id=CAMPAIGN_ID,
        ),
    )
    ledger = _reconcile_ledger(repo, raw.absolute(), manifest, phase_a)
    environment = capture_population_environment()
    identity = resource_execution_identity(
        environment,
        source_revision=plan.identity.source_revision,
        design_digest=manifest["design_digest"],
        workers=1,
        cache_regime=PRODUCTION_CACHE_REGIME,
    )
    issues = execution_identity_issues(identity, workers=1)
    if issues:
        raise MixedDiagnosticError(f"unverified mixed diagnostic identity: {issues}")
    if any(
        pool["num_threads"] != 1 for pool in environment["numerical_runtime"]["pools"]
    ):
        raise MixedDiagnosticError("mixed diagnostic requires one thread per pool")
    reaped = resource.getrusage(resource.RUSAGE_CHILDREN)
    caps = manifest["caps"]
    limits = PhaseBBudget(
        **_effective_limits(
            caps,
            ledger,
            startup_child_cpu_seconds=reaped.ru_utime + reaped.ru_stime,
        ),
        termination_margin_seconds=caps["cpu_termination_margin_seconds"],
        parent_retained_bytes=caps["parent_retained_bytes"],
    )
    if limits.aggregate_cpu_seconds != caps["aggregate_diagnostic_cpu_seconds"]:
        raise MixedDiagnosticError("prior ledger cannot reserve the entire CPU ceiling")
    free_bytes = shutil.disk_usage(plan.destination.parent).free
    if not 0 < limits.combined_bytes <= free_bytes:
        raise MixedDiagnosticError(
            "available disk cannot reserve the combined byte ceiling"
        )
    if limits.peak_rss_bytes > environment["processor"]["physical_memory_bytes"] // 2:
        raise MixedDiagnosticError("mixed diagnostic exceeds the host RSS envelope")
    validate_phase_b_supervision(limits)
    return MixedLaunch(plan, manifest, identity, ledger, limits)


def settle_mixed_diagnostic(
    launch: MixedLaunch, supervisor: dict[str, Any], *, charged_cpu: int
) -> dict[str, Any]:
    """Charge the truthfully retained attempt, including censored work."""
    root = launch.plan.destination
    bytes_before = _retained_bytes(root)
    prior = launch.ledger
    report = {
        "schema_version": "v4.8.phase_c_mixed_settlement.v1",
        "source_revision": launch.plan.identity.source_revision,
        "diagnostic_state": supervisor["status"],
        "worker_supervisor_settlement": supervisor,
        "cpu_seconds_charged": charged_cpu,
        "remaining_campaign_cpu_seconds": prior["remaining_cpu_seconds"] - charged_cpu,
        "diagnostic_bytes_before_settlement": bytes_before,
        "diagnostic_retained_bytes": 0,
        "remaining_campaign_artifact_bytes": prior["remaining_artifact_bytes"],
        "cpu_cap_satisfied": charged_cpu <= launch.limits.aggregate_cpu_seconds,
        "mixed_pair_qualification": (
            "complete" if supervisor["status"] == "completed" else "incomplete"
        ),
        "population_calibration_status": "incomplete",
        "continuation_projection_status": "insufficient_profile",
    }
    while True:
        total = bytes_before + len((strict_json(report) + "\n").encode())
        if total == report["diagnostic_retained_bytes"]:
            break
        report["diagnostic_retained_bytes"] = total
        report["remaining_campaign_artifact_bytes"] = (
            prior["remaining_artifact_bytes"] - total
        )
    publish_population_json(root / "settlement.json", report)
    return report
