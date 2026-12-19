"""P05 scope, denominator and optimum-witness regressions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    bind_batch_attempts,
    calibration_batches,
)

PROTOCOL = (
    Path(__file__).resolve().parents[2] / "configs/planar_paths/planar_2r_v1.json"
)


def test_batches_share_primary_and_timed_anchors() -> None:
    config = json.loads(PROTOCOL.read_bytes())
    batches = calibration_batches(config, scope="calibration")
    assert len(batches) == 21
    assert sum(batch.primary for batch in batches) == 15
    assert sum(batch.timed for batch in batches) == 15
    assert sum(batch.primary and batch.timed for batch in batches) == 9
    production = calibration_batches(
        config, scope="deterministic", deterministic_setting=RefinementSetting(65, 32)
    )
    assert len(production) == 17
    assert all(batch.primary and not batch.timed for batch in production)


def test_certified_incumbent_counts_as_feasible_without_a_finite_optimum() -> None:
    config = json.loads(PROTOCOL.read_bytes())
    batch = next(
        batch
        for batch in calibration_batches(config, scope="calibration")
        if batch.primary and batch.timed
    )
    task = (batch.case_id, "application", "application_000")
    arm, domain = "fourbar", "full_paired"
    loss_key = AttemptKey(*task, arm, domain, "loss")
    timed_key = AttemptKey(*task, arm, domain, "timed_loss")
    digest = "9" * 64
    common = {"arm_id": arm, "domain": domain}
    row = {
        "case_id": batch.case_id,
        "bank_id": task[1],
        "task_id": task[2],
        "status": "completed",
        "resolution": {
            "grid_n": batch.grid_n,
            "edge_n_samples": batch.edge_samples,
            "timed_ticks": batch.ticks,
        },
        "route_results": [
            common | {"objective": "loss", "status": "unresolved_optimum", "value": 0.5}
        ],
        "timed_results": [
            common
            | {
                "policy": "with_waits",
                "status": "unresolved",
                "loss": 0.5,
                "ticks": batch.ticks,
            }
        ],
    }
    results = list(
        bind_batch_attempts(batch, [row], {loss_key: digest, timed_key: digest})
    )
    assert [item.key for item in results] == [loss_key, timed_key]
    assert all(item.feasible and item.value is None for item in results)
    assert all(item.status == "certified_incumbent" for item in results)
    with pytest.raises(ValueError, match="cannot supply"):
        Attempt(loss_key, results[0].setting, digest, "certified_incumbent", True, 0.5)
