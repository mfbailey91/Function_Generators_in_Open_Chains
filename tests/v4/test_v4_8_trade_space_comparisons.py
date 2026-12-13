"""Exercise preregistered example rules and guard the eligible population."""

from __future__ import annotations

import pytest

from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TradeSpaceComparisonError,
    select_population_examples,
)


def test_geometry_medians_precede_outcomes_and_extreme_ties_use_ids():
    materials = []
    pairs = []
    for stratum in range(4):
        ids = [f"p{stratum}_{pair:02}" for pair in range(64)]
        allocation = ids[::2]
        materials.append(
            {
                "stratum": stratum,
                "sorted_descriptor_members": ids,
                "allocation": {"production": list(reversed(allocation))},
            }
        )
        pairs.extend(
            {"pair_id": pair, "stratum": stratum, "mean": None} for pair in allocation
        )
    pairs[1]["mean"] = -1.0
    pairs[6]["mean"] = 1.0
    defined = {
        "cohort": "production",
        "bank_id": "neutral",
        "metric_id": "planning_actuator_travel",
        "policy_id": "dijkstra",
        "pairs": pairs,
    }
    geometry = {"strata": materials}
    selected = select_population_examples(geometry, [defined])
    assert [row["pair_id"] for row in selected["stratum_median"]] == [
        f"p{stratum}_30" for stratum in range(4)
    ]
    [example] = selected["largest_absolute_paired_effect"]
    assert example["n_defined_pairs"] == 2
    assert example["extreme_pair"]["pair_id"] == "p0_02"
    with pytest.raises(TradeSpaceComparisonError, match="mixed or incomplete"):
        select_population_examples(geometry, [{**defined, "pairs": pairs[1:]}])
