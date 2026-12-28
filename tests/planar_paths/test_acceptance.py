"""Adversarial controls for P05 roster, resolution and paired arithmetic."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
    build_refinement_plan,
    evaluate_refinement,
    expected_attempt_keys,
    summarize_pairs,
)

_PROTOCOL = Path(__file__).parents[2] / "configs/planar_paths/planar_2r_v1.json"
_DIGEST = "a" * 64


def _config() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(_PROTOCOL.read_bytes())
    return data


def _mini(n: int = 20, *, paired: bool = False) -> dict[str, Any]:
    config = _config()
    matrix = config["matrix"]
    matrix["bank_ids"] = ["neutral"]
    matrix["arm_ids"] = ["fourbar", "span_matched_gearbox"] if paired else ["fourbar"]
    matrix["domain_ids"] = ["full_paired"]
    matrix["policy_ids"] = ["load" if paired else "travel"]
    scopes = matrix["scopes"]
    scopes["calibration"] = scopes["deterministic"] = {
        "case_ids": ["span_j1_145_j2_145"],
        "task_ids_by_bank": {"neutral": [f"neutral_{index:03d}" for index in range(n)]},
        "primary_route_attempts": n * len(matrix["arm_ids"]),
    }
    return config


def _attempts(
    config: dict[str, Any], values: dict[tuple[str, RefinementSetting], float]
) -> tuple[list[Attempt], dict[AttemptKey, str]]:
    keys = expected_attempt_keys(config, include_timed=False)
    levels = {
        setting
        for pair in build_refinement_plan(config, include_timed=False)
        for setting in (pair.coarse, pair.fine)
    }
    return [
        Attempt(
            key,
            setting,
            _DIGEST,
            "success",
            True,
            values.get((key.task_id, setting), 100.0),
        )
        for key in keys
        for setting in levels
    ], dict.fromkeys(keys, _DIGEST)


def _rate(
    config: dict[str, Any], values: dict[tuple[str, RefinementSetting], float]
) -> tuple[dict[str, Any], dict[str, Any]]:
    attempts, bindings = _attempts(config, values)
    report = evaluate_refinement(attempts, bindings, config, include_timed=False)
    pair = next(
        row
        for row in report["comparisons"]
        if row["axis"] == "grid" and row["fine"]["grid_n"] == 129
    )
    return report, pair


def test_original_refinement_plan_and_unrun_denominators() -> None:
    config = _config()
    plan = build_refinement_plan(config)
    keys = expected_attempt_keys(config)
    assert len(plan) == 8
    assert (
        len(
            {p.coarse for p in plan if not p.timed}
            | {p.fine for p in plan if not p.timed}
        )
        == 5
    )
    for pair in plan:
        if pair.axis in {"grid", "timed_grid"}:
            assert pair.coarse.edge_samples == pair.fine.edge_samples == 32
            assert pair.coarse.timed_ticks == pair.fine.timed_ticks
        elif pair.axis == "edge_samples":
            assert pair.coarse.grid_n == pair.fine.grid_n == 65
            assert pair.coarse.timed_ticks is pair.fine.timed_ticks is None
        else:
            assert pair.coarse.grid_n == pair.fine.grid_n == 65
            assert pair.coarse.edge_samples == pair.fine.edge_samples == 32
    report = evaluate_refinement([], dict.fromkeys(keys, _DIGEST), config)
    assert report["status"] == "not_run"
    assert report["expected_primary_attempts"] == 2160
    assert report["expected_timed_attempts"] == 720
    assert report["inventory"]["missing_attempts"] == 2880
    assert (
        len(expected_attempt_keys(config, scope="deterministic", include_timed=False))
        == 39168
    )


def test_exact_95_percent_and_absolute_zero_rule() -> None:
    config = _mini()
    fine = RefinementSetting(129, 32)
    report, comparison = _rate(config, {("neutral_000", fine): 103.0})
    assert report["status"] == "pass"
    assert comparison["fraction_nonzero_within_tolerance"] == 0.95
    assert comparison["worst_nonzero"]["relative_change"] == 0.03
    report, comparison = _rate(
        config, {("neutral_000", fine): 103.0, ("neutral_001", fine): 97.0}
    )
    assert report["status"] == "resolution_limited"
    assert comparison["classification_counts"]["nonzero_tail"] == 2
    assert comparison["blockers"] == ["nonzero_pass_fraction_failed"]

    values = {
        ("neutral_000", setting): 0.0
        for pair in build_refinement_plan(config, include_timed=False)
        for setting in (pair.coarse, pair.fine)
    }
    values["neutral_000", fine] = 1e-8
    report, comparison = _rate(config, values)
    assert report["status"] == "pass"
    assert comparison["common_finite_nonzero"] == 19
    assert comparison["worst_zero"]["verdict"] == "zero_pass"
    values["neutral_000", fine] = 1.01e-8
    report, comparison = _rate(config, values)
    assert report["status"] == "resolution_limited"
    assert comparison["blockers"] == ["zero_absolute_tolerance_failed"]


def test_partial_and_corrupt_matrix_remain_distinct() -> None:
    config = _mini(n=2)
    rows, bindings = _attempts(config, {})
    report = evaluate_refinement(rows[1:], bindings, config, include_timed=False)
    assert report["status"] == "incomplete_execution"
    assert report["inventory"]["missing_attempts"] == 1
    wrong_input = replace(rows[1], input_sha256="b" * 64)
    wrong_setting = replace(rows[2], setting=RefinementSetting(65, 64, 128))
    report = evaluate_refinement(
        [rows[0], rows[0], wrong_input, wrong_setting, *rows[3:]],
        bindings,
        config,
        include_timed=False,
    )
    assert report["status"] == "invalid_evidence"
    inventory = report["inventory"]
    assert inventory["duplicate_slots"] == 1
    assert inventory["input_mismatch_slots"] == 1
    assert inventory["unexpected_slots"] == 1
    assert inventory["missing_attempts"] == 1
    with pytest.raises(ValueError, match="exact frozen roster"):
        evaluate_refinement([], {}, config, include_timed=False)


def test_feasibility_and_censoring_block_numerical_acceptance() -> None:
    config = _mini(n=2)
    rows, bindings = _attempts(config, {})
    fine = RefinementSetting(129, 32)
    changed = [
        replace(row, status="infeasible", feasible=False, value=None)
        if row.setting == fine and row.key.task_id == "neutral_000"
        else row
        for row in rows
    ]
    report = evaluate_refinement(changed, bindings, config, include_timed=False)
    assert report["status"] == "resolution_limited"
    assert any(
        "feasibility_classification_changed" in row["blockers"]
        for row in report["comparisons"]
    )
    censored = [
        replace(row, status="censored", feasible=None, value=None, reason="cpu cap")
        if row.key.task_id == "neutral_000"
        else row
        for row in rows
    ]
    report = evaluate_refinement(censored, bindings, config, include_timed=False)
    assert report["inventory"]["missing_attempts"] == 0
    assert report["status"] == "resolution_limited"
    assert any("unresolved_outcome" in row["blockers"] for row in report["comparisons"])
    with pytest.raises(ValueError, match="feasibility classification"):
        replace(rows[0], status="censored")


def test_four_paired_cells_and_frozen_selection() -> None:
    config = _mini(n=8, paired=True)
    setting = RefinementSetting(65, 32)
    keys = expected_attempt_keys(config, scope="deterministic", include_timed=False)
    values = [(5, 4), (3, None), (None, 3), (None, None), (2, 4), (3, 5), (4, 4)]
    attempts = []
    for key in keys:
        i = int(key.task_id[-3:])
        if i >= len(values):
            continue
        arm = 0 if key.arm_id == "fourbar" else 1
        value = values[i][arm]
        attempts.append(
            Attempt(
                key,
                setting,
                _DIGEST,
                "success" if value is not None else "infeasible",
                value is not None,
                value,
                endpoint_limited=True if i == 1 and arm == 0 else None,
            )
        )
    report = summarize_pairs(attempts, dict.fromkeys(keys, _DIGEST), setting, config)
    assert report["inventory"]["status"] == "incomplete_execution"
    summary = report["case_bank_summaries"][0]
    assert summary["expected_pairs"] == 8
    assert summary["both_feasible"] == summary["common_finite"] == 4
    assert [
        summary[s]
        for s in (
            "fourbar_only",
            "gearbox_only",
            "neither_feasible",
            "unclassified",
        )
    ] == [1, 1, 1, 1]
    selected = report["examples_by_bank"]["neutral"]
    assert selected["fixed"]["task_id"] == "neutral_000"
    assert selected["endpoint_limited"]["task_id"] == "neutral_001"
    assert selected["adverse"]["task_id"] == "neutral_004"
    assert selected["null"]["task_id"] == "neutral_006"
    assert selected["exploratory"]["task_id"] == "neutral_000"
