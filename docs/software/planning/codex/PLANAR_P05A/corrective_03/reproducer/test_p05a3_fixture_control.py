"""Check the P05A.2 inventory's synthetic positive controls independently.

Only the two-vertex, single-edge test fixture is constructed. The setting
labels identify synthetic slots. No fine lattice or campaign is launched.
"""

import math

import numpy as np
import pytest
from p05a1_operands_fixture import SyntheticGraphs, synthetic_record
from test_p05a_calibration import inventory as inventory

from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossStatus,
    prepare_loss_constraints,
)


def one_edge_cost(protocol, graph, key, horizon, allow_wait):
    """Compute the best certified cost on the isolated 0 -> 1 fixture.

    Each feasible path consists of source waits, one move and goal waits.
    Sweep arrival time. The best goal prefix is either another goal hold
    or a move ending now following only source holds. Never combine holds
    into one cheap interval. Accumulate in chronological order.
    """
    a = graph.arrays
    assert a["directed_edges"].tolist() == [[0, 1]]
    assert a["endpoints"].tolist() == [0, 1]
    q = a["q"]
    arm = graph.arms[key.arm_id]
    assert q.shape == (2, 2) and a["node_valid"].all()
    assert a["b_nodes"].all() and a["b_edges"].all()
    direction = graph.identity["direction"]
    spec = protocol.config["p04_losses"]
    model = nominal_loss_model(protocol.config)
    dt = (
        spec["timed_sensitivity"]["duration_factor"]
        * math.dist(q[0], q[1])
        / (spec["q_feed"] * horizon)
    )
    samples = graph.identity["edge_samples"]

    def certified(ev):
        return np.where(ev.status == LossStatus.CERTIFIED_FEASIBLE, ev.total, np.inf)

    move = prepare_loss_constraints(
        arm, q[:1], q[1:], direction, model, edge_n_samples=samples
    )
    durations = np.arange(1, horizon + 1, dtype=np.float64) * dt
    costs = certified(
        move.evaluate(durations, indices=np.zeros(horizon, dtype=np.int64))
    )
    if not allow_wait:
        return float(costs[-1])
    hold = prepare_loss_constraints(arm, q, q, direction, model, edge_n_samples=samples)
    source, target = certified(hold.evaluate(dt))
    prefix = np.zeros(horizon)
    for t in range(1, horizon):
        prefix[t] = prefix[t - 1] + source
    goal = math.inf
    for t in range(1, horizon + 1):
        arrivals = prefix[:t] + costs[t - 1 :: -1]
        goal = min(goal + target, float(np.min(arrivals)))
    return float(goal)


@pytest.mark.parametrize("objective", ["timed_loss_no_wait", "timed_loss"])
def test_synthetic_positive_control_is_actually_optimal(inventory, objective):
    protocol, _, attempts = inventory
    item = next(
        a
        for a in attempts
        if a.key.case_id == "span_j1_095_j2_095"
        and a.key.bank_id == "neutral"
        and a.key.task_id == "neutral_001"
        and a.key.arm_id == "identity_on_shared_q"
        and a.key.domain_id == "historical_b"
        and a.key.objective == objective
        and (a.setting.grid_n, a.setting.edge_samples, a.setting.timed_ticks)
        == (65, 32, 256)
    )
    graphs = SyntheticGraphs(protocol)
    expected = one_edge_cost(
        protocol,
        graphs(item.key, item.setting),
        item.key,
        256,
        objective == "timed_loss",
    )
    assert math.isfinite(expected)
    scored, record = synthetic_record(protocol, item, graphs)
    row = record["witness"]
    assert scored.status == "success" and row["status"] == "success"
    assert scored.value == row["loss"] == row["optimistic_loss"]
    assert scored.value == pytest.approx(expected, abs=1e-12, rel=1e-12)
