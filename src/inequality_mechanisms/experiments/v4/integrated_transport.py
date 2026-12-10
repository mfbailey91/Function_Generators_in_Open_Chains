"""Bounded deterministic JSONL records for integrated case/task trials."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.experiments.v4.integrated_application import (
    ArmTaskEnvelope,
    IntegratedAttempt,
    TrialKey,
)
from inequality_mechanisms.experiments.v4.integrated_calibration import (
    calibration_case_ids,
)

SMOKE_ROOT = Path("results/v4_review/v4_6_integrated_application_smoke")
STUDY_ROOT = Path("results/v4_review/v4_6_integrated_application_study")
SMOKE_TASKS_PER_BANK = 2
STUDY_TASKS_PER_SHARD = 6
RECORD_SCHEMA = "v4.6.integrated_trial_stream.v1"


class IntegratedTransportError(ValueError):
    """An integrated shard fails its ordered row or task inventory."""


@dataclass(frozen=True, slots=True)
class IntegratedTaskShard:
    """One stable case-and-bank task block shared by all arms and columns."""

    case_id: str
    bank_id: str
    block: int
    task_ids: tuple[str, ...]

    @property
    def shard_id(self) -> str:
        return f"case::{self.case_id}::bank::{self.bank_id}::block::{self.block:02d}"

    @property
    def relative_path(self) -> str:
        return f"cases/{self.case_id}/{self.bank_id}/{self.block:02d}.jsonl.gz"


def integrated_task_shards(
    bank: Mapping[str, Any], *, scope: str
) -> tuple[IntegratedTaskShard, ...]:
    """Declare the 36-envelope smoke and 6,528-envelope full study inventories."""
    if scope not in ("smoke", "study"):
        raise IntegratedTransportError("scope must be smoke or study")
    cases = tuple(bank["geometry"]["case_ids"])
    selected_cases: Sequence[str] = (
        calibration_case_ids(cases) if scope == "smoke" else cases
    )
    if len(cases) != 17 or len(set(cases)) != 17:
        raise IntegratedTransportError("expected 17 distinct canonical cases")
    if any(
        re.fullmatch(r"span_j1_[0-9]{3}_j2_[0-9]{3}", case) is None for case in cases
    ):
        raise IntegratedTransportError("invalid canonical case path component")
    banks = {row["bank_id"]: row["tasks"] for row in bank["banks"]}
    if set(banks) != {"neutral", "application"}:
        raise IntegratedTransportError("missing physical task bank")
    tasks: dict[str, tuple[str, ...]] = {}
    for tag in ("neutral", "application"):
        expected = tuple(f"{tag}_{index:03d}" for index in range(64))
        actual = tuple(row["task_id"] for row in banks[tag])
        if actual != expected:
            raise IntegratedTransportError(
                "the canonical task inventory or ordering changed"
            )
        tasks[tag] = actual[:SMOKE_TASKS_PER_BANK] if scope == "smoke" else actual
    tasks_per_shard = (
        SMOKE_TASKS_PER_BANK if scope == "smoke" else STUDY_TASKS_PER_SHARD
    )
    return tuple(
        IntegratedTaskShard(
            case,
            tag,
            index // tasks_per_shard,
            tasks[tag][index : index + tasks_per_shard],
        )
        for case in selected_cases
        for tag in ("neutral", "application")
        for index in range(0, len(tasks[tag]), tasks_per_shard)
    )


def _row(record_kind: str, **identity: Any) -> dict[str, Any]:
    return {"stream_schema": RECORD_SCHEMA, "record_kind": record_kind, **identity}


def _planning_samples(summary: dict[str, Any]) -> Iterator[dict[str, Any]]:
    if summary.get("trajectory") is None:
        return
    trajectory = dict(summary["trajectory"])
    u, q, x = (trajectory.pop(key) for key in ("u", "q", "x"))
    for index, (u_i, q_i, x_i) in enumerate(zip(u, q, x, strict=True)):
        yield {"index": index, "u": u_i, "q": q_i, "x": x_i}


def _detach_planning(
    summary: dict[str, Any],
) -> tuple[dict[str, Any], Iterator[dict[str, Any]], int]:
    if summary.get("trajectory") is None:
        return summary, iter(()), 0
    trajectory = dict(summary["trajectory"])
    n = len(trajectory["u"])
    if any(len(trajectory[key]) != n for key in ("q", "x")):
        raise IntegratedTransportError(
            "planning trajectory coordinates differ in length"
        )
    stripped = {
        key: value for key, value in trajectory.items() if key not in ("u", "q", "x")
    }
    return {**summary, "trajectory": stripped}, _planning_samples(summary), n


def iter_integrated_envelope_records(
    envelope: ArmTaskEnvelope,
) -> Iterator[dict[str, Any]]:
    """Split full trajectories into individual bounded records without decimation."""
    joined = envelope.to_dict()
    direct_summary, direct_samples, n_direct = _detach_planning(
        joined["direct_planning_reference"]
    )
    joined["direct_planning_reference"] = direct_summary
    key = envelope.attempts[0].key
    envelope_id = f"{key.case_or_pair_id}/{key.task_id}/{key.arm_id}"
    yield _row(
        "envelope", envelope_id=envelope_id, direct_samples=n_direct, payload=joined
    )
    for sample in direct_samples:
        yield _row("direct_planning_sample", envelope_id=envelope_id, payload=sample)
    for attempt in envelope.attempts:
        record = attempt.to_dict()
        payload = dict(record["result"])
        column = attempt.key.column_id
        detail_sources: tuple[tuple[str, Sequence[Mapping[str, Any]]], ...] = ()
        planning_samples: Iterator[dict[str, Any]] = iter(())
        n_planning_samples = 0
        if column == "planning":
            payload, planning_samples, n_planning_samples = _detach_planning(payload)
        elif column == "tracking":
            result = dict(payload["tracking"])
            steps = result.pop("steps")
            if len(steps) != result["attempted_steps"]:
                raise IntegratedTransportError(
                    "tracking detail count differs from trajectory summary"
                )
            detail_sources = (("tracking_step", steps),)
            payload["tracking"] = result
        elif column == "flow":
            states, steps = payload.pop("states"), payload.pop("steps")
            if (
                len(steps) != payload["attempted_steps"]
                or max(0, len(states) - 1) != payload["completed_steps"]
            ):
                raise IntegratedTransportError(
                    "flow detail count differs from trajectory summary"
                )
            detail_sources = (("flow_state", states), ("flow_step", steps))
        record["result"] = payload
        trial_id = record["trial_id"]
        counts = {kind: len(details) for kind, details in detail_sources}
        if column == "planning":
            counts["planning_sample"] = n_planning_samples
        yield _row(
            "trial",
            envelope_id=envelope_id,
            trial_id=trial_id,
            detail_counts=counts,
            payload=record,
        )
        for sample in planning_samples:
            yield _row("planning_sample", trial_id=trial_id, payload=sample)
        for kind, details in detail_sources:
            for index, item in enumerate(details):
                yield _row(kind, trial_id=trial_id, index=index, payload=dict(item))


def _next_row(rows: Iterator[Mapping[str, Any]], kind: str) -> Mapping[str, Any]:
    record = next(rows, None)
    if record is None:
        raise IntegratedTransportError(f"stream ends before {kind}")
    if (
        record.get("stream_schema") != RECORD_SCHEMA
        or record.get("record_kind") != kind
    ):
        raise IntegratedTransportError(f"expected next stream record kind {kind}")
    return record


def _count(value: Any, *, maximum: int) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise IntegratedTransportError(
            "trajectory record count is outside the transport bound"
        )
    return value


def _retain_samples(
    rows: Iterator[Mapping[str, Any]],
    *,
    count: int,
    kind: str,
    identity_name: str,
    identity: str,
    summary: dict[str, Any],
) -> None:
    trajectory = summary.get("trajectory")
    if trajectory is None:
        if count:
            raise IntegratedTransportError(
                "samples cannot belong to an unavailable trajectory"
            )
        return
    arrays: dict[str, list[Any]] = {"u": [], "q": [], "x": []}
    for index in range(count):
        row = _next_row(rows, kind)
        if row.get(identity_name) != identity or row["payload"].get("index") != index:
            raise IntegratedTransportError("planning sample binding or index changed")
        for key, values in arrays.items():
            values.append(row["payload"][key])
    if not count:
        raise IntegratedTransportError(
            "a retained planning trajectory requires samples"
        )
    summary["trajectory"] = {**trajectory, **arrays}


def _trial_key(data: Mapping[str, Any]) -> TrialKey:
    return TrialKey(
        data["bank_digest"],
        data["task_id"],
        data["case_or_pair_id"],
        data["arm_id"],
        data["column_id"],
        data["policy_id"],
        data["config_digest"],
    )


def _retain_steps(
    rows: Iterator[Mapping[str, Any]],
    *,
    trial_id: str,
    kind: str,
    count: int,
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for index in range(count):
        row = _next_row(rows, kind)
        if row.get("trial_id") != trial_id or row.get("index") != index:
            raise IntegratedTransportError(
                f"{kind} is out of order or assigned to another trial"
            )
        output.append(dict(row["payload"]))
    return output


def _hydrate_trial(
    rows: Iterator[Mapping[str, Any]], *, envelope_id: str, pointer: Mapping[str, Any]
) -> IntegratedAttempt:
    row = _next_row(rows, "trial")
    data = row["payload"]
    key = _trial_key(data)
    if (
        data.get("schema_version") != "v4.6.integrated_trial.v1"
        or data.get("trial_id") != key.trial_id
        or row.get("trial_id") != key.trial_id
        or row.get("envelope_id") != envelope_id
        or key.trial_id != pointer.get("trial_id")
        or data.get("status") != pointer.get("status")
        or key.policy_id != pointer.get("policy_id")
    ):
        raise IntegratedTransportError(
            "trial identity or status differs from its envelope"
        )
    details = row["detail_counts"]
    result = dict(data["result"])
    if key.column_id == "planning" and set(details) == {"planning_sample"}:
        n = _count(details["planning_sample"], maximum=1_100_000)
        _retain_samples(
            rows,
            count=n,
            kind="planning_sample",
            identity_name="trial_id",
            identity=key.trial_id,
            summary=result,
        )
    elif key.column_id == "tracking" and set(details) == {"tracking_step"}:
        n = _count(details["tracking_step"], maximum=400)
        tracking = dict(result["tracking"])
        if n != tracking.get("attempted_steps"):
            raise IntegratedTransportError("tracking count differs from its summary")
        tracking["steps"] = _retain_steps(
            rows, trial_id=key.trial_id, kind="tracking_step", count=n
        )
        result["tracking"] = tracking
    elif key.column_id == "flow" and set(details) == {"flow_state", "flow_step"}:
        n_states = _count(details["flow_state"], maximum=8001)
        n_steps = _count(details["flow_step"], maximum=8000)
        if n_steps != result.get("attempted_steps") or max(
            0, n_states - 1
        ) != result.get("completed_steps"):
            raise IntegratedTransportError(
                "flow counts differ from the retained trajectory summary"
            )
        result["states"] = _retain_steps(
            rows, trial_id=key.trial_id, kind="flow_state", count=n_states
        )
        result["steps"] = _retain_steps(
            rows, trial_id=key.trial_id, kind="flow_step", count=n_steps
        )
    elif key.column_id != "force" or details:
        raise IntegratedTransportError("unknown or mismatched scientific detail stream")
    return IntegratedAttempt(key=key, status=data["status"], result=result)


def iter_hydrated_envelopes(
    records: Iterable[Mapping[str, Any]],
) -> Iterator[ArmTaskEnvelope]:
    """Read bounded ordered streams and rejoin every retained trajectory record."""
    rows = iter(records)
    for row in rows:
        if (
            row.get("stream_schema") != RECORD_SCHEMA
            or row.get("record_kind") != "envelope"
        ):
            raise IntegratedTransportError("unexpected record outside an envelope")
        envelope = row["payload"]
        envelope_id = (
            f"{envelope['case_or_pair_id']}/{envelope['task_id']}/{envelope['arm_id']}"
        )
        if row.get("envelope_id") != envelope_id:
            raise IntegratedTransportError(
                "stream envelope identity does not bind its payload"
            )
        direct = dict(envelope["direct_planning_reference"])
        _retain_samples(
            rows,
            count=_count(row["direct_samples"], maximum=64),
            kind="direct_planning_sample",
            identity_name="envelope_id",
            identity=envelope_id,
            summary=direct,
        )
        columns = envelope.get("columns")
        expected = ("planning", "tracking", "force", "flow")
        if not isinstance(columns, Mapping) or set(columns) != set(expected):
            raise IntegratedTransportError(
                "joined envelope must contain all four columns"
            )
        attempts = tuple(
            _hydrate_trial(rows, envelope_id=envelope_id, pointer=pointer)
            for column in expected
            for pointer in columns[column]
        )
        restored = ArmTaskEnvelope(
            str(envelope["bank_id"]),
            float(envelope["task_weight"]),
            attempts,
            direct,
        )
        if restored.to_dict() != {**envelope, "direct_planning_reference": direct}:
            raise IntegratedTransportError(
                "restored trial keys differ from the joined envelope"
            )
        yield restored
