"""Bounded reporting fixtures. These synthetic rows carry no evidentiary credit."""

import csv
import io
import json
import subprocess
import sys
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path

import pytest

from inequality_mechanisms.experiments.planar_paths import acceptance
from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementPair,
    RefinementSetting,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.finite_analysis import (
    _read,
    report,
)
from inequality_mechanisms.experiments.planar_paths.finite_analysis_inputs import (
    INPUTS,
    POLICIES,
    Plan,
    references,
)
from inequality_mechanisms.experiments.planar_paths.finite_analysis_motion import (
    compare_motion,
    doubled_schedule,
    motion,
    outside_fraction,
)
from inequality_mechanisms.experiments.planar_paths.finite_roster import (
    ARMS,
    DESIGN_SHA256,
    DOMAINS,
    batch_plan,
    scoped_tasks,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    digest_operands,
    frozen_task_operands,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)

ROOT = Path(__file__).resolve().parents[2]
REVISION = "a" * 40


@pytest.fixture(scope="module")
def plan():
    return Plan(ROOT, load_p05a_protocol(ROOT))


@pytest.fixture(scope="module")
def archives(plan):
    return references(plan)


def _schedule(ticks, hold=0):
    duration = 9.293210426824375
    steps = []
    for i in range(hold):
        steps.append(
            dict(
                edge_index=None,
                depart_tick=i,
                arrival_tick=i + 1,
                source=0,
                target=0,
                loss=0.001,
                rate_upper=[0, 0],
                effort_upper=[1, 1],
            )
        )
    steps.append(
        dict(
            edge_index=2,
            depart_tick=hold,
            arrival_tick=ticks,
            source=0,
            target=1,
            loss=3.0 - hold * 0.001,
            rate_upper=[1, 1],
            effort_upper=[1, 1],
        )
    )
    return dict(
        ticks=ticks,
        duration=duration,
        tick_duration=duration / ticks,
        wait_ticks=hold,
        move_ticks=ticks - hold,
        steps=steps,
        q_vertices=[[0.0, 0.0]] * (hold + 1) + [[1.0, 0.0]],
        policy="with_waits",
        loss=3.0,
        arm_id="fourbar",
        domain="full_paired",
        status="success",
    )


def _batches(plan, study, archives):
    # Deliberately use the dispatch definition rather than a CSV key inventory.
    timed = study == "B"
    inputs = frozen_input_digests(
        plan.protocol, include_timed=timed, contract_sha256=DESIGN_SHA256
    )
    for grid, edge, ticks, case in batch_plan(study):
        level = RefinementSetting(grid, edge, ticks)
        observations = []
        controls = []
        for bank, task in sorted(scoped_tasks(study, False)):
            labels = {"case_id": case, "bank_id": bank, "task_id": task}
            values = frozen_task_operands(
                plan.protocol,
                AttemptKey(case, bank, task, ARMS[0], DOMAINS[0], "travel"),
            )
            graph = (
                archives["v6"]["graph"]
                if timed
                else {
                    **labels,
                    **values,
                    "grid_n": grid,
                    "edge_samples": edge,
                    "sha256": digest_operands((labels, values, grid, edge)),
                }
            )
            attempts = []
            rows = []
            bundles = []
            field = {"direction": values["direction"]}
            shared = digest_operands(field)
            for arm, domain in product(ARMS, DOMAINS):
                endpoint = {
                    "sampled_endpoint_limited": task.endswith("002"),
                    "certified_exact_endpoint_limit_on_route": False,
                }
                for name in POLICIES if timed else ("travel", "load", "loss"):
                    key = AttemptKey(
                        case, bank, task, arm, domain, POLICIES[name] if timed else name
                    )
                    scalar = 3.0
                    if timed:
                        row = _schedule(ticks)
                        row["policy"] = name
                        row["q_vertices"] = [values["q_start"], values["q_goal"]]
                        row["reachability"] = {"reason": "certified_optimum"}
                    else:
                        if arm == ARMS[0] and name == "load" and task.endswith("003"):
                            scalar += 1 if grid == 33 else -1
                        row = dict(
                            objective=name,
                            value=scalar,
                            route_witness={
                                "q_vertices": [values["q_start"], values["q_goal"]]
                            },
                            endpoint_limit=endpoint,
                        )
                    rows.append(
                        dict(
                            row,
                            arm_id=arm,
                            domain=domain,
                            status="success",
                            evaluated_edge_samples=edge,
                        )
                    )
                    attempts.append(
                        asdict(
                            Attempt(
                                key,
                                level,
                                inputs[key],
                                "success",
                                True,
                                scalar,
                                endpoint_limited=endpoint["sampled_endpoint_limited"]
                                if name == "load"
                                else None,
                            )
                        )
                    )
                if not timed and (grid, edge) == (65, 32):
                    item = dict(
                        **labels,
                        arm_id=arm,
                        domain=domain,
                        grid_n=grid,
                        edge_samples=edge,
                        direction=values["direction"],
                        graph_sha256=graph["sha256"],
                        map_sha256=shared,
                        routes={k: {} for k in ("travel", "load", "loss")},
                        endpoint_limit=endpoint,
                        direct_output_linear={"status": "unresolved_branch"},
                    )
                    bundles.append(dict(item, sha256=digest_operands(item)))
            observations.append(
                dict(
                    **labels,
                    measured_graph=graph,
                    task=values,
                    attempts=attempts,
                    timed_results=rows if timed else [],
                    route_results=[] if timed else rows,
                )
            )
            if bundles:
                controls.append({"bundles": bundles, "maps": {shared: field}})
        yield dict(
            study=study,
            case_id=case,
            observations=observations,
            controls=controls,
            grid_n=grid,
            edge_samples=edge,
            timed_ticks=ticks,
        )


def _rows(files, key):
    return list(csv.DictReader(io.StringIO(files[key]), strict=True))


@pytest.mark.parametrize("study,n,links", [("B", 24, 36), ("R", 1296, 864)])
def test_reports_cover_the_declared_roster(plan, archives, tmp_path, study, n, links):
    files = report(
        ROOT, study, _batches(plan, study, archives), source_revision=REVISION
    )
    fresh = _rows(files, "fresh.csv")
    assert len(fresh) == n
    assert len(_rows(files, "comparisons.csv")) == links
    assert len(json.loads(files["groups.json"])) == 12
    assert json.loads(files["decision.json"])["full_campaign_credit"] == 0
    path = tmp_path / "fresh.csv"
    path.write_text(files["fresh.csv"])
    args = [
        sys.executable,
        "-IB",
        str(ROOT / INPUTS / "check_scope.py"),
        "--repo",
        str(ROOT),
        "--stage",
        study,
        "--fresh",
        str(path),
    ]
    if study == "B":
        assert len(_rows(files, "references.csv")) == 24
        timed = json.loads(files["timed.json"])
        assert len(timed) == 48
        assert all(
            len(r["links"]) == 2 and len(r["historical_box"]) == 2 for r in timed
        )
        pairs = _rows(files, "wait_effects.csv")
        assert len(pairs) == 24
        assert len({(p["origin"], p["grid_n"], p["timed_ticks"]) for p in pairs}) == 4
        assert all(float(p["no_wait_minus_wait_loss"]) >= 0 for p in pairs)
        routes = json.loads(files["routes.json"])
        assert (
            len(routes) == 36
            and sum(r["doubled_schedule"] is not None for r in routes) == 24
        )
        assert all(r["motion"]["fraction_count"] == 513 for r in routes)
        decision = json.loads(files["decision.json"])
        assert decision["steps"] == {
            "coarse_clock": "pass",
            "clock_decision": "resolution_limited",
            "spatial": "resolution_limited",
        }
    else:
        assert all(row["timed_ticks"] == "" for row in fresh)
        assert len(_rows(files, "controls.csv")) == 144
        assert len(_rows(files, "domains.csv")) == 648
        assert len(json.loads(files["strata.json"])) == 108
        contrasts = _rows(files, "contrasts.csv")
        assert len(contrasts) == 432
        assert sum(r["sign_reversal"] == "true" for r in contrasts) == 12
        assert {r["favored"] for r in contrasts} == {"fourbar", "gearbox", "tie"}
        selections = json.loads(files["selections.json"])
        for bank, examples in selections.items():
            assert examples["fixed"] == examples["null"]
            assert examples["adverse"]["task_id"] == f"{bank}_003"
            assert examples["endpoint_limited"]["task_id"] == f"{bank}_002"
            assert examples["exploratory"]["case_id"] == "span_j1_145_j2_145"
        control = tmp_path / "controls.csv"
        control.write_text(files["controls.csv"])
        args.extend(["--controls", str(control)])
    subprocess.run(args, check=True, capture_output=True)
    path.write_text(files["fresh.csv"] + files["fresh.csv"].splitlines()[1] + "\n")
    assert subprocess.run(args, capture_output=True).returncode != 0


def test_reject_wrong_horizon_graph_task_and_missing_batches(plan, archives):
    batches = list(_batches(plan, "B", archives))
    for wrong in [batches[:1], batches[::-1], [batches[0]] * 2, batches + batches]:
        with pytest.raises(ValueError):
            _read(plan, "B", wrong, REVISION, archives)
    obs = batches[0]["observations"][0]
    old = obs["measured_graph"]
    obs["measured_graph"] = dict(old, sha256="0" * 64)
    with pytest.raises(ValueError, match="graph"):
        _read(plan, "B", batches, REVISION, archives)
    obs["measured_graph"] = old
    obs["task"]["q_start"][0] += 1e-8
    with pytest.raises(ValueError, match="identity"):
        _read(plan, "B", batches, REVISION, archives)


def test_control_digest_and_crosswalk_attacks(plan, archives, monkeypatch):
    batches = list(_batches(plan, "R", archives))
    batches[-1]["controls"][-1]["bundles"][-1]["routes"]["load"]["value"] = 2
    with pytest.raises(ValueError, match="control digest"):
        _read(plan, "R", batches, REVISION, {})
    monkeypatch.setitem(plan.tables["timed_references.csv"][0], "loss", "0")
    with pytest.raises(ValueError, match="crosswalk"):
        references(plan)


def test_boundary_and_exact_wait_metrics():
    box = ([-1, -1], [1, 1])
    assert outside_fraction([-2, 0], [2, 0], *box) == 0.5
    assert outside_fraction([1, 0], [1, 1], *box) == 0
    assert outside_fraction([-2, -2], [-2, -2], *box) == 1
    assert outside_fraction([2, 0], [0, 2], *box) == 1
    route = _schedule(4, 1)
    route["q_vertices"] = [[2, 0], [2, 0], [0, 0]]
    summary = motion(route, *box)
    assert summary["time_outside_b"] == 2.5 * route["tick_duration"]
    assert summary["wait_fraction"] == 0.25
    assert summary["longest_move_fraction"] == 0.75
    route["q_vertices"] = [[0, 0], [0, 0], [1e-18, 0]]
    assert motion(route, *box)["moving_q_speed_min"] > 0
    movement = compare_motion(_schedule(4, 1), _schedule(8, 0))
    assert movement["same_q_vertices_without_waits"] is True
    assert movement["elapsed_time"]["max_q"] == 0.25
    assert movement["q_arc_length"]["max_q"] == 0
    assert doubled_schedule(_schedule(4, 1), _schedule(8))["wait_ticks"] == 2
    with pytest.raises(ValueError, match="incompatible doubled"):
        doubled_schedule(_schedule(4, 1), _schedule(16))


def _verdict(plan, count, passes):
    pair = RefinementPair("grid", RefinementSetting(33, 16), RefinementSetting(65, 16))
    keys = [
        AttemptKey("case", "bank", str(n), "fourbar", "full_paired", "load")
        for n in range(count)
    ]
    index = {}
    for i, key in enumerate(keys):
        index[key, pair.coarse] = Attempt(
            key, pair.coarse, "b" * 64, "success", True, 100.0
        )
        index[key, pair.fine] = Attempt(
            key, pair.fine, "b" * 64, "success", True, 102.0 if i < passes else 103.0
        )
    return acceptance._compare_group(
        keys, pair, index, acceptance._gate_tolerances(plan.protocol.config)
    )


def test_inherited_failures_and_boundary(plan):
    for n, good in ((3, 3), (72, 69)):
        assert _verdict(plan, n, good)["status"] == "pass"
        assert _verdict(plan, n, good - 1)["status"] == "resolution_limited"
    key = AttemptKey("case", "bank", "task", "fourbar", "historical_b", "load")
    a = Attempt(key, RefinementSetting(65, 32), "b" * 64, "success", True, 0.0)

    def verdict(first, second):
        return acceptance._compare(first, second, 0.02, 1e-8)[0]

    assert verdict(a, replace(a, value=1e-8)) == "zero_pass"
    assert verdict(a, replace(a, value=1.01e-8)) == "zero_fail"
    infeasible = replace(a, status="infeasible", feasible=False, value=None)
    assert verdict(infeasible, infeasible) == "both_infeasible"
    assert verdict(infeasible, a) == "feasibility_flip"
    ideal = replace(a, value_kind="ideal_unbounded", value=None)
    assert verdict(ideal, ideal) == "both_ideal_unbounded"
    assert verdict(ideal, a) == "status_flip"
    witness = replace(a, status="certified_incumbent", value=None)
    assert verdict(witness, witness) == "unavailable_objective"
    unknown = replace(a, status="unresolved", feasible=None, value=None)
    assert verdict(unknown, unknown) == "unresolved_feasibility"
    assert verdict(None, a) == "missing_comparison"
    pair = RefinementPair("grid", RefinementSetting(33, 32), RefinementSetting(65, 32))
    decision = acceptance._compare_group(
        [key],
        pair,
        {(key, s): replace(ideal, setting=s) for s in (pair.coarse, pair.fine)},
        acceptance._gate_tolerances(plan.protocol.config),
    )
    assert decision["blockers"] == ["no_common_finite_objective"]
