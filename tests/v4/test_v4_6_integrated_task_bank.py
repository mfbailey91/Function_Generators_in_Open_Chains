"""Geometry-only authoring and replay for the V4.6 tasks."""

from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    IntegratedTaskBankError,
    build_integrated_task_bank,
    contains_closed_q_box,
    integrated_geometry_preflight,
    integrated_task_bank_digest,
    validate_integrated_task_bank,
)

_FIXTURE_REVISION = "a" * 40


@pytest.fixture(scope="module")
def task_bank():
    return build_integrated_task_bank(authoring_revision=_FIXTURE_REVISION)


def test_seeded_membership_geometry_and_ledger(task_bank):
    repeated = build_integrated_task_bank(authoring_revision=_FIXTURE_REVISION)
    assert task_bank == repeated
    assert task_bank["sha256"] == integrated_task_bank_digest(task_bank)

    geometry = task_bank["geometry"]
    assert len(geometry["case_ids"]) == 17
    domain = geometry["required_q_domain"]
    lower = np.array(domain["lower"])
    upper = np.array(domain["upper"])
    np.testing.assert_array_equal(lower, [-0.6619575835217318] * 2)
    np.testing.assert_array_equal(upper, [0.6619575835217318] * 2)
    for bank, seed in zip(task_bank["banks"], (46601, 46602), strict=True):
        bank_id = bank["bank_id"]
        assert [row["task_id"] for row in bank["tasks"]] == [
            f"{bank_id}_{index:03}" for index in range(64)
        ]
        assert sum(row["weight"] for row in bank["tasks"]) == 1.0
        assert len(bank["proposal_ledger"]) == bank["proposal_count"]
        rng = np.random.Generator(np.random.PCG64(seed))
        for index, proposal in enumerate(bank["proposal_ledger"]):
            draw = rng.random(4)
            goal = draw[2:] if bank_id == "neutral" else 0.6 + (0.9 - 0.6) * draw[2:]
            assert proposal["proposal_index"] == index
            np.testing.assert_array_equal(
                proposal["q_start"], lower + (upper - lower) * draw[:2]
            )
            np.testing.assert_array_equal(
                proposal["q_goal"], lower + (upper - lower) * goal
            )
        for task in bank["tasks"]:
            proposal = bank["proposal_ledger"][task["proposal_index"]]
            assert proposal["disposition"] == "accepted"
            assert proposal["task_id"] == task["task_id"]
            assert proposal["q_displacement_rad"] >= 0.05
            for suffix in ("start", "goal"):
                q1, q2 = task[f"q_{suffix}"]
                np.testing.assert_allclose(
                    task[f"x_{suffix}"],
                    [np.cos(q1) + np.cos(q1 + q2), np.sin(q1) + np.sin(q1 + q2)],
                    rtol=0,
                    atol=1e-14,
                )
    neutral, application = task_bank["banks"]
    assert [row["path_id"] for row in neutral["tasks"][:4]] == [
        "axis_x",
        "axis_y",
        "diagonal",
        "circle_ccw",
    ]
    for item in application["tasks"]:
        assert item["path_id"] == "axis_y"
        assert item["direction"] == [0.0, 1.0]


@pytest.mark.parametrize("field", ["x_goal", "direction", "proposal_index", "weight"])
def test_rehashed_task_mutations_fail_replay(task_bank, field):
    altered = deepcopy(task_bank)
    task = altered["banks"][0]["tasks"][0]
    task[field] = [0.2, 0.8] if field in ("x_goal", "direction") else 1
    altered["sha256"] = integrated_task_bank_digest(altered)
    with pytest.raises(IntegratedTaskBankError, match="seeded geometry replay"):
        validate_integrated_task_bank(altered)


def test_all_three_mounted_arms_contain_the_entire_domain():
    preflight = integrated_geometry_preflight()
    keys = {(row["case_id"], row["arm_id"]) for row in preflight}
    assert len(preflight) == len(keys) == 51
    assert {row["geometry_status"] for row in preflight} == {"eligible"}
    assert contains_closed_q_box([-1, -1], [1, 1], [-1, -1], [1, 1])
    assert not contains_closed_q_box([-1, -1], [1, 1], [-1, -1], [1, 1.000000000001])
    with pytest.raises(IntegratedTaskBankError, match="finite two-vectors"):
        contains_closed_q_box([-1, -1], [1, 1], [-1, -1], [1, np.nan])
