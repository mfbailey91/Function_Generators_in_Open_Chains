"""Authenticate the retained V4.6 arms, travel curves and terminal witnesses."""

from __future__ import annotations

import gzip
import json
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
    TrialKey,
)
from inequality_mechanisms.experiments.v4.integrated_application_artifact import (
    MAX_INTEGRATED_JSONL_RECORD_BYTES,
    MAX_INTEGRATED_SHARD_BYTES,
    MAX_INTEGRATED_STREAM_RECORDS_PER_SHARD,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.integrated_transport import (
    RECORD_SCHEMA,
    IntegratedTaskShard,
    integrated_task_shards,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS

FloatArray = NDArray[np.float64]
Q_ENDPOINT_ATOL = 1e-9
ARCHIVE_ATOL = 2e-9
ARCHIVE_RTOL = 1e-9
GRID_N = 129
EDGE_SAMPLES = 32
NATIVE_POLICIES = ("dijkstra", "astar")
ROUTE_POLICIES = (*NATIVE_POLICIES, "output_linear")
FORCE_POLICY = "unit_task_direction"


class TravelArchiveError(ValueError):
    """A present archive cannot establish the frozen trace's integrity."""


@dataclass(frozen=True, slots=True)
class ArchivedRoute:
    policy: str
    status: str
    native_status: str | None
    trial_id: str | None
    u: FloatArray | None = None
    q: FloatArray | None = None
    x: FloatArray | None = None
    vertices_q: FloatArray | None = None
    node_ids: tuple[int, ...] = ()
    attachments: tuple[tuple[int, int], ...] = ()
    objective_cost: float | None = None
    lengths: Mapping[str, float] | None = None
    errors: Mapping[str, float] | None = None
    candidate_topology_digest: str | None = None
    admitted_topology_digest: str | None = None


@dataclass(frozen=True, slots=True)
class ArchivedArmTask:
    case_id: str
    bank_id: str
    task_id: str
    arm_id: str
    task: IntegratedMotionTask
    shard_id: str
    raw_sha256: str
    joined_sha256: str
    routes: Mapping[str, ArchivedRoute]
    force: Mapping[str, Any] | None
    force_trial_id: str | None
    joined: Mapping[str, Mapping[str, Any]]
    provenance_issues: tuple[str, ...]
    force_errors: Mapping[str, float] | None = None


def _require(condition: object, message: str) -> None:
    if not condition:
        raise TravelArchiveError(message)


def _close(
    actual: Any, expected: Any, label: str, *, atol: float = ARCHIVE_ATOL
) -> float:
    a = np.asarray(actual, dtype=np.float64)
    b = np.asarray(expected, dtype=np.float64)
    _require(
        a.shape == b.shape
        and np.all(np.isfinite(a))
        and np.all(np.isfinite(b))
        and np.allclose(a, b, atol=atol, rtol=ARCHIVE_RTOL),
        f"V4.6 {label} differs",
    )
    return float(np.max(np.abs(a - b), initial=0.0))


def _member(path: Path, entry: Mapping[str, Any]) -> bool:
    _require(path.resolve() == path, f"aliased V4.6 member {path}")
    if not path.exists():
        return False
    _require(
        path.is_file()
        and path.stat().st_size == entry["byte_count"]
        and sha256_file(path, max_bytes=MAX_INTEGRATED_SHARD_BYTES) == entry["sha256"],
        f"V4.6 member digest or size differs: {path}",
    )
    return True


def _lines(path: Path) -> Iterator[bytes]:
    with gzip.open(path, "rb") as stream:
        for index, line in enumerate(
            iter(lambda: stream.readline(MAX_INTEGRATED_JSONL_RECORD_BYTES + 1), b"")
        ):
            _require(
                index < MAX_INTEGRATED_STREAM_RECORDS_PER_SHARD
                and len(line) <= MAX_INTEGRATED_JSONL_RECORD_BYTES
                and line.endswith(b"\n"),
                f"V4.6 stream ceiling or framing differs: {path}",
            )
            yield line


def _has_kind(line: bytes, kind: bytes) -> bool:
    # Canonical archived JSONL has a single top-level record_kind field.
    return b'"record_kind": "' + kind + b'"' in line


def _samples(
    lines: Iterator[bytes], count: int, kind: str, key: str, identity: str
) -> FloatArray:
    _require(
        type(count) is int and 0 <= count <= 1_100_000, "invalid trace sample count"
    )
    values = np.empty((count, 3, 2), dtype=np.float64)
    for index in range(count):
        line = next(lines, None)
        _require(line is not None, "V4.6 trace ended mid-stream")
        row = json.loads(cast(bytes, line))
        payload = row.get("payload", {})
        _require(
            row["stream_schema"] == RECORD_SCHEMA
            and row["record_kind"] == kind
            and row[key] == identity
            and type(payload.get("index")) is int
            and payload["index"] == index,
            f"V4.6 reordered trace sample: {identity}/{index}",
        )
        point = np.asarray(
            [payload[name] for name in ("u", "q", "x")], dtype=np.float64
        )
        _require(
            point.shape == (3, 2) and np.all(np.isfinite(point)), "invalid U/Q/X sample"
        )
        values[index] = point
    return values


def _fk(q: FloatArray, links: tuple[float, float]) -> FloatArray:
    q1, q12 = q[:, 0], np.sum(q, axis=1)
    l1, l2 = links
    return np.column_stack(
        (l1 * np.cos(q1) + l2 * np.cos(q12), l1 * np.sin(q1) + l2 * np.sin(q12))
    )


def _route(
    samples: FloatArray,
    result: Mapping[str, Any],
    task: IntegratedMotionTask,
    links: tuple[float, float],
    policy: str,
    trial_id: str | None,
) -> ArchivedRoute:
    status = result["status"]
    expected_failure = (
        "unsolved" if trial_id is not None else "unavailable_local_motion"
    )
    _require(status in ("success", expected_failure), "unexpected native route status")
    if status != "success":
        _require(
            not len(samples)
            and result.get("trajectory") is None
            and result["objective_cost"] is None
            and not result.get("path_node_ids"),
            "an unavailable archived route contains a claimed optimum",
        )
        return ArchivedRoute(policy, status, status, trial_id)
    if not len(samples):
        return ArchivedRoute(policy, "missing_provenance", status, trial_id)
    u, q, x = (np.ascontiguousarray(samples[:, i]) for i in range(3))
    endpoints = max(math.dist(q[0], task.q_start), math.dist(q[-1], task.q_goal))
    _require(endpoints <= Q_ENDPOINT_ATOL, "V4.6 trace Q endpoint changed")
    _require(
        np.all(q >= np.asarray(task.domain.lower) - Q_ENDPOINT_ATOL)
        and np.all(q <= np.asarray(task.domain.upper) + Q_ENDPOINT_ATOL),
        "V4.6 trace left its frozen physical domain",
    )
    vertices = q[:: EDGE_SAMPLES - 1].copy()
    identifiers: tuple[int, ...] = ()
    attachments: tuple[tuple[int, int], ...] = ()
    vertex_error = 0.0
    if trial_id is not None:
        identifiers = tuple(result["path_node_ids"])
        attachments = tuple((a, b) for a, b in result["shared_attachments"])
        _require(
            result["grid_n"] == GRID_N
            and result["edge_n_samples"] == EDGE_SAMPLES
            and len(identifiers) == len(vertices) > 0
            and all(
                type(node) is int and 0 <= node < GRID_N**2 + 2 for node in identifiers
            )
            and 1 + (len(identifiers) - 1) * (EDGE_SAMPLES - 1) == len(q),
            "V4.6 trace resolution or path-node identity differs",
        )
        for a, b in pairwise(identifiers):
            if max(a, b) >= GRID_N**2:
                _require(
                    (a, b) in attachments, "query edge lacks an archived attachment"
                )
        ids = np.asarray(identifiers)
        base = ids < GRID_N**2
        indices = np.column_stack(np.divmod(ids[base], GRID_N))
        lower = np.asarray(task.domain.lower)
        step = (np.asarray(task.domain.upper) - lower) / (GRID_N - 1)
        vertex_error = _close(
            vertices[base], lower + step * indices, "base vertex Q", atol=1e-9
        )
        _require(np.all(base[1:-1]), "query node occurs inside archived route")
        _close(result["reached_q"], task.q_goal, "recorded goal Q")
        _require(
            0 <= result["q_goal_residual"] <= 1e-8, "invalid archived goal residual"
        )
    else:
        _require(len(q) == EDGE_SAMPLES, "unexpected direct trace sample count")
    fractions = np.linspace(0.0, 1.0, EDGE_SAMPLES)
    starts = np.arange(max(len(vertices) - 1, 0)) * (EDGE_SAMPLES - 1)
    indices = starts[:, None] + np.arange(EDGE_SAMPLES)
    interpolated = (
        vertices[:-1, None]
        + fractions[None, :, None] * np.diff(vertices, axis=0)[:, None]
    )
    interpolation = _close(
        q[indices], interpolated, "output-linear Q interpolation", atol=1e-9
    )
    lengths = {
        name: float(np.linalg.norm(np.diff(values, axis=0), axis=1).sum())
        for name, values in (("u", u), ("q", q), ("x", x))
    }
    objective = result["objective_cost"]
    _require(type(objective) in (int, float) and objective >= 0, "invalid V4.6 travel")
    errors = {
        "q_endpoints": endpoints,
        "x_endpoints": _close(x[[0, -1]], (task.x_start, task.x_goal), "X endpoints"),
        "x_forward": _close(x, _fk(q, links), "sampled FK", atol=1e-9),
        "q_interpolation": interpolation,
        "base_vertex_q": vertex_error,
        "arc_lengths": max(
            _close(
                length, result["trajectory"][f"path_length_{name}"], f"{name} length"
            )
            for name, length in lengths.items()
        ),
        "objective": _close(lengths["u"], objective, "integrated U objective"),
    }
    return ArchivedRoute(
        policy,
        status,
        status,
        trial_id,
        u,
        q,
        x,
        vertices,
        identifiers,
        attachments,
        float(objective),
        lengths,
        errors,
        result.get("base_candidate_topology_digest"),
        result.get("base_admitted_topology_digest"),
    )


def _policy_witness(
    route: ArchivedRoute, row: Mapping[str, Any], task: IntegratedMotionTask
) -> None:
    _require(
        row["trial_id"] == route.trial_id
        and row["status"] == route.native_status
        and row["success"] is (route.native_status == "success"),
        "V4.6 joined planning policy differs from its trial",
    )
    if route.status == "success":
        assert route.objective_cost is not None
        diagonal = math.dist(task.domain.lower, task.domain.upper)
        _close(
            row["value"], route.objective_cost / diagonal, "joined normalized travel"
        )
    elif route.status == "unsolved":
        _require(row["value"] is None, "V4.6 unsolved route has a joined objective")


def _force_check(
    result: Mapping[str, Any],
    trial_id: str,
    status: str,
    task: IntegratedMotionTask,
    case_id: str,
    arm_id: str,
    joined: Mapping[str, Any] | None,
) -> dict[str, float]:
    witness = result["witness_identity"]
    _require(
        witness["case_or_pair_id"] == case_id
        and witness["task_id"] == task.task_id
        and witness["arm_id"] == arm_id
        and len(witness["branch_id"]) == 64
        and result["actuator_effort_limits"] == [1, 1]
        and math.dist(result["q"], task.q_goal) <= Q_ENDPOINT_ATOL,
        "V4.6 terminal force provenance differs",
    )
    a = np.asarray(result["j_xu"], dtype=np.float64)
    effort = a.T @ np.asarray(task.direction)
    peak = float(np.max(np.abs(effort)))
    field = result["directional_capacity"]
    _require(
        field["status"] == status
        and (
            (peak > DIRECTION_EPS and status == "finite")
            or (peak <= DIRECTION_EPS and status == "unbounded")
        ),
        "V4.6 terminal force classification differs",
    )
    errors = {
        "composite": _close(
            a, np.asarray(result["j_f"]) @ np.asarray(result["j_g"]), "terminal JG"
        ),
        "terminal_x": _close(result["x"], task.x_goal, "terminal X"),
        "direction": _close(
            result["direction"], task.direction, "world force direction"
        ),
        "effort": _close(
            result["unit_force_actuator_effort"], effort, "unit force effort"
        ),
        "utilization": _close(
            result["unit_force_effort_utilization"], np.abs(effort), "force utilization"
        ),
        "peak": _close(
            result["unit_force_peak_effort_utilization"], peak, "force peak"
        ),
    }
    if status == "finite":
        errors["capacity"] = _close(field["value"], 1 / peak, "raw terminal capacity")
    if joined is not None:
        _require(
            joined["trial_id"] == trial_id
            and joined["status"] == status
            and joined["success"] is (peak <= 1),
            "V4.6 joined terminal policy differs from effort feasibility",
        )
        if status == "finite":
            errors["joined_capacity"] = _close(
                joined["value"], math.log(field["value"]), "joined log force"
            )
    return errors


def _joined_rows(
    path: Path,
    shard: IntegratedTaskShard,
    tasks: Mapping[str, Mapping[str, Any]],
    arms: tuple[str, ...],
    bank: str,
    config: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    rows: dict[str, dict[str, dict[str, Any]]] = {}
    for line in _lines(path):
        row = json.loads(line)
        task_id = row["task_id"]
        _require(
            row["schema_version"] == "v4.6.integrated_paired_task.v1"
            and row["case_or_pair_id"] == shard.case_id
            and row["bank_id"] == shard.bank_id
            and row["bank_digest"] == bank
            and row["config_digest"] == config
            and task_id in tasks
            and task_id not in rows
            and row["task_weight"] == tasks[task_id]["weight"],
            "V4.6 joined task identity differs",
        )
        policies = {p["policy_id"]: p["arms"] for p in row["policies"]}
        _require(
            tuple(policies) == tuple(policy for _, policy in REQUIRED_POLICY_CELLS)
            and all(set(policy) == set(arms) for policy in policies.values()),
            "V4.6 joined policies or arms differ",
        )
        rows[task_id] = policies
    _require(tuple(rows) == tuple(tasks), "V4.6 joined task inventory changed")
    return rows


def _selected(
    shards: tuple[IntegratedTaskShard, ...], ids: Sequence[str] | None
) -> tuple[IntegratedTaskShard, ...]:
    if ids is None:
        return shards
    wanted = set(ids)
    selected = tuple(shard for shard in shards if shard.shard_id in wanted)
    _require(
        len(selected) == len(wanted) == len(ids) and len(selected) > 0,
        "selector must name distinct canonical V4.6 shards",
    )
    return selected


def _check_header(
    row: Mapping[str, Any],
    shard: IntegratedTaskShard,
    task_id: str,
    arm_id: str,
    bank: str,
    config: str,
) -> None:
    payload = row["payload"]
    _require(
        row["stream_schema"] == RECORD_SCHEMA
        and row["envelope_id"] == f"{shard.case_id}/{task_id}/{arm_id}"
        and payload["case_or_pair_id"] == shard.case_id
        and payload["task_id"] == task_id
        and payload["arm_id"] == arm_id
        and payload["bank_digest"] == bank
        and payload["config_digest"] == config,
        "V4.6 stream row identity differs",
    )


def _read_arm(
    lines: Iterator[bytes],
    header: Mapping[str, Any],
    shard: IntegratedTaskShard,
    task: IntegratedMotionTask,
    arm_id: str,
    upstream: tuple[str, str],
    links: tuple[float, float],
    joined: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, ArchivedRoute], Mapping[str, Any], str, Mapping[str, float]]:
    bank, config = upstream
    _check_header(header, shard, task.task_id, arm_id, bank, config)
    envelope = header["payload"]
    _require(
        envelope["schema_version"] == "v4.6.integrated_envelope.v1"
        and envelope["bank_id"] == shard.bank_id,
        "V4.6 archived envelope policy differs",
    )
    rows = _samples(
        lines,
        header["direct_samples"],
        "direct_planning_sample",
        "envelope_id",
        header["envelope_id"],
    )
    routes = {
        "output_linear": _route(
            rows,
            envelope["direct_planning_reference"],
            task,
            links,
            "output_linear",
            None,
        )
    }
    force: Mapping[str, Any] | None = None
    force_id: str | None = None
    force_errors: Mapping[str, float] | None = None
    for line in lines:
        if _has_kind(line, b"envelope"):
            raise TravelArchiveError(
                "unexpected envelope before V4.6 policy roster ended"
            )
        if not _has_kind(line, b"trial"):
            if _has_kind(line, b"planning_sample") or _has_kind(
                line, b"direct_planning_sample"
            ):
                raise TravelArchiveError("unbound planning sample")
            continue
        row = json.loads(line)
        _check_header(row, shard, task.task_id, arm_id, bank, config)
        payload = row["payload"]
        column, policy = payload["column_id"], payload["policy_id"]
        key = TrialKey(
            bank, task.task_id, shard.case_id, arm_id, column, policy, config
        )
        trial_id = key.trial_id
        _require(
            payload["schema_version"] == "v4.6.integrated_trial.v1"
            and row["trial_id"] == payload["trial_id"] == trial_id
            and {"trial_id": trial_id, "policy_id": policy, "status": payload["status"]}
            in envelope["columns"][column],
            "V4.6 trial identity differs from its envelope",
        )
        if column == "planning":
            _require(
                policy in NATIVE_POLICIES
                and policy not in routes
                and payload["status"] == payload["result"]["status"],
                "unexpected or duplicate V4.6 route",
            )
            trace = _samples(
                lines,
                row["detail_counts"]["planning_sample"],
                "planning_sample",
                "trial_id",
                trial_id,
            )
            route = _route(trace, payload["result"], task, links, policy, trial_id)
            if joined:
                _policy_witness(route, joined[policy], task)
            routes[policy] = route
        elif column == "force":
            _require(force is None and policy == FORCE_POLICY, "unexpected V4.6 force")
            force = payload["result"]
            force_id = trial_id
            force_errors = _force_check(
                force,
                trial_id,
                payload["status"],
                task,
                shard.case_id,
                arm_id,
                joined.get(policy),
            )
            # The retained writer places planning, tracking, force, then flow.
            # The next envelope search skips all unrelated flow below.
            break
    _require(
        set(routes) == set(ROUTE_POLICIES)
        and force is not None
        and force_id is not None
        and force_errors is not None,
        "incomplete V4.6 route and force policy roster",
    )
    dijkstra, astar = (routes[policy] for policy in NATIVE_POLICIES)
    _require(
        dijkstra.native_status == astar.native_status, "native route statuses differ"
    )
    if dijkstra.objective_cost is not None and astar.objective_cost is not None:
        _close(dijkstra.objective_cost, astar.objective_cost, "native graph optimum")
    return (
        routes,
        cast(Mapping[str, Any], force),
        cast(str, force_id),
        cast(Mapping[str, float], force_errors),
    )


def _iter_traces(
    path: Path,
    shard: IntegratedTaskShard,
    tasks: Mapping[str, Mapping[str, Any]],
    arms: tuple[str, ...],
    upstream: tuple[str, str],
    links: tuple[float, float],
    joined: Mapping[str, Mapping[str, Mapping[str, Any]]],
    raw_sha: str,
    joined_sha: str,
    missing_joined: bool,
) -> Iterator[ArchivedArmTask]:
    lines = _lines(path)
    wanted = iter((task_id, arm_id) for task_id in shard.task_ids for arm_id in arms)
    for line in lines:
        if not _has_kind(line, b"envelope"):
            if _has_kind(line, b"planning_sample") or _has_kind(
                line, b"direct_planning_sample"
            ):
                raise TravelArchiveError("orphaned archived planning sample")
            continue
        identity = next(wanted, None)
        _require(identity is not None, "excess V4.6 archive envelope")
        task_id, arm_id = cast(tuple[str, str], identity)
        task = IntegratedMotionTask.from_bank_row(tasks[task_id])
        arm_joined = {
            policy: entries[arm_id]
            for policy, entries in joined.get(task_id, {}).items()
        }
        routes, force, force_id, errors = _read_arm(
            lines, json.loads(line), shard, task, arm_id, upstream, links, arm_joined
        )
        issues = [
            f"{p}:missing_provenance"
            for p, route in routes.items()
            if route.status == "missing_provenance"
        ]
        if missing_joined:
            issues.append("missing_joined_member")
        yield ArchivedArmTask(
            shard.case_id,
            shard.bank_id,
            task_id,
            arm_id,
            task,
            shard.shard_id,
            raw_sha,
            joined_sha,
            routes,
            force,
            force_id,
            arm_joined,
            tuple(issues),
            errors,
        )
    _require(next(wanted, None) is None, "incomplete V4.6 raw task roster")


def iter_archived_arm_tasks(
    repo: Path, protocol: PlanarProtocol, *, shard_ids: Sequence[str] | None = None
) -> Iterator[ArchivedArmTask]:
    """Stream the full retained V4.6 roster, or explicitly selected archival shards."""
    repo = repo.resolve(strict=True)
    config = protocol.config
    pinned = config["upstream"]["archived_travel"]
    relative = pinned["manifest"]
    manifest_path = repo / relative
    _require(
        manifest_path.resolve() == manifest_path
        and manifest_path.is_file()
        and sha256_file(manifest_path) == config["upstream"]["file_sha256"][relative],
        "frozen V4.6 manifest identity differs",
    )
    manifest = json.loads(manifest_path.read_bytes())
    bank_digest = protocol.task_bank["sha256"]
    evaluation_digest = config["upstream"]["evaluation_digest"]
    _require(
        manifest["registered_root"] == manifest_path.parent.relative_to(repo).as_posix()
        and manifest["scope"] == "study"
        and manifest["source_git_dirty"] is False
        and manifest["files_digest"] == pinned["files_digest"]
        and manifest["source_git_revision"] == pinned["source_revision"]
        and manifest["task_bank_digest"] == pinned["represented_task_inventory_digest"]
        and manifest["source_bank_digest"] == bank_digest
        and manifest["config_digest"] == evaluation_digest,
        "frozen V4.6 archive source, configuration or roster differs",
    )
    inventory = {row["path"]: row for row in manifest["files"]}
    _require(len(inventory) == manifest["n_files"], "duplicate V4.6 manifest path")
    arms = tuple(config["matrix"]["arm_ids"])
    tasks = {
        b["bank_id"]: {row["task_id"]: row for row in b["tasks"]}
        for b in protocol.task_bank["banks"]
    }
    links = cast(tuple[float, float], tuple(config["robot"]["links"]))
    all_shards = integrated_task_shards(protocol.task_bank, scope="study")
    _require(
        {shard.relative_path for shard in all_shards}
        == {path for path in inventory if path.startswith("cases/")}
        and manifest["n_envelopes"]
        == sum(len(shard.task_ids) * len(arms) for shard in all_shards),
        "incomplete V4.6 raw archive manifest inventory",
    )
    joined_cache: dict[str, dict[str, dict[str, Any]]] = {}
    cached_rel: str | None = None
    missing_joined = False
    for shard in _selected(all_shards, shard_ids):
        joined_rel = f"joined/{shard.case_id}/{shard.bank_id}.jsonl.gz"
        joined_entry, raw_entry = inventory[joined_rel], inventory[shard.relative_path]
        upstream = bank_digest, evaluation_digest
        task_bank = tasks[shard.bank_id]
        if joined_rel != cached_rel:
            joined_path = manifest_path.parent / joined_rel
            missing_joined = not _member(joined_path, joined_entry)
            joined_cache = (
                {}
                if missing_joined
                else _joined_rows(joined_path, shard, task_bank, arms, *upstream)
            )
            cached_rel = joined_rel
        raw_path = manifest_path.parent / shard.relative_path
        if _member(raw_path, raw_entry):
            yield from _iter_traces(
                raw_path,
                shard,
                task_bank,
                arms,
                upstream,
                links,
                joined_cache,
                raw_entry["sha256"],
                joined_entry["sha256"],
                missing_joined,
            )
        else:
            for task_id in shard.task_ids:
                task = IntegratedMotionTask.from_bank_row(task_bank[task_id])
                for arm_id in arms:
                    yield ArchivedArmTask(
                        shard.case_id,
                        shard.bank_id,
                        task_id,
                        arm_id,
                        task,
                        shard.shard_id,
                        raw_entry["sha256"],
                        joined_entry["sha256"],
                        {
                            p: ArchivedRoute(p, "missing_provenance", None, None)
                            for p in ROUTE_POLICIES
                        },
                        None,
                        None,
                        {
                            p: a[arm_id]
                            for p, a in joined_cache.get(task_id, {}).items()
                        },
                        ("missing_raw_member", "missing_joined_member")
                        if missing_joined
                        else ("missing_raw_member",),
                    )
