"""Pre-outcome sampler and disjoint stratified allocation controls."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    PairedPopulationBankError,
    _draw_axis,
    allocate_population_pool,
    population_geometry_settings,
    realize_population_pair,
)
from inequality_mechanisms.mechanisms.population import (
    CrankRockerPopulationSpec,
    sample_crank_rocker,
)


def test_allocation_is_fixed_disjoint_and_order_independent():
    candidates = [
        {
            "pair_id": f"p{index:03}",
            "descriptors": {"mean_log_gain_variance": float(index // 2)},
        }
        for index in range(256)
    ]
    strata = allocate_population_pool(candidates)
    assert strata == allocate_population_pool(list(reversed(candidates)))
    all_ids: list[str] = []
    counts: Counter[str] = Counter()
    for index, stratum in enumerate(strata):
        assert stratum["stratum"] == index
        assert stratum["weight"] == 0.25
        assert len(stratum["sorted_descriptor_members"]) == 64
        assert stratum["descriptor_min"] == index * 32
        assert stratum["descriptor_max"] == index * 32 + 31
        for cohort, ids in stratum["allocation"].items():
            counts[cohort] += len(ids)
            all_ids.extend(ids)
    assert len(all_ids) == len(set(all_ids)) == 256
    assert counts == {
        "calibration": 8,
        "pilot": 16,
        "production": 128,
        "heldout": 32,
        "unused": 72,
    }
    with pytest.raises(PairedPopulationBankError, match="duplicate"):
        allocate_population_pool(candidates[:-1] + candidates[:1])


def test_raw_axis_ledger_preserves_inherited_proposal_sequence():
    actual_rng = np.random.Generator(np.random.PCG64(480701))
    reference_rng = np.random.Generator(np.random.PCG64(480701))
    settings = population_geometry_settings()
    spec = CrankRockerPopulationSpec.from_dict(settings["proposal"])
    for axis in range(2):
        bar, ledger = _draw_axis(actual_rng, axis=axis)
        expected = sample_crank_rocker(reference_rng, spec)
        assert bar is not None
        assert bar.lengths == expected.lengths
        assert bar.branch == expected.branch == 1
        assert [row["draw_index"] for row in ledger] == list(range(len(ledger)))
        assert ledger[-1]["disposition"] == "accepted_axis"
        assert not any(row["disposition"] == "accepted_axis" for row in ledger[:-1])


def test_real_descriptor_uses_fixed_fractions_and_single_mount():
    rng = np.random.Generator(np.random.PCG64(480701))
    a, _ = _draw_axis(rng, axis=0)
    b, _ = _draw_axis(rng, axis=1)
    assert a is not None and b is not None
    domain = CommonQDomain((-0.04, -0.06), (0.04, 0.06))
    realized = realize_population_pair((a, b), domain)
    assert len(set(realized.axis_ids)) == 2
    assert realized.pair_id == realize_population_pair((a, b), domain).pair_id
    assert set(realized.arms) == {
        "fourbar",
        "span_matched_gearbox",
        "identity_on_shared_q",
    }
    branch = realized.arms["fourbar"].branch
    assert branch.selector["mounting_application_count"] == 1
    assert not any(realized.arms["fourbar"].robot.input_domain.periodic)
    descriptors = realized.descriptors
    assert descriptors["mean_log_gain_variance"] >= 0.0
    for axis, record in enumerate(descriptors["axes"]):
        assert len(record["log_abs_gain"]) == 65
        assert record["q_samples"][0] == domain.lower[axis]
        assert record["q_samples"][-1] == domain.upper[axis]
