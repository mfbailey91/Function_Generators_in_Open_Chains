"""Substantive V4.8 Markdown report and conditional extension decision."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    PREREQUISITE_PROFILES,
    canonical_digest,
    claim_ledger,
    claim_with_digest,
)
from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TRADE_SPACE_AXES,
)
from inequality_mechanisms.analysis.v4.trade_space_report import (
    REVIEW_HANDOFF_SCHEMA,
    TradeSpaceReportError,
    render_trade_space_research_report,
    render_trade_space_review_handoff,
    render_trade_space_review_handoff_markdown,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.visualization.v4.trade_space_closeout import (
    EXAMPLE_SELECTION_RULES,
    REPRESENTATIVE_EXAMPLE_SCHEMA,
    SUMMARY_ROW_SCHEMA,
    build_trade_space_closeout_readout,
)


def _inventory() -> dict[str, Any]:
    rows = []
    for index, profile in enumerate(PREREQUISITE_PROFILES):
        rows.append(
            {
                "evidence_id": profile.evidence_id,
                "stage_id": profile.stage_id,
                "registered_root": profile.registered_root,
                "evidence_class": profile.evidence_class,
                "evidence_role": profile.evidence_role,
                "completion_status": "verified_complete",
                "claim_eligibility": profile.complete_claim_eligibility,
                "manifest_schema": f"fixture.manifest.{index}",
                "package_id": f"fixture_{index}",
                "package_scope": "study",
                "files_digest": f"{index + 1:x}" * 64,
                "generation_source_revision": f"{index + 1:x}" * 40,
                "verifier_source_revision": "a" * 40,
                "evidence_commit_revision": "b" * 40,
                "verification_log_revision": "c" * 40,
                "git_tree_identity": "d" * 40,
                "verification_log_path": f"logs/{profile.evidence_role}.log",
                "verification_log_sha256": "e" * 64,
            }
        )
    body = {
        "schema_version": "v4.8.evidence_inventory.v1",
        "mission_id": "v4_8_completion_2026_12_08",
        "mission_digest": "1" * 64,
        "progress_digest": "2" * 64,
        "progress_snapshot_revision": "3" * 40,
        "progress_source_path": (
            "docs/software/planning/codex/V4_8_COMPLETION/progress.json"
        ),
        "progress_source_git_blob": "4" * 40,
        "progress_source_sha256": "5" * 64,
        "profiles_digest": "6" * 64,
        "evidence": rows,
        "status_counts": {"verified_complete": len(rows)},
        "inventory_digest": canonical_digest(rows),
    }
    return {**body, "sha256": canonical_digest(body)}


def _claim(inventory: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    production_source = "source::fixture_production"
    heldout_source = "source::fixture_heldout"
    heldout_scope = {
        "stage_id": "V4.7",
        "evidence_id": next(
            row["evidence_id"]
            for row in inventory["evidence"]
            if row["evidence_role"] == "paired_population_and_confirmation"
        ),
        "cohort": "heldout",
        "bank_id": "application",
        "column_id": "force",
        "policy_id": "unit_task_direction",
        "metric_id": "directional_force_log_ratio",
        "unit": "log_capacity_ratio",
    }
    claim = claim_with_digest(
        {
            "claim_id": "v4_8_force_fixture",
            "text": "Fixture force claim; not a project result.",
            "claim_family": "force_effect",
            "scope": {
                "robot": "planar_2r",
                "population": "frozen_v4_7_certified_population",
                "task_mode": "common_physical",
                "bank_ids": ["application"],
                "cohorts": ["heldout", "production"],
                "columns": ["force"],
                "policy_ids": ["unit_task_direction"],
                "metric_ids": ["directional_force_log_ratio"],
                "comparison": "fourbar_minus_span_matched_gearbox",
            },
            "estimand": {
                "formula": "fixture fourbar minus gearbox contrast",
                "normalization": "same unit effort box",
                "denominator": "fixture equal stratum pairs",
                "failure_treatment": "all attempts retained",
                "primary_source_id": production_source,
                "status": "estimated",
                "estimate": 0.125,
                "denominators": {
                    "n_attempted_pairs": 128,
                    "n_defined_pairs": 128,
                },
            },
            "evidence": [production_source, heldout_source],
            "uncertainty": {
                "source_id": production_source,
                "kind": "stratified_pair_bootstrap_percentile_95",
                "bounds": [-0.05, 0.3],
                "status": "fixture_interval",
            },
            "confirmation": {
                "status": "independent_heldout",
                "source_id": heldout_source,
                "scope": heldout_scope,
            },
            "disposition": "qualified",
            "limitations": [
                "Fixture-only evidence; no scientific result.",
                "Unsafe <script>alert('x')</script> | table text.",
            ],
        }
    )
    ledger = claim_ledger(
        [claim],
        evidence_inventory_digest=inventory["inventory_digest"],
        source_catalog_digest="7" * 64,
    )
    return claim, ledger


def _evidence(inventory: dict[str, Any], role: str) -> dict[str, Any]:
    return next(row for row in inventory["evidence"] if row["evidence_role"] == role)


def _source(
    inventory: dict[str, Any],
    role: str,
    record_id: str,
    *,
    claim: dict[str, Any] | None,
) -> dict[str, Any]:
    evidence = _evidence(inventory, role)
    return {
        "stage_id": evidence["stage_id"],
        "evidence_id": evidence["evidence_id"],
        "registered_root": evidence["registered_root"],
        "files_digest": evidence["files_digest"],
        "generation_source_revision": evidence["generation_source_revision"],
        "verifier_source_revision": evidence["verifier_source_revision"],
        "evidence_commit_revision": evidence["evidence_commit_revision"],
        "relative_path": f"summaries/{record_id}.json",
        "source_record_id": f"source::{record_id}",
        "source_record_sha256": "8" * 64,
        "claim_id": None if claim is None else claim["claim_id"],
        "claim_sha256": None if claim is None else claim["claim_sha256"],
    }


def _row(
    inventory: dict[str, Any],
    claim: dict[str, Any],
    *,
    row_id: str,
    role: str,
    column: str,
    bank: str,
    cohort: str,
    policy: str,
    metric: str,
    estimate: float,
    population: bool = False,
) -> dict[str, Any]:
    exact_pairs = [f"pair_{index}" for index in range(4)]
    return {
        "schema_version": SUMMARY_ROW_SCHEMA,
        "row_id": row_id,
        "source_identity": _source(
            inventory, role, row_id, claim=claim if population else None
        ),
        "evidence_class": (
            "population_confirmation" if population else "corrected_deterministic"
        ),
        "completion_status": "verified_complete",
        "claim_eligibility": (
            "population_confirmation" if population else "deterministic_context"
        ),
        "required_for_review": True,
        "scope": {
            "column": column,
            "bank": bank,
            "cohort": cohort,
            "policy": policy,
            "metric": metric,
            "unit": "fixture_unit",
        },
        "metric_label": f"{column} fixture contrast",
        "estimate": estimate,
        "favorable_direction": "higher" if column == "force" else "lower",
        "uncertainty": {
            "kind": "fixture_interval" if population else "none",
            "label": "fixture uncertainty",
            "lower": estimate - 0.1 if population else None,
            "upper": estimate + 0.1 if population else None,
        },
        "denominators": {
            "intended": 4,
            "attempted": 4,
            "eligible": 4,
            "defined": 4,
            "successful": 4,
            "failed": 0,
            "missing": 0,
        },
        "coverage": {
            "status": "complete",
            "label": "all fixture rows present",
            "available_pair_count": 4 if population else None,
            "effective_task_weight": 4.0 if population else None,
        },
        "disposition": "qualified",
        "limitations": ["Fixture-only row; no scientific result."],
        "exact_ids": {
            "task_ids": ["task_0"],
            "case_ids": ["case_0"],
            "pair_ids": exact_pairs,
            "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        },
        "is_primary": False,
        "display_bounds": {"lower": estimate - 1.0, "upper": estimate + 1.0},
    }


def _example(row: dict[str, Any], role: str, index: int) -> dict[str, Any]:
    return {
        "schema_version": REPRESENTATIVE_EXAMPLE_SCHEMA,
        "example_id": f"{role}_{index}",
        "role": role,
        "selection_rule": EXAMPLE_SELECTION_RULES[role],
        "label": f"{role} fixture",
        "summary_row_ids": [row["row_id"]],
        "source_record_ids": [row["source_identity"]["source_record_id"]],
        "task_ids": [],
        "case_ids": [],
        "pair_ids": [f"pair_{index}"] if role == "stratum_median" else [],
        "mechanism_ids": (
            ["identity_on_shared_q"] if role == "identity_control" else []
        ),
        "stratum": index if role == "stratum_median" else None,
        "metric_id": None,
        "status": "illustrative",
        "interpretation": "Fixture illustration only; not a typical-effect estimate.",
    }


def _readout(
    inventory: dict[str, Any],
    claim: dict[str, Any],
    ledger: dict[str, Any],
    *,
    execution_status: str = "ready_for_review",
) -> dict[str, Any]:
    rows = [
        _row(
            inventory,
            claim,
            row_id="tracking",
            role="tracking_study",
            column="tracking",
            bank="neutral",
            cohort="deterministic",
            policy="dls_0_05_uniform_scale",
            metric="tracking_rms_error",
            estimate=0.01,
        ),
        _row(
            inventory,
            claim,
            row_id="flow",
            role="flow_study",
            column="flow",
            bank="application",
            cohort="deterministic",
            policy="u_euclidean",
            metric="flow_convergence_time",
            estimate=-0.1,
        ),
        _row(
            inventory,
            claim,
            row_id="planning",
            role="integrated_study",
            column="planning",
            bank="neutral",
            cohort="deterministic",
            policy="dijkstra",
            metric="planning_actuator_travel",
            estimate=-0.2,
        ),
        _row(
            inventory,
            claim,
            row_id="force_production",
            role="paired_population_and_confirmation",
            column="force",
            bank="application",
            cohort="production",
            policy="unit_task_direction",
            metric="directional_force_log_ratio",
            estimate=0.125,
            population=True,
        ),
        _row(
            inventory,
            claim,
            row_id="force_heldout",
            role="paired_population_and_confirmation",
            column="force",
            bank="application",
            cohort="heldout",
            policy="unit_task_direction",
            metric="directional_force_log_ratio",
            estimate=0.1,
            population=True,
        ),
    ]
    by_id = {row["row_id"]: row for row in rows}
    examples = [_example(by_id["planning"], "identity_control", 0)]
    examples.extend(
        _example(by_id["force_production"], "stratum_median", index)
        for index in range(4)
    )
    return build_trade_space_closeout_readout(
        rows,
        representative_examples=examples,
        source_identity={
            "renderer_source_revision": "9" * 40,
            "evidence_inventory_sha256": inventory["sha256"],
            "claim_ledger_sha256": ledger["sha256"],
        },
        execution_status=execution_status,
    )


def _joint_denominators() -> list[dict[str, Any]]:
    return [
        {
            "bank_id": bank,
            "arm_id": arm,
            "comparison_id": comparison,
            "metric_ids": list(metrics),
            "n_attempted_tasks": 4,
            "n_jointly_defined": 4,
            "n_asymmetrically_defined": 0,
            "n_neither_defined": 0,
            "status_counts": {"ok/ok": 4},
        }
        for bank in ("neutral", "application")
        for arm in FROZEN_MECHANISM_IDS
        for comparison, metrics in TRADE_SPACE_AXES.items()
    ]


def _confirmation() -> dict[str, Any]:
    pair_ids = [f"heldout_{index:02d}" for index in range(32)]
    predictions = [
        {
            "pair_id": pair,
            "stratum": index // 8,
            "descriptor_sha256": "a" * 64,
            "available_task_weight": 1.0,
            "prediction": 0.2,
            "actual": 0.1,
            "error": 0.1,
            "absolute_error": 0.1,
            "squared_error": 0.01,
            "predicted_direction": "positive",
            "actual_direction": "positive",
            "direction_consistent": True,
        }
        for index, pair in enumerate(pair_ids)
    ]
    strata = [
        {
            "stratum": index,
            "n_attempted_pairs": 8,
            "n_actual_defined_pairs": 8,
            "n_prediction_evaluated_pairs": 8,
            "mean_prediction_minus_actual": 0.1,
            "mean_absolute_error": 0.1,
            "mean_squared_error": 0.01,
            "root_mean_squared_error": 0.1,
            "n_direction_defined_pairs": 8,
            "n_direction_consistent_pairs": 8,
            "direction_consistency": 1.0,
        }
        for index in range(4)
    ]
    summary = {
        "aggregation": "equal_weight_across_four_descriptor_strata",
        "strata": strata,
        "n_attempted_pairs": 32,
        "n_actual_defined_pairs": 32,
        "n_prediction_evaluated_pairs": 32,
        "equal_stratum_mean_prediction_minus_actual": 0.1,
        "equal_stratum_mean_absolute_error": 0.1,
        "equal_stratum_root_mean_squared_error": 0.1,
        "equal_stratum_direction_consistency": 1.0,
        "direction_definition": "fixture direction definition",
        "error_definition": "frozen_prediction_minus_heldout_actual_pair_mean",
    }
    claim = {
        "claim_id": "descriptor_fixture",
        "bank_id": "application",
        "metric_id": "directional_force_log_ratio",
        "policy_id": "unit_task_direction",
        "production_report_sha256": "b" * 64,
        "heldout_report_sha256": "c" * 64,
        "model_sha256": "d" * 64,
        "model_status": "frozen_available",
        "status": "heldout_prediction_evaluated",
        "predictions": predictions,
        "summary": summary,
        "primary_ci": None,
        "refit_performed": False,
    }
    body = {
        "schema_version": "v4.7.population_descriptor_confirmation.v1",
        "source_identity": {
            "campaign_id": "fixture",
            "source_git_revision": "e" * 40,
            "config_digest": "f" * 64,
            "population_bank_digest": "1" * 64,
            "task_bank_digest": "2" * 64,
        },
        "model_freeze_sha256": "3" * 64,
        "claim_list_sha256": "4" * 64,
        "cohort": "heldout",
        "heldout_pair_ids": pair_ids,
        "heldout_descriptor_rows_sha256": "5" * 64,
        "claims": [claim],
        "pooling_with_production_ci": False,
        "refit_performed": False,
    }
    return {**body, "sha256": canonical_digest(body)}


def _refinement() -> dict[str, Any]:
    pair_ids = [f"refinement_{index}" for index in range(8)]
    columns = {}
    for column in ("planning", "tracking", "flow"):
        columns[column] = {
            "schema_version": "v4.7.population_calibration_comparison.v1",
            "column": column,
            "n_attempted": 8,
            "n_regular_common_success": 8,
            "n_within_tolerance": 8,
            "fraction_of_regular_common_success_within_tolerance": 1.0,
            "passes": True,
            "counts": {"within_tolerance": 8},
            "maxima": {},
            "records": [
                {
                    "key": [pair, "task", "fourbar", column, "fixture_policy"],
                    "coarse_status": "success",
                    "fine_status": "success",
                    "regular_in_both": True,
                    "disposition": "within_tolerance",
                }
                for pair in pair_ids
            ],
        }
    return {
        "schema_version": "v4.7.population_heldout_refinement.v1",
        "pair_ids": pair_ids,
        "columns": columns,
        "claim_sensitivity": [
            {
                "bank_id": "application",
                "metric_id": "directional_force_log_ratio",
                "policy_id": "unit_task_direction",
                "mean_absolute_paired_refinement_change": None,
                "production_effect_magnitude": 0.125,
                "status": "no_timestep_or_grid_refinement",
                "pair_support": [
                    {
                        "pair_id": pair,
                        "stratum": index // 2,
                        "available_task_weight": 1.0,
                    }
                    for index, pair in enumerate(pair_ids)
                ],
            }
        ],
    }


@pytest.fixture()
def ready_inputs() -> dict[str, Any]:
    inventory = _inventory()
    claim, ledger = _claim(inventory)
    return {
        "inventory": inventory,
        "claim_ledger": ledger,
        "readout": _readout(inventory, claim, ledger),
        "joint_denominators": _joint_denominators(),
        "confirmation": _confirmation(),
        "refinement": _refinement(),
    }


def test_ready_report_covers_all_topics_and_selects_only_conditional_3r_question(
    ready_inputs: dict[str, Any],
) -> None:
    report = render_trade_space_research_report(**ready_inputs)
    assert report == render_trade_space_research_report(**ready_inputs)
    for section in range(1, 14):
        assert f"## {section}." in report
    assert "U→Q→X" in report
    assert "$J_{xu}=J_fJ_g$" in report
    assert "Each claim carries its own metric" in report
    assert "independent_heldout" in report
    assert "no / no" in report
    assert "Use a 3R redundancy question for the next isolated extension" in report
    assert "explicit posture-selection policy" in report
    assert "spatial geometry" in report.lower()
    assert "obstacles" in report.lower()
    assert "dynamics" in report
    assert "hardware" in report
    assert "<script>" not in report
    assert "&lt;script&gt;" in report
    assert "python scripts/reproduce_v4_8.py validate" in report
    assert "Owner review and acceptance remain pending." in report


def test_review_handoff_is_deterministic_exact_and_keeps_checklist_open(
    ready_inputs: dict[str, Any],
) -> None:
    handoff = render_trade_space_review_handoff(**ready_inputs)
    assert handoff == render_trade_space_review_handoff(**ready_inputs)
    assert handoff["schema_version"] == REVIEW_HANDOFF_SCHEMA
    assert handoff["sha256"] == canonical_digest(
        {key: value for key, value in handoff.items() if key != "sha256"}
    )
    assert handoff["execution"] == {
        "status": "ready_for_review",
        "ready_for_owner_review": True,
        "mandatory_predecessors_verified": True,
        "inventory_status_counts": {"verified_complete": 8},
        "missing_evidence_roles": [],
        "owner_review": "pending",
        "owner_acceptance": "not_recorded",
    }
    assert handoff["scientific_status"] == {
        "axis": "claim_specific",
        "claim_count": 1,
        "claim_disposition_counts": {"qualified": 1},
        "universal_leaderboard": False,
    }
    assert handoff["joint_denominators"]["row_count"] == 36
    assert handoff["joint_denominators"]["expected_row_count"] == 36
    assert handoff["joint_denominators"]["n_attempted_tasks"] == 144
    assert handoff["joint_denominators"]["n_jointly_defined"] == 144
    assert handoff["joint_denominators"]["status_counts"] == {"ok/ok": 144}
    assert handoff["heldout_confirmation"] == {
        "present": True,
        "cohort": "heldout",
        "claim_count": 1,
        "claim_status_counts": {"heldout_prediction_evaluated": 1},
        "heldout_pair_count": 32,
        "refit_performed": False,
        "pooled_with_production_ci": False,
    }
    assert handoff["refinement"]["pair_count"] == 8
    assert set(handoff["refinement"]["columns"]) == {
        "planning",
        "tracking",
        "flow",
    }
    assert handoff["next_extension"] == {
        "disposition": "conditional_candidate",
        "candidate": "3R_redundancy",
        "question": (
            "Under the same mounted physical tasks and normalized actuator budgets, "
            "does an added posture degree of freedom change the planning, tracking, "
            "force, and flow tradeoffs attributed to the transmission?"
        ),
        "implementation_opened": False,
    }
    checklist = handoff["review_checklist"]
    assert len(checklist) == 8
    assert {row["status"] for row in checklist} == {"pending_owner_review"}
    assert {row["check_id"] for row in checklist} >= {
        "uqx_maps_and_jacobians",
        "paired_task_reference_equality",
        "representative_quantities",
        "trajectory_metrics",
        "population_estimators",
        "headline_traceability",
    }
    assert (
        "python scripts/generate_v4_8_trade_space_closeout.py --verify"
        in handoff["reproduction_commands"]
    )

    markdown = render_trade_space_review_handoff_markdown(handoff)
    assert markdown == render_trade_space_review_handoff_markdown(handoff)
    assert "# V4.8 completion review handoff" in markdown
    assert "Owner review and acceptance remain pending." in markdown
    assert "## Exact status and denominator handoff" in markdown
    assert "36 / 36 rows" in markdown
    assert "144 attempted comparisons" in markdown
    assert "## Review checklist" in markdown
    assert markdown.count("- [ ] **") == 8
    assert "recorded browser observations" in markdown
    assert "Authorization to implement it remains a separate decision." in markdown


def test_incomplete_review_handoff_defers_extension_without_fake_checks(
    ready_inputs: dict[str, Any],
) -> None:
    incomplete = copy.deepcopy(ready_inputs)
    readout = incomplete["readout"]
    incomplete["readout"] = build_trade_space_closeout_readout(
        readout["rows"],
        representative_examples=readout["representative_examples"],
        source_identity=readout["source_identity"],
        execution_status="incomplete_execution",
    )
    incomplete["joint_denominators"] = []
    incomplete["confirmation"] = None
    incomplete["refinement"] = None
    handoff = render_trade_space_review_handoff(**incomplete)
    assert handoff["execution"]["ready_for_owner_review"] is False
    assert handoff["joint_denominators"]["row_count"] == 0
    assert handoff["heldout_confirmation"]["present"] is False
    assert handoff["refinement"]["present"] is False
    assert handoff["next_extension"] == {
        "disposition": "deferred_incomplete_execution",
        "candidate": None,
        "question": None,
        "implementation_opened": False,
    }
    assert {row["status"] for row in handoff["review_checklist"]} == {
        "blocked_by_incomplete_execution"
    }
    markdown = render_trade_space_review_handoff_markdown(handoff)
    assert "Every extension is deferred" in markdown
    assert "The candidate extension studies 3R redundancy" not in markdown


def test_review_handoff_markdown_rejects_rehashed_command_substitution(
    ready_inputs: dict[str, Any],
) -> None:
    broken = copy.deepcopy(render_trade_space_review_handoff(**ready_inputs))
    broken["reproduction_commands"][0] = "python unsafe.py"
    broken["sha256"] = canonical_digest(
        {key: value for key, value in broken.items() if key != "sha256"}
    )
    with pytest.raises(TradeSpaceReportError, match="commands changed"):
        render_trade_space_review_handoff_markdown(broken)


def test_incomplete_report_defers_extension_and_does_not_imply_unrun_confirmation(
    ready_inputs: dict[str, Any],
) -> None:
    incomplete = copy.deepcopy(ready_inputs)
    readout = incomplete["readout"]
    incomplete["readout"] = build_trade_space_closeout_readout(
        readout["rows"],
        representative_examples=readout["representative_examples"],
        source_identity=readout["source_identity"],
        execution_status="incomplete_execution",
    )
    incomplete["joint_denominators"] = []
    incomplete["confirmation"] = None
    incomplete["refinement"] = None
    report = render_trade_space_research_report(**incomplete)
    assert "Defer every dimensional extension" in report
    assert "Independent heldout descriptor confirmation evidence is pending." in report
    assert "Heldout numerical refinement evidence is pending." in report
    assert "Use a 3R redundancy question for the next isolated extension" not in report
    assert "This handoff is incomplete." in report


def test_joint_denominator_arithmetic_mutation_fails_closed(
    ready_inputs: dict[str, Any],
) -> None:
    broken = copy.deepcopy(ready_inputs)
    broken["joint_denominators"][0]["n_jointly_defined"] = 3
    with pytest.raises(TradeSpaceReportError, match="arithmetic"):
        render_trade_space_research_report(**broken)


def test_rehashed_heldout_refit_claim_fails_closed(
    ready_inputs: dict[str, Any],
) -> None:
    broken = copy.deepcopy(ready_inputs)
    confirmation = broken["confirmation"]
    confirmation["refit_performed"] = True
    confirmation["sha256"] = canonical_digest(
        {key: value for key, value in confirmation.items() if key != "sha256"}
    )
    with pytest.raises(TradeSpaceReportError, match="no-refit"):
        render_trade_space_research_report(**broken)


def test_readout_cannot_borrow_a_different_claim_ledger_digest(
    ready_inputs: dict[str, Any],
) -> None:
    broken = copy.deepcopy(ready_inputs)
    broken["claim_ledger"]["sha256"] = "0" * 64
    with pytest.raises(TradeSpaceReportError, match="content-addressed"):
        render_trade_space_research_report(**broken)
