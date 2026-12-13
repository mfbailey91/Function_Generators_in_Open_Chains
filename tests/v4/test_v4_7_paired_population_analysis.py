"""Mechanism-level estimands, fixed denominators and bootstrap controls."""

from __future__ import annotations

from dataclasses import replace

import pytest

from inequality_mechanisms.analysis.v4.paired_population import (
    PairedPopulationInferenceError,
    PairTaskContrasts,
    analyze_paired_population,
    pair_contrast,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json

_WEIGHTS = {"neutral_000": 0.75, "neutral_001": 0.25}


def _pairs(n: int, values):
    return [
        PairTaskContrasts(f"s{stratum}/p{index:02d}", stratum, values(stratum, index))
        for stratum in range(4)
        for index in range(n)
    ]


def _analyze(pairs, *, metric="planning_actuator_travel", cohort="production"):
    return analyze_paired_population(
        pairs,
        weights=_WEIGHTS,
        bank_id="neutral",
        metric_id=metric,
        policy_id="dijkstra",
        cohort=cohort,
    )


def test_exact_mechanism_mean_and_renormalization():
    pair = PairTaskContrasts("pair", 0, {"neutral_000": -3.0, "neutral_001": None})
    result = pair_contrast(pair, _WEIGHTS, require_complete_values=False)
    assert result.mean == -3.0
    assert result.available_task_weight == 0.75
    assert result.n_attempted_tasks == 2
    assert result.n_defined_tasks == 1


def test_analytic_equal_stratum_mean_and_permutation_invariance():
    pairs = _pairs(32, lambda s, _i: {"neutral_000": 2.0 * s, "neutral_001": 2.0 * s})
    report = _analyze(pairs)
    assert report == _analyze(list(reversed(pairs)))
    assert report["estimate"] == 3.0
    assert report["primary_ci"] == [3.0, 3.0]
    assert report["n_defined_pairs"] == 128
    assert report["bootstrap"]["defined_replicates"] == 10_000
    assert report["precision_status"] == "precision_met"
    strict_json(report)


def test_coverage_denominators_keep_undefined_pairs_and_replicates():
    pairs = _pairs(
        32, lambda _s, i: {"neutral_000": 1.0 if i == 0 else None, "neutral_001": None}
    )
    report = _analyze(pairs)
    assert report["n_pairs"] == 128
    assert report["n_defined_pairs"] == 4
    assert report["estimate"] == 1.0
    assert report["status"] == "coverage_limited"
    assert report["primary_ci"] is None
    assert report["bootstrap"]["defined_replicates"] < 9900
    assert report["bootstrap"]["undefined_replicates"] > 0


def test_fixed_size_and_attempted_denominator_are_mandatory():
    pairs = _pairs(32, lambda _s, _i: {"neutral_000": 1.0, "neutral_001": 0.0})
    with pytest.raises(
        PairedPopulationInferenceError, match="allocation is incomplete"
    ):
        _analyze(pairs[:-1], metric="task_success")
    with pytest.raises(PairedPopulationInferenceError, match="duplicate"):
        _analyze([*pairs[:-1], pairs[0]], metric="task_success")
    pairs[0] = replace(pairs[0], contrasts={"neutral_000": 1.0, "neutral_001": None})
    with pytest.raises(PairedPopulationInferenceError, match="every attempted task"):
        _analyze(pairs, metric="task_success")
    pairs[0] = replace(pairs[0], contrasts={"neutral_000": 1.0})
    with pytest.raises(PairedPopulationInferenceError, match="frozen task"):
        _analyze(pairs)


def test_heldout_is_reported_separately_from_primary_interval():
    heldout = _pairs(8, lambda _s, _i: {"neutral_000": -1.0, "neutral_001": -1.0})
    report = _analyze(heldout, cohort="heldout")
    assert report["estimate"] == -1.0
    assert report["primary_ci"] is None
    assert report["bootstrap"] is None
    with pytest.raises(
        PairedPopulationInferenceError, match="allocation is incomplete"
    ):
        _analyze(heldout, cohort="production")
