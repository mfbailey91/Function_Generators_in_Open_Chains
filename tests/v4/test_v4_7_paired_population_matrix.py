"""Exact population denominators, heldout refinement, and budget accounting."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy

import pytest

from inequality_mechanisms.experiments.v4.paired_population_bank import (
    allocate_population_pool,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationLevel,
    PopulationMatrixError,
    frozen_population_task_ids,
    iter_population_cells,
    population_allocation,
    project_population_budget,
)


def _fixtures():
    candidates = [
        {"pair_id": f"p{i:03}", "descriptors": {"mean_log_gain_variance": float(i)}}
        for i in range(256)
    ]
    allocation = {"pairs": candidates, "strata": allocate_population_pool(candidates)}
    tasks = {
        "banks": [
            {
                "bank_id": tag,
                "tasks": [{"task_id": f"{tag}_{i:03d}"} for i in range(64)],
            }
            for tag in ("neutral", "application")
        ]
    }
    return allocation, tasks


def test_exact_forecast_inventory_and_disjoint_confirmation_refinement():
    bank, tasks = _fixtures()
    allocation = population_allocation(bank)
    identities = frozen_population_task_ids(tasks)
    kwargs = {
        "campaign_id": "fixture",
        "task_ids": identities,
        "resolution_id": "primary",
        "level": PopulationLevel(33, 32, 0.01, 0.01),
    }
    production = Counter(
        cell.column_id
        for cell in iter_population_cells(allocation, cohort="production", **kwargs)
    )
    assert sum(production.values()) == 344_064
    assert (
        sum(1 for _ in iter_population_cells(allocation, cohort="heldout", **kwargs))
        == 86_016
    )
    fine = dict(
        kwargs, resolution_id="finer", level=PopulationLevel(65, 32, 0.005, 0.005)
    )
    refinements = list(
        iter_population_cells(allocation, cohort="heldout_refinement", **fine)
    )
    assert len(refinements) == 18_432
    assert len({cell.cell_id for cell in refinements}) == 18_432
    assert {cell.pair_id for cell in refinements} == set(
        allocation.heldout_refinement_pairs
    )
    assert {cell.seed for cell in refinements} == {480705}
    assert "force" not in {cell.column_id for cell in refinements}


def test_invalid_membership_and_task_order_fail_closed():
    bank, tasks = _fixtures()
    swapped = deepcopy(bank)
    swapped["strata"][0]["allocation"]["heldout"][0] = swapped["strata"][1][
        "allocation"
    ]["heldout"][0]
    with pytest.raises(PopulationMatrixError, match="partition"):
        population_allocation(swapped)
    tasks["banks"].reverse()
    with pytest.raises(PopulationMatrixError, match="reordered"):
        frozen_population_task_ids(tasks)


def test_measured_resource_envelope_accounts_for_every_column_and_worker():
    remaining = {"planning": 10, "tracking": 10, "force": 10, "flow": 100}
    values = dict.fromkeys(remaining, 1.0)
    args = {
        "completed_cpu_seconds": 86_300,
        "completed_artifact_bytes": 100,
        "remaining_cells_by_column": remaining,
        "cpu_seconds_per_cell": values,
        "artifact_bytes_per_cell": values,
        "peak_work_unit_rss_bytes": 30,
        "available_ram_bytes": 100,
    }
    single = project_population_budget(**args, max_workers=1)
    double = project_population_budget(**args, max_workers=2)
    assert single["n_cells_remaining"] == 130
    assert single["projected_total_cpu_seconds"] == 86_430
    assert single["limits_satisfied"] == {
        "cpu_seconds": False,
        "artifact_bytes": True,
        "peak_rss": True,
    }
    assert not double["limits_satisfied"]["peak_rss"]


def test_cpu_projection_uses_the_runtime_exclusive_ceiling():
    remaining = {"planning": 10, "tracking": 10, "force": 10, "flow": 100}
    values = dict.fromkeys(remaining, 1.0)
    common = {
        "completed_artifact_bytes": 100,
        "remaining_cells_by_column": remaining,
        "cpu_seconds_per_cell": values,
        "artifact_bytes_per_cell": values,
        "peak_work_unit_rss_bytes": 30,
        "available_ram_bytes": 100,
        "max_workers": 1,
    }
    below = project_population_budget(
        completed_cpu_seconds=86_269,
        **common,
    )
    equal = project_population_budget(
        completed_cpu_seconds=86_270,
        **common,
    )
    assert below["projected_total_cpu_seconds"] == 86_399
    assert below["limits_satisfied"]["cpu_seconds"] is True
    assert below["resource_projection_status"] == "within_envelope"
    assert equal["projected_total_cpu_seconds"] == 86_400
    assert equal["limits_satisfied"]["cpu_seconds"] is False
    assert equal["resource_projection_status"] == "exceeds_envelope"
