"""Guarded append-only evidence writer for the V4.6 integrated application.

The scientific rows are the lossless ordered records emitted by
``integrated_transport``. This module adds a frozen package topology,
source/config/task identities, replayed paired readouts, bounded stored views,
and a manifest published only after every other member is hash checked.
"""

from __future__ import annotations

import gzip
import hashlib
import importlib
import importlib.metadata
import os
import platform
import sys
import tempfile
import uuid
from collections import Counter, deque
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from contextlib import closing
from dataclasses import asdict, dataclass
from itertools import groupby, islice
from multiprocessing import get_context
from pathlib import Path, PurePosixPath
from typing import Any, cast

from inequality_mechanisms.analysis.v4.integrated_application import (
    join_integrated_task,
    summarize_integrated_bank,
)
from inequality_mechanisms.audits.v4_4_artifact import (
    inventory_digest,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.audits.v4_production_guard import (
    MAX_PRODUCTION_METADATA_BYTES,
    MAX_PRODUCTION_PACKAGE_ENTRIES,
    MAX_PRODUCTION_SHARD_BYTES,
    RESUME_LEDGER_NAME,
    RESUME_SCHEMA,
    CampaignInputs,
    ProductionIdentity,
    ResumeGenerationPlan,
    preflight_fresh_generation,
    preflight_initialization_recovery,
    preflight_resume_generation,
    sha256_file,
)
from inequality_mechanisms.experiments.span_cases import RealizedSpanCase
from inequality_mechanisms.experiments.v4.integrated_application import (
    ArmTaskEnvelope,
    IntegratedCaseEvaluator,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    INTEGRATED_CALIBRATION_REL,
    INTEGRATED_EVALUATION_DEFAULTS_REL,
    INTEGRATED_EVALUATION_REL,
    integrated_evaluation_digest,
    load_integrated_calibration_report,
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    BANK_REL,
    integrated_task_bank_digest,
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    COMPACT_FLOW_SCHEMA,
    SMOKE_ROOT,
    STUDY_ROOT,
    IntegratedTaskShard,
    integrated_task_shards,
    iter_compact_flow_chunks,
    iter_hydrated_envelopes,
    iter_integrated_envelope_records,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
    arms_for_realized,
)

REPO_ROOT = Path(__file__).resolve().parents[4]

INTEGRATED_APPLICATION_PACKAGE_SCHEMA = "v4.6.integrated_application.package.v1"
INTEGRATED_APPLICATION_MANIFEST_SCHEMA = "v4.6.integrated_application.manifest.v1"
INTEGRATED_APPLICATION_TASK_BANK_SCHEMA = "v4.6.integrated_application.task_bank.v1"
INTEGRATED_APPLICATION_SELECTION_SCHEMA = "v4.6.integrated_application.selection.v1"
INTEGRATED_APPLICATION_CALIBRATION_SCHEMA = (
    "v4.6.integrated_application.calibration_report.v1"
)
INTEGRATED_APPLICATION_ENVIRONMENT_SCHEMA = "v4.6.integrated_application.environment.v1"
INTEGRATED_APPLICATION_AGGREGATE_SCHEMA = "v4.6.integrated_application.aggregate.v1"
INTEGRATED_APPLICATION_VALIDATION_SCHEMA = "v4.6.integrated_application.validation.v1"

MAX_INTEGRATED_JSONL_RECORD_BYTES = 1_000_000
MAX_INTEGRATED_METADATA_BYTES = MAX_PRODUCTION_METADATA_BYTES
MAX_INTEGRATED_SHARD_BYTES = MAX_PRODUCTION_SHARD_BYTES
MAX_INTEGRATED_PACKAGE_ENTRIES = MAX_PRODUCTION_PACKAGE_ENTRIES
MAX_INTEGRATED_STREAM_RECORDS_PER_SHARD = 2_000_000
MAX_INTEGRATED_VIEW_BYTES = 4_250_000
MAX_NATIVE_WORKERS = 4

_SCOPES = ("smoke", "study")
_FINAL_SHARD_ID = "final::manifest"
_CALIBRATION_RAW_SHARD_ID = "metadata::calibration_raw"
_CALIBRATION_REPORT_SHARD_ID = "metadata::calibration_report"


class V4_6ArtifactError(ValueError):
    """A V4.6 package is unsafe, incomplete, or internally inconsistent."""

    failure_code = "v4_6_integrated_application_artifact_invalid"


def _sha256_json(payload: Any) -> str:
    return hashlib.sha256(strict_json(payload, indent=None).encode("utf-8")).hexdigest()


def _registered_root(scope: str) -> Path:
    if scope == "smoke":
        return SMOKE_ROOT
    if scope == "study":
        return STUDY_ROOT
    raise ValueError("integrated application scope must be smoke or study")


def _view_shards(
    bank: Mapping[str, Any], *, scope: str, required: bool = True
) -> dict[str, str]:
    try:
        module = importlib.import_module(
            "inequality_mechanisms.visualization.v4.integrated_application"
        )
        function = module.integrated_application_view_shard_paths
    except (AttributeError, ModuleNotFoundError) as exc:
        if not required:
            return {}
        raise V4_6ArtifactError(
            "canonical V4.6 stored-view implementation is unavailable"
        ) from exc
    paths = function(bank, scope=scope)
    if not isinstance(paths, Mapping):
        raise V4_6ArtifactError("integrated stored-view topology is invalid")
    return {str(key): str(value) for key, value in paths.items()}


def _raw_shards(
    bank: Mapping[str, Any], *, scope: str
) -> tuple[IntegratedTaskShard, ...]:
    return integrated_task_shards(bank, scope=scope)


def _ompl_shards(
    bank: Mapping[str, Any], config: Mapping[str, Any], *, scope: str
) -> dict[str, str]:
    """Reserve exact supplementary shards from the accepted request bank."""
    if config["ompl"]["status"] != "demonstration_required":
        return {}
    try:
        module = importlib.import_module(
            "inequality_mechanisms.experiments.v4.integrated_ompl"
        )
        requests = tuple(
            module.iter_integrated_ompl_requests(bank, repo_root=REPO_ROOT)
        )
    except (AttributeError, ModuleNotFoundError) as exc:
        raise V4_6ArtifactError(
            "OMPL is available and the V4.6 supplementary demonstration adapter "
            "is required before production"
        ) from exc
    selected = _selected_ompl_requests(bank, requests, scope=scope)
    groups = {
        (
            str(row["case_id"]),
            str(row["mechanism"]),
            str(row["task_id"]).split("_", 1)[0],
        )
        for row in selected
    }
    topology = {
        f"ompl::{case_id}::{arm_id}::{bank_id}::block::00": (
            f"ompl/cases/{case_id}/{arm_id}/{bank_id}/00.jsonl.gz"
        )
        for case_id, arm_id, bank_id in sorted(groups)
    }
    if not topology:
        raise V4_6ArtifactError("integrated OMPL shard topology is invalid")
    return topology


def _selected_ompl_requests(
    bank: Mapping[str, Any],
    requests: Sequence[Mapping[str, Any]],
    *,
    scope: str,
) -> tuple[Mapping[str, Any], ...]:
    raw = _raw_shards(bank, scope=scope)
    case_ids = {item.case_id for item in raw}
    task_ids = {task_id for item in raw for task_id in item.task_ids}
    selected = tuple(
        row
        for row in requests
        if row.get("case_id") in case_ids and row.get("task_id") in task_ids
    )
    if not selected:
        raise V4_6ArtifactError("integrated OMPL scope intersection is empty")
    return selected


def expected_integrated_application_shards(
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    *,
    scope: str,
    require_views: bool = True,
) -> dict[str, str]:
    """Return the complete outcome-independent package topology."""
    raw = _raw_shards(bank, scope=scope)
    shards = {item.shard_id: item.relative_path for item in raw}
    for case_id, bank_id in sorted({(item.case_id, item.bank_id) for item in raw}):
        shards[f"joined::{case_id}::{bank_id}"] = f"joined/{case_id}/{bank_id}.jsonl.gz"
    shards.update(_ompl_shards(bank, config, scope=scope))
    shards.update(_view_shards(bank, scope=scope, required=require_views))
    shards.update(
        {
            "metadata::aggregate": "aggregate.json",
            _CALIBRATION_RAW_SHARD_ID: "calibration/raw.jsonl.gz",
            _CALIBRATION_REPORT_SHARD_ID: "calibration/report.json",
            "metadata::config": "config.json",
            "metadata::environment": "environment.json",
            "metadata::identity": "production_identity.json",
            "metadata::readme": "README.md",
            "metadata::selection": "selection.json",
            "metadata::source": "source_lock.json",
            "metadata::summary::application": "summaries/application.json",
            "metadata::summary::neutral": "summaries/neutral.json",
            "metadata::task_bank": "task_bank.json",
            "metadata::validation": "validation.json",
            _FINAL_SHARD_ID: "manifest.json",
        }
    )
    if len(shards) + 1 > MAX_INTEGRATED_PACKAGE_ENTRIES:
        raise V4_6ArtifactError("integrated package exceeds the entry ceiling")
    return shards


def _tasks_by_bank(bank: Mapping[str, Any]) -> dict[str, tuple[Mapping[str, Any], ...]]:
    result: dict[str, tuple[Mapping[str, Any], ...]] = {}
    for item in bank["banks"]:
        bank_id = str(item["bank_id"])
        result[bank_id] = tuple(cast(Mapping[str, Any], row) for row in item["tasks"])
    if set(result) != {"neutral", "application"}:
        raise V4_6ArtifactError("integrated physical task banks are incomplete")
    return result


def integrated_application_task_bank(
    bank: Mapping[str, Any], config: Mapping[str, Any], *, scope: str
) -> dict[str, Any]:
    """Freeze the selected physical task/case matrix before outcomes exist."""
    raw = _raw_shards(bank, scope=scope)
    selected_cases = tuple(dict.fromkeys(item.case_id for item in raw))
    selected_tasks = {
        bank_id: list(
            dict.fromkeys(
                task_id
                for item in raw
                if item.bank_id == bank_id
                for task_id in item.task_ids
            )
        )
        for bank_id in ("neutral", "application")
    }
    n_case_tasks = sum(len(item.task_ids) for item in raw)
    expected_envelopes = 3 * n_case_tasks
    if expected_envelopes != (36 if scope == "smoke" else 6528):
        raise V4_6ArtifactError("integrated envelope population changed")
    ompl_identity = _ompl_task_identity(bank, config, scope=scope)
    return {
        "schema_version": INTEGRATED_APPLICATION_TASK_BANK_SCHEMA,
        "scope": scope,
        "registered_root": _registered_root(scope).as_posix(),
        "source_task_bank_digest": bank["sha256"],
        "config_digest": integrated_evaluation_digest(config),
        "case_ids": list(selected_cases),
        "task_ids_by_bank": selected_tasks,
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "policy_cells_per_envelope": 7,
        "expected_case_tasks": n_case_tasks,
        "expected_envelopes": expected_envelopes,
        "expected_trials": 7 * expected_envelopes,
        "raw_shards": [
            {
                "shard_id": item.shard_id,
                "path": item.relative_path,
                "case_id": item.case_id,
                "bank_id": item.bank_id,
                "block": item.block,
                "task_ids": list(item.task_ids),
            }
            for item in raw
        ],
        "supplementary_ompl": ompl_identity,
        "selection_statement": (
            "Physical task banks and case inventory were frozen before evaluation; "
            "every selected task is attempted on all three named arms and all seven "
            "required policy cells. Failed and unavailable outcomes remain rows."
        ),
    }


def _ompl_task_identity(
    bank: Mapping[str, Any], config: Mapping[str, Any], *, scope: str
) -> dict[str, Any]:
    if config["ompl"]["status"] != "demonstration_required":
        return {
            "status": "capability_not_available",
            "expected_requests": 0,
            "request_bank_digest": None,
            "partition_counts": {},
        }
    module = importlib.import_module(
        "inequality_mechanisms.experiments.v4.integrated_ompl"
    )
    selected = _selected_ompl_requests(
        bank,
        tuple(module.iter_integrated_ompl_requests(bank, repo_root=REPO_ROOT)),
        scope=scope,
    )
    digests = [str(module.request_digest(row)) for row in selected]
    if len(digests) != len(set(digests)):
        raise V4_6ArtifactError("integrated OMPL request bank contains duplicates")
    counts: Counter[str] = Counter(
        f"{row['case_id']}::{row['mechanism']}::{str(row['task_id']).split('_', 1)[0]}"
        for row in selected
    )
    return {
        "status": "demonstration_required",
        "expected_requests": len(digests),
        "request_bank_digest": _sha256_json(digests),
        "partition_counts": dict(sorted(counts.items())),
    }


def integrated_application_campaign_inputs(
    bank: Mapping[str, Any], config: Mapping[str, Any], *, scope: str
) -> CampaignInputs:
    task_bank = integrated_application_task_bank(bank, config, scope=scope)
    return CampaignInputs(
        config_digest=integrated_evaluation_digest(config),
        bank_digest=str(bank["sha256"]),
        task_digest=_sha256_json(task_bank),
        campaign_id=f"v4_6_integrated_application_{scope}_v1",
    )


def _atomic_temp(path: Path) -> Path:
    return path.parent / ".v4_pending" / f"{path.name}.{uuid.uuid4().hex}.partial"


def _prepare_atomic(path: Path, *, temp_path: Path | None = None) -> Path:
    if path.exists() or path.is_symlink():
        raise V4_6ArtifactError(f"refusing to overwrite integrated shard {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _atomic_temp(path) if temp_path is None else temp_path
    if temp.exists() or temp.is_symlink():
        raise V4_6ArtifactError(f"integrated pending path is occupied: {temp}")
    temp.parent.mkdir(parents=True, exist_ok=True)
    return temp


def _publish_atomic(temp: Path, path: Path) -> None:
    try:
        os.link(temp, path)
    except FileExistsError as exc:
        raise V4_6ArtifactError(
            f"integrated shard appeared during write: {path}"
        ) from exc
    temp.unlink()


def _write_json_shard(
    path: Path,
    payload: Any,
    *,
    temp_path: Path | None = None,
    max_bytes: int = MAX_INTEGRATED_METADATA_BYTES,
    indent: int | None = 2,
) -> None:
    encoded = (strict_json(payload, indent=indent) + "\n").encode("utf-8")
    if len(encoded) > max_bytes:
        raise V4_6ArtifactError("integrated JSON shard exceeds its byte ceiling")
    temp = _prepare_atomic(path, temp_path=temp_path)
    try:
        temp.write_bytes(encoded)
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)


def _write_text_shard(path: Path, text: str, *, temp_path: Path | None = None) -> None:
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_INTEGRATED_METADATA_BYTES:
        raise V4_6ArtifactError("integrated text shard exceeds its byte ceiling")
    temp = _prepare_atomic(path, temp_path=temp_path)
    try:
        temp.write_bytes(encoded)
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)


def _write_bytes_shard(
    path: Path, payload: bytes, *, temp_path: Path | None = None
) -> None:
    if len(payload) > MAX_INTEGRATED_SHARD_BYTES:
        raise V4_6ArtifactError("integrated binary shard exceeds its byte ceiling")
    temp = _prepare_atomic(path, temp_path=temp_path)
    try:
        temp.write_bytes(payload)
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)


def _write_gzip_records(
    path: Path,
    records: Iterable[Mapping[str, Any]],
    *,
    temp_path: Path | None = None,
) -> int:
    """Write deterministic bounded JSONL without replacing an existing shard."""
    temp = _prepare_atomic(path, temp_path=temp_path)
    count = 0
    try:
        with (
            temp.open("xb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
        ):
            for record in records:
                encoded = (strict_json(record, indent=None) + "\n").encode("utf-8")
                if len(encoded) > MAX_INTEGRATED_JSONL_RECORD_BYTES:
                    raise V4_6ArtifactError(
                        "integrated JSONL record exceeds its byte ceiling"
                    )
                stream.write(encoded)
                count += 1
        if temp.stat().st_size > MAX_INTEGRATED_SHARD_BYTES:
            raise V4_6ArtifactError("integrated gzip shard exceeds its byte ceiling")
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)
    return count


def _bounded_text(path: Path, *, max_bytes: int, label: str) -> str:
    if path.is_symlink() or not path.is_file():
        raise V4_6ArtifactError(f"{label} is not a regular file")
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise V4_6ArtifactError(f"{label} exceeds its byte ceiling")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise V4_6ArtifactError(f"{label} is not UTF-8") from exc


def _read_json(path: Path, *, label: str) -> Any:
    return read_json_text(
        _bounded_text(path, max_bytes=MAX_INTEGRATED_METADATA_BYTES, label=label)
    )


def _iter_gzip_records(
    path: Path, *, max_records: int = MAX_INTEGRATED_STREAM_RECORDS_PER_SHARD
) -> Iterator[dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        raise V4_6ArtifactError(f"integrated stream is not a regular file: {path}")
    if path.stat().st_size > MAX_INTEGRATED_SHARD_BYTES:
        raise V4_6ArtifactError("integrated stream exceeds its byte ceiling")
    try:
        with gzip.open(path, "rb") as stream:
            lines = iter(
                lambda: stream.readline(MAX_INTEGRATED_JSONL_RECORD_BYTES + 1), b""
            )
            for index, line in enumerate(lines):
                if index >= max_records:
                    raise V4_6ArtifactError("integrated stream exceeds its row ceiling")
                if len(line) > MAX_INTEGRATED_JSONL_RECORD_BYTES:
                    raise V4_6ArtifactError(
                        "integrated stream row exceeds its byte ceiling"
                    )
                value = read_json_text(line.decode("utf-8"))
                if not isinstance(value, dict):
                    raise V4_6ArtifactError("integrated stream row must be an object")
                yield value
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, V4_6ArtifactError):
            raise
        raise V4_6ArtifactError(f"unable to read integrated stream {path}") from exc


def _identity_payload(identity: ProductionIdentity) -> dict[str, str]:
    return cast(dict[str, str], asdict(identity))


def _new_resume_payload(
    *,
    mission_id: str,
    registered_root: str,
    identity: ProductionIdentity,
    shards: Mapping[str, str],
) -> dict[str, Any]:
    return {
        "schema_version": RESUME_SCHEMA,
        "mission_id": mission_id,
        "registered_root": registered_root,
        "package_status": "incomplete",
        "identity": _identity_payload(identity),
        "expected_shards": [
            {"shard_id": shard_id, "path": relative}
            for shard_id, relative in sorted(shards.items())
        ],
        "completed_shards": [],
        "pending_shard": None,
    }


def _atomic_replace_json(path: Path, payload: Any) -> None:
    """Replace only the writer-owned incomplete-package journal."""
    temp = path.parent / ".v4_pending" / "resume.json.next"
    if temp.exists() or temp.is_symlink():
        raise V4_6ArtifactError("stale integrated resume transaction")
    encoded = (strict_json(payload) + "\n").encode("utf-8")
    if len(encoded) > MAX_INTEGRATED_METADATA_BYTES:
        raise V4_6ArtifactError("integrated resume journal exceeds its byte ceiling")
    temp.parent.mkdir(parents=True, exist_ok=True)
    temp.write_bytes(encoded)
    os.replace(temp, path)


def _load_resume(path: Path) -> dict[str, Any]:
    payload = _read_json(path, label="integrated resume journal")
    if not isinstance(payload, dict):
        raise V4_6ArtifactError("integrated resume journal must be an object")
    return payload


def _pending_temp_relative(shard_id: str) -> str:
    digest = hashlib.sha256(shard_id.encode("utf-8")).hexdigest()
    return f".v4_pending/{digest}.partial"


def _record_pending(root: Path, shard_id: str, relative_path: str) -> Path:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    if ledger.get("pending_shard") is not None:
        raise V4_6ArtifactError("integrated journal already has a pending shard")
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list) or any(
        row.get("shard_id") == shard_id for row in completed if isinstance(row, Mapping)
    ):
        raise V4_6ArtifactError("integrated shard is already completed")
    temp_relative = _pending_temp_relative(shard_id)
    ledger["pending_shard"] = {
        "shard_id": shard_id,
        "path": relative_path,
        "temp_path": temp_relative,
    }
    _atomic_replace_json(ledger_path, ledger)
    return root / temp_relative


def _relative_ceiling(relative: str) -> int:
    if relative.endswith(".jsonl.gz"):
        return MAX_INTEGRATED_SHARD_BYTES
    if relative.startswith("views/") and relative.endswith(".json"):
        return MAX_INTEGRATED_VIEW_BYTES
    return MAX_INTEGRATED_METADATA_BYTES


def _record_completed(root: Path, shard_id: str, relative_path: str) -> None:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    pending = ledger.get("pending_shard")
    if (
        not isinstance(pending, Mapping)
        or pending.get("shard_id") != shard_id
        or pending.get("path") != relative_path
    ):
        raise V4_6ArtifactError("integrated completion lacks matching pending intent")
    path = root / relative_path
    digest = sha256_file(path, max_bytes=_relative_ceiling(relative_path))
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_6ArtifactError("integrated completed-shard ledger is invalid")
    completed.append({"shard_id": shard_id, "path": relative_path, "sha256": digest})
    ledger["completed_shards"] = sorted(completed, key=lambda row: str(row["shard_id"]))
    ledger["pending_shard"] = None
    _atomic_replace_json(ledger_path, ledger)


def _clear_pending(root: Path) -> None:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    ledger["pending_shard"] = None
    _atomic_replace_json(ledger_path, ledger)


def _resume_identity(root: Path, inputs: CampaignInputs) -> ProductionIdentity:
    payload = _load_resume(root / RESUME_LEDGER_NAME).get("identity")
    expected = {
        "config_digest": inputs.config_digest,
        "bank_digest": inputs.bank_digest,
        "task_digest": inputs.task_digest,
        "campaign_id": inputs.campaign_id,
    }
    if not isinstance(payload, Mapping) or any(
        payload.get(key) != value for key, value in expected.items()
    ):
        raise V4_6ArtifactError("integrated resume campaign identity changed")
    source_revision = payload.get("source_revision")
    if not isinstance(source_revision, str):
        raise V4_6ArtifactError("integrated resume source identity is invalid")
    return ProductionIdentity(source_revision=source_revision, **expected)


def _selected_raw_shards(
    bank: Mapping[str, Any],
    *,
    scope: str,
    case_ids: Sequence[str] | None,
    bank_ids: Sequence[str] | None,
) -> tuple[IntegratedTaskShard, ...]:
    declared = _raw_shards(bank, scope=scope)
    valid_cases = {item.case_id for item in declared}
    valid_banks = {item.bank_id for item in declared}
    selected_cases = valid_cases if case_ids is None else set(case_ids)
    selected_banks = valid_banks if bank_ids is None else set(bank_ids)
    if not selected_cases <= valid_cases or not selected_banks <= valid_banks:
        raise V4_6ArtifactError("stored-reader selector is outside the frozen bank")
    return tuple(
        item
        for item in declared
        if item.case_id in selected_cases and item.bank_id in selected_banks
    )


def _validate_envelope_shard(
    records: Iterable[Mapping[str, Any]],
    *,
    shard: IntegratedTaskShard,
    bank_digest: str,
    config_digest: str,
    compact_flow: bool,
) -> Iterator[ArmTaskEnvelope]:
    expected = [
        (task_id, arm_id)
        for task_id in shard.task_ids
        for arm_id in FROZEN_MECHANISM_IDS
    ]
    observed: list[tuple[str, str]] = []
    for envelope in iter_hydrated_envelopes(records, compact_flow=compact_flow):
        first = envelope.attempts[0].key
        identity = (first.task_id, first.arm_id)
        if (
            first.case_or_pair_id != shard.case_id
            or envelope.bank_id != shard.bank_id
            or first.bank_digest != bank_digest
            or first.config_digest != config_digest
            or any(
                attempt.key.bank_digest != bank_digest
                or attempt.key.config_digest != config_digest
                for attempt in envelope.attempts
            )
        ):
            raise V4_6ArtifactError("stored envelope identity changed")
        observed.append(identity)
        yield envelope
    if observed != expected:
        raise V4_6ArtifactError(
            f"stored integrated shard inventory changed: {shard.shard_id}"
        )


def iter_integrated_application_envelopes(
    package_root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    case_ids: Sequence[str] | None = None,
    bank_ids: Sequence[str] | None = None,
) -> Iterator[ArmTaskEnvelope]:
    """Hydrate and validate complete arm/task envelopes from stored raw shards."""
    root = Path(package_root)
    bank_digest = str(bank["sha256"])
    config_digest = integrated_evaluation_digest(config)
    for shard in _selected_raw_shards(
        bank,
        scope=scope,
        case_ids=case_ids,
        bank_ids=bank_ids,
    ):
        yield from _validate_envelope_shard(
            _iter_gzip_records(root / shard.relative_path),
            shard=shard,
            bank_digest=bank_digest,
            config_digest=config_digest,
            compact_flow=scope == "study",
        )


def iter_integrated_application_trials(
    package_root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    case_ids: Sequence[str] | None = None,
    bank_ids: Sequence[str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield all seven losslessly restored attempts per selected envelope."""
    for envelope in iter_integrated_application_envelopes(
        package_root,
        scope=scope,
        bank=bank,
        config=config,
        case_ids=case_ids,
        bank_ids=bank_ids,
    ):
        for attempt in envelope.attempts:
            yield attempt.to_dict()


def iter_integrated_application_joined_rows(
    package_root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    case_ids: Sequence[str] | None = None,
    bank_ids: Sequence[str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Read bounded stored paired rows in the exact selected task order."""
    root = Path(package_root)
    selected = _selected_raw_shards(
        bank,
        scope=scope,
        case_ids=case_ids,
        bank_ids=bank_ids,
    )
    selected_by_pair: dict[tuple[str, str], list[str]] = {}
    for shard in selected:
        selected_by_pair.setdefault((shard.case_id, shard.bank_id), []).extend(
            shard.task_ids
        )
    config_digest = integrated_evaluation_digest(config)
    for (case_id, bank_id), expected_ids in sorted(selected_by_pair.items()):
        rows = _iter_gzip_records(root / f"joined/{case_id}/{bank_id}.jsonl.gz")
        observed: list[str] = []
        for row in rows:
            if (
                row.get("schema_version") != "v4.6.integrated_paired_task.v1"
                or row.get("case_or_pair_id") != case_id
                or row.get("bank_id") != bank_id
                or row.get("bank_digest") != bank["sha256"]
                or row.get("config_digest") != config_digest
            ):
                raise V4_6ArtifactError("stored integrated joined row changed")
            observed.append(str(row.get("task_id")))
            yield row
        if observed != expected_ids:
            raise V4_6ArtifactError("stored integrated joined task inventory changed")


def _raw_records_for_shard(
    evaluator: IntegratedCaseEvaluator,
    tasks: Mapping[str, Mapping[str, Any]],
    shard: IntegratedTaskShard,
    *,
    compact_flow: bool,
) -> Iterator[dict[str, Any]]:
    observed = 0
    for task_id in shard.task_ids:
        row = tasks.get(task_id)
        if row is None or row.get("bank_id") != shard.bank_id:
            raise V4_6ArtifactError("integrated shard references an unknown task")
        envelopes = tuple(evaluator.evaluate(row, include_step_records=True))
        if len(envelopes) != 3:
            raise V4_6ArtifactError("integrated evaluator changed the arm population")
        for envelope in envelopes:
            observed += 1
            yield from iter_integrated_envelope_records(
                envelope, compact_flow=compact_flow
            )
    if observed != 3 * len(shard.task_ids):
        raise V4_6ArtifactError("integrated shard envelope count changed")


def _native_case_evaluator(
    case: RealizedSpanCase,
    first_task: Mapping[str, Any],
    *,
    bank_digest: str,
    config: Mapping[str, Any],
) -> IntegratedCaseEvaluator:
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    domain = IntegratedMotionTask.from_bank_row(first_task).domain
    planning = build_integrated_planning_lattice(
        arms,
        domain,
        n=int(config["grid_n"]),
        edge_n_samples=int(config["edge_n_samples"]),
    )
    return IntegratedCaseEvaluator(
        case.case.case_id,
        arms,
        planning,
        bank_digest,
        integrated_evaluation_digest(config),
        flow_dt=float(config["flow_dt"]),
        tracking_dt=float(config["tracking_dt"]),
    )


@dataclass(frozen=True, slots=True)
class _NativeSpoolMember:
    """Description of a sealed worker file; the parent verifies it independently."""

    shard_id: str
    relative_path: str
    byte_count: int
    sha256: str
    row_count: int


def _spool_native_case(
    spool: Path,
    case: RealizedSpanCase,
    shards: Sequence[IntegratedTaskShard],
    tasks: Mapping[str, Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    bank_digest: str,
) -> tuple[_NativeSpoolMember, ...]:
    evaluator = _native_case_evaluator(
        case, tasks[shards[0].task_ids[0]], bank_digest=bank_digest, config=config
    )
    retained = []
    for shard in shards:
        path = spool / shard.relative_path
        rows = _write_gzip_records(
            path,
            _raw_records_for_shard(evaluator, tasks, shard, compact_flow=True),
            temp_path=path.with_name(f"{path.name}.partial"),
        )
        retained.append(
            _NativeSpoolMember(
                shard.shard_id,
                shard.relative_path,
                path.stat().st_size,
                sha256_file(path, max_bytes=MAX_INTEGRATED_SHARD_BYTES),
                rows,
            )
        )
    return tuple(retained)


def _publish_native_spool_case(
    destination: Path,
    spool: Path,
    shards: Sequence[IntegratedTaskShard],
    retained: Sequence[_NativeSpoolMember],
) -> Iterator[tuple[str, int]]:
    expected = tuple((shard.shard_id, shard.relative_path) for shard in shards)
    if tuple((item.shard_id, item.relative_path) for item in retained) != expected:
        raise V4_6ArtifactError("native spool shard identities or ordering changed")
    files = {PurePosixPath(path) for _, path in expected}
    dirs = {parent for path in files for parent in path.parents if parent.parts}
    if not spool.is_dir() or spool.resolve(strict=True) != spool:
        raise V4_6ArtifactError("native case spool is missing or aliased")
    observed = set()
    for path in spool.rglob("*"):
        member = PurePosixPath(path.relative_to(spool))
        if path.is_symlink() or not (
            (member in files and path.is_file()) or (member in dirs and path.is_dir())
        ):
            raise V4_6ArtifactError("unexpected native case spool member")
        observed.add(member)
    if observed != files | dirs:
        raise V4_6ArtifactError("incomplete native case spool inventory")
    for item in retained:
        path = spool / item.relative_path
        if (
            type(item.byte_count) is not int
            or not 1 <= item.byte_count <= MAX_INTEGRATED_SHARD_BYTES
            or path.stat().st_size != item.byte_count
            or type(item.row_count) is not int
            or not 1 <= item.row_count <= MAX_INTEGRATED_STREAM_RECORDS_PER_SHARD
        ):
            raise V4_6ArtifactError(
                "native case spool count exceeds its bound or changed"
            )
        with path.open("rb") as raw:
            payload = raw.read(item.byte_count + 1)
        if (
            len(payload) != item.byte_count
            or hashlib.sha256(payload).hexdigest() != item.sha256
        ):
            raise V4_6ArtifactError("native case spool digest changed")
        _write_declared_shard(
            destination,
            shard_id=item.shard_id,
            relative=item.relative_path,
            kind="bytes",
            payload=payload,
        )
        del payload
        path.unlink()
        yield item.shard_id, item.row_count


def _write_parallel_native_cases(
    destination: Path,
    cases: Mapping[str, RealizedSpanCase],
    shards: Sequence[IntegratedTaskShard],
    tasks: Mapping[str, Mapping[str, Any]],
    *,
    repo: Path,
    config: Mapping[str, Any],
    bank_digest: str,
    native_workers: int,
) -> Generator[tuple[str, int], None, None]:
    """Publish completed cases in order with at most one spooled case per worker.

    A stop retains the canonical ledger's committed shards. Unpublished case
    work lives only in the private spool and may have to be recalculated after
    interruption. A hard termination can leave the temporary directory behind.
    """
    if not shards:
        return
    scratch_parent = Path(tempfile.gettempdir()).resolve(strict=True)
    if scratch_parent.is_relative_to(repo):
        raise V4_6ArtifactError("native worker scratch must be outside the repository")
    groups = (
        (case_id, tuple(group))
        for case_id, group in groupby(shards, key=lambda shard: shard.case_id)
    )
    with tempfile.TemporaryDirectory(dir=scratch_parent, prefix="v4-6-native-") as tmp:
        spool = Path(tmp)
        if repo.is_relative_to(spool):
            raise V4_6ArtifactError("native worker scratch overlaps the repository")
        with ProcessPoolExecutor(
            max_workers=native_workers, mp_context=get_context("spawn")
        ) as executor:
            pending: deque[
                tuple[
                    Path,
                    tuple[IntegratedTaskShard, ...],
                    Future[tuple[_NativeSpoolMember, ...]],
                ]
            ] = deque()

            def submit(case_id: str, group: tuple[IntegratedTaskShard, ...]) -> None:
                case_spool = spool / case_id
                future = executor.submit(
                    _spool_native_case,
                    case_spool,
                    cases[case_id],
                    group,
                    tasks,
                    config=config,
                    bank_digest=bank_digest,
                )
                pending.append((case_spool, group, future))

            for case_id, group in islice(groups, native_workers):
                submit(case_id, group)
            while pending:
                case_spool, group, future = pending.popleft()
                yield from _publish_native_spool_case(
                    destination, case_spool, group, future.result()
                )
                following = next(groups, None)
                if following is not None:
                    submit(*following)


def _joined_records_for_pair(
    root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    case_id: str,
    bank_id: str,
) -> Iterator[dict[str, Any]]:
    tasks = {str(row["task_id"]): row for row in _tasks_by_bank(bank)[bank_id]}
    grouped: dict[str, list[dict[str, Any]]] = {}
    selected = _selected_raw_shards(
        bank,
        scope=scope,
        case_ids=(case_id,),
        bank_ids=(bank_id,),
    )
    for shard in selected:
        for record in _iter_trial_summaries(
            root / shard.relative_path, compact_flow=scope == "study"
        ):
            grouped.setdefault(str(record["task_id"]), []).append(record)
    for task_id in (
        value
        for shard in _raw_shards(bank, scope=scope)
        if shard.case_id == case_id and shard.bank_id == bank_id
        for value in shard.task_ids
    ):
        yield join_integrated_task(
            grouped.get(task_id, []),
            task_row=tasks[task_id],
            bank_digest=str(bank["sha256"]),
            config_digest=integrated_evaluation_digest(config),
            case_or_pair_id=case_id,
        )


def _iter_trial_summaries(
    path: Path, *, compact_flow: bool = False
) -> Iterator[dict[str, Any]]:
    """Read join-sufficient rows while streaming past large step/state details."""
    rows = iter(_iter_gzip_records(path))
    for row in rows:
        if row.get("stream_schema") == COMPACT_FLOW_SCHEMA or (
            compact_flow and row.get("record_kind") in {"flow_state", "flow_step"}
        ):
            raise V4_6ArtifactError("unexpected flow detail outside its trial")
        if row.get("record_kind") != "trial":
            continue
        payload = row.get("payload")
        details = row.get("detail_counts")
        if not isinstance(payload, Mapping) or not isinstance(details, Mapping):
            raise V4_6ArtifactError("integrated trial summary framing changed")
        record = dict(payload)
        result = record.get("result")
        if not isinstance(result, Mapping):
            raise V4_6ArtifactError("integrated trial summary result is invalid")
        retained = dict(result)
        if record.get("column_id") == "planning":
            count = details.get("planning_sample")
            if type(count) is not int or count < 0:
                raise V4_6ArtifactError("integrated planning sample count is invalid")
            first_q: Any = None
            trial_id = record.get("trial_id")
            for index in range(count):
                sample = next(rows, None)
                sample_payload = (
                    sample.get("payload") if isinstance(sample, Mapping) else None
                )
                if (
                    not isinstance(sample, Mapping)
                    or not isinstance(sample_payload, Mapping)
                    or sample.get("record_kind") != "planning_sample"
                    or sample.get("trial_id") != trial_id
                    or sample_payload.get("index") != index
                ):
                    raise V4_6ArtifactError("integrated planning samples are reordered")
                if index == 0:
                    first_q = sample_payload["q"]
            trajectory = retained.get("trajectory")
            if trajectory is not None:
                if not isinstance(trajectory, Mapping) or first_q is None:
                    raise V4_6ArtifactError("integrated planning witness is missing")
                retained["trajectory"] = {**trajectory, "q": [first_q]}
        elif compact_flow and record.get("column_id") == "flow":
            trial_id = record.get("trial_id")
            if not isinstance(trial_id, str) or row.get("trial_id") != trial_id:
                raise V4_6ArtifactError(
                    "integrated flow summary trial identity changed"
                )
            for _ in iter_compact_flow_chunks(
                rows, trial_id=trial_id, details=details, result=retained
            ):
                pass
        record["result"] = retained
        yield record


def iter_integrated_application_trial_summaries(
    package_root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Stream join-sufficient records and their canonical raw shard locations."""
    for shard in _raw_shards(bank, scope=scope):
        for record in _iter_trial_summaries(
            package_root / shard.relative_path, compact_flow=scope == "study"
        ):
            yield shard.relative_path, record


def _environment_payload(config: Mapping[str, Any]) -> dict[str, Any]:
    packages: dict[str, str | None] = {}
    for name in ("numpy", "scipy", "ompl"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {
        "schema_version": INTEGRATED_APPLICATION_ENVIRONMENT_SCHEMA,
        "python": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "packages": packages,
        "declared_ompl": dict(config["ompl"]),
    }


def _ompl_request_groups(
    bank: Mapping[str, Any], *, config: Mapping[str, Any], scope: str, repo: Path
) -> dict[str, tuple[Mapping[str, Any], ...]]:
    if config["ompl"]["status"] != "demonstration_required":
        return {}
    module = importlib.import_module(
        "inequality_mechanisms.experiments.v4.integrated_ompl"
    )
    selected = _selected_ompl_requests(
        bank,
        tuple(module.iter_integrated_ompl_requests(bank, repo_root=repo)),
        scope=scope,
    )
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in selected:
        case_id = str(row["case_id"])
        arm_id = str(row["mechanism"])
        bank_id = str(row["task_id"]).split("_", 1)[0]
        shard_id = f"ompl::{case_id}::{arm_id}::{bank_id}::block::00"
        grouped.setdefault(shard_id, []).append(row)
    return {key: tuple(value) for key, value in grouped.items()}


def _ompl_records(
    requests: Sequence[Mapping[str, Any]], *, repo: Path
) -> Iterator[dict[str, Any]]:
    module = importlib.import_module(
        "inequality_mechanisms.experiments.v4.integrated_ompl"
    )
    seen: set[str] = set()
    for request in requests:
        result = module.run_integrated_ompl_request(request, repo_root=repo)
        digest = result.get("request_digest")
        if not isinstance(digest, str) or not digest or digest in seen:
            raise V4_6ArtifactError("integrated OMPL request identity changed")
        seen.add(digest)
        yield cast(dict[str, Any], result)
    if len(seen) != len(requests):
        raise V4_6ArtifactError("integrated OMPL request population changed")


def _aggregate_payloads(
    root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    identity: ProductionIdentity,
    mission_id: str,
    registered_root: str,
    calibration_report: Mapping[str, Any],
    ompl_attempts: int,
) -> tuple[dict[str, Any], dict[str, tuple[str, Any]]]:
    joined = list(
        iter_integrated_application_joined_rows(
            root, scope=scope, bank=bank, config=config
        )
    )
    summaries = {
        bank_id: summarize_integrated_bank(
            [row for row in joined if row["bank_id"] == bank_id]
        )
        for bank_id in ("neutral", "application")
    }
    trials = iter_integrated_application_trials(
        root, scope=scope, bank=bank, config=config
    )
    status_counts: Counter[str] = Counter()
    column_status_counts: dict[str, Counter[str]] = {
        column: Counter() for column in ("planning", "tracking", "force", "flow")
    }
    n_trials = 0
    for trial in trials:
        status = str(trial["status"])
        column = str(trial["column_id"])
        status_counts[status] += 1
        column_status_counts[column][status] += 1
        n_trials += 1
    task_bank = integrated_application_task_bank(bank, config, scope=scope)
    ompl_rows = list(
        iter_integrated_ompl_records(root, scope=scope, bank=bank, config=config)
    )
    if len(ompl_rows) != ompl_attempts:
        raise V4_6ArtifactError("integrated OMPL aggregate population changed")
    ompl_status_counts = Counter(
        str(row["worker"]["status"])
        for row in ompl_rows
        if isinstance(row.get("worker"), Mapping)
    )
    if sum(ompl_status_counts.values()) != ompl_attempts:
        raise V4_6ArtifactError("integrated OMPL worker status is missing")
    expected_ompl = int(task_bank["supplementary_ompl"]["expected_requests"])
    aggregate = {
        "schema_version": INTEGRATED_APPLICATION_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_cases": len(task_bank["case_ids"]),
        "n_case_tasks": task_bank["expected_case_tasks"],
        "n_envelopes": task_bank["expected_envelopes"],
        "n_trials": n_trials,
        "n_ompl_attempts": ompl_attempts,
        "policy_cells_per_envelope": 7,
        "status_counts": dict(sorted(status_counts.items())),
        "column_status_counts": {
            key: dict(sorted(value.items()))
            for key, value in column_status_counts.items()
        },
        "ompl_worker_status_counts": dict(sorted(ompl_status_counts.items())),
        "summary_paths": {
            key: f"summaries/{key}.json" for key in ("neutral", "application")
        },
    }
    expected_trials = int(task_bank["expected_trials"])
    decision = calibration_report.get("decision", calibration_report)
    if not isinstance(decision, Mapping):
        raise V4_6ArtifactError("integrated calibration report is invalid")
    validation = {
        "schema_version": INTEGRATED_APPLICATION_VALIDATION_SCHEMA,
        "scope": scope,
        "exact_population_complete": (
            len(joined) == int(task_bank["expected_case_tasks"])
            and n_trials == expected_trials
        ),
        "expected_case_tasks": task_bank["expected_case_tasks"],
        "observed_case_tasks": len(joined),
        "expected_envelopes": task_bank["expected_envelopes"],
        "observed_envelopes": n_trials // 7,
        "expected_trials": expected_trials,
        "observed_trials": n_trials,
        "observed_ompl_attempts": ompl_attempts,
        "expected_ompl_attempts": expected_ompl,
        "exact_ompl_population_complete": ompl_attempts == expected_ompl,
        "failed_or_unavailable_trials_retained": n_trials
        - sum(
            count
            for status, count in status_counts.items()
            if status in {"success", "ok", "finite", "unbounded"}
        ),
        "calibration_replay_matches_config": all(
            decision[key] == config[key]
            for key in ("grid_n", "edge_n_samples", "planning_resolution_status")
        ),
    }
    if not validation["exact_population_complete"]:
        raise V4_6ArtifactError("integrated package population is incomplete")
    if not validation["exact_ompl_population_complete"]:
        raise V4_6ArtifactError("integrated OMPL population is incomplete")
    source_lock = {
        "schema_version": "v4.6.integrated_application.source_lock.v1",
        "mission_id": mission_id,
        "registered_root": registered_root,
        "generation_source_revision": identity.source_revision,
        "calibration_source_revision": config["source_revision"],
        "task_bank_path": BANK_REL.as_posix(),
        "task_bank_digest": bank["sha256"],
        "evaluation_config_path": INTEGRATED_EVALUATION_REL.as_posix(),
        "evaluation_config_digest": integrated_evaluation_digest(config),
        "evaluation_defaults_path": INTEGRATED_EVALUATION_DEFAULTS_REL.as_posix(),
        "evaluation_defaults_sha256": config["defaults_sha256"],
        "calibration_source_path": INTEGRATED_CALIBRATION_REL.as_posix(),
        "calibration_sha256": config["calibration_sha256"],
        "flow_package_digest": config["flow_package_digest"],
    }
    selection = {
        "schema_version": INTEGRATED_APPLICATION_SELECTION_SCHEMA,
        "scope": scope,
        "task_bank_digest": identity.task_digest,
        "source_task_bank_digest": bank["sha256"],
        "config_digest": integrated_evaluation_digest(config),
        "case_ids": task_bank["case_ids"],
        "task_ids_by_bank": task_bank["task_ids_by_bank"],
        "raw_shards": task_bank["raw_shards"],
        "supplementary_ompl": task_bank["supplementary_ompl"],
    }
    payloads: dict[str, tuple[str, Any]] = {
        "metadata::aggregate": ("json", aggregate),
        "metadata::config": ("json", dict(config)),
        "metadata::environment": ("json", _environment_payload(config)),
        "metadata::identity": ("json", _identity_payload(identity)),
        "metadata::selection": ("json", selection),
        "metadata::source": ("json", source_lock),
        "metadata::summary::application": ("json", summaries["application"]),
        "metadata::summary::neutral": ("json", summaries["neutral"]),
        "metadata::task_bank": ("json", task_bank),
        "metadata::validation": ("json", validation),
    }
    return aggregate, payloads


def _readme_text(
    *, scope: str, aggregate: Mapping[str, Any], identity: ProductionIdentity
) -> str:
    return (
        f"# V4.6 integrated application {scope}\n\n"
        "This package retains the exact shared physical tasks across all three arms "
        "and all seven planning, tracking, force, and flow policy cells. Failed, "
        "unavailable, and boundary outcomes remain in the attempted population. "
        "Unit rate and effort budgets are scientific normalizations, not motor "
        "models. OMPL results are a separately labeled supplementary demonstration.\n\n"
        f"- arm/task envelopes: {aggregate['n_envelopes']}\n"
        f"- policy trials: {aggregate['n_trials']}\n"
        f"- supplementary OMPL attempts: {aggregate['n_ompl_attempts']}\n"
        f"- generation revision: `{identity.source_revision}`\n"
    )


def _bounded_package_files(root: Path) -> set[str]:
    actual: set[str] = set()
    stack = [root]
    entries = 0
    while stack:
        directory = stack.pop()
        try:
            stream = os.scandir(directory)
        except OSError as exc:
            raise V4_6ArtifactError("unable to inventory integrated package") from exc
        with stream:
            for entry in stream:
                entries += 1
                if entries > MAX_INTEGRATED_PACKAGE_ENTRIES:
                    raise V4_6ArtifactError("integrated package exceeds entry ceiling")
                path = Path(entry.path)
                if entry.is_symlink():
                    raise V4_6ArtifactError(f"symlink in integrated package: {path}")
                if entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                elif entry.is_file(follow_symlinks=False):
                    if path != root / "manifest.json":
                        actual.add(path.relative_to(root).as_posix())
                else:
                    raise V4_6ArtifactError("non-regular integrated package member")
    return actual


def _inventory(root: Path, shards: Mapping[str, str]) -> list[dict[str, Any]]:
    expected = {
        relative for shard_id, relative in shards.items() if shard_id != _FINAL_SHARD_ID
    } | {RESUME_LEDGER_NAME}
    actual = _bounded_package_files(root)
    if actual != expected:
        raise V4_6ArtifactError(
            "integrated package member mismatch: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )
    records: list[dict[str, Any]] = []
    for relative in sorted(actual):
        path = root / relative
        ceiling = _relative_ceiling(relative)
        byte_count = path.stat().st_size
        if byte_count > ceiling:
            raise V4_6ArtifactError(f"integrated member exceeds ceiling: {relative}")
        records.append(
            {
                "path": relative,
                "sha256": sha256_file(path, max_bytes=ceiling),
                "byte_count": byte_count,
            }
        )
    return records


def _write_declared_shard(
    root: Path,
    *,
    shard_id: str,
    relative: str,
    kind: str,
    payload: Any,
) -> int:
    temp = _record_pending(root, shard_id, relative)
    path = root / relative
    count = 1
    if kind == "json":
        _write_json_shard(path, payload, temp_path=temp)
    elif kind == "compact_json":
        _write_json_shard(
            path,
            payload,
            temp_path=temp,
            max_bytes=MAX_INTEGRATED_VIEW_BYTES,
            indent=None,
        )
    elif kind == "text":
        if not isinstance(payload, str):
            raise V4_6ArtifactError("integrated text payload is invalid")
        _write_text_shard(path, payload, temp_path=temp)
    elif kind == "gzip":
        count = _write_gzip_records(path, payload, temp_path=temp)
    elif kind == "bytes":
        if not isinstance(payload, bytes):
            raise V4_6ArtifactError("integrated binary payload is invalid")
        _write_bytes_shard(path, payload, temp_path=temp)
    else:
        raise V4_6ArtifactError(f"unknown integrated shard kind {kind!r}")
    _record_completed(root, shard_id, relative)
    return count


def _adopt_or_reset_pending(root: Path, *, plan: ResumeGenerationPlan) -> set[str]:
    completed = {item.shard_id for item in plan.completed_shards}
    pending = plan.pending_shard
    if pending is None:
        return completed
    target_exists = pending.path.is_file() and not pending.path.is_symlink()
    temp_exists = pending.temp_path.is_file() and not pending.temp_path.is_symlink()
    if target_exists:
        if temp_exists:
            if not os.path.samefile(pending.path, pending.temp_path):
                raise V4_6ArtifactError("pending target and temp differ")
            pending.temp_path.unlink()
        _record_completed(root, pending.shard_id, pending.relative_path)
        completed.add(pending.shard_id)
        return completed
    if temp_exists:
        pending.temp_path.unlink()
    _clear_pending(root)
    return completed


def iter_integrated_ompl_records(
    package_root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    """Read every separately labeled supplementary OMPL row."""
    root = Path(package_root)
    paths = _ompl_shards(bank, config, scope=scope)
    groups = _ompl_request_groups(bank, config=config, scope=scope, repo=REPO_ROOT)
    module = importlib.import_module(
        "inequality_mechanisms.experiments.v4.integrated_ompl"
    )
    seen: set[str] = set()
    for shard_id, relative in sorted(paths.items()):
        parts = shard_id.split("::")
        if len(parts) != 6:
            raise V4_6ArtifactError("integrated OMPL shard identity changed")
        _, case_id, arm_id, bank_id, block_label, block = parts
        if block_label != "block" or block != "00":
            raise V4_6ArtifactError("integrated OMPL block identity changed")
        observed: list[str] = []
        for row in _iter_gzip_records(root / relative, max_records=1_000):
            request = row.get("request")
            digest = row.get("request_digest")
            if (
                row.get("schema_version") != "v4.6.integrated_ompl_demonstration.v1"
                or not isinstance(request, Mapping)
                or request.get("case_id") != case_id
                or request.get("mechanism") != arm_id
                or not str(request.get("task_id", "")).startswith(f"{bank_id}_")
                or not isinstance(digest, str)
                or digest in seen
                or digest != module.request_digest(request)
            ):
                raise V4_6ArtifactError("stored integrated OMPL row changed")
            seen.add(digest)
            observed.append(digest)
            yield row
        expected = [str(module.request_digest(row)) for row in groups[shard_id]]
        if observed != expected:
            raise V4_6ArtifactError("stored integrated OMPL request order changed")


def _block_view_payload(
    root: Path,
    *,
    shard: IntegratedTaskShard,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    scope: str,
    identity: ProductionIdentity,
    mission_id: str,
) -> Mapping[str, Any]:
    module = importlib.import_module(
        "inequality_mechanisms.visualization.v4.integrated_application"
    )
    task_rows = {
        str(row["task_id"]): row
        for rows in _tasks_by_bank(bank).values()
        for row in rows
    }
    raw_path = root / shard.relative_path
    source_identity = {
        "scope": scope,
        "mission_id": mission_id,
        "source_git_revision": identity.source_revision,
        "config_digest": identity.config_digest,
        "bank_digest": identity.bank_digest,
        "task_digest": identity.task_digest,
        "campaign_id": identity.campaign_id,
        "calibration_sha256": config["calibration_sha256"],
        "raw_shard_sha256": sha256_file(raw_path, max_bytes=MAX_INTEGRATED_SHARD_BYTES),
    }
    envelopes = _validate_envelope_shard(
        _iter_gzip_records(raw_path),
        shard=shard,
        bank_digest=str(bank["sha256"]),
        config_digest=integrated_evaluation_digest(config),
        compact_flow=scope == "study",
    )
    payload = module.build_integrated_application_block_view(
        shard,
        task_rows=[task_rows[task_id] for task_id in shard.task_ids],
        envelopes=envelopes,
        source_identity=source_identity,
    )
    if not isinstance(payload, Mapping):
        raise V4_6ArtifactError("integrated block-view payload is invalid")
    return payload


def generate_integrated_application_package(
    *,
    scope: str,
    resume: bool = False,
    repo_root: Path | None = None,
    native_workers: int = 1,
    on_shard_complete: Callable[[str, int], None] | None = None,
) -> dict[str, Any]:
    """Generate or append-only resume one exact registered V4.6 package."""
    if scope not in _SCOPES:
        raise ValueError("integrated application scope must be smoke or study")
    if type(native_workers) is not int or not 1 <= native_workers <= MAX_NATIVE_WORKERS:
        raise ValueError(
            f"native worker count must be between 1 and {MAX_NATIVE_WORKERS}"
        )
    if scope != "study" and native_workers != 1:
        raise ValueError("parallel native workers require study scope")
    repo = REPO_ROOT if repo_root is None else Path(repo_root).resolve(strict=True)
    bank = load_integrated_task_bank(repo)
    if bank.get("sha256") != integrated_task_bank_digest(bank):
        raise V4_6ArtifactError("integrated task bank digest changed")
    config = load_integrated_evaluation(repo)
    decision = load_integrated_calibration_report(config, bank, repo_root=repo)
    calibration_report = {
        "schema_version": INTEGRATED_APPLICATION_CALIBRATION_SCHEMA,
        "raw_path": "calibration/raw.jsonl.gz",
        "raw_sha256": config["calibration_sha256"],
        "decision": decision,
    }
    inputs = integrated_application_campaign_inputs(bank, config, scope=scope)
    relative_root = _registered_root(scope).as_posix()
    destination = repo / relative_root
    shards = expected_integrated_application_shards(bank, config, scope=scope)
    ledger_path = destination / RESUME_LEDGER_NAME

    if resume and ledger_path.is_symlink():
        raise V4_6ArtifactError("integrated resume ledger may not be a symlink")
    if resume and not ledger_path.exists():
        initial_temp = destination / ".v4_pending" / "resume.json.initial"
        initialization = preflight_initialization_recovery(
            repo,
            registered_root=relative_root,
            inputs=inputs,
            initial_temp_relative_path=initial_temp.relative_to(destination).as_posix(),
            destination=destination,
        )
        if initialization.initial_temp is not None:
            if (
                initialization.initial_temp_sha256 is None
                or sha256_file(
                    initialization.initial_temp,
                    max_bytes=MAX_INTEGRATED_METADATA_BYTES,
                )
                != initialization.initial_temp_sha256
            ):
                raise V4_6ArtifactError("initial integrated transaction changed")
            initialization.initial_temp.unlink()
        identity = initialization.identity
        mission_id = initialization.mission_id
        _write_json_shard(
            ledger_path,
            _new_resume_payload(
                mission_id=mission_id,
                registered_root=relative_root,
                identity=identity,
                shards=shards,
            ),
            temp_path=initial_temp,
        )
        completed: set[str] = set()
    elif resume:
        identity = _resume_identity(destination, inputs)
        ledger = _load_resume(ledger_path)
        pending = ledger.get("pending_shard")
        recoverable: dict[str, str] = {}
        pending_digest: str | None = None
        if isinstance(pending, Mapping):
            pending_id = str(pending["shard_id"])
            pending_relative = str(pending["path"])
            target = destination / pending_relative
            temp = destination / str(pending["temp_path"])
            if target.is_file() and not target.is_symlink():
                recoverable[pending_id] = sha256_file(
                    target, max_bytes=_relative_ceiling(pending_relative)
                )
            if temp.is_file() and not temp.is_symlink():
                pending_digest = sha256_file(
                    temp, max_bytes=_relative_ceiling(pending_relative)
                )
        plan = preflight_resume_generation(
            repo,
            registered_root=relative_root,
            expected_identity=identity,
            expected_shards=shards,
            recoverable_shards=recoverable,
            pending_temp_sha256=pending_digest,
            destination=destination,
        )
        mission_id = plan.mission_id
        completed = _adopt_or_reset_pending(destination, plan=plan)
    else:
        fresh = preflight_fresh_generation(
            repo,
            registered_root=relative_root,
            inputs=inputs,
            destination=destination,
        )
        identity = fresh.identity
        mission_id = fresh.mission_id
        destination.mkdir(parents=True, exist_ok=False)
        _write_json_shard(
            ledger_path,
            _new_resume_payload(
                mission_id=mission_id,
                registered_root=relative_root,
                identity=identity,
                shards=shards,
            ),
            temp_path=destination / ".v4_pending" / "resume.json.initial",
        )
        completed = set()

    calibration_source = repo / INTEGRATED_CALIBRATION_REL
    if _CALIBRATION_RAW_SHARD_ID not in completed:
        raw_calibration = calibration_source.read_bytes()
        _write_declared_shard(
            destination,
            shard_id=_CALIBRATION_RAW_SHARD_ID,
            relative=shards[_CALIBRATION_RAW_SHARD_ID],
            kind="bytes",
            payload=raw_calibration,
        )
        completed.add(_CALIBRATION_RAW_SHARD_ID)
    if (
        sha256_file(
            destination / shards[_CALIBRATION_RAW_SHARD_ID],
            max_bytes=MAX_INTEGRATED_SHARD_BYTES,
        )
        != config["calibration_sha256"]
    ):
        raise V4_6ArtifactError("stored calibration bytes changed")
    if _CALIBRATION_REPORT_SHARD_ID not in completed:
        _write_declared_shard(
            destination,
            shard_id=_CALIBRATION_REPORT_SHARD_ID,
            relative=shards[_CALIBRATION_REPORT_SHARD_ID],
            kind="json",
            payload=calibration_report,
        )
        completed.add(_CALIBRATION_REPORT_SHARD_ID)

    task_rows = {
        str(row["task_id"]): row
        for rows in _tasks_by_bank(bank).values()
        for row in rows
    }
    realized = {
        case.case.case_id: case
        for case in realize_mounted_cases(load_frozen_v3_6d_registry(repo_root=repo))
    }
    native_shards = tuple(
        shard
        for shard in _raw_shards(bank, scope=scope)
        if shard.shard_id not in completed
    )
    if native_workers > 1:
        parallel = _write_parallel_native_cases(
            destination,
            realized,
            native_shards,
            task_rows,
            repo=repo,
            config=config,
            bank_digest=str(bank["sha256"]),
            native_workers=native_workers,
        )
        with closing(parallel):
            for shard_id, count in parallel:
                completed.add(shard_id)
                if on_shard_complete is not None:
                    on_shard_complete(shard_id, count)
    else:
        for case_id, case_shards in groupby(
            native_shards, key=lambda shard: shard.case_id
        ):
            group = tuple(case_shards)
            evaluator = _native_case_evaluator(
                realized[case_id],
                task_rows[group[0].task_ids[0]],
                bank_digest=str(bank["sha256"]),
                config=config,
            )
            for shard in group:
                count = _write_declared_shard(
                    destination,
                    shard_id=shard.shard_id,
                    relative=shards[shard.shard_id],
                    kind="gzip",
                    payload=_raw_records_for_shard(
                        evaluator, task_rows, shard, compact_flow=scope == "study"
                    ),
                )
                completed.add(shard.shard_id)
                if on_shard_complete is not None:
                    on_shard_complete(shard.shard_id, count)

    joined_ids = {shard_id for shard_id in shards if shard_id.startswith("joined::")}
    for shard_id in sorted(joined_ids - completed):
        _, case_id, bank_id = shard_id.split("::")
        count = _write_declared_shard(
            destination,
            shard_id=shard_id,
            relative=shards[shard_id],
            kind="gzip",
            payload=_joined_records_for_pair(
                destination,
                scope=scope,
                bank=bank,
                config=config,
                case_id=case_id,
                bank_id=bank_id,
            ),
        )
        completed.add(shard_id)
        if on_shard_complete is not None:
            on_shard_complete(shard_id, count)

    ompl_groups = _ompl_request_groups(bank, config=config, scope=scope, repo=repo)
    ompl_ids = set(_ompl_shards(bank, config, scope=scope))
    if set(ompl_groups) != ompl_ids:
        raise V4_6ArtifactError("integrated OMPL request topology changed")
    for shard_id in sorted(ompl_ids - completed):
        count = _write_declared_shard(
            destination,
            shard_id=shard_id,
            relative=shards[shard_id],
            kind="gzip",
            payload=_ompl_records(ompl_groups[shard_id], repo=repo),
        )
        completed.add(shard_id)
        if on_shard_complete is not None:
            on_shard_complete(shard_id, count)
    n_ompl_attempts = sum(
        1
        for _ in iter_integrated_ompl_records(
            destination, scope=scope, bank=bank, config=config
        )
    )
    if n_ompl_attempts != sum(len(value) for value in ompl_groups.values()):
        raise V4_6ArtifactError("stored integrated OMPL population changed")

    view_ids = set(_view_shards(bank, scope=scope))
    missing_views = view_ids - completed
    if missing_views:
        view_module = importlib.import_module(
            "inequality_mechanisms.visualization.v4.integrated_application"
        )
        static_payloads = {
            "view::asset::css": (
                "text",
                view_module.integrated_application_view_assets()[
                    "views/assets/integrated_application.css"
                ],
            ),
            "view::asset::js": (
                "text",
                view_module.integrated_application_view_assets()[
                    "views/assets/integrated_application.js"
                ],
            ),
            "view::index": (
                "text",
                view_module.integrated_application_view_index(bank, scope=scope),
            ),
        }
        for shard_id in sorted(set(static_payloads) & missing_views):
            kind, payload = static_payloads[shard_id]
            _write_declared_shard(
                destination,
                shard_id=shard_id,
                relative=shards[shard_id],
                kind=kind,
                payload=payload,
            )
            completed.add(shard_id)
        for shard in _raw_shards(bank, scope=scope):
            prefix = f"view::{shard.shard_id}"
            payload_id = f"{prefix}::payload"
            html_id = f"{prefix}::html"
            if {payload_id, html_id} <= completed:
                continue
            payload = _block_view_payload(
                destination,
                shard=shard,
                bank=bank,
                config=config,
                scope=scope,
                identity=identity,
                mission_id=mission_id,
            )
            if payload_id not in completed:
                _write_declared_shard(
                    destination,
                    shard_id=payload_id,
                    relative=shards[payload_id],
                    kind="compact_json",
                    payload=payload,
                )
                completed.add(payload_id)
            if html_id not in completed:
                _write_declared_shard(
                    destination,
                    shard_id=html_id,
                    relative=shards[html_id],
                    kind="text",
                    payload=view_module.integrated_application_block_html(payload),
                )
                completed.add(html_id)
        if not view_ids <= completed:
            raise V4_6ArtifactError("integrated stored-view shard bank changed")

    metadata_ids = {
        shard_id
        for shard_id in shards
        if shard_id.startswith("metadata::")
        and shard_id not in {_CALIBRATION_RAW_SHARD_ID, _CALIBRATION_REPORT_SHARD_ID}
    }
    missing_metadata = metadata_ids - completed
    if missing_metadata:
        aggregate, payloads = _aggregate_payloads(
            destination,
            scope=scope,
            bank=bank,
            config=config,
            identity=identity,
            mission_id=mission_id,
            registered_root=relative_root,
            calibration_report=calibration_report,
            ompl_attempts=n_ompl_attempts,
        )
        payloads["metadata::readme"] = (
            "text",
            _readme_text(scope=scope, aggregate=aggregate, identity=identity),
        )
        if set(payloads) != metadata_ids:
            raise V4_6ArtifactError("integrated metadata shard bank changed")
        for shard_id in sorted(missing_metadata):
            kind, payload = payloads[shard_id]
            _write_declared_shard(
                destination,
                shard_id=shard_id,
                relative=shards[shard_id],
                kind=kind,
                payload=payload,
            )
            completed.add(shard_id)

    final_plan = preflight_resume_generation(
        repo,
        registered_root=relative_root,
        expected_identity=identity,
        expected_shards=shards,
        destination=destination,
    )
    missing_final = {item.shard_id for item in final_plan.missing_shards}
    if missing_final != {_FINAL_SHARD_ID}:
        raise V4_6ArtifactError(
            f"integrated package cannot finalize with missing {missing_final}"
        )
    aggregate = _read_json(destination / "aggregate.json", label="integrated aggregate")
    if not isinstance(aggregate, Mapping):
        raise V4_6ArtifactError("integrated aggregate is invalid")
    inventory = _inventory(destination, shards)
    files_digest = inventory_digest(inventory)
    manifest = {
        "schema_version": INTEGRATED_APPLICATION_MANIFEST_SCHEMA,
        "package_schema_version": INTEGRATED_APPLICATION_PACKAGE_SCHEMA,
        "package": f"v4_6_integrated_application_{scope}",
        "scope": scope,
        "mission_id": mission_id,
        "registered_root": relative_root,
        "source_git_revision": identity.source_revision,
        "source_git_dirty": False,
        "production_identity": _identity_payload(identity),
        "config_digest": identity.config_digest,
        "source_bank_digest": identity.bank_digest,
        "task_bank_digest": identity.task_digest,
        "calibration_sha256": config["calibration_sha256"],
        "n_case_tasks": aggregate["n_case_tasks"],
        "n_envelopes": aggregate["n_envelopes"],
        "n_trials": aggregate["n_trials"],
        "n_ompl_attempts": aggregate["n_ompl_attempts"],
        "resume_ledger_status": "superseded_by_atomic_manifest",
        "n_files": len(inventory),
        "files": inventory,
        "files_digest": files_digest,
    }
    final_temp = destination / ".v4_pending" / "manifest.json.partial"
    _write_json_shard(destination / "manifest.json", manifest, temp_path=final_temp)
    return {
        "package": manifest["package"],
        "scope": scope,
        "output": str(destination),
        "source_git_revision": identity.source_revision,
        "files_digest": files_digest,
        "n_case_tasks": manifest["n_case_tasks"],
        "n_envelopes": manifest["n_envelopes"],
        "n_trials": manifest["n_trials"],
        "n_ompl_attempts": manifest["n_ompl_attempts"],
    }


__all__ = [
    "INTEGRATED_APPLICATION_AGGREGATE_SCHEMA",
    "INTEGRATED_APPLICATION_CALIBRATION_SCHEMA",
    "INTEGRATED_APPLICATION_ENVIRONMENT_SCHEMA",
    "INTEGRATED_APPLICATION_MANIFEST_SCHEMA",
    "INTEGRATED_APPLICATION_PACKAGE_SCHEMA",
    "INTEGRATED_APPLICATION_SELECTION_SCHEMA",
    "INTEGRATED_APPLICATION_TASK_BANK_SCHEMA",
    "INTEGRATED_APPLICATION_VALIDATION_SCHEMA",
    "MAX_INTEGRATED_JSONL_RECORD_BYTES",
    "MAX_INTEGRATED_METADATA_BYTES",
    "MAX_INTEGRATED_PACKAGE_ENTRIES",
    "MAX_INTEGRATED_SHARD_BYTES",
    "REPO_ROOT",
    "V4_6ArtifactError",
    "expected_integrated_application_shards",
    "generate_integrated_application_package",
    "integrated_application_campaign_inputs",
    "integrated_application_task_bank",
    "iter_integrated_application_envelopes",
    "iter_integrated_application_trial_summaries",
    "iter_integrated_application_joined_rows",
    "iter_integrated_application_trials",
    "iter_integrated_ompl_records",
]
