"""Preflight and settle a derived continuation of the frozen mixed diagnostic."""

from __future__ import annotations

import hashlib
import resource
import shutil
import subprocess
from dataclasses import asdict, dataclass
from decimal import Decimal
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
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    validate_phase_b_supervision,
)
from inequality_mechanisms.experiments.v4.population_phase_c import (
    MANIFEST as PREDECESSOR_MANIFEST,
)
from inequality_mechanisms.experiments.v4.population_phase_c import (
    PACKET,
    _reconcile_ledger,
    _retained_bytes,
)
from inequality_mechanisms.experiments.v4.population_phase_c import (
    REGISTERED_ROOT as PREDECESSOR_ROOT,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
    mixed_phase_identity,
)

MANIFEST = PACKET / "phase_c_mixed_resume_manifest.json"
REGISTRY = PACKET / "phase_c_mixed_resume_mission.json"
REGISTERED_ROOT = "results/v4_review/v4_7_fine_mixed_qualification_resume"
CAMPAIGN_ID = "v4.7_fine_mixed_qualification_resume_v1"
RETRY_MANIFEST = PACKET / "phase_c_mixed_retry_manifest.json"
RETRY_REGISTRY = PACKET / "phase_c_mixed_retry_mission.json"
RETRY_ROOT = "results/v4_review/v4_7_fine_mixed_qualification_retry"
RETRY_CAMPAIGN_ID = "v4.7_fine_mixed_qualification_retry_v1"
RETRY_RECEIPTS = PACKET / "verification/phase_c_mixed_resume"
_PREDECESSOR_RECEIPTS = PACKET / "verification/phase_c_mixed"
_SOURCE_PATHS = (
    "src",
    "scripts",
    "configs",
    "pyproject.toml",
)
_RESUME_SOURCE_ADDENDA = (
    "src/inequality_mechanisms/experiments/v4/population_phase_c_resume.py",
    "src/inequality_mechanisms/experiments/v4/population_phase_c_resume_worker.py",
    "scripts/generate_v4_7_phase_c_mixed_resume.py",
)
_QUALITY_REGISTRY = "scripts/check_v4_7_quality.py"
_RETRY_SOURCE_CHANGES = (
    *_RESUME_SOURCE_ADDENDA,
    "src/inequality_mechanisms/experiments/v4/population_phase_b_limits.py",
    _QUALITY_REGISTRY,
)


class MixedResumeError(ValueError):
    """A frozen checkpoint, numerical runtime or continuation allowance differs."""


@dataclass(frozen=True, slots=True)
class MixedResumeLaunch:
    plan: FreshGenerationPlan
    manifest: dict[str, Any]
    prior_root: Path
    prior_launch: dict[str, Any]
    prior_custody: dict[str, Any]
    execution_identity: dict[str, Any]
    ledger: dict[str, Any]
    limits: PhaseBBudget
    predecessor_native_limits_digest: str | None = None

    def record(self) -> dict[str, Any]:
        details: dict[str, Any] = {
            "schema_version": f"v4.8.phase_c_mixed_resume_launch.v{self.version}",
            "mission_id": self.plan.mission_id,
            "registered_root": self.plan.registered_root,
            "source_revision": self.plan.identity.source_revision,
            "production_identity": asdict(self.plan.identity),
            "manifest_sha256": self.plan.identity.config_digest,
            "native_phase": self.manifest["native_phase"],
            "scope": self.manifest["scope"],
            "pair_id": self.manifest["pair_id"],
            "design_digest": self.manifest["design_digest"],
            "expected_cells": self.manifest["expected_cells"],
            "ordered_cell_ids_sha256": self.manifest["ordered_cell_ids_sha256"],
            "predecessor": self.manifest["predecessor"],
            "historical_source_revision": self.prior_launch["source_revision"],
            "historical_execution_identity": self.prior_launch["execution_identity"],
            "historical_execution_digest": self.prior_launch["execution_digest"],
            "scientific_source_comparison": {
                "paths": list(_SOURCE_PATHS),
                "new_continuation_paths": list(_RESUME_SOURCE_ADDENDA),
                "lint_registry_path": _QUALITY_REGISTRY,
            },
            "execution_identity": self.execution_identity,
            "execution_digest": population_digest(self.execution_identity),
            "reconciled_prior_ledger": self.ledger,
            "effective_limits": asdict(self.limits),
        }
        if self.predecessor_native_limits_digest is not None:
            details["predecessor_native_limits_digest"] = (
                self.predecessor_native_limits_digest
            )
            details["scientific_source_comparison"] = {
                "paths": list(_SOURCE_PATHS),
                "base_continuation_source_revision": self.manifest["predecessor"][
                    "orchestration_source_revision"
                ],
                "permitted_retry_changes": list(_RETRY_SOURCE_CHANGES),
            }
        return details

    @property
    def version(self) -> int:
        return 2 if self.predecessor_native_limits_digest is not None else 1


def _assert_scientific_source_equivalence(
    repo: Path, historical: str, current: str
) -> None:
    allowed = {("A", path) for path in _RESUME_SOURCE_ADDENDA} | {
        ("M", _QUALITY_REGISTRY)
    }
    if not _source_changes(repo, historical, current) <= allowed:
        raise MixedResumeError("historical scientific source changed")


def _source_changes(repo: Path, previous: str, current: str) -> set[tuple[str, str]]:
    result = subprocess.run(
        [
            "git",
            "diff",
            "--no-renames",
            "--name-status",
            "-z",
            previous,
            current,
            "--",
            *_SOURCE_PATHS,
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    fields = result.stdout.decode().split("\0")[:-1]
    return set(zip(fields[::2], fields[1::2], strict=True))


def _assert_retry_source_equivalence(
    repo: Path, historical: str, previous: str, current: str
) -> None:
    _assert_scientific_source_equivalence(repo, historical, previous)
    if _source_changes(repo, previous, current) != {
        ("M", path) for path in _RETRY_SOURCE_CHANGES
    }:
        raise MixedResumeError(
            "checkpoint retry changes differ from the operational source list"
        )


def _verify_custody(
    repo: Path, source: Path, predecessor: dict[str, Any], custody: dict[str, Any]
) -> None:
    registered_root = predecessor["registered_root"]
    if (
        custody["evidence_revision"] != predecessor["evidence_revision"]
        or custody["source_revision"]
        != predecessor.get(
            "orchestration_source_revision", predecessor["historical_source_revision"]
        )
        or custody["files"] != predecessor["files"]
        or custody["retained_bytes"] != predecessor["retained_bytes"]
    ):
        raise MixedResumeError("predecessor custody does not identify the frozen run")
    git_tree = subprocess.check_output(
        [
            "git",
            "ls-tree",
            "-r",
            "-l",
            "-z",
            predecessor["evidence_revision"],
            "--",
            registered_root,
        ],
        cwd=repo,
    )
    members: dict[str, tuple[str, int]] = {}
    for line in git_tree.rstrip(b"\0").split(b"\0"):
        metadata, raw_path = line.split(b"\t", 1)
        mode, kind, raw_oid, raw_count = metadata.split()
        if (mode, kind) != (b"100644", b"blob"):
            raise MixedResumeError("predecessor Git object is not a regular file")
        relative = Path(raw_path.decode()).relative_to(registered_root).as_posix()
        members[relative] = (raw_oid.decode(), int(raw_count))
    retained: set[str] = set()
    for path in source.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise MixedResumeError(
                "predecessor contains a nonregular or aliased member"
            )
        if path.is_file():
            retained.add(path.relative_to(source).as_posix())
    if (
        set(members) != set(custody["members"])
        or retained != set(members)
        or len(members) != custody["files"]
        or sum(count for _, count in members.values()) != custody["retained_bytes"]
    ):
        raise MixedResumeError("predecessor archive membership changed")
    for name, (oid, count) in members.items():
        record = custody["members"][name]
        path = source / name
        if (
            (record["git_blob"], record["bytes"]) != (oid, count)
            or path.stat().st_size != count
            or sha256_file(path, max_bytes=count) != record["sha256"]
        ):
            raise MixedResumeError(f"predecessor archive bytes changed: {name}")


def _verify_predecessor(
    repo: Path, manifest: dict[str, Any]
) -> tuple[Path, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    predecessor = manifest["predecessor"]
    if predecessor["registered_root"] != PREDECESSOR_ROOT:
        raise MixedResumeError("predecessor root differs from the frozen diagnostic")
    receipt_paths = {
        "readback": ("readback.json", "readback_sha256"),
        "custody": ("git_custody.json", "custody_sha256"),
        "accounting": ("ledger.json", "accounting_sha256"),
        "recovery": ("scratch_recovery.json", "recovery_sha256"),
    }
    records = {}
    for label, (name, digest_field) in receipt_paths.items():
        path = repo / _PREDECESSOR_RECEIPTS / name
        if sha256_file(path) != predecessor[digest_field]:
            raise MixedResumeError(f"frozen predecessor receipt changed: {name}")
        records[label] = read_population_json(path)
    source = repo / PREDECESSOR_ROOT
    _verify_custody(repo, source, predecessor, records["custody"])
    launch = read_population_json(source / "launch.json")
    settlement = read_population_json(source / "settlement.json")
    native = read_population_json(source / "mixed/phase_identity.json")
    native_ledger = read_population_json(source / "mixed/phase_ledger.json")
    readback, recovery = records["readback"], records["recovery"]
    if (
        launch["source_revision"] != predecessor["historical_source_revision"]
        or launch["execution_digest"] != predecessor["historical_execution_digest"]
        or launch["execution_digest"] != population_digest(launch["execution_identity"])
        or launch["execution_identity"]["source_revision"] != launch["source_revision"]
        or launch["scope"] != "mixed_pair_qualification_diagnostic_only"
        or launch["manifest_sha256"] != sha256_file(repo / PREDECESSOR_MANIFEST)
        or settlement != readback["settlement"]
        or settlement["diagnostic_state"] != "censored"
        or settlement["mixed_pair_qualification"] != "incomplete"
        or settlement["cpu_cap_satisfied"] is not True
        or settlement["diagnostic_retained_bytes"] != predecessor["retained_bytes"]
        or native["identity_digest"] != predecessor["native_phase_identity_digest"]
        or native_ledger["identity_digest"] != native["identity_digest"]
        or native_ledger["package_status"] != "incomplete"
        or native_ledger["next_cell_index"] != predecessor["cursor"]
        or native_ledger["n_verified"] != predecessor["cursor"]
        or readback["native_archive"]["verified_cursor"] != predecessor["cursor"]
        or readback["native_archive"]["remaining_cells"]
        != predecessor["remaining_cells"]
        or readback["native_archive"]["remaining_ids_sha256"]
        != predecessor["remaining_ids_sha256"]
        or readback["observations"]["active_cell_at_stop"]
        != predecessor["first_remaining_cell_id"]
        or recovery["first_remaining_cell_verified"]
        != predecessor["first_remaining_cell_id"]
        or recovery["remaining_ids_sha256"] != predecessor["remaining_ids_sha256"]
        or (source / "mixed/phase_manifest.json").exists()
    ):
        raise MixedResumeError(
            "predecessor is not the frozen censored native checkpoint"
        )
    inputs = load_mixed_inputs(repo)
    cells = inputs.cells
    cursor = predecessor["cursor"]
    remaining = cells[cursor:]
    ids = "".join(f"{cell.cell_id}\n" for cell in cells).encode()
    suffix = "".join(f"{cell.cell_id}\n" for cell in remaining).encode()
    expected_identity = mixed_phase_identity(
        inputs,
        source_revision=launch["source_revision"],
        environment_digest=launch["execution_digest"],
    )
    if (
        len(cells) != launch["expected_cells"]
        or len(cells) != manifest["expected_cells"]
        or len(remaining) != predecessor["remaining_cells"]
        or not 0 < cursor < len(cells)
        or cells[0].pair_id != manifest["pair_id"]
        or inputs.design_digest != manifest["design_digest"]
        or hashlib.sha256(ids).hexdigest() != manifest["ordered_cell_ids_sha256"]
        or hashlib.sha256(suffix).hexdigest() != predecessor["remaining_ids_sha256"]
        or remaining[0].cell_id != predecessor["first_remaining_cell_id"]
        or expected_identity.to_dict() != native["identity"]
        or expected_identity.digest != native["identity_digest"]
    ):
        raise MixedResumeError("native checkpoint differs from the exact frozen roster")
    return source, launch, settlement, records["custody"], records["accounting"]


def _verify_retry_predecessor(
    repo: Path, manifest: dict[str, Any], historical_launch: dict[str, Any]
) -> tuple[Path, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], str]:
    predecessor = manifest["predecessor"]
    if predecessor["registered_root"] != REGISTERED_ROOT:
        raise MixedResumeError(
            "retry predecessor is outside the registered continuation"
        )
    records = {}
    for name, field in (
        ("readback", "readback_sha256"),
        ("git_custody", "custody_sha256"),
        ("ledger", "accounting_sha256"),
        ("task_custody", "task_custody_sha256"),
    ):
        path = repo / RETRY_RECEIPTS / f"{name}.json"
        if sha256_file(path) != predecessor[field]:
            raise MixedResumeError(f"retry predecessor receipt changed: {name}")
        records[name] = read_population_json(path)
    source = repo / REGISTERED_ROOT
    _verify_custody(repo, source, predecessor, records["git_custody"])
    launch = read_population_json(source / "launch.json")
    settlement = read_population_json(source / "settlement.json")
    native = read_population_json(source / "mixed/phase_identity.json")
    ledger = read_population_json(source / "mixed/phase_ledger.json")
    readback, task = records["readback"], records["task_custody"]
    archive = readback["native_archive"]
    cursor = predecessor["cursor"]
    if (
        launch["source_revision"] != predecessor["orchestration_source_revision"]
        or launch["source_revision"] != readback["source_revision"]
        or launch["historical_source_revision"] != historical_launch["source_revision"]
        or launch["historical_source_revision"]
        != predecessor["historical_source_revision"]
        or launch["historical_execution_digest"]
        != historical_launch["execution_digest"]
        or launch["historical_execution_digest"]
        != predecessor["historical_execution_digest"]
        or launch["historical_execution_identity"]
        != historical_launch["execution_identity"]
        or settlement != readback["settlement"]
        or settlement["diagnostic_state"] != "censored"
        or settlement["mixed_pair_qualification"] != "incomplete"
        or settlement["cpu_cap_satisfied"] is not True
        or settlement["worker_supervisor_settlement"]["reason"]
        != "unavailable archive watchdog sampling"
        or native["identity_digest"] != predecessor["native_phase_identity_digest"]
        or ledger["identity_digest"] != native["identity_digest"]
        or ledger["package_status"] != "incomplete"
        or ledger["next_cell_index"] != cursor
        or ledger["n_verified"] != cursor
        or ledger["n_attempts"] != task["verified_attempt_records"]
        or ledger["current_attempts"] != 0
        or ledger["completed_pairs"]
        or archive["verified_cursor"] != cursor
        or archive["remaining_cells"] != predecessor["remaining_cells"]
        or archive["remaining_ids_sha256"] != predecessor["remaining_ids_sha256"]
        or task["verified_result_records"] != cursor
        or task["remaining_ids_sha256"] != predecessor["remaining_ids_sha256"]
        or task["first_remaining_cell_id"] != predecessor["first_remaining_cell_id"]
        or not readback["inherited_interruption_recovery_verified"]
        or readback["observations"]["active_cell_at_stop"] is not None
        or (source / "mixed/phase_manifest.json").exists()
    ):
        raise MixedResumeError(
            "retry predecessor differs from the task-boundary checkpoint"
        )
    return (
        source,
        launch,
        settlement,
        records["git_custody"],
        records["ledger"],
        native["limits_digest"],
    )


def _resume_ledger(
    prior: dict[str, Any],
    launch: dict[str, Any],
    settlement: dict[str, Any],
    accounting: dict[str, Any],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    closeout_cpu = sum(
        charge["charged_cpu_seconds"] for charge in accounting["closeout_charges"]
    )
    prior_cpu = Decimal(str(prior["remaining_cpu_seconds"]))
    paid_cpu = Decimal(str(settlement["cpu_seconds_charged"]))
    remaining = prior_cpu - paid_cpu - closeout_cpu
    remaining_bytes = (
        prior["remaining_artifact_bytes"] - settlement["diagnostic_retained_bytes"]
    )
    replay = prior["reserved_independent_replay_cpu_seconds"]
    closeout = prior["reserved_closeout_cpu_seconds"] - closeout_cpu
    caps = manifest["caps"]
    if (
        launch["reconciled_prior_ledger"] != prior
        or Decimal(str(settlement["remaining_campaign_cpu_seconds"]))
        != prior_cpu - paid_cpu
        or settlement["remaining_campaign_artifact_bytes"] != remaining_bytes
        or accounting["status"] != "settled_mixed_diagnostic"
        or accounting["generating_source_revision"] != launch["source_revision"]
        or accounting["evidence_revision"]
        != manifest["predecessor"]["evidence_revision"]
        or accounting["diagnostic_cpu_seconds_charged"] != paid_cpu
        or accounting["retained_diagnostic_bytes"]
        != settlement["diagnostic_retained_bytes"]
        or Decimal(str(accounting["remaining_campaign_cpu_seconds"])) != remaining
        or accounting["remaining_campaign_artifact_bytes"] != remaining_bytes
        or accounting["reserved_independent_replay_cpu_seconds"] != replay
        or accounting["reserved_closeout_cpu_seconds"] != closeout
        or caps["reserved_independent_replay_cpu_seconds"] != replay
        or caps["reserved_closeout_cpu_seconds"] != closeout
        or Decimal(str(accounting["remaining_cpu_seconds_after_reserves"]))
        != remaining - replay - closeout
    ):
        raise MixedResumeError(
            "checkpoint charges do not reconcile to the frozen ledger"
        )
    return {
        **prior,
        "prior_mixed_diagnostic_charged_cpu_seconds": int(paid_cpu),
        "prior_mixed_closeout_cpu_seconds": closeout_cpu,
        "total_charged_cpu_seconds": prior["total_charged_cpu_seconds"]
        + int(paid_cpu)
        + closeout_cpu,
        "total_retained_bytes": prior["total_retained_bytes"]
        + settlement["diagnostic_retained_bytes"],
        "remaining_cpu_seconds": float(remaining),
        "remaining_artifact_bytes": remaining_bytes,
        "reserved_independent_replay_cpu_seconds": replay,
        "reserved_closeout_cpu_seconds": closeout,
    }


def prepare_mixed_resume(
    repo: Path, raw: Path, *, retry: bool = False
) -> MixedResumeLaunch:
    """Reconcile provenance, live numerical runtime and budget without writing."""
    manifest_path = RETRY_MANIFEST if retry else MANIFEST
    manifest = read_population_json(repo / manifest_path)
    original_manifest = read_population_json(repo / MANIFEST) if retry else manifest
    version = 2 if retry else 1
    if (
        manifest["schema_version"] != f"v4.8.phase_c_mixed_resume_manifest.v{version}"
        or manifest["scope"] != "mixed_pair_qualification_continuation_diagnostic_only"
        or manifest["native_phase"] != "mixed"
    ):
        raise MixedResumeError("unrecognized mixed continuation manifest")
    phase_a = read_population_json(repo / PHASE_A_MANIFEST)
    _check_frozen_inputs(repo, phase_a)
    plan = preflight_fresh_generation(
        repo,
        registered_root=RETRY_ROOT if retry else REGISTERED_ROOT,
        mission_path=RETRY_REGISTRY if retry else REGISTRY,
        inputs=CampaignInputs(
            config_digest=sha256_file(repo / manifest_path),
            bank_digest=phase_a["frozen_configuration_sha256"][
                "configs/v4/paired_population_geometry_bank_v1.json.gz"
            ],
            task_digest=manifest["predecessor"]["remaining_ids_sha256"],
            campaign_id=RETRY_CAMPAIGN_ID if retry else CAMPAIGN_ID,
        ),
    )
    source, launch, settlement, custody, accounting = _verify_predecessor(
        repo, original_manifest
    )
    prior = _reconcile_ledger(
        repo,
        raw.absolute(),
        read_population_json(repo / PREDECESSOR_MANIFEST),
        phase_a,
    )
    ledger = _resume_ledger(prior, launch, settlement, accounting, original_manifest)
    native_limits_digest = None
    if retry:
        source, previous, settlement, custody, accounting, native_limits_digest = (
            _verify_retry_predecessor(repo, manifest, launch)
        )
        _assert_retry_source_equivalence(
            repo,
            launch["source_revision"],
            previous["source_revision"],
            plan.identity.source_revision,
        )
        if any(
            manifest[key] != original_manifest[key]
            for key in (
                "scope",
                "native_phase",
                "design_digest",
                "pair_id",
                "expected_cells",
                "cells_by_column",
                "distinct_tasks",
                "ordered_cell_ids_sha256",
            )
        ):
            raise MixedResumeError("retry changed the mixed diagnostic roster")
        ledger = _resume_ledger(ledger, previous, settlement, accounting, manifest)
    else:
        _assert_scientific_source_equivalence(
            repo, launch["source_revision"], plan.identity.source_revision
        )
    environment = capture_population_environment()
    historical = launch["execution_identity"]
    if (
        environment != historical["environment"]
        or historical["cache_regime"] != PRODUCTION_CACHE_REGIME
        or execution_identity_issues(historical, workers=1)
        or any(
            pool["num_threads"] != 1
            for pool in environment["numerical_runtime"]["pools"]
        )
    ):
        raise MixedResumeError(
            "live runtime differs from the historical execution identity"
        )
    identity = resource_execution_identity(
        environment,
        source_revision=plan.identity.source_revision,
        design_digest=manifest["design_digest"],
        workers=1,
        cache_regime=PRODUCTION_CACHE_REGIME,
    )
    issues = execution_identity_issues(identity, workers=1)
    if issues:
        raise MixedResumeError(f"invalid continuation execution identity: {issues}")
    reaped = resource.getrusage(resource.RUSAGE_CHILDREN)
    caps = manifest["caps"]
    limits = PhaseBBudget(
        **_effective_limits(
            caps, ledger, startup_child_cpu_seconds=reaped.ru_utime + reaped.ru_stime
        ),
        termination_margin_seconds=caps["cpu_termination_margin_seconds"],
        parent_retained_bytes=caps["parent_retained_bytes"],
    )
    if limits.aggregate_cpu_seconds != caps["aggregate_diagnostic_cpu_seconds"]:
        raise MixedResumeError(
            "frozen reserves leave less than the declared CPU allowance"
        )
    if limits.combined_bytes > shutil.disk_usage(plan.destination.parent).free:
        raise MixedResumeError(
            "available disk cannot reserve the continuation envelope"
        )
    if limits.peak_rss_bytes > environment["processor"]["physical_memory_bytes"] // 2:
        raise MixedResumeError("continuation RSS exceeds the inherited host envelope")
    validate_phase_b_supervision(limits)
    return MixedResumeLaunch(
        plan,
        manifest,
        source,
        launch,
        custody,
        identity,
        ledger,
        limits,
        native_limits_digest,
    )


def settle_mixed_resume(
    launch: MixedResumeLaunch, supervisor: dict[str, Any], *, charged_cpu: int
) -> dict[str, Any]:
    """Charge only this segment's CPU and retain its full derivative byte footprint."""
    root = launch.plan.destination
    bytes_before = _retained_bytes(root)
    report = {
        "schema_version": f"v4.8.phase_c_mixed_resume_settlement.v{launch.version}",
        "source_revision": launch.plan.identity.source_revision,
        "historical_source_revision": launch.prior_launch["source_revision"],
        "historical_execution_digest": launch.prior_launch["execution_digest"],
        "predecessor": launch.manifest["predecessor"],
        "diagnostic_state": supervisor["status"],
        "worker_supervisor_settlement": supervisor,
        "cpu_seconds_charged": charged_cpu,
        "remaining_campaign_cpu_seconds": launch.ledger["remaining_cpu_seconds"]
        - charged_cpu,
        "diagnostic_bytes_before_settlement": bytes_before,
        "diagnostic_retained_bytes": 0,
        "remaining_campaign_artifact_bytes": launch.ledger["remaining_artifact_bytes"],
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
        # The original remains protected. Retained copies are additional bytes.
        report["remaining_campaign_artifact_bytes"] = (
            launch.ledger["remaining_artifact_bytes"] - total
        )
    publish_population_json(root / "settlement.json", report)
    return report
