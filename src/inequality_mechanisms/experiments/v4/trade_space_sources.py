"""Assemble V4.8 presentation records from audited deterministic and paired data."""

from __future__ import annotations

import copy
import itertools
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from inequality_mechanisms.analysis.v4.evidence_claim_contract import canonical_digest
from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    build_integrated_trade_space_rows,
    select_integrated_examples,
    select_population_examples,
)
from inequality_mechanisms.experiments.v4.integrated_application_artifact import (
    iter_integrated_application_trial_summaries,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    integrated_evaluation_digest,
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.trade_space_provenance import _object

_METRIC_LABELS = {
    "planning_actuator_travel": "Actuator travel relative to the shared Q diagonal",
    "tracking_rms_error": "Cartesian tracking RMS relative to robot reach",
    "directional_force_log_ratio": "Log directional force-capacity ratio",
    "flow_convergence_time": "Flow convergence time relative to the horizon",
    "task_success": "Task success difference",
}
_HIGHER_IS_FAVORABLE = {"task_success", "directional_force_log_ratio"}

REVIEW_CORRECTION_EFFECT_SCHEMA = "v4.8.review_correction.effect.v1"
REVIEW_CORRECTION_READOUT_SCHEMA = "v4.8.review_correction.readout.v1"

_SELECTED_DETERMINISTIC_POLICIES = {
    "planning_actuator_travel": "dijkstra",
    "tracking_rms_error": "dls_0_05_uniform_scale",
    "directional_force_log_ratio": "unit_task_direction",
    "flow_convergence_time": "u_euclidean",
}
_SELECTED_DETERMINISTIC_RESULTS = {
    ("neutral", "planning_actuator_travel"): (
        -0.23063104483966435,
        (1088, 1088, 1088, 0, 0, 0),
    ),
    ("application", "planning_actuator_travel"): (
        -0.23155401533902234,
        (1088, 1088, 1088, 0, 0, 0),
    ),
    ("neutral", "tracking_rms_error"): (
        -0.00027422689612547783,
        (1088, 961, 961, 0, 8, 119),
    ),
    ("application", "tracking_rms_error"): (
        -0.00033448761814771515,
        (1088, 1088, 1088, 0, 0, 0),
    ),
    ("neutral", "directional_force_log_ratio"): (
        -0.2853345578868515,
        (1088, 1088, 707, 0, 282, 99),
    ),
    ("application", "directional_force_log_ratio"): (
        -0.2983325442465681,
        (1088, 1088, 321, 0, 676, 91),
    ),
    ("neutral", "flow_convergence_time"): (
        -0.4584999999999999,
        (1088, 1, 1, 19, 4, 1064),
    ),
    ("application", "flow_convergence_time"): (
        -0.3431538461538462,
        (1088, 13, 13, 29, 4, 1042),
    ),
}
_OUTCOME_SEMANTICS = {
    "planning_actuator_travel": (
        "Selected planning trial reaches the exact physical goal.",
        "The contrast is defined only when both selected planning trials succeed.",
    ),
    "tracking_rms_error": (
        "Selected tracking trial completes the full declared duration.",
        "The contrast is defined only when both selected tracking trials complete.",
    ),
    "directional_force_log_ratio": (
        "The unit physical task demand is feasible under the common unit effort box.",
        "Finite directional capacities define the contrast independently of "
        "unit-demand feasibility.",
    ),
    "flow_convergence_time": (
        "Selected unscaled U-Euclidean flow reaches its goal within the fixed horizon.",
        "The contrast is conditional on both arms converging in normalized policy "
        "time with horizon 20.",
    ),
}


def _evidence(inventory: Mapping[str, Any], role: str) -> Mapping[str, Any]:
    matches = [
        row
        for row in inventory["evidence"]
        if row["completion_status"] == "verified_complete"
        and row["evidence_role"] == role
    ]
    if len(matches) != 1:
        raise ValueError(f"the verified evidence role is required: {role}")
    return dict(matches[0])


def _at(repo: Path, evidence: Mapping[str, Any], path: str) -> dict[str, Any]:
    return _object(repo / str(evidence["registered_root"]) / path)


def _study(inventory: Mapping[str, Any], stage: str) -> Mapping[str, Any]:
    candidates = [
        row
        for row in inventory["evidence"]
        if row["stage_id"] == stage
        and row["completion_status"] == "verified_complete"
        and row["claim_eligibility"]
        in ("deterministic_context", "population_confirmation")
        and row["evidence_role"] != "corrected_atlas"
    ]
    if len(candidates) != 1:
        raise ValueError(f"one verified study is required for {stage}")
    return dict(candidates[0])


def trade_space_source_declarations(
    repo: Path,
    inventory: Mapping[str, Any],
    *,
    include_population: bool = True,
) -> list[dict[str, Any]]:
    """Request every actual deterministic, production, and confirmation estimand."""
    integrated = _study(inventory, "V4.6")
    selected: list[dict[str, Any]] = []
    for bank in ("neutral", "application"):
        path = f"summaries/{bank}.json"
        summary = _at(repo, integrated, path)
        for policy in summary["policies"]:
            selected.append(
                {
                    "source_kind": "v4_6_integrated_bank_summary",
                    "evidence_id": integrated["evidence_id"],
                    "relative_path": path,
                    "selector": {
                        "bank_id": bank,
                        "column_id": policy["column_id"],
                        "policy_id": policy["policy_id"],
                    },
                }
            )
    if not include_population:
        return selected
    population = _study(inventory, "V4.7")
    for cohort in ("production", "heldout"):
        path = f"{cohort}_analysis.json"
        report = _at(repo, population, path)["payload"]
        for row in report["estimands"]:
            selected.append(
                {
                    "source_kind": "v4_7_population_estimand",
                    "evidence_id": population["evidence_id"],
                    "relative_path": path,
                    "selector": {
                        "cohort": cohort,
                        **{
                            field: row[field]
                            for field in ("bank_id", "metric_id", "policy_id")
                        },
                    },
                }
            )
    confirm_path = "confirmation.json"
    confirmation = _at(repo, population, confirm_path)["payload"]
    for row in confirmation["claims"]:
        for statistic in (
            "equal_stratum_mean_prediction_minus_actual",
            "equal_stratum_mean_absolute_error",
            "equal_stratum_root_mean_squared_error",
            "equal_stratum_direction_consistency",
        ):
            selected.append(
                {
                    "source_kind": "v4_7_descriptor_confirmation",
                    "evidence_id": population["evidence_id"],
                    "relative_path": confirm_path,
                    "selector": {
                        "claim_id": row["claim_id"],
                        "summary_metric": statistic,
                    },
                }
            )
    return selected


def _ids(
    *,
    cases: Sequence[str] = (),
    tasks: Sequence[str] = (),
    pairs: Sequence[str] = (),
    mechanisms: Sequence[str] = (),
) -> dict[str, list[str]]:
    return {
        "case_ids": list(cases),
        "task_ids": list(tasks),
        "pair_ids": list(pairs),
        "mechanism_ids": list(mechanisms),
    }


def _count(
    *,
    intended: int,
    attempted: int,
    defined: int,
    successful: int,
) -> dict[str, int]:
    return {
        "intended": intended,
        "attempted": attempted,
        "eligible": defined,
        "defined": defined,
        "successful": successful,
        "failed": attempted - successful,
        "missing": intended - attempted,
    }


def deterministic_effect_coverage(
    denominators: Mapping[str, Any], *, intended: int | None = None
) -> dict[str, Any]:
    """Expose deterministic coverage without changing archived field meanings."""
    fields = (
        "n_attempted_pairs",
        "n_defined_pairs",
        "n_joint_success",
        "n_fourbar_only_success",
        "n_gearbox_only_success",
        "n_joint_failure",
    )
    counts: dict[str, int] = {}
    for field in fields:
        value = denominators.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"deterministic denominator {field} is invalid")
        counts[field] = value
    attempted = counts["n_attempted_pairs"]
    defined = counts["n_defined_pairs"]
    intended_count = attempted if intended is None else intended
    if (
        isinstance(intended_count, bool)
        or not isinstance(intended_count, int)
        or intended_count < attempted
        or defined > attempted
        or sum(
            counts[field]
            for field in (
                "n_joint_success",
                "n_fourbar_only_success",
                "n_gearbox_only_success",
                "n_joint_failure",
            )
        )
        != attempted
    ):
        raise ValueError("deterministic denominator accounting changed")
    both = counts["n_joint_success"]
    fourbar_only = counts["n_fourbar_only_success"]
    gearbox_only = counts["n_gearbox_only_success"]
    neither = counts["n_joint_failure"]
    return {
        "intended": intended_count,
        "attempted": attempted,
        "missing": intended_count - attempted,
        "defined": defined,
        # Compatibility only: V4.8 summary-row v1 used eligible for the number
        # of defined contrasts.  It is intentionally not redefined here.
        "eligible_compatibility": defined,
        "defined_fraction_of_attempted": (
            None if attempted == 0 else defined / attempted
        ),
        "paired_outcomes": {
            "both_success": both,
            "fourbar_only_success": fourbar_only,
            "gearbox_only_success": gearbox_only,
            "neither_success": neither,
            "fourbar_total_success": both + fourbar_only,
            "gearbox_total_success": both + gearbox_only,
        },
    }


def deterministic_outcome_label(denominators: Mapping[str, Any]) -> str:
    """Return the full paired outcome partition for compatibility rows."""
    outcomes = deterministic_effect_coverage(denominators)["paired_outcomes"]
    return (
        "Paired outcomes: "
        f"both {outcomes['both_success']}; "
        f"four-bar only {outcomes['fourbar_only_success']}; "
        f"span-matched gearbox only {outcomes['gearbox_only_success']}; "
        f"neither {outcomes['neither_success']}"
    )


def build_review_correction_effect_readout(
    catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Project the eight reviewed deterministic effects with explicit coverage."""
    sources = catalog.get("sources")
    if (
        catalog.get("schema_version") != "v4.8.claim_source_catalog.v1"
        or not isinstance(sources, Sequence)
        or isinstance(sources, (str, bytes))
        or catalog.get("source_catalog_digest") != canonical_digest(sources)
        or catalog.get("sha256")
        != canonical_digest(
            {key: value for key, value in catalog.items() if key != "sha256"}
        )
    ):
        raise ValueError("review correction source catalog identity changed")
    selected: dict[tuple[str, str], Mapping[str, Any]] = {}
    for item in sources:
        if not isinstance(item, Mapping):
            raise ValueError("review correction source row is invalid")
        scope = item.get("scope")
        if not isinstance(scope, Mapping) or scope.get("cohort") != "deterministic":
            continue
        metric = scope.get("metric_id")
        bank = scope.get("bank_id")
        if (
            metric not in _SELECTED_DETERMINISTIC_POLICIES
            or bank not in {"neutral", "application"}
            or scope.get("policy_id") != _SELECTED_DETERMINISTIC_POLICIES[metric]
        ):
            continue
        key = str(bank), str(metric)
        if key in selected:
            raise ValueError("review correction selected effect is duplicated")
        selected[key] = item
    if set(selected) != set(_SELECTED_DETERMINISTIC_RESULTS):
        raise ValueError("review correction selected effect matrix changed")

    rows: list[dict[str, Any]] = []
    for metric in _SELECTED_DETERMINISTIC_POLICIES:
        for bank in ("neutral", "application"):
            source = selected[bank, metric]
            scope = source["scope"]
            estimator = source["estimator"]
            expected_estimate, expected_counts = _SELECTED_DETERMINISTIC_RESULTS[
                bank, metric
            ]
            estimate = estimator.get("estimate")
            coverage = deterministic_effect_coverage(
                estimator.get("denominators", {}), intended=1088
            )
            outcomes = coverage["paired_outcomes"]
            observed_counts = (
                coverage["attempted"],
                coverage["defined"],
                outcomes["both_success"],
                outcomes["fourbar_only_success"],
                outcomes["gearbox_only_success"],
                outcomes["neither_success"],
            )
            if estimate != expected_estimate or observed_counts != expected_counts:
                raise ValueError("reviewed deterministic result changed")
            outcome_semantics, effect_semantics = _OUTCOME_SEMANTICS[metric]
            rows.append(
                {
                    "schema_version": REVIEW_CORRECTION_EFFECT_SCHEMA,
                    "source_id": source["source_id"],
                    "source_record_sha256": source["source_identity"][
                        "source_record_sha256"
                    ],
                    "bank_id": bank,
                    "column_id": scope["column_id"],
                    "metric_id": metric,
                    "policy_id": scope["policy_id"],
                    "estimate": estimate,
                    "unit": scope["unit"],
                    "favorable_direction": (
                        "higher" if metric in _HIGHER_IS_FAVORABLE else "lower"
                    ),
                    "coverage": coverage,
                    "outcome_semantics": outcome_semantics,
                    "effect_semantics": effect_semantics,
                    "archived_eligible_semantics": (
                        "Compatibility field equal to defined contrast count; "
                        "not the attempted denominator or an outcome category."
                    ),
                }
            )
    body = {
        "schema_version": REVIEW_CORRECTION_READOUT_SCHEMA,
        "execution_status": "incomplete_execution",
        "population_confirmation_status": "absent_terminal_incomplete_v4_7",
        "source_catalog_sha256": catalog["sha256"],
        "selected_effect_count": len(rows),
        "rows": rows,
    }
    return {**body, "sha256": canonical_digest(body)}


def apply_review_coverage_correction(
    readout: Mapping[str, Any], catalog: Mapping[str, Any]
) -> dict[str, Any]:
    """Return a derived v1 readout with complete deterministic outcome labels."""
    sources = catalog.get("sources")
    if not isinstance(sources, Sequence) or isinstance(sources, (str, bytes)):
        raise ValueError("review correction source catalog rows are invalid")
    labels = {
        str(source["source_id"]): deterministic_outcome_label(
            source["estimator"]["denominators"]
        )
        for source in sources
        if isinstance(source, Mapping)
        and source.get("source_kind") == "v4_6_integrated_bank_summary"
    }
    corrected = copy.deepcopy(dict(readout))
    rows = corrected.get("rows")
    if not isinstance(rows, list):
        raise ValueError("review correction readout rows are invalid")
    matched: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("review correction readout row is invalid")
        row_id = row.get("row_id")
        if row_id in labels:
            coverage = row.get("coverage")
            if not isinstance(coverage, dict):
                raise ValueError("review correction coverage row is invalid")
            coverage["label"] = labels[str(row_id)]
            matched.add(str(row_id))
    if matched != set(labels):
        raise ValueError("review correction readout lost deterministic source rows")
    corrected["sha256"] = canonical_digest(
        {key: value for key, value in corrected.items() if key != "sha256"}
    )
    return corrected


def _present(
    *,
    row_id: str,
    evidence: Mapping[str, Any],
    source: Mapping[str, Any],
    scope: Mapping[str, Any],
    label: str,
    estimate: float | None,
    uncertainty: Mapping[str, Any],
    denominators: Mapping[str, int],
    coverage: Mapping[str, Any],
    disposition: str,
    limitations: Sequence[str],
    exact_ids: Mapping[str, Sequence[str]],
    is_primary: bool,
) -> dict[str, Any]:
    metric = str(scope["metric"])
    direction = (
        "higher"
        if metric in _HIGHER_IS_FAVORABLE
        else "lower"
        if metric in _METRIC_LABELS
        else "descriptive"
    )
    return {
        "schema_version": "v4.8.trade_space.summary_row.v1",
        "row_id": row_id,
        "source_identity": dict(source),
        "evidence_class": evidence["evidence_class"],
        "completion_status": evidence["completion_status"],
        "claim_eligibility": evidence["claim_eligibility"],
        "required_for_review": True,
        "scope": dict(scope),
        "metric_label": label,
        "estimate": estimate,
        "favorable_direction": direction,
        "uncertainty": dict(uncertainty),
        "denominators": dict(denominators),
        "coverage": dict(coverage),
        "disposition": disposition,
        "limitations": list(limitations),
        "exact_ids": dict(exact_ids),
        "is_primary": is_primary,
        "display_bounds": None,
    }


def _context_identity(
    evidence: Mapping[str, Any], relative: str, *, selector: str, record: Any
) -> dict[str, Any]:
    return {
        key: evidence[key]
        for key in (
            "stage_id",
            "evidence_id",
            "registered_root",
            "files_digest",
            "generation_source_revision",
            "evidence_commit_revision",
        )
    } | {
        "verifier_source_revision": evidence["verifier_source_revision"],
        "relative_path": relative,
        "source_record_id": f"record::{canonical_digest([relative, selector])}",
        "source_record_sha256": canonical_digest(record),
        "claim_id": None,
        "claim_sha256": None,
    }


def _context_rows(repo: Path, inventory: Mapping[str, Any]) -> list[dict[str, Any]]:
    tracking = _evidence(inventory, "tracking_study")
    track = _at(repo, tracking, "aggregate.json")
    ordinary = [row for row in track["metric_strata"] if row["matrix_role"] == "base"]
    results = []
    for mode in ("common_physical", "capability_normalized"):
        samples = [row for row in ordinary if row["scaling_mode"] == mode]
        attempts = sum(row["n_runs"] for row in samples)
        success = sum(row["n_completed_ok"] for row in samples)
        if not samples or not attempts:
            raise ValueError(f"retained tracking stratum is absent for {mode}")
        results.append(
            _present(
                row_id=f"deterministic_tracking_{mode}",
                evidence=tracking,
                source=_context_identity(
                    tracking, "aggregate.json", selector=mode, record=samples
                ),
                scope={
                    "column": "tracking",
                    "bank": mode,
                    "cohort": "deterministic",
                    "policy": "registered_primary_policy_matrix",
                    "metric": "full_duration_tracking_fraction",
                    "unit": "fraction",
                },
                label="Full-duration tracking outcomes",
                estimate=success / attempts,
                uncertainty={
                    "kind": "none",
                    "label": "Finite retained task count",
                    "lower": None,
                    "upper": None,
                },
                denominators=_count(
                    intended=attempts,
                    attempted=attempts,
                    defined=attempts,
                    successful=success,
                ),
                coverage={
                    "status": "verified_retained_matrix",
                    "label": "Declared base attempts",
                    "available_pair_count": None,
                    "effective_task_weight": None,
                },
                disposition="qualified",
                limitations=(
                    "Each scaling mode retains its own full attempted denominator.",
                ),
                exact_ids=_ids(),
                is_primary=False,
            )
        )
    flow = _study(inventory, "V4.5")
    flow_summary = _at(repo, flow, "aggregate.json")["paired_readout"]
    pairs = flow_summary["n_coordinate_control_pairs"]
    consistent = flow_summary["n_coordinate_terminal_status_match"]
    results.append(
        _present(
            row_id="deterministic_flow_coordinate_control",
            evidence=flow,
            source=_context_identity(
                flow, "aggregate.json", selector="paired_readout", record=flow_summary
            ),
            scope={
                "column": "flow",
                "bank": "retained_nine_start",
                "cohort": "deterministic",
                "policy": "q_euclidean_and_u_covariant_q_control",
                "metric": "coordinate_terminal_status_match",
                "unit": "fraction",
            },
            label="Q and covariant U terminal status agreement",
            estimate=consistent / pairs if pairs else None,
            uncertainty={
                "kind": "none",
                "label": "Finite retained control count",
                "lower": None,
                "upper": None,
            },
            denominators=_count(
                intended=pairs, attempted=pairs, defined=pairs, successful=consistent
            ),
            coverage={
                "status": "verified_retained_matrix",
                "label": "Fixed coordinate-control pairs",
                "available_pair_count": pairs,
                "effective_task_weight": None,
            },
            disposition="qualified",
            limitations=(
                "Matching terminal codes can include matching typed failures.",
            ),
            exact_ids=_ids(),
            is_primary=False,
        )
    )
    return results


def _population_report_index(
    repo: Path, inventory: Mapping[str, Any]
) -> dict[tuple[str, str, str, str], tuple[Mapping[str, Any], Mapping[str, Any]]]:
    population = _study(inventory, "V4.7")
    output = {}
    for cohort in ("production", "heldout"):
        report = _at(repo, population, f"{cohort}_analysis.json")["payload"]
        statuses = {
            (row["bank_id"], row["policy_id"]): row["denominators"]
            for row in report["policy_status"]
        }
        for item in report["estimands"]:
            key = cohort, item["bank_id"], item["metric_id"], item["policy_id"]
            output[key] = item, statuses[item["bank_id"], item["policy_id"]]
    return output


def trade_space_report_rows(
    repo: Path,
    *,
    inventory: Mapping[str, Any],
    catalog: Mapping[str, Any],
    claims: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Bind plot/readout rows to exact source and primary-claim identities."""
    evidence_by_id = {row["evidence_id"]: row for row in inventory["evidence"]}
    claim_by_source = {
        source_id: claim
        for claim in claims["claims"]
        if claim["claim_family"].endswith("_effect")
        for source_id in claim["evidence"]
    }
    population: (
        dict[
            tuple[str, str, str, str],
            tuple[Mapping[str, Any], Mapping[str, Any]],
        ]
        | None
    ) = None
    rows = _context_rows(repo, inventory)
    for source in catalog["sources"]:
        if source["source_kind"] not in {
            "v4_6_integrated_bank_summary",
            "v4_7_population_estimand",
        }:
            continue
        scope = source["scope"]
        metric, bank, policy, cohort = (
            scope[field] for field in ("metric_id", "bank_id", "policy_id", "cohort")
        )
        evidence = evidence_by_id[scope["evidence_id"]]
        estimator = source["estimator"]
        retained = estimator["denominators"]
        claim = claim_by_source[source["source_id"]]
        covered_weight = None
        if cohort == "deterministic":
            attempts = int(retained["n_attempted_pairs"])
            defined = int(retained["n_defined_pairs"])
            successful = int(retained["n_joint_success"])
            n_pairs = defined
            exact = _ids()
        else:
            if population is None:
                population = _population_report_index(repo, inventory)
            report, status = population[cohort, bank, metric, policy]
            attempts = int(retained["n_attempted_tasks"])
            defined = int(retained["n_defined_tasks"])
            successful = int(status["common_success"])
            n_pairs = int(retained["n_defined_pairs"])
            covered_weight = (
                sum(row["available_task_weight"] for row in report["pairs"])
                / report["n_pairs"]
            )
            exact = _ids(pairs=[row["pair_id"] for row in report["pairs"]])
        uncertainty = estimator["uncertainty"]
        bounds = uncertainty["bounds"] or (None, None)
        rows.append(
            _present(
                row_id=source["source_id"],
                evidence=evidence,
                source={
                    **{
                        "verifier_source_revision"
                        if field == "verification_source_revision"
                        else field: value
                        for field, value in source["source_identity"].items()
                    },
                    "claim_id": claim["claim_id"],
                    "claim_sha256": claim["claim_sha256"],
                },
                scope={
                    "column": scope["column_id"],
                    "bank": bank,
                    "cohort": cohort,
                    "policy": policy,
                    "metric": metric,
                    "unit": scope["unit"],
                },
                label=_METRIC_LABELS[metric],
                estimate=estimator["estimate"],
                uncertainty={
                    "kind": uncertainty["kind"],
                    "label": uncertainty["status"],
                    "lower": bounds[0],
                    "upper": bounds[1],
                },
                denominators=_count(
                    intended=attempts,
                    attempted=attempts,
                    defined=defined,
                    successful=successful,
                ),
                coverage={
                    "status": estimator["status"],
                    "label": (
                        deterministic_outcome_label(retained)
                        if cohort == "deterministic"
                        else "Paired observations with a defined quantity"
                    ),
                    "available_pair_count": n_pairs,
                    "effective_task_weight": covered_weight,
                },
                disposition=claim["disposition"],
                limitations=claim["limitations"],
                exact_ids=exact,
                is_primary=cohort == "production",
            )
        )
    return rows


def load_integrated_trade_space(
    repo: Path, inventory: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Load exact raw arm/task joins without storing whole trajectories twice."""
    evidence = _study(inventory, "V4.6")
    package = repo / evidence["registered_root"]
    bank = load_integrated_task_bank(repo)
    config = load_integrated_evaluation(repo)
    config_digest = integrated_evaluation_digest(config)
    tasks = {row["task_id"]: row for corpus in bank["banks"] for row in corpus["tasks"]}
    records = iter_integrated_application_trial_summaries(
        package, scope="study", bank=bank
    )
    grouped_records = itertools.groupby(
        records,
        key=lambda item: (item[0], item[1]["case_or_pair_id"], item[1]["task_id"]),
    )
    result: list[dict[str, Any]] = []
    for (path, case_id, task_id), group in grouped_records:
        inputs = [record for _, record in group]
        rows = build_integrated_trade_space_rows(
            inputs,
            task_row=tasks[task_id],
            bank_digest=bank["sha256"],
            config_digest=config_digest,
            case_id=case_id,
        )
        result.extend({**row, "raw_shard": path} for row in rows)
    if len(result) != _at(repo, evidence, "manifest.json")["n_envelopes"]:
        raise ValueError(
            "V4.8 cross-column joins lost or duplicated a physical attempt"
        )
    return result


def _example(
    role: str,
    *,
    label: str,
    rows: Sequence[Mapping[str, Any]],
    exact_ids: Mapping[str, Sequence[str]],
    status: str,
    interpretation: str,
    stratum: int | None = None,
    metric: str | None = None,
) -> dict[str, Any]:
    from inequality_mechanisms.visualization.v4.trade_space_closeout import (
        EXAMPLE_SELECTION_RULES,
    )

    row_ids = [row["row_id"] for row in rows]
    source_ids = [row["source_identity"]["source_record_id"] for row in rows]
    identifier = canonical_digest([role, row_ids, exact_ids, status])
    return {
        "schema_version": "v4.8.trade_space.representative_example.v1",
        "example_id": f"example::{identifier}",
        "role": role,
        "selection_rule": EXAMPLE_SELECTION_RULES[role],
        "label": label,
        "summary_row_ids": row_ids,
        "source_record_ids": source_ids,
        **dict(exact_ids),
        "stratum": stratum,
        "metric_id": metric,
        "status": status,
        "interpretation": interpretation,
    }


def trade_space_examples(
    repo: Path,
    *,
    inventory: Mapping[str, Any],
    comparisons: Sequence[Mapping[str, Any]],
    summary_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Link the fixed illustrative roles to their exact verified rows."""
    integrated = _study(inventory, "V4.6")
    population = _study(inventory, "V4.7")
    lookup = {
        (row["bank_id"], row["case_id"], row["task_id"], row["arm_id"]): row
        for row in comparisons
    }
    population_rows = {
        (row["scope"]["bank"], row["scope"]["metric"], row["scope"]["policy"]): row
        for row in summary_rows
        if row["scope"]["cohort"] == "production"
    }
    integrated_selection = select_integrated_examples(comparisons)
    population_selection = select_population_examples(
        load_population_geometry_bank(repo),
        _at(repo, population, "production_analysis.json")["payload"]["estimands"],
    )
    examples = []

    def individual(
        row: Mapping[str, Any], *, metric_id: str, status: str, role: str
    ) -> None:
        measured = row["metrics"][metric_id]
        identifier = "::".join((measured["source_trial_id"], metric_id))
        ids = _ids(
            cases=[row["case_id"]],
            tasks=[row["task_id"]],
            mechanisms=[row["arm_id"]],
        )
        source = _context_identity(
            integrated,
            row["raw_shard"],
            selector=identifier,
            record=measured,
        )
        report_row = _present(
            row_id=f"individual::{identifier}",
            evidence=integrated,
            source=source,
            scope={
                "column": (
                    "planning"
                    if metric_id == "actuator_travel"
                    else "force"
                    if metric_id == "directional_force_capacity"
                    else "flow"
                    if metric_id.startswith("flow")
                    else "tracking"
                ),
                "bank": row["bank_id"],
                "cohort": "illustration",
                "policy": "frozen_integrated_policy",
                "metric": metric_id,
                "unit": measured["unit"],
            },
            label=metric_id.replace("_", " ").capitalize(),
            estimate=measured["value"],
            uncertainty={
                "kind": "none",
                "label": "Individual retained outcome",
                "lower": None,
                "upper": None,
            },
            denominators=_count(
                intended=1,
                attempted=1,
                defined=int(measured["value"] is not None),
                successful=int(measured["value"] is not None),
            ),
            coverage={
                "status": status,
                "label": "Single source trial",
                "available_pair_count": None,
                "effective_task_weight": None,
            },
            disposition="qualified"
            if measured["value"] is not None
            else "inconclusive",
            limitations=(
                "Illustrative source record selected by the frozen example rule.",
            ),
            exact_ids=ids,
            is_primary=False,
        )
        if not any(item["row_id"] == report_row["row_id"] for item in summary_rows):
            summary_rows.append(report_row)
        examples.append(
            _example(
                role,
                label=f"{row['case_id']} / {row['task_id']} / {row['arm_id']}",
                rows=(report_row,),
                exact_ids=ids,
                status=status,
                metric=metric_id,
                interpretation="Illustrative task linked to its retained trial.",
            )
        )

    identity = integrated_selection["identity_control"]
    individual(
        identity,
        metric_id="actuator_travel",
        status="identity_reference",
        role="identity_control",
    )
    for failure in integrated_selection["failure_or_resolution_sensitive"]:
        row = lookup[
            tuple(
                failure[field] for field in ("bank_id", "case_id", "task_id", "arm_id")
            )
        ]
        individual(
            row,
            metric_id=failure["metric_id"],
            status=failure["status"],
            role="failure_or_resolution_sensitive",
        )
    for median in population_selection["stratum_median"]:
        pair = median["pair_id"]
        scope = population_rows["neutral", "planning_actuator_travel", "dijkstra"]
        examples.append(
            _example(
                "stratum_median",
                label=f"Stratum {median['stratum'] + 1} descriptor median",
                rows=(scope,),
                exact_ids=_ids(pairs=[pair]),
                stratum=median["stratum"],
                status="geometry_selected",
                interpretation=(
                    "Lower descriptor median among the 32 frozen production "
                    "pairs in this stratum."
                ),
            )
        )
    for extreme in population_selection["largest_absolute_paired_effect"]:
        pair = extreme["extreme_pair"]
        if pair is None:
            continue
        metric = extreme["metric_id"]
        scope = population_rows[extreme["bank_id"], metric, extreme["policy_id"]]
        examples.append(
            _example(
                "largest_absolute_paired_effect",
                label=f"{extreme['bank_id']} {metric} extreme",
                rows=(scope,),
                exact_ids=_ids(pairs=[pair["pair_id"]]),
                stratum=pair["stratum"],
                metric=metric,
                status="defined",
                interpretation=(
                    "Extreme absolute pair effect with available task weight "
                    f"{pair['available_task_weight']:.4g}."
                ),
            )
        )
    return examples
