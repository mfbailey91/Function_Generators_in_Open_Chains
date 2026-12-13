"""Check scientific payload parity across population evaluator cache states."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from itertools import chain
from typing import Any

import pytest

from inequality_mechanisms.adapters.operating_branch_robot import (
    OperatingBranchRobotModel,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.paired_population_bank import SOLVER_SEED
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
)


def test_population_cache_and_order_preserve_exact_science(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    geometry = load_population_geometry_bank()
    tasks = load_integrated_task_bank()
    allocation = population_allocation(geometry)
    first_pair, second_pair = allocation.pairs_by_cohort["calibration"][:2]
    # The diagnostics use exact bank tasks, one with a near-singular goal
    # and one with a start close to the common Q boundary.
    neutral, application = "neutral_003", "application_006"
    coarse = PopulationLevel(4, 4, 0.01, 0.1)
    finer = PopulationLevel(5, 5, 0.005, 0.05)
    blocks = []
    for pair, task, resolution, level, planning_only in (
        (first_pair, neutral, "coarse", coarse, False),
        (first_pair, application, "coarse", coarse, False),
        (first_pair, neutral, "finer", finer, True),
        (second_pair, neutral, "coarse", coarse, True),
    ):
        blocks.append(
            tuple(
                PopulationCell(
                    "population_cache_fixture",
                    "calibration",
                    pair,
                    allocation.stratum_of_pair[pair],
                    task,
                    arm,
                    column,
                    policy,
                    SOLVER_SEED,
                    resolution,
                    level,
                )
                for arm in FROZEN_MECHANISM_IDS
                for column, policy in REQUIRED_POLICY_CELLS
                if not planning_only or column == "planning"
            )
        )
    grouped = tuple(chain.from_iterable(blocks))
    # Visit every block through A* first, then revisit them for the rest.
    # The interrupted task locality is exercised only at the evaluator level.
    interleaved = tuple(block[1] for block in blocks) + tuple(
        chain.from_iterable(block[:1] + block[2:] for block in blocks)
    )
    assert len(grouped) == len({cell.cell_id for cell in grouped}) == 54

    def evaluate(cells: tuple[PopulationCell, ...], *, reuse_case: bool):
        stages: Counter[str] = Counter()

        @contextmanager
        def observe(stage: str, details: Mapping[str, Any]) -> Iterator[None]:
            stages[stage] += 1
            if stage == "planning_policy_access" and details["cached"]:
                stages["warm_policy"] += 1
            yield

        def new_evaluator() -> PopulationEvaluator:
            return PopulationEvaluator(
                geometry,
                tasks,
                config_digest="b" * 64,
                planning_enabled=True,
                observer=observe,
            )

        evaluator = new_evaluator() if reuse_case else None
        payloads = {}
        for cell in cells:
            if not reuse_case:
                evaluator = new_evaluator()
            assert evaluator is not None
            outcome, blobs = evaluator.evaluate(cell)
            evaluator.validate(cell, outcome, blobs)
            assert outcome["cell_id"] == cell.cell_id
            # The canonical outcome retains status, expansions, costs, and the
            # trajectory inventories. Compare the lossless chunks themselves too.
            payloads[cell.cell_id] = (strict_json(outcome).encode(), blobs)
        return payloads, stages

    cached, grouped_stages = evaluate(grouped, reuse_case=True)
    reordered, interleaved_stages = evaluate(interleaved, reuse_case=True)
    with monkeypatch.context() as disabled:
        disabled.setattr(
            OperatingBranchRobotModel, "with_cached_inverse", lambda self: self
        )
        uncached, cold_stages = evaluate(grouped, reuse_case=False)

    assert tuple(cached) == tuple(cell.cell_id for cell in grouped)
    assert tuple(reordered) == tuple(cell.cell_id for cell in interleaved)
    assert reordered == cached == uncached
    for stages, cold, attached in (
        (grouped_stages, 3, 4),
        (interleaved_stages, 6, 8),
        (cold_stages, 54, 24),
    ):
        assert stages["cold_planning_lattice"] == cold
        assert stages["common_q_lattice"] == cold
        assert stages["embed_certified_arm"] == cold * len(FROZEN_MECHANISM_IDS)
        assert stages["compile_paired_lattice_edges"] == cold
        assert stages["planning_query_attachments"] == attached
        assert stages["planning_search"] == attached * 6
        assert stages["warm_policy"] == 24 - attached
