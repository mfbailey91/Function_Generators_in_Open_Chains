"""Construct V4.8 claims from independently checked immutable estimand sources."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    CLAIM_LEDGER_SCHEMA,
    canonical_digest,
    source_identity,
)

_FORMULAS = {
    "planning_actuator_travel": "four-bar actuator travel minus matched gearbox travel",
    "tracking_rms_error": "four-bar Cartesian RMS minus matched gearbox Cartesian RMS",
    "directional_force_log_ratio": "log(four-bar capacity / gearbox capacity)",
    "flow_convergence_time": "four-bar convergence time minus gearbox convergence time",
    "task_success": "four-bar task success minus matched gearbox task success",
}
_NORMALIZATION = {
    "planning_actuator_travel": "shared Q-domain diagonal",
    "tracking_rms_error": "planar robot reach L1 + L2",
    "directional_force_log_ratio": "same normalized actuator effort box in both arms",
    "flow_convergence_time": "frozen policy horizon",
    "task_success": "one attempted physical task",
}
_FAILURE_TREATMENT = {
    "planning_actuator_travel": "defined on common successful exact-goal plans",
    "tracking_rms_error": "defined on common full-duration tracking outcomes",
    "directional_force_log_ratio": "requires two finite positive force capacities",
    "flow_convergence_time": "defined on common converged trajectories",
    "task_success": "compares typed success over every attempted physical task",
}
_REFINEMENT_FIELDS = {
    "bank_id",
    "metric_id",
    "policy_id",
    "mean_absolute_paired_refinement_change",
    "production_effect_magnitude",
    "status",
    "pair_support",
}
_REFINEMENT_STATUSES = {
    "no_timestep_or_grid_refinement",
    "coverage_limited",
    "resolution_sensitive",
    "refinement_change_smaller_than_production_effect",
}


def _key(source: Mapping[str, Any]) -> tuple[str, str, str]:
    scope = source["scope"]
    return str(scope["bank_id"]), str(scope["metric_id"]), str(scope["policy_id"])


def _format_effect(value: Any) -> str:
    return "undefined" if value is None else f"{float(value):.6g}"


def _claim(
    *,
    family: str,
    text: str,
    primary: Mapping[str, Any],
    support: Sequence[Mapping[str, Any]],
    heldout: Mapping[str, Any] | None,
    disposition: str,
    limitations: Sequence[str],
    descriptor_statistic: str | None = None,
) -> dict[str, Any]:
    all_sources = [primary, *support]
    if heldout is not None and heldout["source_id"] != primary["source_id"]:
        all_sources.append(heldout)
    source_scopes = [source["scope"] for source in all_sources]
    metric = str(primary["scope"]["metric_id"])
    source_estimator = primary["estimator"]
    claim_identity = {
        "family": family,
        "primary": primary["source_id"],
        "support": [source["source_id"] for source in all_sources[1:]],
    }
    body = {
        "claim_id": f"v4_8_{family}_{canonical_digest(claim_identity)[:16]}",
        "claim_family": family,
        "text": text,
        "scope": {
            "robot": "planar_2r",
            "population": (
                "frozen_v4_7_certified_population"
                if primary["scope"]["cohort"] in ("production", "heldout")
                else "17_declared_v4_6_cases"
            ),
            "task_mode": "common_physical",
            **{
                plural: sorted({scope[singular] for scope in source_scopes})
                for plural, singular in (
                    ("bank_ids", "bank_id"),
                    ("cohorts", "cohort"),
                    ("columns", "column_id"),
                    ("policy_ids", "policy_id"),
                    ("metric_ids", "metric_id"),
                )
            },
            "comparison": "fourbar_minus_span_matched_gearbox",
        },
        "estimand": {
            "formula": descriptor_statistic or _FORMULAS[metric],
            "normalization": (
                "equal weighting of the four heldout geometry strata"
                if descriptor_statistic
                else _NORMALIZATION[metric]
            ),
            "denominator": (
                "heldout pairs with a defined frozen prediction and observed contrast"
                if descriptor_statistic
                else "pair-weighted finite task means within four equal-weight strata"
                if primary["scope"]["cohort"] == "production"
                else "declared V4.6 paired mechanism-task cases within the task bank"
            ),
            "failure_treatment": (
                "undefined observations and unavailable predictions remain visible"
                if descriptor_statistic
                else _FAILURE_TREATMENT[metric]
            ),
            "primary_source_id": primary["source_id"],
            "status": source_estimator["status"],
            "estimate": source_estimator["estimate"],
            "denominators": source_estimator["denominators"],
        },
        "evidence": [source["source_id"] for source in all_sources],
        "uncertainty": {
            "source_id": primary["source_id"],
            **source_estimator["uncertainty"],
        },
        "confirmation": (
            {"status": "not_applicable", "source_id": None, "scope": None}
            if primary["scope"]["cohort"] == "deterministic"
            else {"status": "absent", "source_id": None, "scope": None}
            if heldout is None
            else {
                "status": "independent_heldout",
                "source_id": heldout["source_id"],
                "scope": heldout["scope"],
            }
        ),
        "disposition": disposition,
        "limitations": list(limitations),
    }
    return {**body, "claim_sha256": canonical_digest(body)}


def _population_disposition(
    primary: Mapping[str, Any],
    heldout: Mapping[str, Any] | None,
    sensitivity: str | None,
) -> str:
    estimate = primary["estimator"]["estimate"]
    interval = primary["estimator"]["uncertainty"]["bounds"]
    if estimate is None or interval is None or interval[0] <= 0.0 <= interval[1]:
        return "inconclusive"
    if heldout is None or heldout["estimator"]["estimate"] is None:
        return "qualified"
    if (
        estimate * heldout["estimator"]["estimate"] <= 0.0
        or sensitivity == "resolution_sensitive"
    ):
        return "inconclusive"
    return "qualified"


def _refinement_sensitivity(
    rows: Sequence[Mapping[str, Any]],
    *,
    expected: set[tuple[str, str, str]],
) -> dict[tuple[str, str, str], str]:
    retained: dict[tuple[str, str, str], str] = {}
    for row in rows:
        if set(row) != _REFINEMENT_FIELDS:
            raise ValueError("claim refinement sensitivity fields changed")
        key_values = tuple(
            row[field] for field in ("bank_id", "metric_id", "policy_id")
        )
        if any(not isinstance(value, str) or not value for value in key_values):
            raise ValueError("claim refinement sensitivity identity is invalid")
        key = (str(key_values[0]), str(key_values[1]), str(key_values[2]))
        if key in retained:
            raise ValueError("claim refinement sensitivity scope is duplicated")
        status = row["status"]
        if status not in _REFINEMENT_STATUSES:
            raise ValueError("claim refinement sensitivity status changed")
        retained[key] = str(status)
    if set(retained) != expected:
        missing = sorted(expected - set(retained))
        extra = sorted(set(retained) - expected)
        raise ValueError(
            "claim refinement sensitivity differs from production estimands: "
            f"missing={missing}, extra={extra}"
        )
    return retained


def build_trade_space_claim_ledger(
    inventory: Mapping[str, Any],
    source_catalog: Mapping[str, Any],
    *,
    refinement_rows: Sequence[Mapping[str, Any]],
    source_declarations: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build finite-bank effects, task comparisons, and deterministic claims."""
    by_cohort: dict[str, dict[tuple[str, str, str], Mapping[str, Any]]] = {
        "deterministic": {},
        "production": {},
        "heldout": {},
    }
    for source in source_catalog["sources"]:
        if source["source_kind"] not in {
            "v4_6_integrated_bank_summary",
            "v4_7_population_estimand",
        }:
            continue
        key = _key(source)
        population = by_cohort[source["scope"]["cohort"]]
        if key in population:
            raise ValueError("a claim scope has multiple retained estimators")
        population[key] = source
    sensitivity = _refinement_sensitivity(
        refinement_rows, expected=set(by_cohort["production"])
    )
    claims = []
    for cohort in ("deterministic", "production"):
        for key, source in sorted(by_cohort[cohort].items()):
            bank, metric, policy = key
            column = source["scope"]["column_id"]
            confirm = by_cohort["heldout"].get(key) if cohort == "production" else None
            value = _format_effect(source["estimator"]["estimate"])
            disposition = (
                _population_disposition(source, confirm, sensitivity.get(key))
                if cohort == "production"
                else "qualified"
                if source["estimator"]["estimate"] is not None
                else "inconclusive"
            )
            confirming_number = ""
            if confirm is not None:
                confirmation_value = _format_effect(confirm["estimator"]["estimate"])
                confirming_number = (
                    f" The separate heldout estimate is {confirmation_value}."
                )
            limits = [
                "The estimate applies to the declared tasks and planar geometry.",
                "Continuous quantities retain their paired eligibility denominator.",
            ]
            if (
                sensitivity.get(key) == "resolution_sensitive"
                and cohort == "production"
            ):
                limits.append(
                    "The fixed heldout subset showed comparable refinement changes."
                )
            claims.append(
                _claim(
                    family=f"{column}_effect",
                    text=(
                        f"The {bank} corpus estimate for {_FORMULAS[metric]} "
                        f"under {policy} is {value}.{confirming_number}"
                    ),
                    primary=source,
                    support=(),
                    heldout=confirm,
                    disposition=disposition,
                    limitations=limits,
                )
            )
            peer = by_cohort[cohort].get(("application", metric, policy))
            if bank == "neutral" and peer is not None:
                paired_value = _format_effect(peer["estimator"]["estimate"])
                claims.append(
                    _claim(
                        family="task_dependence",
                        text=(
                            f"For {_FORMULAS[metric]} under {policy}, the neutral "
                            f"estimate is {value} and the application estimate is "
                            f"{paired_value}."
                        ),
                        primary=source,
                        support=(peer,),
                        heldout=confirm,
                        disposition=(
                            "qualified"
                            if source["estimator"]["estimate"] is not None
                            and peer["estimator"]["estimate"] is not None
                            else "inconclusive"
                        ),
                        limitations=(
                            "The two finite task banks retain their frozen weights.",
                            "The displayed difference has no separate interval.",
                        ),
                    )
                )
    sources_by_id = {
        source["source_id"]: source for source in source_catalog["sources"]
    }
    for declaration in source_declarations:
        if declaration["source_kind"] != "v4_7_descriptor_confirmation":
            continue
        source_id = source_identity(
            evidence_id=declaration["evidence_id"],
            relative_path=declaration["relative_path"],
            record_kind=declaration["source_kind"],
            selector=declaration["selector"],
        )
        source = sources_by_id[source_id]
        statistic = declaration["selector"]["summary_metric"].replace("_", " ")
        bank, metric, policy = _key(source)
        estimate = source["estimator"]["estimate"]
        value = _format_effect(estimate)
        evaluated = source["estimator"]["denominators"]["n_prediction_evaluated_pairs"]
        claims.append(
            _claim(
                family="descriptor_relationship",
                text=(
                    f"For {bank} {metric} under {policy}, the frozen model's "
                    f"heldout {statistic} is {value} across {evaluated} "
                    "evaluated predictions."
                ),
                primary=source,
                support=(),
                heldout=source,
                disposition="qualified" if estimate is not None else "inconclusive",
                limitations=(
                    "The descriptive error uses the fixed heldout cohort.",
                    "The exploratory regression was frozen before confirmation.",
                ),
                descriptor_statistic=statistic,
            )
        )
    deterministic = by_cohort["deterministic"]
    for bank in ("neutral", "application"):
        for left, right in (
            (
                ("planning_actuator_travel", "dijkstra"),
                ("directional_force_log_ratio", "unit_task_direction"),
            ),
            (
                ("planning_actuator_travel", "dijkstra"),
                ("tracking_rms_error", "dls_0_05_uniform_scale"),
            ),
            (
                ("tracking_rms_error", "dls_0_05_uniform_scale"),
                ("flow_convergence_time", "u_euclidean"),
            ),
        ):
            a, b = deterministic.get((bank, *left)), deterministic.get((bank, *right))
            if a is None or b is None:
                continue
            values = a["estimator"]["estimate"], b["estimator"]["estimate"]
            claims.append(
                _claim(
                    family="tradeoff",
                    text=(
                        f"For the deterministic {bank} tasks, the separate "
                        f"{left[0]} and {right[0]} estimates are "
                        f"{_format_effect(values[0])} and {_format_effect(values[1])}."
                    ),
                    primary=a,
                    support=(b,),
                    heldout=None,
                    disposition="qualified" if None not in values else "inconclusive",
                    limitations=(
                        "Each estimate retains its own eligible denominator.",
                        "The paired plot reports joint availability.",
                    ),
                )
            )
    body = {
        "schema_version": CLAIM_LEDGER_SCHEMA,
        "evidence_inventory_digest": inventory["inventory_digest"],
        "source_catalog_digest": source_catalog["source_catalog_digest"],
        "claims": sorted(claims, key=lambda row: row["claim_id"]),
    }
    return {**body, "sha256": canonical_digest(body)}
