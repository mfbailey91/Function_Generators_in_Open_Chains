"""Production-only descriptor freeze and no-refit heldout confirmation."""

from __future__ import annotations

import copy
import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4 import population_descriptor_confirmation as desc
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    DESCRIPTOR_SAMPLE_COUNT,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    population_allocation,
)

CLAIM = ("neutral", "planning_actuator_travel", "dijkstra")
_COEFFICIENTS = (0.7, -0.3, 0.2, -0.1, 0.4, -0.25)


def _digest(value: Any) -> str:
    return hashlib.sha256(strict_json(value, indent=None).encode()).hexdigest()


def _axis(index: int, axis: int) -> dict[str, Any]:
    q = [
        -0.5 + sample / (DESCRIPTOR_SAMPLE_COUNT - 1)
        for sample in range(DESCRIPTOR_SAMPLE_COUNT)
    ]
    centered = [value - 0.5 for value in q]
    base = 0.006 * ((index * (axis + 3)) % (17 + 2 * axis)) - 0.04 * axis
    slope = 0.04 + 0.002 * ((index * (5 + axis)) % (23 + axis))
    curve = 0.003 * ((index * (7 + axis)) % (13 + 2 * axis))
    logs = [base + slope * value + curve * value * value for value in centered]
    gains = [math.exp(value) for value in logs]
    mean_log = math.fsum(logs) / len(logs)
    variance = math.fsum((value - mean_log) ** 2 for value in logs) / len(logs)
    return {
        "axis": axis,
        "q_samples": q,
        "log_abs_gain": logs,
        "log_gain_variance": variance,
        "mean_abs_gain": math.fsum(gains) / len(gains),
        "min_abs_gain": min(gains),
        "max_abs_gain": max(gains),
        "input_span": 0.7 + 0.011 * ((index * (11 + axis)) % (29 + 2 * axis)),
        "output_span": 1.4 + 0.009 * ((index * (13 + axis)) % (31 + 2 * axis)),
    }


def _descriptors(index: int) -> dict[str, Any]:
    axes = [_axis(index, axis) for axis in range(2)]
    return {
        "axes": axes,
        "mean_log_gain_variance": 0.5
        * math.fsum(row["log_gain_variance"] for row in axes),
        "gain_asymmetry": abs(axes[0]["mean_abs_gain"] - axes[1]["mean_abs_gain"]),
        "min_abs_gain": min(row["min_abs_gain"] for row in axes),
        "max_abs_gain": max(row["max_abs_gain"] for row in axes),
    }


def _bank() -> tuple[dict[str, Any], dict[str, str]]:
    pairs = [
        {"pair_id": f"pair_{index:03d}", "descriptors": _descriptors(index)}
        for index in range(256)
    ]
    strata: list[dict[str, Any]] = []
    counts = (
        ("calibration", 2),
        ("pilot", 4),
        ("production", 32),
        ("heldout", 8),
        ("unused", 18),
    )
    for stratum in range(4):
        members = [
            f"pair_{index:03d}" for index in range(64 * stratum, 64 * (stratum + 1))
        ]
        allocation: dict[str, list[str]] = {}
        offset = 0
        for cohort, count in counts:
            allocation[cohort] = members[offset : offset + count]
            offset += count
        strata.append(
            {
                "stratum": stratum,
                "sorted_descriptor_members": members,
                "allocation": allocation,
            }
        )
    body = {
        "schema_version": "v4.7.paired_population_geometry_bank.v1",
        "source_revision": "a" * 40,
        "task_bank_digest": "b" * 64,
        "pairs": pairs,
        "strata": strata,
    }
    bank = {**body, "sha256": _digest(body)}
    source = {
        "campaign_id": "v4_7_paired_population",
        "source_git_revision": "a" * 40,
        "config_digest": "c" * 64,
        "population_bank_digest": bank["sha256"],
        "task_bank_digest": "b" * 64,
    }
    return bank, source


def _target(pair: Mapping[str, Any]) -> float:
    vector = desc.population_descriptor_vector(pair)
    features = vector["features"]
    return 3.0 + math.fsum(
        coefficient * float(features[feature])
        for coefficient, feature in zip(_COEFFICIENTS, desc.FEATURE_IDS, strict=True)
    )


def _report(
    bank: Mapping[str, Any],
    *,
    cohort: str,
    actual: Callable[[Mapping[str, Any]], float],
    undefined: Sequence[str] = (),
) -> dict[str, Any]:
    allocation = population_allocation(bank)
    ids = allocation.pairs_by_cohort[cohort]
    pairs = {pair["pair_id"]: pair for pair in bank["pairs"]}
    undefined_ids = set(undefined)
    rows = []
    for pair_id in ids:
        mean = None if pair_id in undefined_ids else actual(pairs[pair_id])
        rows.append(
            {
                "pair_id": pair_id,
                "stratum": allocation.stratum_of_pair[pair_id],
                "available_task_weight": 0.0 if mean is None else 1.0,
                "n_defined_tasks": 0 if mean is None else 64,
                "n_attempted_tasks": 64,
                "mean": mean,
            }
        )
    return {
        "schema_version": "v4.7.paired_population_estimand.v1",
        "cohort": cohort,
        "bank_id": CLAIM[0],
        "metric_id": CLAIM[1],
        "policy_id": CLAIM[2],
        "contrast": "fourbar_minus_span_matched_gearbox",
        "independent_unit": "two_axis_mechanism_pair",
        "conditioning": "defined_paired_task_rows",
        "n_pairs": len(rows),
        "n_defined_pairs": sum(row["mean"] is not None for row in rows),
        "strata": [],
        "pairs": rows,
        "estimate": None,
        "status": "fixture",
        "primary_ci": None,
        "bootstrap": None,
    }


@pytest.fixture(scope="module")
def frozen_fixture() -> dict[str, Any]:
    bank, source = _bank()
    production = _report(bank, cohort="production", actual=_target)
    freeze = desc.freeze_population_descriptor_models(
        (production,),
        population_bank=bank,
        source_identity=source,
        claim_identities=(CLAIM,),
    )
    return {"bank": bank, "source": source, "production": production, "freeze": freeze}


def test_descriptor_vector_uses_only_six_declared_two_axis_reductions() -> None:
    bank, _ = _bank()
    pair = bank["pairs"][37]
    vector = desc.population_descriptor_vector(pair)
    assert vector["schema_version"] == desc.DESCRIPTOR_SCHEMA
    assert tuple(vector["features"]) == desc.FEATURE_IDS
    axes = pair["descriptors"]["axes"]
    assert vector["features"]["mean_input_span"] == pytest.approx(
        0.5 * (axes[0]["input_span"] + axes[1]["input_span"])
    )
    assert vector["features"]["mean_output_span"] == pytest.approx(
        0.5 * (axes[0]["output_span"] + axes[1]["output_span"])
    )
    assert set(desc.FEATURE_DEFINITIONS) == set(desc.FEATURE_IDS)

    changed = copy.deepcopy(pair)
    changed["descriptors"]["axes"][0]["log_gain_variance"] += 0.01
    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="samples"):
        desc.population_descriptor_vector(changed)

    uneven = copy.deepcopy(pair)
    uneven["descriptors"]["axes"][0]["q_samples"][17] += 1e-4
    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="equal-Q"):
        desc.population_descriptor_vector(uneven)


def test_production_freeze_binds_claim_report_source_and_full_feature_model(
    frozen_fixture,
) -> None:
    freeze = frozen_fixture["freeze"]
    assert freeze["schema_version"] == desc.MODEL_FREEZE_SCHEMA
    assert freeze["heldout_access_status"] == "not_opened_during_model_freeze"
    assert len(freeze["production_pair_ids"]) == 128
    assert len(freeze["claims"]) == 1
    model = freeze["claims"][0]["model"]
    assert model["status"] == "frozen_available"
    assert model["algorithm"] == desc.MODEL_ALGORITHM
    assert tuple(model["feature_ids"]) == desc.FEATURE_IDS
    assert set(model["coefficients"]) == set(desc.FEATURE_IDS)
    assert model["n_training_pairs"] == 128
    assert model["training_rmse"] < 1e-10
    assert freeze["claims"][0]["production_report_sha256"] == _digest(
        frozen_fixture["production"]
    )
    assert freeze["sha256"] == _digest(
        {key: value for key, value in freeze.items() if key != "sha256"}
    )
    assert desc.verify_population_descriptor_model_freeze(
        freeze,
        production_reports=(frozen_fixture["production"],),
        population_bank=frozen_fixture["bank"],
        source_identity=frozen_fixture["source"],
        claim_identities=(CLAIM,),
    ) == {"n_claims": 1, "n_production_pairs": 128, "n_available_models": 1}
    strict_json(freeze)


def test_heldout_confirmation_applies_frozen_model_without_refit(
    frozen_fixture, monkeypatch
) -> None:
    heldout = _report(
        frozen_fixture["bank"],
        cohort="heldout",
        actual=lambda pair: _target(pair) + 0.25,
    )
    original = copy.deepcopy(frozen_fixture["freeze"])

    def forbidden_refit(*_args, **_kwargs):
        raise AssertionError("heldout confirmation attempted to refit")

    monkeypatch.setattr(desc.np.linalg, "lstsq", forbidden_refit)
    result = desc.evaluate_population_descriptor_confirmation(
        frozen_fixture["freeze"],
        (heldout,),
        population_bank=frozen_fixture["bank"],
        source_identity=frozen_fixture["source"],
    )
    assert frozen_fixture["freeze"] == original
    assert result["schema_version"] == desc.CONFIRMATION_SCHEMA
    assert result["cohort"] == "heldout"
    assert result["pooling_with_production_ci"] is False
    assert result["refit_performed"] is False
    claim = result["claims"][0]
    assert claim["status"] == "heldout_prediction_evaluated"
    assert claim["primary_ci"] is None
    assert claim["refit_performed"] is False
    assert len(claim["predictions"]) == 32
    assert all(row["error"] == pytest.approx(-0.25) for row in claim["predictions"])
    summary = claim["summary"]
    assert summary["n_actual_defined_pairs"] == 32
    assert summary["equal_stratum_mean_prediction_minus_actual"] == pytest.approx(-0.25)
    assert summary["equal_stratum_mean_absolute_error"] == pytest.approx(0.25)
    assert summary["equal_stratum_root_mean_squared_error"] == pytest.approx(0.25)
    assert summary["equal_stratum_direction_consistency"] == 1.0
    strict_json(result)


def test_undefined_heldout_actual_is_retained_in_denominators(frozen_fixture) -> None:
    allocation = population_allocation(frozen_fixture["bank"])
    missing = allocation.pairs_by_cohort["heldout"][0]
    heldout = _report(
        frozen_fixture["bank"],
        cohort="heldout",
        actual=lambda pair: _target(pair) + 0.1,
        undefined=(missing,),
    )
    result = desc.evaluate_population_descriptor_confirmation(
        frozen_fixture["freeze"],
        (heldout,),
        population_bank=frozen_fixture["bank"],
        source_identity=frozen_fixture["source"],
    )
    claim = result["claims"][0]
    row = next(item for item in claim["predictions"] if item["pair_id"] == missing)
    assert row["prediction"] is not None
    assert row["actual"] is None
    assert row["error"] is None
    assert row["direction_consistent"] is None
    assert claim["summary"]["n_attempted_pairs"] == 32
    assert claim["summary"]["n_actual_defined_pairs"] == 31


def test_stale_freeze_wrong_cohort_and_incomplete_claims_fail_closed(
    frozen_fixture,
) -> None:
    stale = copy.deepcopy(frozen_fixture["freeze"])
    stale["claims"][0]["model"]["intercept"] += 1.0
    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="digest"):
        desc.evaluate_population_descriptor_confirmation(
            stale,
            (_report(frozen_fixture["bank"], cohort="heldout", actual=_target),),
            population_bank=frozen_fixture["bank"],
            source_identity=frozen_fixture["source"],
        )

    rehashed = copy.deepcopy(frozen_fixture["freeze"])
    model = rehashed["claims"][0]["model"]
    model["intercept"] += 1.0
    model["model_sha256"] = _digest(
        {key: value for key, value in model.items() if key != "model_sha256"}
    )
    rehashed["sha256"] = _digest(
        {key: value for key, value in rehashed.items() if key != "sha256"}
    )
    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="sources"):
        desc.verify_population_descriptor_model_freeze(
            rehashed,
            production_reports=(frozen_fixture["production"],),
            population_bank=frozen_fixture["bank"],
            source_identity=frozen_fixture["source"],
            claim_identities=(CLAIM,),
        )

    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="cohort"):
        desc.freeze_population_descriptor_models(
            (_report(frozen_fixture["bank"], cohort="heldout", actual=_target),),
            population_bank=frozen_fixture["bank"],
            source_identity=frozen_fixture["source"],
            claim_identities=(CLAIM,),
        )
    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="claim list"):
        desc.freeze_population_descriptor_models(
            (frozen_fixture["production"],),
            population_bank=frozen_fixture["bank"],
            source_identity=frozen_fixture["source"],
            claim_identities=(CLAIM, CLAIM),
        )

    bad_weight = copy.deepcopy(frozen_fixture["production"])
    bad_weight["pairs"][0]["available_task_weight"] = 0.5
    with pytest.raises(
        desc.PopulationDescriptorConfirmationError, match="equal weights"
    ):
        desc.freeze_population_descriptor_models(
            (bad_weight,),
            population_bank=frozen_fixture["bank"],
            source_identity=frozen_fixture["source"],
            claim_identities=(CLAIM,),
        )
    with pytest.raises(desc.PopulationDescriptorConfirmationError, match="policy"):
        desc.freeze_population_descriptor_models(
            (frozen_fixture["production"],),
            population_bank=frozen_fixture["bank"],
            source_identity=frozen_fixture["source"],
            claim_identities=(("neutral", "planning_actuator_travel", "u_euclidean"),),
        )


def test_zero_variance_descriptor_model_is_unavailable_without_feature_dropping() -> (
    None
):
    bank, source = _bank()
    template = copy.deepcopy(bank["pairs"][0]["descriptors"])
    for pair in bank["pairs"]:
        pair["descriptors"] = copy.deepcopy(template)
    bank["sha256"] = _digest(
        {key: value for key, value in bank.items() if key != "sha256"}
    )
    source["population_bank_digest"] = bank["sha256"]
    report = _report(bank, cohort="production", actual=lambda _pair: 1.0)
    freeze = desc.freeze_population_descriptor_models(
        (report,),
        population_bank=bank,
        source_identity=source,
        claim_identities=(CLAIM,),
    )
    model = freeze["claims"][0]["model"]
    assert model["status"] == "unavailable_zero_descriptor_variance"
    assert model["coefficients"] is None
    assert set(model["failure_detail"]["zero_scale_feature_ids"]) == set(
        desc.FEATURE_IDS
    )

    heldout = _report(bank, cohort="heldout", actual=lambda _pair: 1.0)
    result = desc.evaluate_population_descriptor_confirmation(
        freeze,
        (heldout,),
        population_bank=bank,
        source_identity=source,
    )
    claim = result["claims"][0]
    assert claim["status"] == "heldout_prediction_unavailable_frozen_model"
    assert all(row["prediction"] is None for row in claim["predictions"])
    assert claim["summary"]["equal_stratum_mean_absolute_error"] is None
