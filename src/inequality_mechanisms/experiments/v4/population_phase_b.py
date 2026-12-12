"""Authorize, reconcile and settle the bounded Phase B resource diagnostic."""

from __future__ import annotations

import math
import resource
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
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_campaign import (
    _read_resource_history,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    PopulationCampaign,
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_CACHE_REGIME,
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)

DOCS = Path("docs/software/planning/codex")
PHASE_A_MANIFEST = DOCS / "V4_8_CERTIFICATION_FOLLOWUP/phase_b_manifest.json"
REGISTRY = DOCS / "V4_8_PHASE_B/mission.json"
REGISTERED_ROOT = "results/v4_review/v4_7_fine_resource_qualification"
CAMPAIGN_ID = "v4.7_fine_resource_qualification_v1"
PRIOR_PREFIX = DOCS / "V4_8_COMPLETION/verification/v4_7_calibration_prefix"
PRIOR_DIAGNOSTIC = DOCS / "V4_8_REVIEW_FIXES"
CUSTODY = Path("results/v4_review/v4_7_calibration_prefix_transport/custody.json")


class PhaseBDiagnosticError(ValueError):
    """The bounded diagnostic could not establish its launch or evidence gates."""


@dataclass(frozen=True, slots=True)
class PhaseBLaunch:
    """A read-only launch decision pinned to one checkout and runtime."""

    plan: FreshGenerationPlan
    manifest: dict[str, Any]
    execution_identity: dict[str, Any]
    ledger: dict[str, Any]
    limits: dict[str, int]

    def record(self) -> dict[str, Any]:
        return {
            "schema_version": "v4.8.phase_b_launch.v1",
            "mission_id": self.plan.mission_id,
            "registered_root": self.plan.registered_root,
            "source_revision": self.plan.identity.source_revision,
            "production_identity": asdict(self.plan.identity),
            "phase_a_manifest_sha256": self.manifest["manifest_sha256"],
            "ordered_cells": self.manifest["ordered_cells"],
            "design_digest": self.manifest["scientific_design_digest"],
            "execution_identity": self.execution_identity,
            "execution_digest": population_digest(self.execution_identity),
            "reconciled_prior_ledger": self.ledger,
            "effective_limits": self.limits,
            "scope": "five_frozen_diagnostic_cells",
        }


def _check_frozen_inputs(repo: Path, manifest: dict[str, Any]) -> None:
    for name, expected in manifest["frozen_configuration_sha256"].items():
        if sha256_file(repo / name) != expected:
            raise PhaseBDiagnosticError(
                f"frozen diagnostic configuration changed: {name}"
            )
    prior = manifest["predecessors"]
    for relative, key in (
        ("profile_workload.json", "old_diagnostic_workload_sha256"),
        ("resource_profile.json", "old_profile_sha256"),
        ("verification/diagnostic_profile.jsonl", "old_diagnostic_journal_sha256"),
    ):
        if sha256_file(repo / PRIOR_DIAGNOSTIC / relative) != prior[key]:
            raise PhaseBDiagnosticError(
                f"prior diagnostic identity changed: {relative}"
            )
    cells = manifest["ordered_cells"]
    if cells[0]["cell_id"] != prior["first_previously_censored_cell_id"]:
        raise PhaseBDiagnosticError("the previously censored cell must be first")
    for expected_ordinal, cell in enumerate(cells, 1):
        body = {
            key: value
            for key, value in cell.items()
            if key not in {"ordinal", "predecessor_ordinal_zero_based", "cell_id"}
        }
        if (
            cell["ordinal"] != expected_ordinal
            or population_digest(body) != cell["cell_id"]
        ):
            raise PhaseBDiagnosticError("frozen diagnostic cell or order changed")
    if [cell["policy_id"] for cell in cells] != [
        "astar",
        "dijkstra",
        "q_euclidean",
        "u_covariant_q_control",
        "u_euclidean",
    ]:
        raise PhaseBDiagnosticError("diagnostic policy order changed")


def _archive_bytes(repo: Path, raw: Path) -> int:
    custody = read_population_json(repo / CUSTODY)
    expected = {row["path"]: row for row in custody["files"]}
    actual = {}
    for path in raw.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise PhaseBDiagnosticError("non-regular member in retained calibration")
        if path.is_file():
            actual[path.relative_to(raw).as_posix()] = path
    if set(expected) != set(actual):
        raise PhaseBDiagnosticError("retained raw calibration inventory changed")
    size = 0
    for name, path in actual.items():
        row = expected[name]
        n = path.stat().st_size
        if n != row["byte_count"] or sha256_file(path) != row["sha256"]:
            raise PhaseBDiagnosticError(f"retained calibration member changed: {name}")
        size += n
    return size


def _prior_diagnostic(repo: Path) -> tuple[int, int]:
    directory = repo / PRIOR_DIAGNOSTIC
    report = read_population_json(directory / "resource_profile.json")
    attempts = report["diagnostic_attempts"]
    total_bytes = 0
    charges = []
    for attempt in attempts:
        name = attempt["journal"]
        relative = Path(name)
        if relative.name != name or name in {"", ".", ".."}:
            raise PhaseBDiagnosticError("invalid previous diagnostic journal path")
        path = directory / "verification" / relative
        if (
            path.stat().st_size != attempt["log_bytes"]
            or sha256_file(path) != attempt["journal_sha256"]
        ):
            raise PhaseBDiagnosticError("previous diagnostic journal identity changed")
        total_bytes += attempt["log_bytes"]
        charges.append(float(attempt["cpu_seconds"]))
    return math.ceil(math.fsum(charges)), total_bytes


def _reconcile_prior_ledger(
    repo: Path, raw: Path, manifest: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    if raw != raw.resolve(strict=True):
        raise PhaseBDiagnosticError("retained calibration path must be unaliased")
    retained_bytes = _archive_bytes(repo, raw)
    anchor = read_population_json(raw / "campaign_identity.json")
    tasks = load_integrated_task_bank(repo)
    geometry = load_population_geometry_bank(repo)
    design = anchor["design"]
    if (
        design["task_bank_digest"] != tasks["sha256"]
        or design["geometry_bank_digest"] != geometry["sha256"]
        or population_digest(design) != manifest["scientific_design_digest"]
    ):
        raise PhaseBDiagnosticError("retained campaign design differs from Phase A")
    campaign = PopulationCampaign(
        raw,
        anchor["source_revision"],
        design,
        anchor["environment"],
        geometry,
        tasks,
        population_allocation(geometry),
        anchor["geometry_cpu_seconds"],
        anchor["ram_capacity_bytes"],
        anchor["prior_attempt"]["total_cpu_seconds"],
    )
    journal = raw / "resources.jsonl"
    settled = _read_resource_history(campaign, journal.read_bytes())
    replay = read_population_json(
        repo / PRIOR_PREFIX / "adjacent_replay_resources.json"
    )
    disposition = read_population_json(
        repo / PRIOR_PREFIX / "calibration_disposition.json"
    )
    before_diagnostic = settled.total_cpu_seconds + replay["cpu_seconds"]
    if (
        replay["exit_code"] != 0
        or before_diagnostic != disposition["total_cpu_seconds_after_replay"]
        or retained_bytes != disposition["verified_retained_artifact_bytes"]
    ):
        raise PhaseBDiagnosticError(
            "prior campaign accounting differs from reviewed ledger"
        )
    diagnostic_cpu, diagnostic_bytes = _prior_diagnostic(repo)
    cpu = before_diagnostic + diagnostic_cpu
    storage = retained_bytes + diagnostic_bytes
    snapshot = manifest["ledger_snapshot"]
    if (
        cpu != snapshot["spent_campaign_cpu_seconds_including_diagnostic"]
        or storage != snapshot["retained_campaign_bytes_including_diagnostic_journals"]
    ):
        raise PhaseBDiagnosticError(
            "current prior charges differ from Phase A checkpoint"
        )
    return {
        "settled_calibration_cpu_seconds": settled.total_cpu_seconds,
        "adjacent_readback_cpu_seconds": replay["cpu_seconds"],
        "previous_diagnostic_charged_cpu_seconds": diagnostic_cpu,
        "total_charged_cpu_seconds": cpu,
        "total_retained_bytes": storage,
        "calibration_journal_sha256": sha256_file(journal),
        "remaining_cpu_seconds": design["max_cpu_seconds"] - cpu,
        "remaining_artifact_bytes": design["max_artifact_bytes"] - storage,
    }, design


def _effective_limits(
    caps: dict[str, Any],
    ledger: dict[str, Any],
    *,
    startup_child_cpu_seconds: float = 0.0,
) -> dict[str, int]:
    reserves = (
        caps["reserved_independent_replay_cpu_seconds"]
        + caps["reserved_closeout_cpu_seconds"]
    )
    aggregate = min(
        int(caps["aggregate_diagnostic_cpu_seconds"]),
        math.floor(ledger["remaining_cpu_seconds"] - reserves),
    )
    supervisor = int(caps["supervisor_hard_cpu_seconds"])
    worker = min(
        int(caps["worker_hard_cpu_seconds"]),
        aggregate
        - supervisor
        - int(caps["cpu_termination_margin_seconds"])
        - math.ceil(startup_child_cpu_seconds),
    )
    storage = int(caps["peak_additional_retained_plus_temporary_bytes"])
    if worker <= 0 or ledger["remaining_artifact_bytes"] < storage:
        raise PhaseBDiagnosticError(
            "live allowance cannot cover diagnostic limits and reserves"
        )
    return {
        "aggregate_cpu_seconds": aggregate,
        "worker_cpu_seconds": worker,
        "supervisor_cpu_seconds": supervisor,
        "retained_bytes": int(caps["additional_retained_bytes"]),
        "temporary_bytes": int(caps["additional_temporary_bytes"]),
        "combined_bytes": storage,
        "peak_rss_bytes": int(caps["aggregate_process_tree_peak_rss_bytes"]),
    }


def prepare_phase_b_launch(repo: Path, raw: Path) -> PhaseBLaunch:
    """Reconcile the exact prior charges and verify the clean measured configuration."""
    raw = raw.absolute()
    manifest_path = repo / PHASE_A_MANIFEST
    manifest = read_population_json(manifest_path)
    _check_frozen_inputs(repo, manifest)
    plan = preflight_fresh_generation(
        repo,
        registered_root=REGISTERED_ROOT,
        mission_path=REGISTRY,
        inputs=CampaignInputs(
            config_digest=sha256_file(manifest_path),
            bank_digest=manifest["frozen_configuration_sha256"][
                "configs/v4/paired_population_geometry_bank_v1.json.gz"
            ],
            task_digest=population_digest({"ordered_cells": manifest["ordered_cells"]}),
            campaign_id=CAMPAIGN_ID,
        ),
    )
    ledger, design = _reconcile_prior_ledger(repo, raw, manifest)
    if (
        design["max_cpu_seconds"] != manifest["caps"]["original_campaign_cpu_seconds"]
        or design["max_artifact_bytes"]
        != manifest["caps"]["original_campaign_artifact_bytes"]
    ):
        raise PhaseBDiagnosticError("diagnostic envelope differs from frozen campaign")
    environment = capture_population_environment()
    identity = resource_execution_identity(
        environment,
        source_revision=plan.identity.source_revision,
        design_digest=manifest["scientific_design_digest"],
        workers=1,
        cache_regime=PRODUCTION_CACHE_REGIME,
    )
    issues = execution_identity_issues(identity, workers=1)
    if issues:
        raise PhaseBDiagnosticError(
            f"unverified diagnostic execution identity: {issues}"
        )
    if any(
        pool["num_threads"] != 1 for pool in environment["numerical_runtime"]["pools"]
    ):
        raise PhaseBDiagnosticError(
            "diagnostic requires one active numerical thread per pool"
        )
    reaped = resource.getrusage(resource.RUSAGE_CHILDREN)
    limits = _effective_limits(
        manifest["caps"],
        ledger,
        startup_child_cpu_seconds=reaped.ru_utime + reaped.ru_stime,
    )
    if (
        limits["peak_rss_bytes"]
        > environment["processor"]["physical_memory_bytes"] // 2
    ):
        raise PhaseBDiagnosticError(
            "diagnostic memory cap exceeds original host envelope"
        )
    return PhaseBLaunch(
        plan,
        {**manifest, "manifest_sha256": sha256_file(manifest_path)},
        identity,
        ledger,
        limits,
    )


def process_tree_cpu_seconds() -> float:
    """CPU accumulated by the caller and its already reaped children."""
    return math.fsum(
        getattr(usage, field)
        for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)
        for usage in (resource.getrusage(who),)
        for field in ("ru_utime", "ru_stime")
    )


def publish_settlement(
    launch: PhaseBLaunch, settled: dict[str, Any], *, charged_cpu: float
) -> dict[str, Any]:
    """Record the final charge and the durable evidence footprint."""
    root = launch.plan.destination
    current_bytes = sum(
        path.stat().st_size for path in root.rglob("*") if path.is_file()
    )
    prior = launch.ledger
    report = {
        "schema_version": "v4.8.phase_b_settlement.v1",
        "source_revision": launch.plan.identity.source_revision,
        "diagnostic_state": settled["status"],
        "worker_supervisor_settlement": settled,
        "cpu_seconds_charged": charged_cpu,
        "remaining_campaign_cpu_seconds": prior["remaining_cpu_seconds"] - charged_cpu,
        "diagnostic_bytes_before_settlement": current_bytes,
        "diagnostic_retained_bytes": 0,
        "remaining_campaign_artifact_bytes": prior["remaining_artifact_bytes"],
        "cpu_cap_satisfied": charged_cpu <= launch.limits["aggregate_cpu_seconds"],
        "population_calibration_status": "incomplete",
        "continuation_projection_status": "insufficient_profile",
    }
    # Include the settlement itself in the prospective retained byte count.
    while True:
        retained = current_bytes + len((strict_json(report) + "\n").encode())
        if retained == report["diagnostic_retained_bytes"]:
            break
        report["diagnostic_retained_bytes"] = retained
        report["remaining_campaign_artifact_bytes"] = (
            prior["remaining_artifact_bytes"] - retained
        )
    publish_population_json(root / "settlement.json", report)
    return report
