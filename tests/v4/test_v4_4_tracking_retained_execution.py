"""Retained-source selection and live U->Q->X tracking execution."""

from __future__ import annotations

from inequality_mechanisms.experiments.v4.velocity_tracking import (
    iter_tracking_run_specs,
    load_tracking_starts,
    run_tracking_scope,
    tracking_selection_record,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    load_velocity_tracking_experiment,
)


def test_smoke_selection_resolves_exact_retained_triplets_and_denominator() -> None:
    config = load_velocity_tracking_experiment()
    selected = config["smoke"]
    grids = tuple((int(row[0]), int(row[1])) for row in selected["grid_indices"])
    starts = load_tracking_starts(tuple(selected["case_ids"]), grids)
    assert len(starts) == 8
    assert all(
        set(start.arms) == set(config["common"]["mechanisms"]) for start in starts
    )
    assert all(
        start.start_identity["grid_index"] in selected["grid_indices"]
        for start in starts
    )
    record = tracking_selection_record(config, scope="smoke", starts=starts)
    assert record["expected_base_runs"] == 768
    assert len(record["selection_digest"]) == 64
    specs = list(iter_tracking_run_specs(config, scope="smoke", starts=starts))
    assert len(specs) == 768
    assert len({spec.run_id for _start, spec in specs}) == 768


def test_real_retained_run_uses_typed_terminal_boundary_without_clipping() -> None:
    result = next(run_tracking_scope(scope="smoke", limit=1))
    assert result.failure_code == "domain_boundary_exit"
    assert result.completed_steps == 51
    assert result.attempted_steps == 52
    assert result.terminal_event is not None
    assert result.terminal_event["attempted_u"] != result.terminal_event["accepted_u"]
    assert result.final_t == result.completed_steps * result.spec.dt
    assert len(result.steps) == result.attempted_steps
    assert result.steps[0].command_delta_norm == result.initial_command_jump
    assert result.steps[0].j_xu != result.steps[-1].j_xu
