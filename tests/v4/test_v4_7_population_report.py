"""Verify separate cohorts and repeatable portable population figures."""

from __future__ import annotations

from inequality_mechanisms.visualization.v4.paired_population import (
    plot_population_descriptors,
    plot_population_effects,
    render_population_readout,
)


def test_pair_and_bank_scope_stays_visible_and_figures_are_repeatable():
    production = {
        "estimands": [
            {
                "bank_id": bank,
                "metric_id": "planning_actuator_travel",
                "policy_id": "dijkstra",
                "estimate": effect,
                "n_defined_pairs": 128,
                "n_pairs": 128,
                "primary_ci": None,
                "status": "coverage_limited",
                "pairs": [{"pair_id": "fixture", "mean": effect}],
            }
            for bank, effect in (("application", -0.125), ("neutral", 0.375))
        ],
        "policy_status": [
            {
                "bank_id": bank,
                "metric_id": "planning_actuator_travel",
                "policy_id": "dijkstra",
                "denominators": {"attempted_tasks": 8192},
            }
            for bank in ("application", "neutral")
        ],
    }
    heldout = {
        "estimands": [
            {**row, "estimate": 0.625, "n_defined_pairs": 32, "n_pairs": 32}
            for row in production["estimands"]
        ]
    }
    refinement = {
        "claim_sensitivity": [
            {**row, "status": "resolution_sensitive"} for row in production["estimands"]
        ]
    }
    page = render_population_readout(production, heldout, refinement)
    assert "8192" in page
    assert "128 / 128" in page
    assert "0.625 (32 / 32)" in page
    assert "coverage_limited" in page
    assert "resolution_sensitive" in page
    effects = plot_population_effects(production, heldout)
    assert effects == plot_population_effects(production, heldout)
    pairs = [{"pair_id": "fixture", "descriptors": {"mean_log_gain_variance": 0.125}}]
    descriptors = plot_population_descriptors(production, pairs)
    assert effects.startswith(b"\x89PNG\r\n\x1a\n")
    assert descriptors.startswith(b"\x89PNG\r\n\x1a\n")
