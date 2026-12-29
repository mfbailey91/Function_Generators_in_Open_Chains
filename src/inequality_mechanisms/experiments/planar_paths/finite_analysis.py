"""Pure, fail-closed reports over authenticated generation batches.

The caller verifies publication, writer agreement and both sets of sealed
measurements before supplying any batches. No simulation or writing occurs here.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from .acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
    Slot,
    frozen_input_digests,
)
from .finite_analysis_inputs import (
    CONTROL,
    KEY,
    POLICIES,
    SLOT,
    Plan,
    Record,
    fields,
    references,
    require,
    slot,
)
from .finite_analysis_motion import motion
from .finite_analysis_pairs import (
    Outcome,
    comparisons,
    decisions,
    primary_panels,
    wait_effects,
)
from .finite_roster import DESIGN_SHA256, batch_plan, scoped_tasks
from .p05a_operands import check_timing_pairs, digest_operands, frozen_task_operands
from .p05a_protocol import load_p05a_protocol


def verify_references(repo: Path) -> dict[str, str]:
    plan = Plan(repo, load_p05a_protocol(repo))
    return {pub["run_id"]: pub["graph"]["sha256"] for pub in references(plan).values()}


def _json(item: Any) -> str:
    return json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _csv(records: Sequence[Record]) -> str:
    require(bool(records), "cannot publish empty readback")
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
    writer.writeheader()
    for row in records:
        require(row.keys() == records[0].keys(), "inconsistent export schema")
        writer.writerow(
            {
                k: _json(v) if isinstance(v, (dict, list, tuple, bool)) else v
                for k, v in row.items()
            }
        )
    return stream.getvalue()


def _ordered(
    records: Iterable[Record],
    plan: Plan,
    table: str,
    study: str,
    names: tuple[str, ...],
) -> list[Record]:
    """Use the declared order only after authenticating all actual operand keys."""
    index = {}
    for row in records:
        key = fields(row, names)
        require(key not in index, "duplicate readback key")
        index[key] = row
    expected = [fields(row, names) for row in plan.rows(table, study)]
    require(
        set(index) == set(expected) and len(index) == len(expected),
        "missing or extra readback key",
    )
    return [index[k] for k in expected]


def _q_digest(witness: Record, timed: bool) -> str | None:
    if timed:
        if not witness["q_vertices"]:
            return None
        q = witness["q_vertices"]
        vertices = [q[0]] + [
            b
            for b, s in zip(q[1:], witness["steps"], strict=True)
            if s["edge_index"] is not None
        ]
    else:
        if witness["route_witness"] is None:
            return None
        vertices = witness["route_witness"]["q_vertices"]
    return digest_operands(vertices)


def _outcome(
    attempt: Attempt,
    row: Record,
    graph: Record,
    source_revision: str,
    source_digest: str,
    origin: str = "fresh",
) -> Outcome:
    key = attempt.key
    timed = key.timed
    value = row["loss" if timed else "value"]
    if attempt.status in ("success", "zero_motion"):
        require(
            row["status"] == attempt.status
            and value == attempt.value
            and (value is not None or attempt.value_kind == "ideal_unbounded"),
            "objective value differs from measured witness",
        )
    endpoint = row.get("endpoint_limit") or {}
    work = row if timed else (row.get("route_witness") or {})
    export = {
        **slot("B" if timed else "R", origin, key, attempt.setting),
        "status": attempt.status,
        "original_status": row["status"],
        "feasible": attempt.feasible,
        "value": attempt.value,
        "value_kind": attempt.value_kind
        or ("finite" if attempt.value is not None else "unavailable"),
        "reason": attempt.reason,
        "witness_value": value,
        "optimistic_loss": row.get("optimistic_loss"),
        "optimality_gap": value - row["optimistic_loss"]
        if value is not None and row.get("optimistic_loss") is not None
        else None,
        "demand": row.get("demand"),
        "safe_request_load": row.get("safe_request_load"),
        "sampled_endpoint_limited": endpoint.get("sampled_endpoint_limited"),
        "certified_exact_endpoint_limit_on_route": endpoint.get(
            "certified_exact_endpoint_limit_on_route"
        ),
        "duration": row.get("duration"),
        "actuator_travel": work.get("actuator_travel", row.get("travel")),
        **{
            k: work.get(k)
            for k in ("copper", "drag", "shaft_work", "external_work", "power_residual")
        },
        "wait_ticks": row.get("wait_ticks"),
        "wait_time": row.get("wait_time"),
        "move_ticks": row.get("move_ticks"),
        "move_time": row.get("move_time"),
        "reachability": row.get("reachability"),
        "input_sha256": attempt.input_sha256,
        "graph_sha256": graph["sha256"],
        "q_route_sha256": _q_digest(row, timed),
        "witness_sha256": digest_operands(row),
        "source_revision": source_revision,
        "source_sha256": source_digest,
    }
    return Outcome(attempt, export, row if timed else None)


def _controls(
    capture: Record, obs: Record, source_revision: str, source_digest: str
) -> Iterator[Record]:
    maps = capture["maps"]
    require(
        len(maps) == 1 and len(capture["bundles"]) == 6, "wrong control multiplicity"
    )
    (shared,) = maps
    require(digest_operands(maps[shared]) == shared, "changed direction map")
    loads = {
        (r["arm_id"], r["domain"]): r
        for r in obs["route_results"]
        if r["objective"] == "load"
    }
    for bundle in capture["bundles"]:
        endpoint = bundle["endpoint_limit"] or {}
        require(
            digest_operands({k: x for k, x in bundle.items() if k != "sha256"})
            == bundle["sha256"]
            and bundle["map_sha256"] == shared
            and bundle["graph_sha256"] == obs["measured_graph"]["sha256"]
            and all(bundle[k] == obs[k] for k in KEY[:3])
            and bundle["direction"] == obs["task"]["direction"]
            and bundle["endpoint_limit"]
            == loads[bundle["arm_id"], bundle["domain"]]["endpoint_limit"]
            and set(bundle["routes"]) == {"travel", "load", "loss"},
            "control digest or physical identity differs",
        )
        yield {
            **{k: bundle[k] for k in CONTROL},
            "sampled_endpoint_limited": endpoint.get("sampled_endpoint_limited"),
            "certified_exact_endpoint_limit_on_route": endpoint.get(
                "certified_exact_endpoint_limit_on_route"
            ),
            "direct_status": bundle["direct_output_linear"]["status"],
            **{k: bundle[k] for k in ("graph_sha256", "map_sha256")},
            "bundle_sha256": bundle["sha256"],
            "source_revision": source_revision,
            "source_sha256": source_digest,
        }


def _read(
    plan: Plan,
    study: str,
    batches: Iterable[Record],
    source_revision: str,
    archive: Mapping[str, Record],
) -> tuple[dict[Slot, Outcome], list[Record]]:
    outcomes: dict[Slot, Outcome] = {}
    controls: list[Record] = []
    timed = study == "B"
    inputs = frozen_input_digests(
        plan.protocol, include_timed=timed, contract_sha256=DESIGN_SHA256
    )
    for batch, spec in zip(batches, batch_plan(study), strict=True):
        grid, edge, ticks, case = spec
        setting = RefinementSetting(grid, edge, ticks)
        require(
            batch["study"] == study
            and (
                batch["grid_n"],
                batch["edge_samples"],
                batch["timed_ticks"],
                batch["case_id"],
            )
            == spec,
            "unexpected batch dispatch or order",
        )
        pending = set(scoped_tasks(study, False))
        capture = not timed and (grid, edge) == (65, 32)
        require(
            len(batch["controls"]) == (len(pending) if capture else 0),
            "missing or extra controls",
        )
        for n, obs in enumerate(batch["observations"]):
            task = obs["bank_id"], obs["task_id"]
            graph = obs["measured_graph"]
            require(
                obs["case_id"] == case
                and task in pending
                and (graph["case_id"], graph["bank_id"], graph["task_id"])
                == (case, *task)
                and graph["grid_n"] == grid
                and graph["edge_samples"] == edge,
                "duplicate or mismatched physical block",
            )
            pending.remove(task)
            raw = obs["timed_results" if timed else "route_results"]
            require(
                len(raw) == (12 if timed else 18)
                and obs["route_results" if timed else "timed_results"] == [],
                "missing or mixed objective family",
            )
            if timed:
                require(graph == archive["v6"]["graph"], "B graph changed from v6")
            source = digest_operands(obs)
            for record, row in zip(obs["attempts"], raw, strict=True):
                objective = POLICIES[row["policy"]] if timed else row["objective"]
                key = AttemptKey(case, *task, row["arm_id"], row["domain"], objective)
                attempt = Attempt(
                    **{
                        **record,
                        "key": AttemptKey(**record["key"]),
                        "setting": RefinementSetting(**record["setting"]),
                    }
                )
                require(
                    (key, setting) not in outcomes
                    and attempt.key == key
                    and attempt.setting == setting
                    and inputs.get(key) == attempt.input_sha256
                    and row["evaluated_edge_samples"] == edge
                    and all(
                        obs["task"][k] == graph[k] == v
                        for k, v in frozen_task_operands(plan.protocol, key).items()
                    ),
                    "invalid readback operand or attempt identity",
                )
                if timed:
                    require(
                        row["ticks"] == ticks
                        and row["duration"] == plan.design["B"]["duration"]
                        and row["tick_duration"] == row["duration"] / row["ticks"],
                        "B measured clock differs",
                    )
                outcomes[key, setting] = _outcome(
                    attempt, row, graph, source_revision, source
                )
            if capture:
                controls.extend(
                    _controls(batch["controls"][n], obs, source_revision, source)
                )
        require(not pending, "incomplete batch coverage")
    return outcomes, controls


def _archived(
    plan: Plan, archive: Mapping[str, Record], outcomes: dict[Slot, Outcome]
) -> list[Record]:
    exports = []
    for origin, bundle in archive.items():
        ref = plan.design["published"][origin]
        graph = bundle["graph"]
        for w in bundle["rows"]:
            key = AttemptKey(
                graph["case_id"],
                graph["bank_id"],
                graph["task_id"],
                w["arm_id"],
                w["domain"],
                POLICIES[w["policy"]],
            )
            level = RefinementSetting(
                graph["grid_n"], graph["edge_samples"], w["ticks"]
            )
            require((key, level) not in outcomes, "archived slot repeated")
            attempt = Attempt(
                key,
                level,
                digest_operands(
                    (bundle["task"], graph, key.objective, key.arm_id, key.domain_id)
                ),
                w["status"],
                True,
                w["loss"],
                reason=w["reachability"]["reason"],
            )
            item = _outcome(
                attempt,
                w,
                graph,
                ref["admission_revision"],
                ref["science_sha256"],
                origin,
            )
            item.export.update(
                run_id=ref["run_id"],
                manifest_sha256=ref["manifest_sha256"],
                solver_revision=ref["source_revision"],
                generation_proof_sha256=bundle["proofs"]["generation"][key],
                replay_proof_sha256=bundle["proofs"]["independent_replay"][key],
            )
            outcomes[key, level] = item
            exports.append(item.export)
    return _ordered(exports, plan, "timed_references.csv", "B", SLOT)


def _times(plan: Plan, outcomes: Mapping[Slot, Outcome]) -> list[Record]:
    domain = plan.protocol.historical_domain
    rows = []
    checks = []
    for (key, level), outcome in outcomes.items():
        witness = outcome.timed
        if witness is None:
            raise ValueError("missing timed observation")
        checks.append(
            (
                (
                    key.case_id,
                    key.bank_id,
                    key.task_id,
                    level,
                    outcome.export["graph_sha256"],
                    key.arm_id,
                    key.domain_id,
                ),
                witness,
            )
        )
        paired = plan.protocol.full_domains[key.case_id]
        rows.append(
            {
                **outcome.export,
                "links": plan.protocol.config["robot"]["links"],
                "historical_box": [domain.lower, domain.upper],
                "paired_box": [paired.lower, paired.upper],
                "metrics": motion(witness, domain.lower, domain.upper),
                "witness": witness,
            }
        )
    require(check_timing_pairs(checks), "missing paired timing outcome")
    return rows


def report(
    repo: Path, study: str, batches: Iterable[Record], *, source_revision: str
) -> dict[str, str]:
    """Return only data derived from the measured operands in verified batches."""
    require(
        study in ("B", "R")
        and re.fullmatch("[0-9a-f]{40}", source_revision) is not None,
        "unknown study or invalid source revision",
    )
    plan = Plan(repo, load_p05a_protocol(repo))
    archive = references(plan) if study == "B" else {}
    outcomes, controls = _read(plan, study, batches, source_revision, archive)
    fresh = _ordered(
        (o.export for o in outcomes.values()), plan, "fresh_keys.csv", study, SLOT
    )
    tables = {"fresh.csv": fresh}
    panels: dict[str, Any] = {}
    if study == "B":
        tables["references.csv"] = _archived(plan, archive, outcomes)
        panels["timed.json"] = _times(plan, outcomes)
        tables["wait_effects.csv"] = wait_effects(panels["timed.json"])
    else:
        tables["controls.csv"] = _ordered(
            controls, plan, "control_keys.csv", study, CONTROL
        )
        (
            tables["contrasts.csv"],
            panels["strata.json"],
            panels["selections.json"],
            tables["domains.csv"],
        ) = primary_panels(plan, outcomes)
    joins, groups, routes = comparisons(plan, study, outcomes)
    tables["comparisons.csv"] = joins
    if study == "B":
        panels["routes.json"] = routes
    panels["groups.json"] = groups
    panels["decision.json"] = dict(
        decisions(study, groups),
        source_revision=source_revision,
        fresh_sha256=digest_operands(fresh),
    )
    return {
        **{name: _csv(rows) for name, rows in tables.items()},
        **{name: _json(panel) + "\n" for name, panel in panels.items()},
    }
