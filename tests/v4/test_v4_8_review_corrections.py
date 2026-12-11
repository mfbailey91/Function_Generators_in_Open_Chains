"""F5 deterministic review coverage and guarded derived-report corrections."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4.evidence_claim_contract import canonical_digest
from inequality_mechanisms.analysis.v4.trade_space_report import _effect_table
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.v4 import trade_space_review_corrections as fix
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.trade_space_sources import (
    apply_review_coverage_correction,
    build_review_correction_effect_readout,
    deterministic_effect_coverage,
)

REPO = Path(__file__).resolve().parents[2]
PREDECESSOR = REPO / "results/v4_review/v4_8_incomplete_review"


def _catalog() -> dict[str, Any]:
    return read_population_json(PREDECESSOR / "claim_sources.json")


def _resign_catalog(catalog: dict[str, Any]) -> None:
    catalog["source_catalog_digest"] = canonical_digest(catalog["sources"])
    catalog["sha256"] = canonical_digest(
        {key: value for key, value in catalog.items() if key != "sha256"}
    )


def test_effect_readout_preserves_selected_means_and_full_outcomes() -> None:
    readout = build_review_correction_effect_readout(_catalog())
    assert readout["execution_status"] == "incomplete_execution"
    assert (
        readout["population_confirmation_status"] == "absent_terminal_incomplete_v4_7"
    )
    assert readout["selected_effect_count"] == 8
    by_key = {(row["bank_id"], row["metric_id"]): row for row in readout["rows"]}
    assert {key: row["estimate"] for key, row in by_key.items()} == {
        ("neutral", "planning_actuator_travel"): -0.23063104483966435,
        ("application", "planning_actuator_travel"): -0.23155401533902234,
        ("neutral", "tracking_rms_error"): -0.00027422689612547783,
        ("application", "tracking_rms_error"): -0.00033448761814771515,
        ("neutral", "directional_force_log_ratio"): -0.2853345578868515,
        ("application", "directional_force_log_ratio"): -0.2983325442465681,
        ("neutral", "flow_convergence_time"): -0.4584999999999999,
        ("application", "flow_convergence_time"): -0.3431538461538462,
    }
    force = by_key["neutral", "directional_force_log_ratio"]
    assert force["coverage"]["defined"] == 1088
    assert force["coverage"]["paired_outcomes"] == {
        "both_success": 707,
        "fourbar_only_success": 0,
        "gearbox_only_success": 282,
        "neither_success": 99,
        "fourbar_total_success": 707,
        "gearbox_total_success": 989,
    }
    flow = by_key["application", "flow_convergence_time"]
    assert flow["coverage"]["defined"] == 13
    assert flow["coverage"]["eligible_compatibility"] == 13
    assert flow["coverage"]["paired_outcomes"] == {
        "both_success": 13,
        "fourbar_only_success": 29,
        "gearbox_only_success": 4,
        "neither_success": 1042,
        "fourbar_total_success": 42,
        "gearbox_total_success": 17,
    }
    assert "horizon 20" in flow["effect_semantics"]
    assert readout["sha256"] == canonical_digest(
        {key: value for key, value in readout.items() if key != "sha256"}
    )


def test_effect_coverage_handles_zero_attempts_and_missing_without_a_ratio() -> None:
    zero = {
        "n_attempted_pairs": 0,
        "n_defined_pairs": 0,
        "n_joint_success": 0,
        "n_fourbar_only_success": 0,
        "n_gearbox_only_success": 0,
        "n_joint_failure": 0,
    }
    assert deterministic_effect_coverage(zero, intended=5) == {
        "intended": 5,
        "attempted": 0,
        "missing": 5,
        "defined": 0,
        "eligible_compatibility": 0,
        "defined_fraction_of_attempted": None,
        "paired_outcomes": {
            "both_success": 0,
            "fourbar_only_success": 0,
            "gearbox_only_success": 0,
            "neither_success": 0,
            "fourbar_total_success": 0,
            "gearbox_total_success": 0,
        },
    }
    table = _effect_table(
        [
            {
                "scope": {
                    "bank": "fixture",
                    "cohort": "deterministic",
                    "policy": "fixture",
                    "unit": "normalized",
                },
                "uncertainty": {"kind": "none", "lower": None, "upper": None},
                "metric_label": "zero-attempt fixture",
                "estimate": None,
                "denominators": {
                    "intended": 5,
                    "attempted": 0,
                    "eligible": 0,
                    "defined": 0,
                    "successful": 0,
                    "failed": 0,
                    "missing": 5,
                },
                "coverage": {"label": "No paired trial was attempted"},
                "source_identity": {
                    "stage_id": "V4.6",
                    "registered_root": "results/fixture",
                    "relative_path": "summary.json",
                    "source_record_id": "record::fixture",
                },
                "disposition": "inconclusive",
            }
        ]
    )
    assert "0/0 defined; 5 missing; compatibility eligible 0" in table
    assert "No paired trial was attempted" in table


@pytest.mark.parametrize(
    "mutation",
    (
        lambda row: row["estimator"].__setitem__("estimate", 0.0),
        lambda row: row["estimator"]["denominators"].__setitem__(
            "n_joint_failure", 1063
        ),
    ),
)
def test_reviewed_mean_or_outcome_mutation_fails_closed(mutation) -> None:
    catalog = copy.deepcopy(_catalog())
    row = next(
        source
        for source in catalog["sources"]
        if source["scope"]["bank_id"] == "neutral"
        and source["scope"]["metric_id"] == "flow_convergence_time"
        and source["scope"]["policy_id"] == "u_euclidean"
    )
    mutation(row)
    _resign_catalog(catalog)
    with pytest.raises(ValueError, match="deterministic result|accounting"):
        build_review_correction_effect_readout(catalog)


def test_boolean_or_inconsistent_deterministic_count_fails_closed() -> None:
    denominators = {
        "n_attempted_pairs": 1,
        "n_defined_pairs": 1,
        "n_joint_success": 1,
        "n_fourbar_only_success": 0,
        "n_gearbox_only_success": 0,
        "n_joint_failure": 0,
    }
    with pytest.raises(ValueError, match="invalid"):
        deterministic_effect_coverage(
            {**denominators, "n_defined_pairs": True}, intended=1
        )
    with pytest.raises(ValueError, match="accounting"):
        deterministic_effect_coverage(
            {**denominators, "n_joint_failure": 1}, intended=1
        )


def test_derived_report_uses_attempts_and_full_outcomes_without_mutating_archive(
    tmp_path: Path,
) -> None:
    archived = read_population_json(PREDECESSOR / "readout.json")
    catalog = _catalog()
    corrected = apply_review_coverage_correction(archived, catalog)
    assert archived["rows"] != corrected["rows"]
    archived_flow = next(
        row
        for row in archived["rows"]
        if row["scope"]["bank"] == "neutral"
        and row["scope"]["metric"] == "flow_convergence_time"
        and row["scope"]["policy"] == "u_euclidean"
    )
    corrected_flow = next(
        row for row in corrected["rows"] if row["row_id"] == archived_flow["row_id"]
    )
    assert archived_flow["coverage"]["label"] == (
        "Paired observations with a defined quantity"
    )
    assert corrected_flow["denominators"] == archived_flow["denominators"]
    assert corrected_flow["coverage"]["label"] == (
        "Paired outcomes: both 1; four-bar only 19; "
        "span-matched gearbox only 4; neither 1064"
    )

    values = fix._predecessor_inputs(REPO)
    predecessor, effect_readout, payloads = fix._render_payloads(REPO, values)
    report = payloads["RESEARCH_REPORT.md"].decode()
    assert "1/1088 defined; 0 missing; compatibility eligible 1" in report
    assert "1/1 defined" not in report
    assert "demand infeasibility does not erase a finite capacity contrast" in report
    assert "fixed horizon 20 and is not a percentage speedup" in report

    identity = ProductionIdentity(
        source_revision="a" * 40,
        **asdict(fix._campaign_inputs(predecessor, effect_readout)),
    )
    packet = tmp_path / "packet"
    manifest = fix._write_package(
        packet,
        mission_id="fixture-review-fix",
        identity=identity,
        predecessor=predecessor,
        effect_readout=effect_readout,
        payloads=payloads,
    )
    assert manifest["scientific_status"] == "incomplete_execution"
    assert manifest["n_files"] == 6
    page = (packet / "index.html").read_text()
    assert '<meta charset="utf-8">' in page
    assert "defined / attempted" in page
    assert "Intended" in page
    assert "Outcome meaning" in page
    assert "full declared duration" in page.lower()
    assert "V4.7 population\nand confirmation evidence are absent" in page
    assert "-0.4584999999999999" in page
    assert "overflow-x:auto" in page


def test_cli_has_only_guarded_generate_and_verify_modes() -> None:
    script = REPO / "scripts/generate_v4_8_review_corrections.py"
    environment = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert "--generate" in result.stdout
    assert "--verify" in result.stdout
    assert "--output" not in result.stdout
    assert "--resume" not in result.stdout


def test_registered_generator_reaches_exact_guard_before_any_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, Any] = {}

    def reject_preflight(repo: Path, **kwargs: Any) -> None:
        observed.update(repo=repo, **kwargs)
        raise RuntimeError("fixture preflight stop")

    monkeypatch.setattr(fix, "preflight_fresh_generation", reject_preflight)
    with pytest.raises(RuntimeError, match="fixture preflight stop"):
        fix.generate_v4_8_review_corrections(REPO)
    assert observed["repo"] == REPO.resolve()
    assert observed["registered_root"] == fix.REGISTERED_REVIEW_CORRECTION_ROOT
    assert observed["mission_path"] == fix.REVIEW_FIX_MISSION_PATH
    assert "destination" not in observed
    inputs = observed["inputs"]
    assert inputs.campaign_id == fix.REVIEW_CORRECTION_CAMPAIGN_ID
    assert inputs.config_digest == canonical_digest(fix._CONTRACT)


def test_source_revision_validation_rejects_non_commit_identity() -> None:
    with pytest.raises(fix.ReviewCorrectionArtifactError, match="source revision"):
        fix._verify_source_revision(REPO, "not-a-commit")
