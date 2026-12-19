"""Read-only arithmetic witness for two inherited V4.6 trajectory shards."""

from __future__ import annotations

import gzip
import hashlib
import itertools
import json
import math
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

_ROOT = Path("results/v4_review/v4_6_integrated_application_study")
_CASE = "span_j1_145_j2_145"
_ARMS = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
_GRAPH_N, _EDGE_SAMPLES = 129, 32
_Q_ENDPOINT_LIMIT_RAD = 1e-9
_ARCHIVE_ATOL = 2e-9
_ARCHIVE_RTOL = 1e-9


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _checked(
    root: Path, relative: str, inventory: Mapping[str, Any]
) -> tuple[Path, str]:
    path = root / relative
    entry = inventory[relative]
    _require(
        path.is_file()
        and path.resolve() == path
        and path.stat().st_size == entry["byte_count"],
        f"V4.6 witness member changed: {relative}",
    )
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    _require(digest == entry["sha256"], f"V4.6 SHA-256 changed: {relative}")
    return path, digest


def _samples(
    stream: Iterator[str], count: int, kind: str, key: str, identity: str
) -> list[dict[str, Any]]:
    samples = []
    for index in range(count):
        row = json.loads(next(stream))
        payload = row["payload"]
        _require(
            row["stream_schema"] == "v4.6.integrated_trial_stream.v1"
            and row["record_kind"] == kind
            and row[key] == identity
            and payload["index"] == index
            and all(
                len(payload[coord]) == 2
                and all(math.isfinite(v) for v in payload[coord])
                for coord in ("u", "q", "x")
            ),
            f"V4.6 {kind} identity or coordinate changed",
        )
        samples.append(payload)
    return samples


def _close(a: float, b: float, label: str) -> float:
    error = abs(a - b)
    _require(
        math.isfinite(error) and error <= _ARCHIVE_ATOL + _ARCHIVE_RTOL * abs(b),
        f"V4.6 arithmetic mismatch: {label}",
    )
    return error


def _trace(
    rows: list[dict[str, Any]], trial: Mapping[str, Any], task: Mapping[str, Any]
) -> dict[str, float]:
    endpoint_error = max(
        math.dist(rows[0]["q"], task["q_start"]),
        math.dist(rows[-1]["q"], task["q_goal"]),
    )
    _require(endpoint_error <= _Q_ENDPOINT_LIMIT_RAD, "V4.6 Q endpoint residual")
    lengths = {
        coord: math.fsum(
            math.dist(a[coord], b[coord]) for a, b in itertools.pairwise(rows)
        )
        for coord in ("u", "q", "x")
    }
    return {
        "q_endpoint_residual_rad": endpoint_error,
        "x_endpoint_residual": max(
            _close(rows[0]["x"][axis], task["x_start"][axis], "start X")
            for axis in range(2)
        ),
        "x_goal_residual": max(
            _close(rows[-1]["x"][axis], task["x_goal"][axis], "goal X")
            for axis in range(2)
        ),
        "arc_length_abs_error": max(
            _close(trial["trajectory"][f"path_length_{key}"], value, f"arc {key}")
            for key, value in lengths.items()
        ),
        "actuator_objective_abs_error": _close(
            trial["objective_cost"], lengths["u"], "actuator objective"
        ),
    }


def audit_native_witness(
    repo: Path, manifest: Mapping[str, Any], tasks: Mapping[str, Any]
) -> dict[str, Any]:
    """Read both 145x145 block 00 archives and their joined rows without solving."""
    if "banks" in tasks:
        tasks = {
            row["task_id"]: row for bank in tasks["banks"] for row in bank["tasks"]
        }
    _require(
        manifest["registered_root"] == _ROOT.as_posix()
        and manifest["scope"] == "study",
        "expected inherited V4.6 study",
    )
    root = Path(repo) / _ROOT
    inventory = {row["path"]: row for row in manifest["files"]}
    output: dict[str, Any] = {}
    for bank in ("neutral", "application"):
        selected_tasks = {f"{bank}_{index:03d}" for index in range(6)}
        raw_rel = f"cases/{_CASE}/{bank}/00.jsonl.gz"
        joined_rel = f"joined/{_CASE}/{bank}.jsonl.gz"
        raw, raw_digest = _checked(root, raw_rel, inventory)
        joined, joined_digest = _checked(root, joined_rel, inventory)
        with gzip.open(joined, "rt", encoding="utf-8") as stream:
            paired = {
                (row["task_id"], policy["policy_id"], arm): value
                for row in map(json.loads, stream)
                if row["task_id"] in selected_tasks
                for policy in row["policies"]
                for arm, value in policy["arms"].items()
            }
        errors: dict[str, float] = {}
        directs, forces = set(), set()
        plans: dict[tuple[str, str, str], tuple[list[int], float]] = {}
        plan_samples = 0
        graph_excess = {arm: [] for arm in _ARMS}
        first_task_force: dict[str, Any] = {}
        unit_feasible = 0

        def record_errors(prefix: str, measures: Mapping[str, float]) -> None:
            for key, value in measures.items():
                label = f"{prefix}_{key}"
                errors[label] = max(errors.get(label, 0.0), value)

        with gzip.open(raw, "rt", encoding="utf-8") as stream:
            for line in stream:
                # The shipped JSONL uses a space after ":" and keeps compact
                # flow detail separate. Its payload is outside this witness.
                if (
                    '"record_kind": "envelope"' not in line
                    and '"record_kind": "trial"' not in line
                ):
                    continue
                row = json.loads(line)
                payload = row["payload"]
                tid, arm = payload["task_id"], payload["arm_id"]
                task = tasks[tid]
                _require(
                    row["stream_schema"] == "v4.6.integrated_trial_stream.v1"
                    and payload["case_or_pair_id"] == _CASE
                    and tid in selected_tasks
                    and arm in _ARMS,
                    "V4.6 witness case, task, arm or stream schema changed",
                )
                if row["record_kind"] == "envelope":
                    direct = payload["direct_planning_reference"]
                    n = row["direct_samples"]
                    _require(
                        direct["status"] == "success"
                        and n == _EDGE_SAMPLES
                        and (tid, arm) not in directs,
                        "V4.6 direct reference inventory changed",
                    )
                    points = _samples(
                        stream,
                        n,
                        "direct_planning_sample",
                        "envelope_id",
                        row["envelope_id"],
                    )
                    record_errors("direct", _trace(points, direct, task))
                    directs.add((tid, arm))
                elif payload["column_id"] == "planning":
                    policy = payload["policy_id"]
                    trial = payload["result"]
                    ids = trial["path_node_ids"]
                    n = row["detail_counts"]["planning_sample"]
                    trial_id = row["trial_id"]
                    _require(
                        payload["status"] == trial["status"] == "success"
                        and trial["grid_n"] == _GRAPH_N
                        and trial["edge_n_samples"] == _EDGE_SAMPLES
                        and len(ids) >= 2
                        and n == 1 + (len(ids) - 1) * (_EDGE_SAMPLES - 1)
                        and ids[:2] in trial["shared_attachments"]
                        and ids[-2:] in trial["shared_attachments"]
                        and (tid, arm, policy) not in plans,
                        "V4.6 planning identity, resolution or attachments changed",
                    )
                    expected = paired[tid, policy, arm]
                    diagonal = math.dist(
                        task["required_q_domain"]["lower"],
                        task["required_q_domain"]["upper"],
                    )
                    _require(
                        expected["status"] == "success"
                        and expected["success"] is True
                        and expected["trial_id"] == trial_id == payload["trial_id"],
                        "V4.6 joined planning row changed",
                    )
                    points = _samples(
                        stream, n, "planning_sample", "trial_id", trial_id
                    )
                    record_errors(
                        "planning",
                        {
                            **_trace(points, trial, task),
                            "normalized_objective_abs_error": _close(
                                expected["value"],
                                trial["objective_cost"] / diagonal,
                                "joined planning objective",
                            ),
                        },
                    )
                    plan_samples += n
                    if policy == "dijkstra":
                        chord = math.dist(points[0]["u"], points[-1]["u"])
                        excess = trial["objective_cost"] - chord
                        _require(
                            excess >= -1e-12,
                            "Travel is shorter than its actuator chord",
                        )
                        graph_excess[arm].append(excess)
                    plans[tid, arm, policy] = (ids, trial["objective_cost"])
                elif payload["column_id"] == "force":
                    trial = payload["result"]
                    direction = task["direction"]
                    expected = paired[tid, "unit_task_direction", arm]
                    _require(
                        payload["status"]
                        == trial["directional_capacity"]["status"]
                        == "finite"
                        and trial["direction"] == direction
                        and trial["rank"] == 2
                        and trial["actuator_effort_limits"] == [1, 1]
                        and math.dist(trial["q"], task["q_goal"])
                        <= _Q_ENDPOINT_LIMIT_RAD
                        and expected["status"] == "finite"
                        and expected["trial_id"]
                        == row["trial_id"]
                        == payload["trial_id"]
                        and (tid, arm) not in forces,
                        "V4.6 terminal force identity or witness changed",
                    )
                    peak = max(
                        abs(
                            math.fsum(
                                trial["j_xu"][j][k] * direction[j] for j in range(2)
                            )
                        )
                        for k in range(2)
                    )
                    capacity = trial["directional_capacity"]["value"]
                    retained_utilization = trial["unit_force_peak_effort_utilization"]
                    feasible = peak <= 1
                    _require(
                        expected["success"] is feasible
                        and feasible == (retained_utilization <= 1),
                        "V4.6 joined unit feasibility must use the unit-effort request",
                    )
                    # The archived writer and its independent V4.6 verifier
                    # prescribe the natural log of finite positive capacities.
                    # Check that stored encoding directly on trial-ID matches.
                    record_errors(
                        "force",
                        {
                            "unit_force_peak_utilization_abs_error": _close(
                                retained_utilization, peak, "unit-force peak effort"
                            ),
                            "directional_capacity_abs_error": _close(
                                capacity, 1 / peak, "terminal directional capacity"
                            ),
                            "log_capacity_abs_error": _close(
                                expected["value"],
                                math.log(capacity),
                                "joined log capacity",
                            ),
                        },
                    )
                    unit_feasible += feasible
                    if tid == f"{bank}_000":
                        first_task_force[arm] = {
                            "trial_id": expected["trial_id"],
                            "raw_directional_capacity": capacity,
                            "raw_unit_force_peak_utilization": retained_utilization,
                            "joined_value": expected["value"],
                            "joined_success": expected["success"],
                        }
                    forces.add((tid, arm))
        pairs = {(tid, arm) for tid in selected_tasks for arm in _ARMS}
        _require(
            directs == forces == pairs
            and set(plans)
            == {
                (tid, arm, policy)
                for tid, arm in pairs
                for policy in ("dijkstra", "astar")
            },
            "V4.6 witness does not exhaust its fixed roster",
        )
        different_paths = 0
        for tid, arm in pairs:
            dijkstra, d_cost = plans[tid, arm, "dijkstra"]
            astar, a_cost = plans[tid, arm, "astar"]
            _require(a_cost == d_cost, "V4.6 represented graph costs differ")
            different_paths += dijkstra != astar
        output[bank] = {
            "raw_path": (_ROOT / raw_rel).as_posix(),
            "raw_sha256": raw_digest,
            "joined_path": (_ROOT / joined_rel).as_posix(),
            "joined_sha256": joined_digest,
            "n_arm_tasks": len(pairs),
            "n_direct_traces": len(directs),
            "n_planning_traces": len(plans),
            "n_planning_samples": plan_samples,
            "n_terminal_force_witnesses": len(forces),
            "n_unit_force_feasible": unit_feasible,
            "first_task_force_encoding_witnesses": first_task_force,
            "n_same_cost_different_node_route": different_paths,
            "dijkstra_excess_over_endpoint_actuator_chord": {
                arm: {"min": min(values), "max": max(values)}
                for arm, values in graph_excess.items()
            },
            "max_errors": errors,
        }
    return {
        "case_id": _CASE,
        "grid_n": _GRAPH_N,
        "edge_n_samples": _EDGE_SAMPLES,
        "limits": {
            "q_endpoint_residual_rad": _Q_ENDPOINT_LIMIT_RAD,
            "archive_arithmetic_atol": _ARCHIVE_ATOL,
            "archive_arithmetic_rtol": _ARCHIVE_RTOL,
        },
        "joined_force_rule": {
            "value": "natural_log_of_raw_finite_positive_directional_capacity",
            "success": "defined_capacity_and_unit_force_peak_effort_utilization_le_one",
        },
        "banks": output,
    }
