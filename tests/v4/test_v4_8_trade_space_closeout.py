"""V4.8 explicit-row trade-space rendering and fail-closed presentation."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4 import trade_space_comparisons as comparisons
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.visualization.v4 import trade_space_closeout as view


def _source(stage: str, row_id: str, *, claim: bool) -> dict[str, Any]:
    stage_number = stage[-1]
    return {
        "stage_id": stage,
        "evidence_id": f"v4_{stage_number}_verified_evidence",
        "registered_root": f"results/v4_review/v4_{stage_number}_fixture",
        "files_digest": stage_number * 64,
        "generation_source_revision": stage_number * 40,
        "verifier_source_revision": "a" * 40,
        "evidence_commit_revision": "b" * 40,
        "relative_path": f"summaries/{row_id}.json",
        "source_record_id": f"source::{row_id}",
        "source_record_sha256": ("c" if claim else "d") * 64,
        "claim_id": f"v4_8_{row_id}" if claim else None,
        "claim_sha256": "e" * 64 if claim else None,
    }


def _row(
    *,
    row_id: str,
    stage: str,
    column: str,
    metric: str,
    metric_label: str,
    unit: str | None,
    estimate: float | None,
    evidence_class: str,
    bank: str,
    cohort: str,
    policy: str,
    claim: bool,
    failed: int = 0,
    disposition: str = "qualified",
    uncertainty_kind: str = "none",
    uncertainty_label: str = "deterministic_no_statistical_interval",
    lower: float | None = None,
    upper: float | None = None,
    is_primary: bool = True,
) -> dict[str, Any]:
    attempted = 32
    defined = attempted - failed
    return {
        "schema_version": view.SUMMARY_ROW_SCHEMA,
        "row_id": row_id,
        "source_identity": _source(stage, row_id, claim=claim),
        "evidence_class": evidence_class,
        "completion_status": "verified_complete",
        "claim_eligibility": (
            "population_confirmation" if claim else "deterministic_context"
        ),
        "required_for_review": True,
        "scope": {
            "column": column,
            "bank": bank,
            "cohort": cohort,
            "policy": policy,
            "metric": metric,
            "unit": unit,
        },
        "metric_label": metric_label,
        "estimate": estimate,
        "favorable_direction": "lower" if column != "force" else "higher",
        "uncertainty": {
            "kind": uncertainty_kind,
            "label": uncertainty_label,
            "lower": lower,
            "upper": upper,
        },
        "denominators": {
            "intended": attempted,
            "attempted": attempted,
            "eligible": defined,
            "defined": defined,
            "successful": defined,
            "failed": failed,
            "missing": 0,
        },
        "coverage": {
            "status": "coverage_limited" if estimate is None else "complete",
            "label": (
                "heldout pair mean undefined"
                if estimate is None
                else "all intended fixture cells attempted"
            ),
            "available_pair_count": defined if claim else None,
            "effective_task_weight": float(defined) if claim else None,
        },
        "disposition": disposition,
        "limitations": [
            "fixture-only evidence; no scientific result",
            "unsafe <script>fixture text</script>",
        ],
        "exact_ids": {
            "task_ids": ["task_000", "task_001"],
            "case_ids": ["case_000"],
            "pair_ids": [f"pair_{index:03d}" for index in range(4)],
            "mechanism_ids": [
                "fourbar",
                "identity_on_shared_q",
                "span_matched_gearbox",
            ],
        },
        "is_primary": is_primary,
        "display_bounds": (
            None
            if estimate is None
            else {
                "lower": min(-1.0, estimate - 0.5),
                "upper": max(1.0, estimate + 0.5),
            }
        ),
    }


def _rows() -> list[dict[str, Any]]:
    return [
        _row(
            row_id="v44_tracking",
            stage="V4.4",
            column="tracking",
            metric="tracking_rms_error",
            metric_label="Tracking RMS contrast",
            unit="rad",
            estimate=0.04,
            evidence_class="corrected_deterministic",
            bank="common_physical",
            cohort="deterministic_17_case",
            policy="dls_0_05_uniform_scale",
            claim=False,
            failed=1,
        ),
        _row(
            row_id="v45_flow",
            stage="V4.5",
            column="flow",
            metric="flow_convergence_time",
            metric_label="Flow convergence-time contrast",
            unit="normalized time",
            estimate=-0.12,
            evidence_class="corrected_deterministic",
            bank="common_physical",
            cohort="deterministic_17_case",
            policy="u_covariant_q_control",
            claim=False,
        ),
        _row(
            row_id="v46_planning",
            stage="V4.6",
            column="planning",
            metric="planning_actuator_travel",
            metric_label="Actuator-travel contrast",
            unit="actuator rad",
            estimate=-0.2,
            evidence_class="corrected_deterministic",
            bank="neutral",
            cohort="integrated_fixed_bank",
            policy="dijkstra",
            claim=False,
        ),
        _row(
            row_id="v46_force",
            stage="V4.6",
            column="force",
            metric="directional_force_log_ratio",
            metric_label="Directional force log-ratio",
            unit="log ratio",
            estimate=0.18,
            evidence_class="corrected_deterministic",
            bank="application",
            cohort="integrated_fixed_bank",
            policy="unit_task_direction",
            claim=False,
        ),
        _row(
            row_id="v47_production_tracking",
            stage="V4.7",
            column="tracking",
            metric="tracking_rms_error_population",
            metric_label="Production tracking RMS contrast",
            unit="rad",
            estimate=0.03,
            evidence_class="population_confirmation",
            bank="neutral",
            cohort="production",
            policy="dls_0_05_uniform_scale",
            claim=True,
            uncertainty_kind="stratified_pair_bootstrap_percentile_95",
            uncertainty_label="production percentile 95% interval",
            lower=-0.01,
            upper=0.08,
        ),
        _row(
            row_id="v47_heldout_flow_gap",
            stage="V4.7",
            column="flow",
            metric="flow_convergence_time_heldout",
            metric_label="Heldout flow convergence-time contrast",
            unit="normalized time",
            estimate=None,
            evidence_class="population_confirmation",
            bank="application",
            cohort="heldout",
            policy="q_euclidean",
            claim=True,
            failed=4,
            disposition="inconclusive",
            uncertainty_kind="heldout_no_primary_ci",
            uncertainty_label="independent confirmation; no pooled CI",
        ),
    ]


def _example(
    row: dict[str, Any],
    *,
    example_id: str,
    role: str,
    task_ids: list[str] | None = None,
    pair_ids: list[str] | None = None,
    mechanism_ids: list[str] | None = None,
    stratum: int | None = None,
    metric_id: str | None = None,
    status: str = "illustrative",
    interpretation: str = "Fixture illustration only.",
) -> dict[str, Any]:
    return {
        "schema_version": view.REPRESENTATIVE_EXAMPLE_SCHEMA,
        "example_id": example_id,
        "role": role,
        "selection_rule": view.EXAMPLE_SELECTION_RULES[role],
        "label": f"{role} fixture",
        "summary_row_ids": [row["row_id"]],
        "source_record_ids": [row["source_identity"]["source_record_id"]],
        "task_ids": [] if task_ids is None else task_ids,
        "case_ids": [],
        "pair_ids": [] if pair_ids is None else pair_ids,
        "mechanism_ids": [] if mechanism_ids is None else mechanism_ids,
        "stratum": stratum,
        "metric_id": metric_id,
        "status": status,
        "interpretation": interpretation,
    }


def _examples(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {row["row_id"]: row for row in rows}
    output = [
        _example(
            by_id["v46_planning"],
            example_id="identity_control",
            role="identity_control",
            mechanism_ids=["identity_on_shared_q"],
        ),
        _example(
            by_id["v44_tracking"],
            example_id="failure_timeout",
            role="failure_or_resolution_sensitive",
            task_ids=["task_000"],
            status="timeout",
            interpretation="Typed timeout fixture retained as a failure example.",
        ),
    ]
    for stratum in range(4):
        output.append(
            _example(
                by_id["v47_production_tracking"],
                example_id=f"median_stratum_{stratum}",
                role="stratum_median",
                pair_ids=[f"pair_{stratum:03d}"],
                stratum=stratum,
            )
        )
    metric_rows: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["is_primary"]:
            metric_rows.setdefault(row["scope"]["metric"], row)
    for index, (metric, row) in enumerate(sorted(metric_rows.items())):
        output.append(
            _example(
                row,
                example_id=f"extreme_{index:02d}",
                role="largest_absolute_paired_effect",
                task_ids=["task_001"],
                metric_id=metric,
                status="observed",
                interpretation=(
                    "Extreme absolute paired-effect fixture; explicitly not typical."
                ),
            )
        )
    return output


def _identity() -> dict[str, str]:
    return {
        "renderer_source_revision": "f" * 40,
        "evidence_inventory_sha256": "1" * 64,
        "claim_ledger_sha256": "2" * 64,
    }


_INTEGRATED_METRICS = {
    "actuator_travel": ("rad", "lower"),
    "tracking_requested_peak": ("fraction_of_unit_rate_box", "lower"),
    "tracking_cartesian_rms": ("link_length_unit", "lower"),
    "directional_force_capacity": (
        "unit_actuator_effort_per_link_length",
        "higher",
    ),
    "directional_ray_speed": (
        "link_length_unit_per_policy_second",
        "higher",
    ),
    "flow_convergence_time": ("policy_second", "lower"),
    "flow_actuator_travel": ("rad", "lower"),
}


def _integrated_rows() -> list[dict[str, Any]]:
    arms = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
    output: list[dict[str, Any]] = []
    for bank_index, bank in enumerate(("neutral", "application")):
        for task_index in range(2):
            for arm_index, arm in enumerate(arms):
                metrics: dict[str, dict[str, Any]] = {}
                for metric_index, (metric, (unit, favorable)) in enumerate(
                    _INTEGRATED_METRICS.items()
                ):
                    value: float | None = (
                        0.25
                        + 2.0 * bank_index
                        + 0.12 * task_index
                        + 0.03 * arm_index
                        + 0.01 * metric_index
                    )
                    status = "ok"
                    if (
                        bank == "application"
                        and task_index == 1
                        and arm == "fourbar"
                        and metric in ("flow_convergence_time", "flow_actuator_travel")
                    ):
                        value = None
                        status = "timeout"
                    metrics[metric] = {
                        "value": value,
                        "unit": unit,
                        "favorable_direction": favorable,
                        "status": status,
                        "source_trial_id": (
                            f"trial::{bank}::{task_index}::{arm}::{metric}"
                        ),
                    }
                output.append(
                    {
                        "schema_version": "v4.8.trade_space.arm_task.v1",
                        "bank_id": bank,
                        "task_id": f"{bank}_{task_index:03d}",
                        "case_id": "case_000",
                        "arm_id": arm,
                        "task_weight": 1.0 / 64.0,
                        "task_bank_digest": "3" * 64,
                        "config_digest": "4" * 64,
                        "policies": {
                            "planning": "dijkstra",
                            "tracking": "dls_0_05_uniform_scale",
                            "force": "unit_task_direction",
                            "flow": "u_euclidean",
                        },
                        "witness": {
                            "q": [-0.2 + 0.01 * task_index, 0.1],
                            "x": [1.7, -0.2 + 0.01 * task_index],
                            "direction": [0.0, 1.0],
                            "arm_id": arm,
                        },
                        "physical_status": {
                            "velocity": "regular",
                            "force": "regular",
                        },
                        "metrics": metrics,
                        "partial_tracking_metrics": None,
                        "partial_flow_metrics": (
                            {"path_length_u": 0.5}
                            if any(
                                row["status"] == "timeout" for row in metrics.values()
                            )
                            else None
                        ),
                        "tracking_reference": {
                            "scale_anchor": "identity_on_shared_q",
                            "mode": "common_physical",
                            "speed": 0.2,
                            "path_id": "axis_y",
                        },
                        "raw_shard": f"cases/case_000/{bank}/00.jsonl.gz",
                    }
                )
    return output


def _canonical_builder_records(bank: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    q = [-0.2, 0.1]
    x = [1.7, -0.2]
    direction = [0.0, 1.0]
    for arm_index, arm in enumerate(
        ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
    ):
        trial_prefix = f"trial::{bank}::{arm}"
        witness = {
            "u": [-0.1 + 0.02 * arm_index, 0.12],
            "q": q,
            "x": x,
            "j_g": [[1.0, 0.0], [0.0, 1.0]],
            "j_f": [[0.1, -0.2], [1.0, 0.8]],
            "j_xu": [[0.1, -0.2], [1.0, 0.8]],
        }
        physical_status = "near_singular" if arm == "fourbar" else "regular"
        records.extend(
            (
                {
                    "arm_id": arm,
                    "column_id": "planning",
                    "policy_id": "dijkstra",
                    "status": "success",
                    "trial_id": f"{trial_prefix}::planning",
                    "result": {"objective_cost": 0.3 + 0.1 * arm_index},
                },
                {
                    "arm_id": arm,
                    "column_id": "tracking",
                    "policy_id": "dls_0_05_uniform_scale",
                    "status": "ok",
                    "trial_id": f"{trial_prefix}::tracking",
                    "result": {
                        "tracking": {
                            "metrics": {
                                "peak_rate_utilization_requested": (
                                    0.4 + 0.1 * arm_index
                                ),
                                "rms_cartesian_error": 0.01 + 0.002 * arm_index,
                            },
                            "scale_anchor_mechanism": "identity_on_shared_q",
                            "scaling_mode": "common_physical",
                            "reference_speed": 0.2,
                            "path_id": "axis_y",
                        },
                        "terminal_velocity": {
                            "capability": {
                                **witness,
                                "directions": {"task": direction},
                                "rate_limits": [1.0, 1.0],
                                "status": physical_status,
                                "directional_ray_speed": {
                                    "task": 0.7 + 0.05 * arm_index
                                },
                                "direction_status": {"task": "finite"},
                            }
                        },
                    },
                },
                {
                    "arm_id": arm,
                    "column_id": "force",
                    "policy_id": "unit_task_direction",
                    "status": "finite",
                    "trial_id": f"{trial_prefix}::force",
                    "result": {
                        **witness,
                        "direction": direction,
                        "actuator_effort_limits": [1.0, 1.0],
                        "whole_set_status": physical_status,
                        "directional_capacity": {
                            "status": "finite",
                            "value": 1.2 + 0.1 * arm_index,
                        },
                    },
                },
                {
                    "arm_id": arm,
                    "column_id": "flow",
                    "policy_id": "u_euclidean",
                    "status": "success",
                    "trial_id": f"{trial_prefix}::flow",
                    "result": {
                        "final_t": 1.0 + 0.1 * arm_index,
                        "metrics": {"path_length_u": 0.2 + 0.05 * arm_index},
                    },
                },
            )
        )
    return records


@pytest.fixture(scope="module")
def ready_readout() -> dict[str, Any]:
    rows = _rows()
    return view.build_trade_space_closeout_readout(
        rows,
        representative_examples=_examples(rows),
        source_identity=_identity(),
        execution_status="ready_for_review",
    )


def test_readout_is_deterministic_separated_and_retains_typed_gap(
    ready_readout: dict[str, Any],
) -> None:
    rows = _rows()
    reverse = view.build_trade_space_closeout_readout(
        tuple(reversed(rows)),
        representative_examples=tuple(reversed(_examples(rows))),
        source_identity=_identity(),
        execution_status="ready_for_review",
    )
    assert strict_json(reverse, indent=None) == strict_json(ready_readout, indent=None)
    assert ready_readout["presentation_contract"] == {
        "scientific_values": "verbatim_explicit_validated_summary_rows",
        "unit_conversion": "none",
        "cohort_pooling": "none",
        "bank_pooling": "none",
        "policy_pooling": "none",
        "universal_score": None,
        "representative_selection": "upstream_frozen_rules_only",
    }
    assert ready_readout["inventory"]["stage_ids"] == [
        "V4.4",
        "V4.5",
        "V4.6",
        "V4.7",
    ]
    assert ready_readout["inventory"]["column_ids"] == [
        "flow",
        "force",
        "planning",
        "tracking",
    ]
    assert ready_readout["inventory"]["n_typed_gaps"] == 1
    gap = next(row for row in ready_readout["rows"] if row["estimate"] is None)
    assert gap["scope"]["cohort"] == "heldout"
    assert gap["uncertainty"]["kind"] == "heldout_no_primary_ci"
    assert gap["disposition"] == "inconclusive"


def test_static_html_escapes_content_and_displays_exact_provenance(
    ready_readout: dict[str, Any],
) -> None:
    rendered = view.render_trade_space_closeout_html(
        ready_readout,
        figures={
            "effect estimates": "figures/effects.svg",
            "coverage": "figures/coverage.svg",
        },
    )
    assert rendered == view.render_trade_space_closeout_html(
        ready_readout,
        figures={
            "coverage": "figures/coverage.svg",
            "effect estimates": "figures/effects.svg",
        },
    )
    assert "No universal leaderboard or combined score" in rendered
    assert "common_physical · deterministic_17_case" in rendered
    assert "stratified_pair_bootstrap_percentile_95" in rendered
    assert "intended 32 · attempted 32" in rendered
    assert "source::v47_production_tracking" in rendered
    assert "v4_8_v47_production_tracking" in rendered
    assert "unsafe &lt;script&gt;fixture text&lt;/script&gt;" in rendered
    assert "unsafe <script>" not in rendered
    assert "Extreme examples are not typical-effect estimates" in rendered
    assert "table-layout:fixed" in rendered
    assert "overflow-wrap:anywhere;word-break:break-word" in rendered
    assert "text-overflow" not in rendered


def test_matplotlib_figures_keep_units_groups_counts_and_gaps(
    ready_readout: dict[str, Any], tmp_path: Path
) -> None:
    effects_path = tmp_path / "effects.svg"
    coverage_path = tmp_path / "coverage.svg"
    effects = view.plot_trade_space_effect_estimates(ready_readout, effects_path)
    coverage = view.plot_trade_space_coverage(ready_readout, coverage_path)
    assert effects_path.is_file() and effects_path.stat().st_size > 1_000
    assert coverage_path.is_file() and coverage_path.stat().st_size > 1_000
    assert effects["no_universal_score"] is True
    assert any(group["unit"] == "actuator rad" for group in effects["groups"])
    assert any(group["n_typed_gaps"] == 1 for group in effects["groups"])
    assert all(
        len({group[key]}) == 1
        for group in effects["groups"]
        for key in ("bank", "cohort", "metric")
    )
    assert coverage["percentage_conversion"] is False
    effects_svg = effects_path.read_text(encoding="utf-8")
    coverage_svg = coverage_path.read_text(encoding="utf-8")
    assert "Actuator-travel contrast" in effects_svg
    assert "typed gap: inconclusive / coverage_limited" in effects_svg
    assert "not percent-converted" in coverage_svg
    assert "32/31/31 of 32" in coverage_svg


def test_invalid_provenance_denominators_interval_and_bounds_fail_closed() -> None:
    row = _rows()[0]

    absolute = copy.deepcopy(row)
    absolute["source_identity"]["relative_path"] = "/tmp/forged.json"
    with pytest.raises(view.TradeSpaceCloseoutError, match="repository-relative"):
        view.validate_trade_space_summary_rows((absolute,))

    denominator = copy.deepcopy(row)
    denominator["denominators"]["failed"] = 0
    with pytest.raises(view.TradeSpaceCloseoutError, match="successful plus failed"):
        view.validate_trade_space_summary_rows((denominator,))

    interval = copy.deepcopy(row)
    interval["uncertainty"] = {
        "kind": "percentile_95",
        "label": "forged interval",
        "lower": 0.5,
        "upper": -0.5,
    }
    with pytest.raises(view.TradeSpaceCloseoutError, match="reversed"):
        view.validate_trade_space_summary_rows((interval,))

    clipped = copy.deepcopy(row)
    clipped["display_bounds"] = {"lower": -0.01, "upper": 0.01}
    with pytest.raises(view.TradeSpaceCloseoutError, match="silently clip"):
        view.validate_trade_space_summary_rows((clipped,))

    population = copy.deepcopy(_rows()[-1])
    population["source_identity"]["claim_id"] = None
    population["source_identity"]["claim_sha256"] = None
    with pytest.raises(view.TradeSpaceCloseoutError, match="claim digest"):
        view.validate_trade_space_summary_rows((population,))

    duplicate = copy.deepcopy(row)
    duplicate["row_id"] = "duplicate_projection"
    with pytest.raises(view.TradeSpaceCloseoutError, match="scope is projected"):
        view.validate_trade_space_summary_rows((row, duplicate))


def test_incomplete_execution_renders_but_cannot_be_promoted() -> None:
    rows = _rows()
    incomplete = rows[0]
    incomplete["completion_status"] = "incomplete_execution"
    incomplete["claim_eligibility"] = "none"
    incomplete["source_identity"]["claim_id"] = "v4_8_incomplete_v44"
    incomplete["source_identity"]["claim_sha256"] = "9" * 64
    incomplete["estimate"] = None
    incomplete["display_bounds"] = None
    incomplete["disposition"] = "inconclusive"
    incomplete["denominators"].update(
        intended=32,
        attempted=31,
        eligible=30,
        defined=30,
        successful=30,
        failed=1,
        missing=1,
    )
    examples = _examples(rows)
    result = view.build_trade_space_closeout_readout(
        rows,
        representative_examples=examples,
        source_identity=_identity(),
        execution_status="incomplete_execution",
    )
    assert result["inventory"]["n_missing_required_attempts"] == 1
    html = view.render_trade_space_closeout_html(result)
    assert "This is an incomplete handoff" in html
    assert "does not promote it to completion" in html
    with pytest.raises(view.TradeSpaceCloseoutError, match="unfinished required"):
        view.build_trade_space_closeout_readout(
            rows,
            representative_examples=examples,
            source_identity=_identity(),
            execution_status="ready_for_review",
        )

    no_confirmation = _rows()
    no_confirmation[-1]["scope"]["cohort"] = "production"
    with pytest.raises(view.TradeSpaceCloseoutError, match="production/heldout"):
        view.build_trade_space_closeout_readout(
            no_confirmation,
            representative_examples=_examples(no_confirmation),
            source_identity=_identity(),
            execution_status="ready_for_review",
        )


def test_partial_overview_scopes_zero_missing_to_retained_deterministic_rows() -> None:
    rows = [row for row in _rows() if row["source_identity"]["stage_id"] != "V4.7"]
    readout = view.build_trade_space_closeout_readout(
        rows,
        representative_examples=[],
        source_identity=_identity(),
        execution_status="incomplete_execution",
    )
    assert readout["inventory"]["n_missing_required_attempts"] == 0
    rendered = view.render_trade_space_closeout_html(readout)
    assert (
        "0 missing required attempts among the displayed retained deterministic "
        "rows" in rendered
    )
    assert (
        "V4.7 population and confirmation evidence are absent from this partial "
        "review and are not included in that count" in rendered
    )


def test_ready_review_does_not_require_an_impossible_undefined_extreme() -> None:
    rows = _rows()
    unavailable = next(row for row in rows if row["row_id"] == "v45_flow")
    unavailable["estimate"] = None
    unavailable["display_bounds"] = None
    unavailable["disposition"] = "inconclusive"
    unavailable["denominators"].update(
        eligible=0,
        defined=0,
        successful=0,
        failed=32,
    )
    unavailable["coverage"].update(
        status="unavailable",
        label="all attempted conditional values are undefined",
    )
    examples = [
        example
        for example in _examples(rows)
        if not (
            example["role"] == "largest_absolute_paired_effect"
            and example["metric_id"] == "flow_convergence_time"
        )
    ]
    readout = view.build_trade_space_closeout_readout(
        rows,
        representative_examples=examples,
        source_identity=_identity(),
        execution_status="ready_for_review",
    )
    retained = next(row for row in readout["rows"] if row["row_id"] == "v45_flow")
    assert retained["estimate"] is None
    assert retained["coverage"]["status"] == "unavailable"
    assert retained["denominators"]["attempted"] == 32
    assert retained["denominators"]["defined"] == 0


def test_representative_examples_must_resolve_exact_source_and_scientific_ids() -> None:
    rows = _rows()
    examples = _examples(rows)
    forged_source = copy.deepcopy(examples)
    forged_source[0]["source_record_ids"] = ["source::another-record"]
    with pytest.raises(view.TradeSpaceCloseoutError, match="source IDs"):
        view.build_trade_space_closeout_readout(
            rows,
            representative_examples=forged_source,
            source_identity=_identity(),
            execution_status="ready_for_review",
        )

    forged_pair = copy.deepcopy(examples)
    forged_pair[0]["pair_ids"] = ["pair_not_in_source"]
    with pytest.raises(view.TradeSpaceCloseoutError, match="do not resolve"):
        view.build_trade_space_closeout_readout(
            rows,
            representative_examples=forged_pair,
            source_identity=_identity(),
            execution_status="ready_for_review",
        )

    unlabeled_extreme = copy.deepcopy(examples)
    extreme = next(
        row
        for row in unlabeled_extreme
        if row["role"] == "largest_absolute_paired_effect"
    )
    extreme["interpretation"] = "Typical mechanism fixture."
    with pytest.raises(view.TradeSpaceCloseoutError, match="labeled as extremes"):
        view.build_trade_space_closeout_readout(
            rows,
            representative_examples=unlabeled_extreme,
            source_identity=_identity(),
            execution_status="ready_for_review",
        )


def test_integrated_six_axis_figures_keep_full_banks_arms_and_typed_gaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _integrated_rows()
    saved_layouts: list[str] = []
    save_figure = view._save_figure

    def save_without_label_collision(fig: Any, path: Path) -> None:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        title = next(
            text for text in fig.texts if "no combined score" in text.get_text()
        )
        title_box = title.get_window_extent(renderer)
        x_label_boxes = []
        for ax in fig.axes:
            y_label_box = ax.yaxis.label.get_window_extent(renderer)
            x_label_box = ax.xaxis.label.get_window_extent(renderer)
            panel_title_box = ax.title.get_window_extent(renderer)
            denominator_box = next(
                text.get_window_extent(renderer)
                for text in ax.texts
                if "jointly defined" in text.get_text()
            )
            assert title_box.y0 - y_label_box.y1 >= 12.0
            assert title_box.y0 - panel_title_box.y1 >= 12.0
            assert x_label_box.y0 - denominator_box.y1 >= 4.0
            assert ax.get_ylabel().count("\n") == 2
            assert "\n" not in ax.get_xlabel()
            assert "_" not in ax.get_xlabel()
            assert "_" not in ax.get_ylabel()
            x_label_boxes.append(x_label_box)
        assert not x_label_boxes[0].overlaps(x_label_boxes[1])
        saved_layouts.append(path.name)
        save_figure(fig, path)

    monkeypatch.setattr(view, "_save_figure", save_without_label_collision)
    catalog = view.plot_integrated_trade_space_comparisons(rows, tmp_path)
    assert catalog["schema_version"] == view.INTEGRATED_COMPARISON_CATALOG_SCHEMA
    assert catalog["no_universal_score"] is True
    assert len(catalog["figures"]) == 6
    assert len(saved_layouts) == 6
    assert len(catalog["records"]) == len(rows) * 6
    assert len(catalog["denominators"]) == 2 * 3 * 6
    for figure in catalog["figures"]:
        path = tmp_path / figure["relative_path"]
        assert path.is_file() and path.stat().st_size > 1_000
        assert [panel["bank_id"] for panel in figure["panels"]] == [
            "neutral",
            "application",
        ]
        assert all(len(panel["denominators"]) == 3 for panel in figure["panels"])
    gaps = [record for record in catalog["records"] if not record["jointly_defined"]]
    assert gaps
    assert any(
        record["x"]["status"] == "timeout" or record["y"]["status"] == "timeout"
        for record in gaps
    )
    assert all(record["x"]["source_trial_id"] for record in catalog["records"])
    assert all(
        record["physical_status"] == {"velocity": "regular", "force": "regular"}
        for record in catalog["records"]
    )
    assert all(record["raw_shard"] for record in catalog["records"])
    assert all(len(record["source_row_sha256"]) == 64 for record in catalog["records"])
    assert catalog["metric_contract"]["directional_force_capacity"] == {
        "unit": "unit_actuator_effort_per_link_length",
        "favorable_direction": "higher",
    }
    neutral = catalog["figures"][0]["panels"][0]
    application = catalog["figures"][0]["panels"][1]
    assert neutral["x_bounds"][1] < application["x_bounds"][0]

    rendered = view.render_integrated_trade_space_comparisons_html(catalog)
    assert rendered == view.render_integrated_trade_space_html(catalog)
    assert "No universal leaderboard or combined score" in rendered
    assert "neutral and application banks use separate full-value axes" in rendered
    assert "Machine-readable comparison rows and statuses" in rendered
    assert "timeout" in rendered
    for comparison_id in view.TRADE_SPACE_AXES:
        assert comparison_id in rendered
    document = view.render_integrated_trade_space_comparisons_document(catalog)
    assert document.startswith('<!doctype html>\n<html lang="en">')
    assert document.index('<meta charset="utf-8">') < document.index("<body>")
    assert '<meta name="viewport"' in document
    assert rendered in document
    assert "table-layout:fixed" in document
    assert "overflow-wrap:anywhere;word-break:break-word" in document
    assert b"\xc2\xb7 catalog" in document.encode("utf-8")
    assert "text-overflow" not in document
    svg = (tmp_path / catalog["figures"][0]["relative_path"]).read_text(
        encoding="utf-8"
    )
    assert "identity_on_shared_q" in svg
    assert "jointly defined" in svg
    assert "Directional force capacity" in svg
    assert "unit actuator effort / link length" in svg
    assert "directional_force_capacity [unit_actuator" not in svg


def test_canonical_comparison_builder_rows_render_with_physical_provenance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def joined(
        _records: object,
        *,
        task_row: dict[str, Any],
        bank_digest: str,
        config_digest: str,
        case_or_pair_id: str,
    ) -> dict[str, Any]:
        assert bank_digest == "3" * 64
        assert config_digest == "4" * 64
        assert case_or_pair_id == "case_000"
        return {
            "bank_id": task_row["bank_id"],
            "task_id": task_row["task_id"],
            "task_weight": task_row["weight"],
        }

    monkeypatch.setattr(comparisons, "join_integrated_task", joined)
    rows: list[dict[str, Any]] = []
    for bank in ("neutral", "application"):
        built = comparisons.build_integrated_trade_space_rows(
            _canonical_builder_records(bank),
            task_row={
                "bank_id": bank,
                "task_id": f"{bank}_000",
                "weight": 1.0 / 64.0,
                "direction": [0.0, 1.0],
            },
            bank_digest="3" * 64,
            config_digest="4" * 64,
            case_id="case_000",
        )
        assert built[0]["physical_status"] == {
            "velocity": "near_singular",
            "force": "near_singular",
        }
        rows.extend(
            {
                **row,
                "raw_shard": f"cases/case_000/{bank}/00.jsonl.gz",
            }
            for row in built
        )

    catalog = view.plot_integrated_trade_space_comparisons(rows, tmp_path)
    fourbar = next(
        record for record in catalog["records"] if record["arm_id"] == "fourbar"
    )
    assert fourbar["physical_status"] == {
        "velocity": "near_singular",
        "force": "near_singular",
    }
    assert fourbar["raw_shard"].endswith("/00.jsonl.gz")

    lost_status = copy.deepcopy(rows)
    del lost_status[0]["physical_status"]
    with pytest.raises(view.TradeSpaceCloseoutError, match="row schema changed"):
        view.plot_integrated_trade_space_comparisons(
            lost_status, tmp_path / "lost_status"
        )


def test_integrated_trade_space_rejects_unit_arm_mode_and_catalog_mutations(
    tmp_path: Path,
) -> None:
    rows = _integrated_rows()

    wrong_unit = copy.deepcopy(rows)
    wrong_unit[0]["metrics"]["actuator_travel"]["unit"] = "percent"
    with pytest.raises(view.TradeSpaceCloseoutError, match="unit or direction"):
        view.plot_integrated_trade_space_comparisons(wrong_unit, tmp_path / "unit")

    missing_arm = copy.deepcopy(rows[:-1])
    with pytest.raises(view.TradeSpaceCloseoutError, match="three-arm"):
        view.plot_integrated_trade_space_comparisons(missing_arm, tmp_path / "arm")

    mixed_mode = copy.deepcopy(rows)
    mixed_mode[0]["tracking_reference"]["mode"] = "capability_normalized"
    with pytest.raises(view.TradeSpaceCloseoutError, match="common-physical"):
        view.plot_integrated_trade_space_comparisons(mixed_mode, tmp_path / "mode")

    changed_witness = copy.deepcopy(rows)
    changed_witness[1]["witness"]["q"][0] += 0.01
    with pytest.raises(view.TradeSpaceCloseoutError, match="physical witness q"):
        view.plot_integrated_trade_space_comparisons(
            changed_witness, tmp_path / "witness"
        )

    changed_status = copy.deepcopy(rows)
    changed_status[0]["physical_status"]["velocity"] = "fabricated"
    with pytest.raises(view.TradeSpaceCloseoutError, match="not canonical"):
        view.plot_integrated_trade_space_comparisons(
            changed_status, tmp_path / "physical_status"
        )

    changed_shard = copy.deepcopy(rows)
    changed_shard[0]["raw_shard"] = "../outside.jsonl.gz"
    with pytest.raises(view.TradeSpaceCloseoutError, match="repository-relative"):
        view.plot_integrated_trade_space_comparisons(
            changed_shard, tmp_path / "raw_shard"
        )

    catalog = view.plot_integrated_trade_space_comparisons(rows, tmp_path / "valid")
    catalog["records"][0]["x"]["status"] = "fabricated"
    with pytest.raises(view.TradeSpaceCloseoutError, match="digest changed"):
        view.render_integrated_trade_space_comparisons_html(catalog)


def test_integrated_physical_witness_keeps_valid_v46_roundtrip_differences() -> None:
    rows = _integrated_rows()
    retained = copy.deepcopy(rows)
    fourbar = next(
        row
        for row in retained
        if row["bank_id"] == "neutral"
        and row["task_id"] == "neutral_000"
        and row["arm_id"] == "fourbar"
    )
    # Authentic retained V4.6 maxima at the first failing task were 4.69e-11
    # in Q and 9.90e-11 in X: nonzero, but well inside the accepted 1e-9
    # physical-witness round-trip tolerance.
    fourbar["witness"]["q"][0] += 4.688655824911161e-11
    fourbar["witness"]["x"][1] += 9.895819765869077e-11
    validated = view._validated_integrated_rows(retained)
    observed = next(
        row
        for row in validated
        if row["bank_id"] == "neutral"
        and row["task_id"] == "neutral_000"
        and row["arm_id"] == "fourbar"
    )
    assert observed["witness"] == fourbar["witness"]

    cross_task = copy.deepcopy(rows)
    target = next(
        row
        for row in cross_task
        if row["bank_id"] == "neutral"
        and row["task_id"] == "neutral_000"
        and row["arm_id"] == "fourbar"
    )
    foreign = next(
        row
        for row in cross_task
        if row["bank_id"] == "neutral"
        and row["task_id"] == "neutral_001"
        and row["arm_id"] == "fourbar"
    )
    target["witness"]["q"] = copy.deepcopy(foreign["witness"]["q"])
    target["witness"]["x"] = copy.deepcopy(foreign["witness"]["x"])
    with pytest.raises(view.TradeSpaceCloseoutError, match="physical witness [qx]"):
        view._validated_integrated_rows(cross_task)

    swapped = copy.deepcopy(rows)
    swapped[0]["witness"]["q"].reverse()
    with pytest.raises(view.TradeSpaceCloseoutError, match="physical witness q"):
        view._validated_integrated_rows(swapped)

    wrong_direction = copy.deepcopy(rows)
    wrong_direction[0]["witness"]["direction"] = [1.0, 0.0]
    with pytest.raises(
        view.TradeSpaceCloseoutError, match="physical witness direction"
    ):
        view._validated_integrated_rows(wrong_direction)
