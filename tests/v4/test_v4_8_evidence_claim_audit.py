"""Independent V4.8 evidence inventory and claim-identity mutations."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    PREREQUISITE_PROFILES,
    VERIFICATION_RECORD_SCHEMA,
    canonical_digest,
    claim_ledger,
    claim_with_digest,
)
from inequality_mechanisms.analysis.v4.trade_space_claims import (
    build_trade_space_claim_ledger,
)
from inequality_mechanisms.audits.v4_4_artifact import inventory_digest, strict_json
from inequality_mechanisms.audits.v4_8_evidence_claim_audit import (
    V4_8EvidenceClaimAuditError,
    build_v4_8_claim_source_catalog,
    build_v4_8_evidence_inventory,
    verify_v4_8_claim_ledger,
    verify_v4_8_claim_source_catalog,
    verify_v4_8_evidence_inventory,
)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, text=True, capture_output=True, check=True
    )
    return result.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(
        repo,
        "-c",
        "user.name=V4.8 Audit Fixture",
        "-c",
        "user.email=v4-8-audit@example.invalid",
        "commit",
        "-m",
        message,
    )
    return _git(repo, "rev-parse", "HEAD")


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(strict_json(value) + "\n", encoding="utf-8")


def _population_payload(cohort: str) -> dict[str, Any]:
    n_pairs = 128 if cohort == "production" else 32
    pairs = [
        {
            "pair_id": f"{cohort}_{index:03d}",
            "stratum": index // (n_pairs // 4),
            "available_task_weight": 1.0,
            "n_defined_tasks": 64,
            "n_attempted_tasks": 64,
            "mean": 0.1 + index * 1e-5,
        }
        for index in range(n_pairs)
    ]
    estimand: dict[str, Any] = {
        "schema_version": "v4.7.paired_population_estimand.v1",
        "cohort": cohort,
        "bank_id": "neutral",
        "metric_id": "planning_actuator_travel",
        "policy_id": "dijkstra",
        "contrast": "fourbar_minus_span_matched_gearbox",
        "independent_unit": "two_axis_mechanism_pair",
        "conditioning": "defined_paired_task_rows",
        "n_pairs": n_pairs,
        "n_defined_pairs": n_pairs,
        "strata": [],
        "pairs": pairs,
        "estimate": 0.1005,
    }
    if cohort == "production":
        estimand.update(
            {
                "status": "coverage_met",
                "min_pairs_per_stratum": 24,
                "min_available_task_weight_per_pair": 0.75,
                "primary_ci": [0.08, 0.12],
                "half_width": 0.02,
                "half_width_target": 0.1,
                "precision_status": "precision_met",
                "bootstrap": {
                    "seed": 480704,
                    "replicates": 10_000,
                    "defined_replicates": 10_000,
                },
            }
        )
    else:
        estimand.update(
            {"status": "heldout_descriptive", "primary_ci": None, "bootstrap": None}
        )
    attempted = n_pairs * 64
    return {
        "schema_version": "v4.7.population_cohort_analysis.v1",
        "cohort": cohort,
        "task_bank_digest": "8" * 64,
        "estimands": [estimand],
        "policy_status": [
            {
                "bank_id": "neutral",
                "metric_id": "planning_actuator_travel",
                "policy_id": "dijkstra",
                "arm_order": [
                    "fourbar",
                    "span_matched_gearbox",
                    "identity_on_shared_q",
                ],
                "denominators": {
                    "attempted_tasks": attempted,
                    "defined_continuous": attempted,
                    "common_success": attempted,
                    "fourbar_only_success": 0,
                    "gearbox_only_success": 0,
                    "neither_success": 0,
                },
                "status_combinations": [
                    {"statuses": ["success", "success", "success"], "count": attempted}
                ],
            }
        ],
    }


def _population_wrapper(design_digest: str, cohort: str) -> dict[str, Any]:
    payload = _population_payload(cohort)
    return {
        "design_digest": design_digest,
        "payload": payload,
        "sha256": canonical_digest(payload),
    }


def _descriptor_summary(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    strata: list[dict[str, Any]] = []
    for stratum in range(4):
        rows = [row for row in predictions if row["stratum"] == stratum]
        defined = [row for row in rows if row["actual"] is not None]
        evaluated = [row for row in defined if row["error"] is not None]
        errors = [float(row["error"]) for row in evaluated]
        direction = [
            row for row in evaluated if row["direction_consistent"] is not None
        ]
        strata.append(
            {
                "stratum": stratum,
                "n_attempted_pairs": len(rows),
                "n_actual_defined_pairs": len(defined),
                "n_prediction_evaluated_pairs": len(evaluated),
                "mean_prediction_minus_actual": math.fsum(errors) / len(errors),
                "mean_absolute_error": math.fsum(abs(item) for item in errors)
                / len(errors),
                "mean_squared_error": math.fsum(item * item for item in errors)
                / len(errors),
                "root_mean_squared_error": math.sqrt(
                    math.fsum(item * item for item in errors) / len(errors)
                ),
                "n_direction_defined_pairs": len(direction),
                "n_direction_consistent_pairs": sum(
                    bool(row["direction_consistent"]) for row in direction
                ),
                "direction_consistency": sum(
                    bool(row["direction_consistent"]) for row in direction
                )
                / len(direction),
            }
        )

    def equal_mean(field: str) -> float:
        return math.fsum(float(row[field]) for row in strata) / 4.0

    return {
        "aggregation": "equal_weight_across_four_descriptor_strata",
        "strata": strata,
        "n_attempted_pairs": len(predictions),
        "n_actual_defined_pairs": sum(row["n_actual_defined_pairs"] for row in strata),
        "n_prediction_evaluated_pairs": sum(
            row["n_prediction_evaluated_pairs"] for row in strata
        ),
        "equal_stratum_mean_prediction_minus_actual": equal_mean(
            "mean_prediction_minus_actual"
        ),
        "equal_stratum_mean_absolute_error": equal_mean("mean_absolute_error"),
        "equal_stratum_root_mean_squared_error": math.sqrt(
            equal_mean("mean_squared_error")
        ),
        "equal_stratum_direction_consistency": equal_mean("direction_consistency"),
        "direction_definition": (
            "exact sign of frozen prediction versus exact sign of heldout pair mean; "
            "zero is its own direction"
        ),
        "error_definition": "frozen_prediction_minus_heldout_actual_pair_mean",
    }


def _descriptor_confirmation_wrapper(
    design_digest: str, source_revision: str
) -> dict[str, Any]:
    predictions: list[dict[str, Any]] = []
    for index in range(32):
        actual = 0.5 + index / 100.0
        prediction = actual + 0.1
        error = prediction - actual
        predictions.append(
            {
                "pair_id": f"pair_{index:03d}",
                "stratum": index // 8,
                "descriptor_sha256": f"{index % 10}" * 64,
                "available_task_weight": 64.0,
                "prediction": prediction,
                "actual": actual,
                "error": error,
                "absolute_error": abs(error),
                "squared_error": error * error,
                "predicted_direction": "positive",
                "actual_direction": "positive",
                "direction_consistent": True,
            }
        )
    claim = {
        "claim_id": "neutral::planning_actuator_travel::dijkstra",
        "bank_id": "neutral",
        "metric_id": "planning_actuator_travel",
        "policy_id": "dijkstra",
        "production_report_sha256": "1" * 64,
        "heldout_report_sha256": "2" * 64,
        "model_sha256": "3" * 64,
        "model_status": "frozen_available",
        "status": "heldout_prediction_evaluated",
        "predictions": predictions,
        "summary": _descriptor_summary(predictions),
        "primary_ci": None,
        "refit_performed": False,
    }
    body = {
        "schema_version": "v4.7.population_descriptor_confirmation.v1",
        "source_identity": {
            "campaign_id": "v4_7_paired_population",
            "source_git_revision": source_revision,
            "config_digest": "4" * 64,
            "population_bank_digest": "5" * 64,
            "task_bank_digest": "8" * 64,
        },
        "model_freeze_sha256": "6" * 64,
        "claim_list_sha256": "7" * 64,
        "cohort": "heldout",
        "heldout_pair_ids": [row["pair_id"] for row in predictions],
        "heldout_descriptor_rows_sha256": "8" * 64,
        "claims": [claim],
        "pooling_with_production_ci": False,
        "refit_performed": False,
    }
    payload = {**body, "sha256": canonical_digest(body)}
    return {
        "design_digest": design_digest,
        "payload": payload,
        "sha256": canonical_digest(payload),
    }


def _integrated_summary() -> dict[str, Any]:
    return {
        "schema_version": "v4.6.integrated_bank_summary.v1",
        "bank_id": "neutral",
        "bank_digest": "7" * 64,
        "config_digest": "6" * 64,
        "policies": [
            {
                "column_id": "planning",
                "policy_id": "dijkstra",
                "n_attempted_pairs": 12,
                "n_defined_pairs": 10,
                "n_joint_success": 10,
                "n_fourbar_only_success": 1,
                "n_gearbox_only_success": 0,
                "n_joint_failure": 1,
                "conditional_mean_contrast": 0.05,
                "unconditional_success_contrast": 1 / 12,
                "per_arm_status_counts": {},
            }
        ],
    }


def _manifest(
    root: Path,
    *,
    profile: Any,
    source_revision: str,
    files: Mapping[str, Any],
) -> tuple[dict[str, Any], str]:
    for relative, payload in files.items():
        _write_json(root / relative, payload)
    records = [
        {
            "path": path.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "byte_count": path.stat().st_size,
        }
        for path in sorted(root.rglob("*"))
        if path.is_file()
    ]
    digest = inventory_digest(records)
    scope = (
        "smoke"
        if profile.evidence_role.endswith("_smoke")
        else "study"
        if profile.evidence_role in {"tracking_study", "flow_study", "integrated_study"}
        else None
    )
    if profile.stage_id == "V4.7":
        manifest: dict[str, Any] = {
            "schema_version": "v4.7.population_campaign_manifest.v1",
            "package_status": "complete",
            "source_revision": source_revision,
            "design_digest": "9" * 64,
            "geometry_bank_digest": "5" * 64,
            "task_bank_digest": "8" * 64,
            "n_files": len(records),
            "files": records,
            "files_digest": digest,
            "total_cpu_seconds": 1.0,
            "artifact_bytes": sum(row["byte_count"] for row in records),
        }
    else:
        manifest = {
            "schema_version": f"fixture.{profile.stage_id}.manifest.v1",
            "package": Path(profile.registered_root).name,
            "registered_root": profile.registered_root,
            "source_git_dirty": False,
            "source_git_revision": source_revision,
            "files": records,
            "files_digest": digest,
        }
        if scope is not None:
            manifest["scope"] = scope
    _write_json(root / "manifest.json", manifest)
    return manifest, digest


@pytest.fixture()
def campaign(tmp_path: Path) -> dict[str, Any]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    historical = repo / "results/v4_review/historical_context"
    historical.mkdir(parents=True)
    (historical / "retained.txt").write_text("retained\n", encoding="utf-8")
    base = _commit(repo, "historical baseline")
    historical_tree = _git(
        repo, "rev-parse", f"{base}:results/v4_review/historical_context"
    )
    (repo / "source.txt").write_text("prospective source\n", encoding="utf-8")
    source_revision = _commit(repo, "generation and verifier source")

    digests: dict[str, str] = {}
    log_paths: dict[str, str] = {}
    log_digests: dict[str, str] = {}
    for profile in PREREQUISITE_PROFILES:
        root = repo / profile.registered_root
        root.mkdir(parents=True)
        files: dict[str, Any] = {"aggregate.json": {"profile": profile.evidence_role}}
        if profile.evidence_role == "integrated_study":
            files["summaries/neutral.json"] = _integrated_summary()
        if profile.stage_id == "V4.7":
            design_digest = "9" * 64
            files = {
                "campaign_identity.json": {"design_digest": design_digest},
                "calibration.json": {"status": "passed"},
                "pilot_audit.json": {"status": "passed"},
                "production_analysis.json": _population_wrapper(
                    design_digest, "production"
                ),
                "descriptor_freeze.json": {"status": "frozen"},
                "heldout_analysis.json": _population_wrapper(design_digest, "heldout"),
                "confirmation.json": _descriptor_confirmation_wrapper(
                    design_digest, source_revision
                ),
                "heldout_refinement.json": {"status": "complete"},
            }
        _, digests[profile.evidence_id] = _manifest(
            root,
            profile=profile,
            source_revision=source_revision,
            files=files,
        )
        log_relative = f"logs/{profile.evidence_role}.verify.log"
        log = repo / log_relative
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(f"verify {profile.evidence_role}\nverified\n", encoding="utf-8")
        log_paths[profile.evidence_id] = log_relative
        log_digests[profile.evidence_id] = hashlib.sha256(log.read_bytes()).hexdigest()
    evidence_commit = _commit(repo, "verified prerequisite evidence")

    mission = {
        "schema_version": 1,
        "mission_id": "v4_8_completion_fixture",
        "base_commit": base,
        "stages": [
            {
                "id": stage_id,
                "result_roots": [
                    profile.registered_root
                    for profile in PREREQUISITE_PROFILES
                    if profile.stage_id == stage_id
                ],
            }
            for stage_id in ("V4.4", "V4.5", "V4.6", "V4.7")
        ]
        + [
            {
                "id": "V4.8",
                "result_roots": ["results/v4_review/v4_8_trade_space_closeout"],
            }
        ],
        "protected_roots": [
            {
                "path": "results/v4_review/historical_context",
                "baseline_git_tree": historical_tree,
            }
        ],
    }
    progress = {
        "mission_id": mission["mission_id"],
        "stages": {
            stage_id: {
                "state": "internally_complete",
                "completed_work_packages": [],
                "evidence": [
                    {
                        "root": profile.registered_root,
                        "files_digest": digests[profile.evidence_id],
                    }
                    for profile in PREREQUISITE_PROFILES
                    if profile.stage_id == stage_id
                ],
                "gate_records": [],
                "blockers": [],
            }
            for stage_id in ("V4.4", "V4.5", "V4.6", "V4.7")
        },
    }
    progress_source_path = "docs/progress.json"
    _write_json(repo / progress_source_path, progress)
    progress_snapshot_revision = _commit(repo, "freeze prerequisite progress")

    first_log = repo / log_paths[PREREQUISITE_PROFILES[0].evidence_id]
    first_log.write_text(
        first_log.read_text(encoding="utf-8") + "later append-only entry\n",
        encoding="utf-8",
    )
    current_progress = copy.deepcopy(progress)
    current_progress["completion_only_note"] = "later V4.8 bookkeeping"
    _write_json(repo / progress_source_path, current_progress)
    _commit(repo, "append log and advance current progress")

    verification_records = [
        {
            "schema_version": VERIFICATION_RECORD_SCHEMA,
            "evidence_id": profile.evidence_id,
            "stage_id": profile.stage_id,
            "registered_root": profile.registered_root,
            "files_digest": digests[profile.evidence_id],
            "generation_source_revision": source_revision,
            "verifier_source_revision": source_revision,
            "evidence_commit_revision": evidence_commit,
            "verification_log_revision": evidence_commit,
            "command": f"verify {profile.evidence_role}",
            "exit_code": 0,
            "log_path": log_paths[profile.evidence_id],
            "log_sha256": log_digests[profile.evidence_id],
        }
        for profile in PREREQUISITE_PROFILES
    ]
    inventory = build_v4_8_evidence_inventory(
        repo,
        mission=mission,
        progress=progress,
        progress_snapshot_revision=progress_snapshot_revision,
        progress_source_path=progress_source_path,
        verification_records=verification_records,
    )
    v47 = next(
        profile for profile in PREREQUISITE_PROFILES if profile.stage_id == "V4.7"
    )
    declarations = [
        {
            "source_kind": "v4_7_population_estimand",
            "evidence_id": v47.evidence_id,
            "relative_path": f"{cohort}_analysis.json",
            "selector": {
                "cohort": cohort,
                "bank_id": "neutral",
                "metric_id": "planning_actuator_travel",
                "policy_id": "dijkstra",
            },
        }
        for cohort in ("production", "heldout")
    ] + [
        {
            "source_kind": "v4_7_descriptor_confirmation",
            "evidence_id": v47.evidence_id,
            "relative_path": "confirmation.json",
            "selector": {
                "claim_id": "neutral::planning_actuator_travel::dijkstra",
                "summary_metric": "equal_stratum_root_mean_squared_error",
            },
        }
    ]
    catalog = build_v4_8_claim_source_catalog(inventory, declarations, repo_root=repo)
    production = next(
        row
        for row in catalog["sources"]
        if row["source_kind"] == "v4_7_population_estimand"
        and row["scope"]["cohort"] == "production"
    )
    heldout = next(
        row
        for row in catalog["sources"]
        if row["source_kind"] == "v4_7_population_estimand"
        and row["scope"]["cohort"] == "heldout"
    )
    descriptor = next(
        row
        for row in catalog["sources"]
        if row["source_kind"] == "v4_7_descriptor_confirmation"
    )
    claim = claim_with_digest(
        {
            "claim_id": "v4_8_planning_neutral_dijkstra",
            "text": (
                "The paired population planning contrast is positive in this fixture."
            ),
            "claim_family": "planning_effect",
            "scope": {
                "robot": "planar_2r",
                "population": "paired_population",
                "task_mode": "common_physical",
                "bank_ids": ["neutral"],
                "cohorts": ["heldout", "production"],
                "columns": ["planning"],
                "policy_ids": ["dijkstra"],
                "metric_ids": ["planning_actuator_travel"],
                "comparison": "fourbar_minus_span_matched_gearbox",
            },
            "estimand": {
                "formula": "fourbar_minus_span_matched_gearbox",
                "normalization": "required_q_diagonal",
                "denominator": "all_attempted_pairs_with_defined_rows",
                "failure_treatment": "retain_typed_failures",
                "primary_source_id": production["source_id"],
                "status": production["estimator"]["status"],
                "estimate": production["estimator"]["estimate"],
                "denominators": production["estimator"]["denominators"],
            },
            "evidence": [production["source_id"], heldout["source_id"]],
            "uncertainty": {
                "source_id": production["source_id"],
                **production["estimator"]["uncertainty"],
            },
            "confirmation": {
                "status": "independent_heldout",
                "source_id": heldout["source_id"],
                "scope": heldout["scope"],
            },
            "disposition": "supported",
            "limitations": ["Finite frozen physical task bank."],
        }
    )
    descriptor_claim = claim_with_digest(
        {
            "claim_id": "v4_8_z_descriptor_heldout_rmse",
            "text": (
                "The production-frozen descriptor model has the retained heldout "
                "prediction RMSE in this fixture."
            ),
            "claim_family": "descriptor_relationship",
            "scope": {
                "robot": "planar_2r",
                "population": "paired_population",
                "task_mode": "common_physical",
                "bank_ids": ["neutral"],
                "cohorts": ["heldout"],
                "columns": ["planning"],
                "policy_ids": ["dijkstra"],
                "metric_ids": ["planning_actuator_travel"],
                "comparison": "fourbar_minus_span_matched_gearbox",
            },
            "estimand": {
                "formula": "frozen_production_ols_heldout_prediction_rmse",
                "normalization": "equal_weight_across_four_descriptor_strata",
                "denominator": "all_heldout_pairs_with_prediction_and_actual",
                "failure_treatment": "retain_unavailable_predictions_and_actuals",
                "primary_source_id": descriptor["source_id"],
                "status": descriptor["estimator"]["status"],
                "estimate": descriptor["estimator"]["estimate"],
                "denominators": descriptor["estimator"]["denominators"],
            },
            "evidence": [descriptor["source_id"]],
            "uncertainty": {
                "source_id": descriptor["source_id"],
                **descriptor["estimator"]["uncertainty"],
            },
            "confirmation": {
                "status": "independent_heldout",
                "source_id": descriptor["source_id"],
                "scope": descriptor["scope"],
            },
            "disposition": "qualified",
            "limitations": [
                "Production-frozen linear descriptor model; no heldout refit.",
                "Heldout prediction metric is descriptive and has no pooled CI.",
            ],
        }
    )
    ledger = claim_ledger(
        [claim, descriptor_claim],
        evidence_inventory_digest=inventory["inventory_digest"],
        source_catalog_digest=catalog["source_catalog_digest"],
    )
    return {
        "repo": repo,
        "mission": mission,
        "progress": progress,
        "progress_snapshot_revision": progress_snapshot_revision,
        "progress_source_path": progress_source_path,
        "verification_records": verification_records,
        "inventory": inventory,
        "declarations": declarations,
        "catalog": catalog,
        "production": production,
        "heldout": heldout,
        "descriptor": descriptor,
        "ledger": ledger,
        "descriptor_claim": descriptor_claim,
    }


def _rebuild_ledger(
    campaign: Mapping[str, Any], claim: Mapping[str, Any]
) -> dict[str, Any]:
    return claim_ledger(
        [claim],
        evidence_inventory_digest=campaign["inventory"]["inventory_digest"],
        source_catalog_digest=campaign["catalog"]["source_catalog_digest"],
    )


def _refinement_sensitivity_row(
    *, status: str = "refinement_change_smaller_than_production_effect"
) -> dict[str, Any]:
    return {
        "bank_id": "neutral",
        "metric_id": "planning_actuator_travel",
        "policy_id": "dijkstra",
        "mean_absolute_paired_refinement_change": 0.01,
        "production_effect_magnitude": 0.25,
        "status": status,
        "pair_support": [],
    }


def test_inventory_catalog_and_claim_ledger_bind_exact_git_evidence(
    campaign: Mapping[str, Any],
) -> None:
    assert verify_v4_8_evidence_inventory(
        campaign["inventory"],
        repo_root=campaign["repo"],
        mission=campaign["mission"],
        progress=campaign["progress"],
        progress_snapshot_revision=campaign["progress_snapshot_revision"],
        progress_source_path=campaign["progress_source_path"],
        verification_records=campaign["verification_records"],
    ) == {
        "n_evidence_rows": 9,
        "n_verified_complete": 8,
        "n_historical": 1,
        "n_not_claim_eligible": 4,
    }
    assert verify_v4_8_claim_source_catalog(
        campaign["catalog"],
        inventory=campaign["inventory"],
        declarations=campaign["declarations"],
        repo_root=campaign["repo"],
    ) == {"n_sources": 3, "n_production_sources": 1, "n_heldout_sources": 2}
    descriptor = campaign["descriptor"]
    assert descriptor["estimator"]["status"] == "heldout_prediction_evaluated"
    assert descriptor["estimator"]["denominators"] == {
        "n_attempted_pairs": 32,
        "n_actual_defined_pairs": 32,
        "n_prediction_evaluated_pairs": 32,
        "n_direction_defined_pairs": 32,
        "n_direction_consistent_pairs": 32,
    }
    assert descriptor["estimator"]["uncertainty"]["kind"] == "none"
    assert verify_v4_8_claim_ledger(
        campaign["ledger"],
        inventory=campaign["inventory"],
        source_catalog=campaign["catalog"],
    ) == {
        "n_claims": 2,
        "disposition_counts": {"qualified": 1, "supported": 1},
        "n_sources": 3,
    }


def test_trade_space_claim_builder_requires_exact_refinement_sensitivity(
    campaign: Mapping[str, Any],
) -> None:
    row = _refinement_sensitivity_row()
    ledger = build_trade_space_claim_ledger(
        campaign["inventory"],
        campaign["catalog"],
        refinement_rows=[row],
        source_declarations=campaign["declarations"],
    )
    assert (
        verify_v4_8_claim_ledger(
            ledger,
            inventory=campaign["inventory"],
            source_catalog=campaign["catalog"],
        )["n_claims"]
        == 2
    )

    with pytest.raises(ValueError, match="differs from production estimands"):
        build_trade_space_claim_ledger(
            campaign["inventory"],
            campaign["catalog"],
            refinement_rows=[],
            source_declarations=campaign["declarations"],
        )

    duplicate = _refinement_sensitivity_row(status="resolution_sensitive")
    with pytest.raises(ValueError, match="scope is duplicated"):
        build_trade_space_claim_ledger(
            campaign["inventory"],
            campaign["catalog"],
            refinement_rows=[duplicate, row],
            source_declarations=campaign["declarations"],
        )

    invalid = {**row, "status": "fabricated_stability"}
    with pytest.raises(ValueError, match="status changed"):
        build_trade_space_claim_ledger(
            campaign["inventory"],
            campaign["catalog"],
            refinement_rows=[invalid],
            source_declarations=campaign["declarations"],
        )


def test_mutated_manifest_bytes_and_verification_checkpoint_fail(
    campaign: Mapping[str, Any],
) -> None:
    source_path = (
        campaign["repo"]
        / "results/v4_review/v4_7_paired_population_corrective/production_analysis.json"
    )
    source_path.write_text(source_path.read_text() + " ", encoding="utf-8")
    with pytest.raises(V4_8EvidenceClaimAuditError, match="digest|changes"):
        build_v4_8_evidence_inventory(
            campaign["repo"],
            mission=campaign["mission"],
            progress=campaign["progress"],
            progress_snapshot_revision=campaign["progress_snapshot_revision"],
            progress_source_path=campaign["progress_source_path"],
            verification_records=campaign["verification_records"],
        )

    _git(campaign["repo"], "checkout", "--", source_path.relative_to(campaign["repo"]))
    wrong_log_checkpoint = copy.deepcopy(campaign["verification_records"])
    wrong_log_checkpoint[0]["verification_log_revision"] = _git(
        campaign["repo"], "rev-parse", "HEAD"
    )
    with pytest.raises(V4_8EvidenceClaimAuditError, match="log digest"):
        build_v4_8_evidence_inventory(
            campaign["repo"],
            mission=campaign["mission"],
            progress=campaign["progress"],
            progress_snapshot_revision=campaign["progress_snapshot_revision"],
            progress_source_path=campaign["progress_source_path"],
            verification_records=wrong_log_checkpoint,
        )

    wrong_command = copy.deepcopy(campaign["verification_records"])
    wrong_command[0]["command"] = "fabricated verification command"
    with pytest.raises(V4_8EvidenceClaimAuditError, match="command is absent"):
        build_v4_8_evidence_inventory(
            campaign["repo"],
            mission=campaign["mission"],
            progress=campaign["progress"],
            progress_snapshot_revision=campaign["progress_snapshot_revision"],
            progress_source_path=campaign["progress_source_path"],
            verification_records=wrong_command,
        )

    with pytest.raises(V4_8EvidenceClaimAuditError, match="frozen progress"):
        build_v4_8_evidence_inventory(
            campaign["repo"],
            mission=campaign["mission"],
            progress=campaign["progress"],
            progress_snapshot_revision=_git(campaign["repo"], "rev-parse", "HEAD"),
            progress_source_path=campaign["progress_source_path"],
            verification_records=campaign["verification_records"],
        )


def test_alias_missing_and_scope_mismatched_source_rows_fail(
    campaign: Mapping[str, Any],
) -> None:
    alias = copy.deepcopy(campaign["declarations"])
    alias[0]["relative_path"] = "../production_analysis.json"
    with pytest.raises(V4_8EvidenceClaimAuditError, match="canonical relative"):
        build_v4_8_claim_source_catalog(
            campaign["inventory"], alias, repo_root=campaign["repo"]
        )

    missing = copy.deepcopy(campaign["declarations"])
    missing[0]["selector"]["policy_id"] = "astar"
    with pytest.raises(V4_8EvidenceClaimAuditError, match="missing or duplicated"):
        build_v4_8_claim_source_catalog(
            campaign["inventory"], missing, repo_root=campaign["repo"]
        )

    wrong_scope = copy.deepcopy(campaign["declarations"])
    wrong_scope[0]["selector"]["cohort"] = "heldout"
    with pytest.raises(V4_8EvidenceClaimAuditError, match="cohort and report path"):
        build_v4_8_claim_source_catalog(
            campaign["inventory"], wrong_scope, repo_root=campaign["repo"]
        )

    invented_descriptor_metric = copy.deepcopy(campaign["declarations"])
    invented_descriptor_metric[-1]["selector"]["summary_metric"] = (
        "rubric_specific_score"
    )
    with pytest.raises(V4_8EvidenceClaimAuditError, match="summary metric"):
        build_v4_8_claim_source_catalog(
            campaign["inventory"],
            invented_descriptor_metric,
            repo_root=campaign["repo"],
        )


def test_estimator_denominator_and_confirmation_scope_mutations_fail(
    campaign: Mapping[str, Any],
) -> None:
    denominator = copy.deepcopy(campaign["ledger"]["claims"][0])
    denominator["estimand"]["denominators"]["n_pairs"] = 127
    denominator = claim_with_digest(
        {key: value for key, value in denominator.items() if key != "claim_sha256"}
    )
    with pytest.raises(V4_8EvidenceClaimAuditError, match="denominator"):
        verify_v4_8_claim_ledger(
            _rebuild_ledger(campaign, denominator),
            inventory=campaign["inventory"],
            source_catalog=campaign["catalog"],
        )

    confirmation = copy.deepcopy(campaign["ledger"]["claims"][0])
    confirmation["confirmation"]["scope"]["policy_id"] = "astar"
    confirmation = claim_with_digest(
        {key: value for key, value in confirmation.items() if key != "claim_sha256"}
    )
    with pytest.raises(V4_8EvidenceClaimAuditError, match="confirmation scope"):
        verify_v4_8_claim_ledger(
            _rebuild_ledger(campaign, confirmation),
            inventory=campaign["inventory"],
            source_catalog=campaign["catalog"],
        )


def test_historical_smoke_pending_and_incomplete_cannot_support_claims(
    campaign: Mapping[str, Any],
) -> None:
    historical = next(
        row
        for row in campaign["inventory"]["evidence"]
        if row["completion_status"] == "historical"
    )
    forged_catalog = copy.deepcopy(campaign["catalog"])
    forged_catalog["sources"][0]["scope"]["evidence_id"] = historical["evidence_id"]
    forged_catalog["source_catalog_digest"] = canonical_digest(
        forged_catalog["sources"]
    )
    forged_catalog["sha256"] = canonical_digest(
        {key: value for key, value in forged_catalog.items() if key != "sha256"}
    )
    forged_ledger = claim_ledger(
        campaign["ledger"]["claims"],
        evidence_inventory_digest=campaign["inventory"]["inventory_digest"],
        source_catalog_digest=forged_catalog["source_catalog_digest"],
    )
    with pytest.raises(V4_8EvidenceClaimAuditError, match="historical|pending"):
        verify_v4_8_claim_ledger(
            forged_ledger,
            inventory=campaign["inventory"],
            source_catalog=forged_catalog,
        )

    partial_progress = copy.deepcopy(campaign["progress"])
    partial_progress["stages"]["V4.5"]["state"] = "incomplete_execution"
    partial_progress["stages"]["V4.5"]["evidence"] = []
    records = [
        row for row in campaign["verification_records"] if row["stage_id"] != "V4.5"
    ]
    partial_source_path = "docs/partial_progress.json"
    _write_json(campaign["repo"] / partial_source_path, partial_progress)
    partial_revision = _commit(campaign["repo"], "freeze incomplete progress")
    partial = build_v4_8_evidence_inventory(
        campaign["repo"],
        mission=campaign["mission"],
        progress=partial_progress,
        progress_snapshot_revision=partial_revision,
        progress_source_path=partial_source_path,
        verification_records=records,
    )
    v45 = [row for row in partial["evidence"] if row["stage_id"] == "V4.5"]
    assert {row["completion_status"] for row in v45} == {"incomplete_execution"}
    assert {row["claim_eligibility"] for row in v45} == {"none"}

    pending_root = next(
        profile.registered_root
        for profile in PREREQUISITE_PROFILES
        if profile.evidence_role == "flow_smoke"
    )
    shutil.rmtree(campaign["repo"] / pending_root)
    partial_progress["stages"]["V4.5"]["state"] = "not_started"
    _write_json(campaign["repo"] / partial_source_path, partial_progress)
    pending_revision = _commit(campaign["repo"], "freeze pending progress")
    partial = build_v4_8_evidence_inventory(
        campaign["repo"],
        mission=campaign["mission"],
        progress=partial_progress,
        progress_snapshot_revision=pending_revision,
        progress_source_path=partial_source_path,
        verification_records=records,
    )
    pending = next(
        row for row in partial["evidence"] if row["registered_root"] == pending_root
    )
    assert pending["completion_status"] == "pending"
    assert pending["claim_eligibility"] == "none"


def test_verification_commit_and_population_wrapper_identity_fail_closed(
    campaign: Mapping[str, Any],
) -> None:
    wrong_commit = copy.deepcopy(campaign["verification_records"])
    wrong_commit[0]["evidence_commit_revision"] = wrong_commit[0][
        "generation_source_revision"
    ]
    with pytest.raises(V4_8EvidenceClaimAuditError, match="Git identity check"):
        build_v4_8_evidence_inventory(
            campaign["repo"],
            mission=campaign["mission"],
            progress=campaign["progress"],
            progress_snapshot_revision=campaign["progress_snapshot_revision"],
            progress_source_path=campaign["progress_source_path"],
            verification_records=wrong_commit,
        )

    wrapper_path = (
        campaign["repo"]
        / "results/v4_review/v4_7_paired_population_corrective/production_analysis.json"
    )
    wrapper = json.loads(wrapper_path.read_text())
    wrapper["payload"]["estimands"][0]["status"] = "coverage_limited"
    _write_json(wrapper_path, wrapper)
    with pytest.raises(V4_8EvidenceClaimAuditError, match="bytes changed"):
        build_v4_8_claim_source_catalog(
            campaign["inventory"],
            campaign["declarations"],
            repo_root=campaign["repo"],
        )
