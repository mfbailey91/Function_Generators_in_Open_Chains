"""Assemble V4.8 presentation records from audited deterministic and paired data."""

from __future__ import annotations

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
                    "label": "Paired observations with a defined quantity",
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
