"""Append-only V4-406/407 tracking evidence writer.

The writer binds the prospective experiment matrix to one clean source
revision, writes deterministic per-case trajectory shards, and retains a
hash-checked resume journal.  ``manifest.json`` is the atomic completion
marker and is always the final evidence file created.
"""

from __future__ import annotations

import gzip
import math
import os
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    inventory_digest,
    read_json_text,
    sha256,
    strict_json,
)
from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    RESUME_SCHEMA,
    CampaignInputs,
    ProductionIdentity,
    ResumeGenerationPlan,
    preflight_finalized_duplicate_cleanup,
    preflight_fresh_generation,
    preflight_initialization_recovery,
    preflight_resume_generation,
)
from inequality_mechanisms.experiments.v4.velocity_tracking import (
    load_tracking_starts,
    run_tracking_scope,
    tracking_selection_record,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    MAX_TRACKING_JSONL_RECORD_BYTES,
    MAX_TRACKING_METADATA_BYTES,
    MAX_TRACKING_PACKAGE_ENTRIES,
    MAX_TRAJECTORY_SHARD_BYTES,
    TRACKING_SMOKE_ROOT,
    TRACKING_STUDY_ROOT,
    bounded_tracking_file_digest,
    load_velocity_tracking_experiment,
    read_bounded_tracking_text,
    tracking_experiment_digest,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
TRACKING_PACKAGE_SCHEMA = "v4.4.velocity.tracking.package.v1"
TRACKING_MANIFEST_SCHEMA = "v4.4.velocity.tracking.manifest.v1"
TRACKING_TASK_BANK_SCHEMA = "v4.4.velocity.tracking.task_bank.v1"
TRACKING_AGGREGATE_SCHEMA = "v4.4.velocity.tracking.aggregate.v1"
TRACKING_REFINEMENT_REPORT_SCHEMA = "v4.4.velocity.tracking.refinement_report.v1"
TRACKING_VALIDATION_SCHEMA = "v4.4.velocity.tracking.validation.v1"
_SCOPES = ("smoke", "study")
_FINAL_SHARD_ID = "final::manifest"


def _trajectory_tracking_shards(
    config: Mapping[str, Any], *, scope: str
) -> dict[str, str]:
    return {
        f"case::{case_id}::mechanism::{mechanism_id}": (
            f"cases/{case_id}/mechanisms/{mechanism_id}/runs.jsonl.gz"
        )
        for case_id in config[scope]["case_ids"]
        for mechanism_id in config["common"]["mechanisms"]
    }


def tracking_task_bank(config: Mapping[str, Any], *, scope: str) -> dict[str, Any]:
    """Return the outcome-independent task-bank identity for one scope."""
    if scope not in _SCOPES:
        raise ValueError("tracking scope must be smoke or study")
    scoped = config[scope]
    payload: dict[str, Any] = {
        "schema_version": TRACKING_TASK_BANK_SCHEMA,
        "scope": scope,
        "case_ids": list(scoped["case_ids"]),
        "grid_indices": [list(item) for item in scoped["grid_indices"]],
        "mechanisms": list(config["common"]["mechanisms"]),
        "modes": list(config["common"]["modes"]),
        "paths": list(config["common"]["paths"]),
        "policies": list(config["common"]["policies"]),
        "base_dt": config["common"]["base_dt"],
        "duration": config["common"]["duration"],
        "kp": config["common"]["kp"],
        "expected_base_runs": scoped["expected_base_runs"],
        "source": dict(config["source"]),
        "contract": dict(config["contract"]),
        "storage": dict(config["storage"]),
        "trajectory_shards": [
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(
                _trajectory_tracking_shards(config, scope=scope).items()
            )
        ],
    }
    if scope == "smoke":
        payload["policy_ids"] = list(scoped["policy_ids"])
    else:
        payload["refinement"] = dict(scoped["refinement"])
        payload["refinement_dt"] = list(config["common"]["refinement_dt"])
    return payload


def tracking_campaign_inputs(
    config: Mapping[str, Any], *, scope: str
) -> CampaignInputs:
    """Bind source, config, and task identities before outcomes exist."""
    bank = tracking_task_bank(config, scope=scope)
    return CampaignInputs(
        config_digest=tracking_experiment_digest(config),
        bank_digest=str(config["source"]["files_digest"]),
        task_digest=sha256(strict_json(bank, indent=None).encode("utf-8")),
        campaign_id=f"v4_4_velocity_tracking_{scope}_v1",
    )


def _registered_root(scope: str) -> Path:
    if scope == "smoke":
        return TRACKING_SMOKE_ROOT
    if scope == "study":
        return TRACKING_STUDY_ROOT
    raise ValueError("tracking scope must be smoke or study")


def _trajectory_run_count(config: Mapping[str, Any], *, scope: str) -> int:
    scoped = config[scope]
    denominator = len(scoped["case_ids"]) * len(config["common"]["mechanisms"])
    base = int(scoped["expected_base_runs"])
    if base % denominator:
        raise V4_4ArtifactError("tracking base matrix is not case-mechanism-shardable")
    total = base // denominator
    if scope == "study":
        refinement = int(scoped["refinement"]["expected_additional_runs"])
        if refinement % denominator:
            raise V4_4ArtifactError("tracking refinement matrix is not case-shardable")
        total += refinement // denominator
    return total


def expected_tracking_shards(
    config: Mapping[str, Any], *, scope: str
) -> dict[str, str]:
    """Freeze the complete append-only shard bank, including final marker."""
    shards = _trajectory_tracking_shards(config, scope=scope)
    metadata = {
        "metadata::aggregate": "aggregate.json",
        "metadata::config": "config.json",
        "metadata::failures": "failures.jsonl.gz",
        "metadata::index": "index.html",
        "metadata::identity": "production_identity.json",
        "metadata::readme": "README.md",
        "metadata::selection": "selection.json",
        "metadata::source": "source_lock.json",
        "metadata::summaries": "summaries.jsonl.gz",
        "metadata::task_bank": "task_bank.json",
        "metadata::validation": "validation.json",
    }
    if scope == "study":
        metadata["metadata::refinement"] = "refinement.json"
    shards.update(metadata)
    shards[_FINAL_SHARD_ID] = "manifest.json"
    return shards


def _atomic_temp(path: Path) -> Path:
    workspace = path.parent / ".v4_pending"
    return workspace / f"{path.name}.{uuid.uuid4().hex}.partial"


def _prepare_atomic(path: Path, *, temp_path: Path | None = None) -> Path:
    if path.exists() or path.is_symlink():
        raise V4_4ArtifactError(f"refusing to overwrite tracking shard {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _atomic_temp(path) if temp_path is None else temp_path
    if temp.exists() or temp.is_symlink():
        raise V4_4ArtifactError(f"tracking pending path is occupied: {temp}")
    temp.parent.mkdir(parents=True, exist_ok=True)
    return temp


def _publish_atomic(temp: Path, path: Path) -> None:
    """Publish without an overwrite race, then remove the private hard link."""
    try:
        os.link(temp, path)
    except FileExistsError as exc:
        raise V4_4ArtifactError(
            f"tracking shard appeared during write: {path}"
        ) from exc
    temp.unlink()


def _write_json_shard(
    path: Path,
    payload: Any,
    *,
    temp_path: Path | None = None,
    max_bytes: int = MAX_TRACKING_METADATA_BYTES,
) -> None:
    encoded = (strict_json(payload) + "\n").encode("utf-8")
    if len(encoded) > max_bytes:
        raise V4_4ArtifactError(
            f"tracking JSON shard exceeds frozen {max_bytes}-byte ceiling"
        )
    temp = _prepare_atomic(path, temp_path=temp_path)
    temp.write_bytes(encoded)
    _publish_atomic(temp, path)


def _write_text_shard(
    path: Path,
    text: str,
    *,
    temp_path: Path | None = None,
    max_bytes: int = MAX_TRACKING_METADATA_BYTES,
) -> None:
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        raise V4_4ArtifactError(
            f"tracking text shard exceeds frozen {max_bytes}-byte ceiling"
        )
    temp = _prepare_atomic(path, temp_path=temp_path)
    temp.write_bytes(encoded)
    _publish_atomic(temp, path)


def _write_gzip_records(
    path: Path,
    records: Iterable[Mapping[str, Any]],
    *,
    expected_count: int | None = None,
    temp_path: Path | None = None,
    max_bytes: int | None = None,
    max_record_bytes: int = MAX_TRACKING_JSONL_RECORD_BYTES,
) -> int:
    if max_record_bytes < 1:
        raise ValueError("tracking JSONL record bound must be positive")
    temp = _prepare_atomic(path, temp_path=temp_path)
    count = 0
    try:
        with (
            temp.open("xb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
        ):
            for record in records:
                encoded = (strict_json(record, indent=None) + "\n").encode("utf-8")
                if len(encoded) > max_record_bytes:
                    raise V4_4ArtifactError(
                        "tracking JSONL record exceeds frozen "
                        f"{max_record_bytes}-byte ceiling"
                    )
                stream.write(encoded)
                count += 1
        if expected_count is not None and count != expected_count:
            raise V4_4ArtifactError(
                f"tracking shard expected {expected_count} records, got {count}"
            )
        if max_bytes is not None and temp.stat().st_size > max_bytes:
            raise V4_4ArtifactError(
                f"tracking shard exceeds frozen {max_bytes}-byte ceiling"
            )
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)
    return count


def _atomic_replace_json(path: Path, payload: Any) -> None:
    """Replace only the writer-owned resume journal atomically."""
    temp = path.parent / ".v4_pending" / "resume.json.next"
    if temp.exists() or temp.is_symlink():
        raise V4_4ArtifactError(f"stale tracking journal transaction: {temp}")
    encoded = (strict_json(payload) + "\n").encode("utf-8")
    if len(encoded) > MAX_TRACKING_METADATA_BYTES:
        raise V4_4ArtifactError("tracking resume journal exceeds frozen byte ceiling")
    temp.parent.mkdir(parents=True, exist_ok=True)
    temp.write_bytes(encoded)
    os.replace(temp, path)


def _identity_payload(identity: ProductionIdentity) -> dict[str, str]:
    return asdict(identity)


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
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(shards.items())
        ],
        "completed_shards": [],
        "pending_shard": None,
    }


def _read_tracking_json(
    path: Path,
    *,
    max_bytes: int = MAX_TRACKING_METADATA_BYTES,
    label: str,
) -> Any:
    return read_json_text(
        read_bounded_tracking_text(path, max_bytes=max_bytes, label=label)
    )


def _load_resume(path: Path) -> dict[str, Any]:
    payload = _read_tracking_json(path, label="tracking resume journal")
    if not isinstance(payload, dict):
        raise V4_4ArtifactError("resume journal must be an object")
    return payload


def _relative_file_ceiling(
    relative_path: str,
    *,
    max_metadata_bytes: int = MAX_TRACKING_METADATA_BYTES,
    max_shard_bytes: int = MAX_TRAJECTORY_SHARD_BYTES,
) -> int:
    return (
        max_shard_bytes if relative_path.endswith(".jsonl.gz") else max_metadata_bytes
    )


def _bounded_digest(path: Path, *, max_bytes: int, label: str) -> str:
    digest, _size = bounded_tracking_file_digest(
        path,
        max_bytes=max_bytes,
        label=label,
    )
    return digest


def _pending_temp_relative(shard_id: str) -> str:
    digest = sha256(shard_id.encode("utf-8"))
    return f".v4_pending/{digest}.partial"


def _record_pending(root: Path, shard_id: str, relative_path: str) -> Path:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    if ledger.get("pending_shard") is not None:
        raise V4_4ArtifactError("tracking resume journal already has a pending shard")
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_4ArtifactError("resume completed_shards is invalid")
    if any(row.get("shard_id") == shard_id for row in completed):
        raise V4_4ArtifactError(f"tracking shard already completed: {shard_id}")
    temp_relative = _pending_temp_relative(shard_id)
    ledger["pending_shard"] = {
        "shard_id": shard_id,
        "path": relative_path,
        "temp_path": temp_relative,
    }
    _atomic_replace_json(ledger_path, ledger)
    return root / temp_relative


def _clear_pending(root: Path, shard_id: str, relative_path: str) -> None:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    expected = {
        "shard_id": shard_id,
        "path": relative_path,
        "temp_path": _pending_temp_relative(shard_id),
    }
    if ledger.get("pending_shard") != expected:
        raise V4_4ArtifactError("tracking pending shard identity changed")
    ledger["pending_shard"] = None
    _atomic_replace_json(ledger_path, ledger)


def _record_completed(root: Path, shard_id: str, relative_path: str) -> None:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_4ArtifactError("resume completed_shards is invalid")
    if any(row.get("shard_id") == shard_id for row in completed):
        raise V4_4ArtifactError(f"tracking shard already completed: {shard_id}")
    expected_pending = {
        "shard_id": shard_id,
        "path": relative_path,
        "temp_path": _pending_temp_relative(shard_id),
    }
    if ledger.get("pending_shard") != expected_pending:
        raise V4_4ArtifactError("tracking completion lacks matching pending intent")
    path = root / relative_path
    digest = _bounded_digest(
        path,
        max_bytes=_relative_file_ceiling(relative_path),
        label=f"completed tracking shard {shard_id}",
    )
    completed.append(
        {
            "shard_id": shard_id,
            "path": relative_path,
            "sha256": digest,
        }
    )
    ledger["completed_shards"] = sorted(completed, key=lambda row: str(row["shard_id"]))
    ledger["pending_shard"] = None
    _atomic_replace_json(ledger_path, ledger)


def _resume_identity(root: Path, inputs: CampaignInputs) -> ProductionIdentity:
    payload = _load_resume(root / RESUME_LEDGER_NAME)
    identity = payload.get("identity")
    if not isinstance(identity, Mapping) or not isinstance(
        identity.get("source_revision"), str
    ):
        raise V4_4ArtifactError("resume identity is missing source revision")
    return ProductionIdentity(
        source_revision=str(identity["source_revision"]),
        config_digest=inputs.config_digest,
        bank_digest=inputs.bank_digest,
        task_digest=inputs.task_digest,
        campaign_id=inputs.campaign_id,
    )


@dataclass(frozen=True, slots=True)
class _PendingInspection:
    recoverable_shards: Mapping[str, str]
    pending_temp_sha256: str | None
    pending_temp_valid: bool
    stale_transactions: tuple[tuple[Path, str], ...]


def _journal_transaction_path(root: Path) -> Path:
    return root / ".v4_pending" / "resume.json.next"


def _final_manifest_temp_path(root: Path) -> Path:
    return root / ".v4_pending" / "manifest.json.partial"


def _initial_resume_temp_path(root: Path) -> Path:
    return root / ".v4_pending" / "resume.json.initial"


def _metadata_shard_matches(
    path: Path,
    kind: str,
    payload: Any,
    *,
    max_file_bytes: int = MAX_TRAJECTORY_SHARD_BYTES,
    max_record_bytes: int = MAX_TRACKING_JSONL_RECORD_BYTES,
) -> bool:
    if max_file_bytes < 1 or max_record_bytes < 1:
        raise ValueError("tracking metadata byte ceilings must be positive")
    try:
        file_size = path.stat().st_size
        if not path.is_file() or path.is_symlink() or file_size > max_file_bytes:
            return False
        if kind == "json":
            expected = (strict_json(payload) + "\n").encode("utf-8")
            if len(expected) > max_file_bytes or file_size != len(expected):
                return False
            with path.open("rb") as stream:
                return stream.read(len(expected) + 1) == expected
        if kind == "text":
            if not isinstance(payload, str):
                return False
            expected = payload.encode("utf-8")
            if len(expected) > max_file_bytes or file_size != len(expected):
                return False
            with path.open("rb") as stream:
                return stream.read(len(expected) + 1) == expected
        if kind == "gzip":
            if not isinstance(payload, Sequence) or isinstance(payload, (str, bytes)):
                return False
            with gzip.open(path, "rb") as stream:
                for expected in payload:
                    expected_line = (strict_json(expected, indent=None) + "\n").encode(
                        "utf-8"
                    )
                    if len(expected_line) > max_record_bytes:
                        return False
                    line = stream.readline(len(expected_line) + 1)
                    if line != expected_line:
                        return False
                return stream.read(1) == b""
    except (EOFError, OSError, UnicodeError, ValueError):
        return False
    raise V4_4ArtifactError(f"unknown tracking metadata kind {kind}")


def _pending_shard_is_valid(
    path: Path,
    *,
    root: Path,
    shard_id: str,
    config: Mapping[str, Any],
    scope: str,
    identity: ProductionIdentity,
    mission_id: str,
    registered_root: str,
) -> bool:
    if shard_id.startswith("case::"):
        parts = shard_id.split("::")
        if len(parts) == 2:
            case_id = parts[1]
            mechanism_id = None
        elif len(parts) == 4 and parts[2] == "mechanism":
            case_id = parts[1]
            mechanism_id = parts[3]
        else:
            return False
        try:
            from inequality_mechanisms.audits.v4_4_tracking_artifact import (
                verify_v4_4_tracking_case_shard,
            )

            verify_v4_4_tracking_case_shard(
                path,
                config=config,
                scope=scope,
                case_id=case_id,
                mechanism_id=mechanism_id,
                deep=True,
            )
        except (OSError, ValueError):
            return False
        return True
    if not shard_id.startswith("metadata::"):
        return False
    try:
        aggregate, payloads = _metadata_payloads(
            root=root,
            config=config,
            scope=scope,
            identity=identity,
            mission_id=mission_id,
            registered_root=registered_root,
        )
    except (OSError, ValueError):
        return False
    payloads["metadata::readme"] = (
        "text",
        _readme_text(scope=scope, aggregate=aggregate, identity=identity),
    )
    payloads["metadata::index"] = (
        "text",
        _index_text(scope=scope, aggregate=aggregate),
    )
    if shard_id not in payloads:
        return False
    kind, payload = payloads[shard_id]
    max_file_bytes = int(
        config["storage"][
            "max_trajectory_shard_bytes" if kind == "gzip" else "max_metadata_bytes"
        ]
    )
    return _metadata_shard_matches(
        path,
        kind,
        payload,
        max_file_bytes=max_file_bytes,
        max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
    )


def _iter_case_records(
    root: Path,
    case_ids: Sequence[str],
    mechanism_ids: Sequence[str],
    *,
    expected_records_per_shard: int,
    max_record_bytes: int = MAX_TRACKING_JSONL_RECORD_BYTES,
) -> Iterator[dict[str, Any]]:
    from inequality_mechanisms.audits.v4_4_tracking_artifact import (
        _iter_counted_gzip,
    )

    for case_id in case_ids:
        for mechanism_id in mechanism_ids:
            path = (
                root / "cases" / case_id / "mechanisms" / mechanism_id / "runs.jsonl.gz"
            )
            for payload in _iter_counted_gzip(
                path,
                max_records=expected_records_per_shard,
                require_exact=True,
                max_record_bytes=max_record_bytes,
            ):
                yield dict(payload)


def _case_record_stream(
    *, scope: str, config_path: Path | None, case_id: str, mechanism_id: str
) -> Iterator[dict[str, Any]]:
    for result in run_tracking_scope(
        scope=scope,
        config_path=config_path,
        case_ids=(case_id,),
        mechanism_ids=(mechanism_id,),
    ):
        yield result.to_dict(include_steps=True)


def _summary_record(record: Mapping[str, Any]) -> dict[str, Any]:
    summary = dict(record)
    steps = summary.pop("steps", None)
    if not isinstance(steps, list):
        raise V4_4ArtifactError("tracking trajectory row is missing its step list")
    summary["retained_step_records"] = len(steps)
    return summary


def _refinement_key(record: Mapping[str, Any]) -> tuple[str, ...]:
    start = record["start_identity"]
    policy = record["policy"]
    if not isinstance(start, Mapping) or not isinstance(policy, Mapping):
        raise V4_4ArtifactError("tracking summary identity is invalid")
    grid = start["grid_index"]
    if not isinstance(grid, Sequence) or len(grid) != 2:
        raise V4_4ArtifactError("tracking refinement grid identity is invalid")
    return (
        str(start["case_id"]),
        str(start["q_sample_id"]),
        f"{int(grid[0])},{int(grid[1])}",
        str(record["mechanism_id"]),
        str(record["scaling_mode"]),
        str(record["path_id"]),
        str(policy["policy_id"]),
    )


def _refinement_report(
    summaries: Sequence[Mapping[str, Any]], config: Mapping[str, Any]
) -> dict[str, Any]:
    refinement = config["study"]["refinement"]
    grids = {tuple(int(value) for value in item) for item in refinement["grid_indices"]}
    modes = {str(item) for item in refinement["modes"]}
    paths = {str(item) for item in refinement["paths"]}
    expected_dt = (
        float(config["common"]["base_dt"]),
        *(float(item) for item in config["common"]["refinement_dt"]),
    )
    grouped: dict[tuple[str, ...], dict[float, Mapping[str, Any]]] = {}
    for record in summaries:
        start = record["start_identity"]
        if not isinstance(start, Mapping):
            raise V4_4ArtifactError("tracking start identity is invalid")
        grid = tuple(int(value) for value in start["grid_index"])
        if (
            grid not in grids
            or str(record["scaling_mode"]) not in modes
            or str(record["path_id"]) not in paths
        ):
            continue
        dt = float(record["dt"])
        if dt not in expected_dt:
            continue
        key = _refinement_key(record)
        if dt in grouped.setdefault(key, {}):
            raise V4_4ArtifactError("duplicate tracking refinement cell")
        grouped[key][dt] = record

    rows: list[dict[str, Any]] = []
    diverged = 0
    status_changed = 0
    roundoff_floor = 1e-12
    for key in sorted(grouped):
        samples = grouped[key]
        if set(samples) != set(expected_dt):
            raise V4_4ArtifactError("incomplete tracking refinement triplet")
        coarse, half, quarter = (samples[dt] for dt in expected_dt)
        final_x = []
        for record in (coarse, half, quarter):
            value = record["final_x"]
            if not isinstance(value, Sequence) or len(value) != 2:
                raise V4_4ArtifactError("tracking refinement final_x is invalid")
            final_x.append((float(value[0]), float(value[1])))
        coarse_half = math.dist(final_x[0], final_x[1])
        half_quarter = math.dist(final_x[1], final_x[2])
        ratio = None if half_quarter <= roundoff_floor else coarse_half / half_quarter
        codes = [str(item["failure_code"]) for item in (coarse, half, quarter)]
        stable = len(set(codes)) == 1
        nonincreasing = half_quarter <= coarse_half + roundoff_floor
        if not stable:
            classification = "inconclusive_status_changed"
            status_changed += 1
        elif nonincreasing:
            classification = "stable_nonincreasing_endpoint_change"
        else:
            classification = "refinement_diverged"
            diverged += 1
        rows.append(
            {
                "identity": {
                    "case_id": key[0],
                    "q_sample_id": key[1],
                    "grid_index": [int(value) for value in key[2].split(",")],
                    "mechanism_id": key[3],
                    "scaling_mode": key[4],
                    "path_id": key[5],
                    "policy_id": key[6],
                },
                "run_ids": [str(item["run_id"]) for item in (coarse, half, quarter)],
                "dt": list(expected_dt),
                "failure_codes": codes,
                "failure_status_stable": stable,
                "endpoint_x_coarse_half": coarse_half,
                "endpoint_x_half_quarter": half_quarter,
                "successive_error_ratio": ratio,
                "endpoint_change_nonincreasing": nonincreasing,
                "classification": classification,
                "rms_cartesian_error": [
                    float(item["metrics"]["rms_cartesian_error"])
                    for item in (coarse, half, quarter)
                ],
                "terminal_time": [
                    float(item["final_t"]) for item in (coarse, half, quarter)
                ],
            }
        )
    expected = int(refinement["expected_additional_runs"]) // 2
    if len(rows) != expected:
        raise V4_4ArtifactError(
            f"expected {expected} refinement triplets, got {len(rows)}"
        )
    return {
        "schema_version": TRACKING_REFINEMENT_REPORT_SCHEMA,
        "criterion": {
            "endpoint_change": "successive_halving_must_be_nonincreasing",
            "roundoff_floor": roundoff_floor,
            "status_change": "inconclusive_not_forced_to_common_success",
        },
        "n_triplets": len(rows),
        "n_refinement_diverged": diverged,
        "n_status_changed": status_changed,
        "records": rows,
    }


def _aggregate_records(
    summaries: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    scope: str,
) -> dict[str, Any]:
    expected = int(config[scope]["expected_base_runs"])
    if scope == "study":
        expected += int(config[scope]["refinement"]["expected_additional_runs"])
    if len(summaries) != expected:
        raise V4_4ArtifactError(
            f"tracking aggregate expected {expected} rows, got {len(summaries)}"
        )
    run_ids = [str(record["run_id"]) for record in summaries]
    if len(set(run_ids)) != len(run_ids):
        raise V4_4ArtifactError("tracking run ids are not unique")
    failures = Counter(str(record["failure_code"]) for record in summaries)
    mechanisms = Counter(str(record["mechanism_id"]) for record in summaries)
    modes = Counter(str(record["scaling_mode"]) for record in summaries)
    policies = Counter(str(record["policy"]["policy_id"]) for record in summaries)
    metric_names = (
        tuple(str(key) for key in summaries[0]["metrics"]) if summaries else ()
    )
    base_dt = float(config["common"]["base_dt"])
    grouped: dict[tuple[str, str, float, str, str, str], list[Mapping[str, Any]]] = {}
    for record in summaries:
        dt = float(record["dt"])
        role = "base" if math.isclose(dt, base_dt, abs_tol=1e-15) else "refinement"
        policy = record["policy"]
        if not isinstance(policy, Mapping):
            raise V4_4ArtifactError("tracking aggregate policy is invalid")
        key = (
            role,
            str(record["scaling_mode"]),
            dt,
            str(record["mechanism_id"]),
            str(record["path_id"]),
            str(policy["policy_id"]),
        )
        grouped.setdefault(key, []).append(record)
    metric_strata: list[dict[str, Any]] = []
    for key in sorted(grouped):
        records = grouped[key]
        completed_records = [
            record for record in records if record["failure_code"] == "ok"
        ]
        completed_metrics: dict[str, dict[str, float]] | None = None
        if completed_records:
            completed_metrics = {}
            for name in metric_names:
                values = [
                    float(record["metrics"][name]) for record in completed_records
                ]
                if not all(math.isfinite(value) for value in values):
                    raise V4_4ArtifactError(f"nonfinite tracking metric {name}")
                completed_metrics[name] = {
                    "mean": sum(values) / len(values),
                    "maximum": max(values),
                }
        metric_strata.append(
            {
                "population_role": "unconditional_per_mechanism_status_and_survivors",
                "matrix_role": key[0],
                "scaling_mode": key[1],
                "scientific_role": (
                    "primary_same_physical_task"
                    if key[0] == "base" and key[1] == "common_physical"
                    else "secondary_capability_normalized"
                    if key[0] == "base"
                    else "numerical_refinement"
                ),
                "dt": key[2],
                "mechanism_id": key[3],
                "path_id": key[4],
                "policy_id": key[5],
                "n_runs": len(records),
                "n_completed_ok": len(completed_records),
                "n_typed_terminal_outcomes": len(records) - len(completed_records),
                "failure_code_counts": dict(
                    sorted(Counter(str(row["failure_code"]) for row in records).items())
                ),
                "completed_ok_metric_population": (
                    "full-duration completed runs only; typed terminal outcomes "
                    "remain in the denominator and failure counts"
                ),
                "completed_ok_metrics": completed_metrics,
            }
        )
    mechanism_order = tuple(str(item) for item in config["common"]["mechanisms"])
    paired_cells: dict[
        tuple[str, str, float, str, str, str, str, int, int],
        dict[str, Mapping[str, Any]],
    ] = {}
    for record in summaries:
        if record["scaling_mode"] != "common_physical":
            continue
        start = record["start_identity"]
        policy = record["policy"]
        if not isinstance(start, Mapping) or not isinstance(policy, Mapping):
            raise V4_4ArtifactError("tracking paired aggregate identity is invalid")
        grid = start.get("grid_index")
        if not isinstance(grid, Sequence) or len(grid) != 2:
            raise V4_4ArtifactError("tracking paired aggregate grid is invalid")
        dt = float(record["dt"])
        role = "base" if math.isclose(dt, base_dt, abs_tol=1e-15) else "refinement"
        paired_key = (
            role,
            str(record["scaling_mode"]),
            dt,
            str(record["path_id"]),
            str(policy["policy_id"]),
            str(start["case_id"]),
            str(start["q_sample_id"]),
            int(grid[0]),
            int(grid[1]),
        )
        mechanism_id = str(record["mechanism_id"])
        cell = paired_cells.setdefault(paired_key, {})
        if mechanism_id in cell:
            raise V4_4ArtifactError("duplicate tracking paired mechanism cell")
        cell[mechanism_id] = record
    expected_mechanisms = set(mechanism_order)
    paired_by_stratum: dict[
        tuple[str, str, float, str, str],
        list[dict[str, Mapping[str, Any]]],
    ] = {}
    for paired_key, cell in paired_cells.items():
        if set(cell) != expected_mechanisms:
            raise V4_4ArtifactError("tracking paired cell lacks an exact arm triplet")
        paired_by_stratum.setdefault(paired_key[:5], []).append(cell)
    paired_strata: list[dict[str, Any]] = []
    for stratum_key in sorted(paired_by_stratum):
        cells = paired_by_stratum[stratum_key]
        common_success = [
            cell
            for cell in cells
            if all(
                cell[mechanism]["failure_code"] == "ok" for mechanism in mechanism_order
            )
        ]
        pattern_counts: Counter[tuple[str, ...]] = Counter(
            tuple(str(cell[mechanism]["failure_code"]) for mechanism in mechanism_order)
            for cell in cells
        )
        common_metrics: dict[str, dict[str, dict[str, float]]] | None = None
        if common_success:
            common_metrics = {}
            for mechanism in mechanism_order:
                mechanism_metrics: dict[str, dict[str, float]] = {}
                for name in metric_names:
                    values = [
                        float(cell[mechanism]["metrics"][name])
                        for cell in common_success
                    ]
                    if not all(math.isfinite(value) for value in values):
                        raise V4_4ArtifactError(f"nonfinite paired metric {name}")
                    mechanism_metrics[name] = {
                        "mean": sum(values) / len(values),
                        "maximum": max(values),
                    }
                common_metrics[mechanism] = mechanism_metrics
        paired_strata.append(
            {
                "population_role": "exact_common_success_paired_arm_comparison",
                "matrix_role": stratum_key[0],
                "scaling_mode": stratum_key[1],
                "scientific_role": (
                    "primary_same_physical_task"
                    if stratum_key[0] == "base" and stratum_key[1] == "common_physical"
                    else "secondary_capability_normalized"
                    if stratum_key[0] == "base"
                    else "numerical_refinement"
                ),
                "dt": stratum_key[2],
                "path_id": stratum_key[3],
                "policy_id": stratum_key[4],
                "mechanism_order": list(mechanism_order),
                "n_paired_tasks": len(cells),
                "n_common_success": len(common_success),
                "n_excluded_noncommon_success": len(cells) - len(common_success),
                "outcome_pattern_counts": [
                    {
                        "failure_codes_by_mechanism": {
                            mechanism: pattern[index]
                            for index, mechanism in enumerate(mechanism_order)
                        },
                        "count": count,
                    }
                    for pattern, count in sorted(pattern_counts.items())
                ],
                "common_success_population": (
                    "exact shared case/q/grid/mode/path/policy/dt tasks for which "
                    "all declared mechanisms completed the full duration"
                ),
                "common_success_metrics_by_mechanism": common_metrics,
            }
        )
    return {
        "schema_version": TRACKING_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_runs": len(summaries),
        "n_completed_ok": failures.get("ok", 0),
        "n_typed_terminal_outcomes": len(summaries) - failures.get("ok", 0),
        "failure_code_counts": dict(sorted(failures.items())),
        "mechanism_counts": dict(sorted(mechanisms.items())),
        "scaling_mode_counts": dict(sorted(modes.items())),
        "policy_counts": dict(sorted(policies.items())),
        "retained_step_records": sum(
            int(record["retained_step_records"]) for record in summaries
        ),
        "metric_aggregation_contract": (
            "never_pool_scaling_modes_or timesteps; unconditional per-mechanism "
            "status strata are separate from exact common-physical common-success "
            "paired strata; capability-normalized trajectories are never paired"
        ),
        "metric_strata": metric_strata,
        "paired_common_success_strata": paired_strata,
    }


def _metadata_payloads(
    *,
    root: Path,
    config: Mapping[str, Any],
    scope: str,
    identity: ProductionIdentity,
    mission_id: str,
    registered_root: str,
) -> tuple[dict[str, Any], dict[str, tuple[str, Any]]]:
    case_ids = tuple(str(item) for item in config[scope]["case_ids"])
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    summaries = [
        _summary_record(record)
        for record in _iter_case_records(
            root,
            case_ids,
            mechanisms,
            expected_records_per_shard=_trajectory_run_count(config, scope=scope),
            max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
        )
    ]
    aggregate = _aggregate_records(summaries, config=config, scope=scope)
    failures = [record for record in summaries if record["failure_code"] != "ok"]
    grids = tuple(
        (int(item[0]), int(item[1])) for item in config[scope]["grid_indices"]
    )
    starts = load_tracking_starts(case_ids, grids)
    selection = tracking_selection_record(config, scope=scope, starts=starts)
    task_bank = tracking_task_bank(config, scope=scope)
    identity_payload = {
        "mission_id": mission_id,
        "registered_root": registered_root,
        "production_identity": _identity_payload(identity),
    }
    validation: dict[str, Any] = {
        "schema_version": TRACKING_VALIDATION_SCHEMA,
        "scope": scope,
        "expected_runs": aggregate["n_runs"],
        "observed_runs": len(summaries),
        "unique_run_ids": len({record["run_id"] for record in summaries}),
        "n_typed_terminal_outcomes": len(failures),
        "n_silent_drops": 0,
        "all_declared_cases_present": len(case_ids),
        "raw_trajectory_rows_equal_summary_rows": True,
        "source_lock": dict(config["source"]),
        **identity_payload,
    }
    if scope == "study":
        refinement_report = _refinement_report(summaries, config)
        validation["refinement"] = {
            key: refinement_report[key]
            for key in (
                "n_triplets",
                "n_refinement_diverged",
                "n_status_changed",
            )
        }
    else:
        refinement_report = None
    payloads: dict[str, tuple[str, Any]] = {
        "metadata::aggregate": ("json", aggregate),
        "metadata::config": ("json", dict(config)),
        "metadata::failures": ("gzip", failures),
        "metadata::identity": ("json", identity_payload),
        "metadata::selection": ("json", selection),
        "metadata::source": (
            "json",
            {
                "source": dict(config["source"]),
                "contracts": dict(config["contract"]),
                **identity_payload,
            },
        ),
        "metadata::summaries": ("gzip", summaries),
        "metadata::task_bank": ("json", task_bank),
        "metadata::validation": ("json", validation),
    }
    if refinement_report is not None:
        payloads["metadata::refinement"] = ("json", refinement_report)
    return aggregate, payloads


def _readme_text(
    *, scope: str, aggregate: Mapping[str, Any], identity: ProductionIdentity
) -> str:
    return (
        f"# V4.4 velocity tracking {scope}\n\n"
        "Stateful Cartesian tracking on retained mounted U -> Q -> X branches. "
        "All attempted outcomes, including boundary exits and solver failures, "
        "are retained. Normalized actuator rates are comparison coordinates, "
        "not hardware motor ratings.\n\n"
        f"- runs: {aggregate['n_runs']}\n"
        f"- retained step records: {aggregate['retained_step_records']}\n"
        f"- typed terminal outcomes: {aggregate['n_typed_terminal_outcomes']}\n"
        f"- generation revision: `{identity.source_revision}`\n"
    )


def _index_text(*, scope: str, aggregate: Mapping[str, Any]) -> str:
    counts = "".join(
        f"<li><code>{code}</code>: {count}</li>"
        for code, count in aggregate["failure_code_counts"].items()
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>V4.4 tracking {scope}</title></head><body>"
        f"<h1>V4.4 velocity tracking {scope}</h1>"
        f"<p>Runs: {aggregate['n_runs']}; retained steps: "
        f"{aggregate['retained_step_records']}.</p>"
        f"<h2>Terminal outcomes</h2><ul>{counts}</ul>"
        "<p><a href='aggregate.json'>aggregate</a> · "
        "<a href='validation.json'>validation</a> · "
        "<a href='selection.json'>selection</a></p></body></html>\n"
    )


def _bounded_package_files(root: Path, *, max_entries: int) -> set[str]:
    if max_entries < 1:
        raise ValueError("tracking package entry ceiling must be positive")
    actual: set[str] = set()
    stack = [root]
    entries = 0
    try:
        while stack:
            directory = stack.pop()
            with os.scandir(directory) as stream:
                for entry in stream:
                    entries += 1
                    if entries > max_entries:
                        raise V4_4ArtifactError(
                            "tracking package exceeds the frozen entry ceiling"
                        )
                    path = Path(entry.path)
                    if entry.is_symlink():
                        raise V4_4ArtifactError(f"symlink in tracking package: {path}")
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        if path != root / "manifest.json":
                            actual.add(path.relative_to(root).as_posix())
                    else:
                        raise V4_4ArtifactError(
                            f"non-regular member in tracking package: {path}"
                        )
    except OSError as exc:
        raise V4_4ArtifactError("unable to inventory tracking package") from exc
    return actual


def _inventory(
    root: Path,
    expected_shards: Mapping[str, str],
    *,
    max_metadata_bytes: int = MAX_TRACKING_METADATA_BYTES,
    max_shard_bytes: int = MAX_TRAJECTORY_SHARD_BYTES,
    max_entries: int = MAX_TRACKING_PACKAGE_ENTRIES,
) -> list[dict[str, Any]]:
    expected = {
        relative
        for shard_id, relative in expected_shards.items()
        if shard_id != _FINAL_SHARD_ID
    } | {RESUME_LEDGER_NAME}
    actual = _bounded_package_files(root, max_entries=max_entries)
    if actual != expected:
        raise V4_4ArtifactError(
            "tracking package member mismatch: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )
    gzip_shards = {relative for relative in expected if relative.endswith(".jsonl.gz")}
    records: list[dict[str, Any]] = []
    for relative in sorted(actual):
        ceiling = max_shard_bytes if relative in gzip_shards else max_metadata_bytes
        digest, byte_count = bounded_tracking_file_digest(
            root / relative,
            max_bytes=ceiling,
            label=f"tracking package member {relative}",
        )
        records.append({"path": relative, "sha256": digest, "byte_count": byte_count})
    return records


def _validated_case_records(
    *,
    scope: str,
    config_path: Path | None,
    case_id: str,
    mechanism_id: str,
) -> Iterator[dict[str, Any]]:
    seen: set[str] = set()
    for record in _case_record_stream(
        scope=scope,
        config_path=config_path,
        case_id=case_id,
        mechanism_id=mechanism_id,
    ):
        start = record.get("start_identity")
        run_id = record.get("run_id")
        if not isinstance(start, Mapping) or start.get("case_id") != case_id:
            raise V4_4ArtifactError("tracking shard contains a foreign case identity")
        if record.get("mechanism_id") != mechanism_id:
            raise V4_4ArtifactError(
                "tracking shard contains a foreign mechanism identity"
            )
        if not isinstance(run_id, str) or not run_id or run_id in seen:
            raise V4_4ArtifactError("tracking case shard has duplicate run identity")
        seen.add(run_id)
        yield record


def _safe_pending_member(root: Path, value: Any, *, label: str) -> Path:
    if not isinstance(value, str) or not value:
        raise V4_4ArtifactError(f"{label} must be a nonempty relative path")
    relative = Path(value)
    if relative.is_absolute() or relative.as_posix() != value or ".." in relative.parts:
        raise V4_4ArtifactError(f"{label} is not a canonical relative path")
    path = root / relative
    current = root
    for component in relative.parts:
        current = current / component
        if current.is_symlink():
            raise V4_4ArtifactError(f"{label} contains a symlink component")
    try:
        path.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise V4_4ArtifactError(f"{label} escapes the tracking package") from exc
    return path


def _inspect_pending_recovery(
    *,
    root: Path,
    config: Mapping[str, Any],
    scope: str,
    identity: ProductionIdentity,
    registered_root: str,
) -> _PendingInspection:
    """Read-only validation of the one shard intent durably journaled pre-write."""
    ledger = _load_resume(root / RESUME_LEDGER_NAME)
    mission_id = ledger.get("mission_id")
    if not isinstance(mission_id, str) or not mission_id:
        raise V4_4ArtifactError("resume journal mission identity is invalid")
    stale_transactions: list[tuple[Path, str]] = []
    for stale_relative in (
        ".v4_pending/resume.json.next",
        ".v4_pending/resume.json.initial",
        ".v4_pending/manifest.json.partial",
    ):
        stale = _safe_pending_member(
            root, stale_relative, label="stale writer transaction"
        )
        if stale.exists() or stale.is_symlink():
            if not stale.is_file() or stale.is_symlink():
                raise V4_4ArtifactError(
                    "stale writer transaction is not a regular file"
                )
            stale_transactions.append(
                (
                    stale,
                    _bounded_digest(
                        stale,
                        max_bytes=int(config["storage"]["max_metadata_bytes"]),
                        label="stale tracking writer transaction",
                    ),
                )
            )

    pending = ledger.get("pending_shard")
    if pending is None:
        return _PendingInspection({}, None, False, tuple(stale_transactions))
    if not isinstance(pending, Mapping) or set(pending) != {
        "shard_id",
        "path",
        "temp_path",
    }:
        raise V4_4ArtifactError("resume journal pending_shard is invalid")
    shard_id = pending.get("shard_id")
    if not isinstance(shard_id, str) or not shard_id:
        raise V4_4ArtifactError("resume journal pending shard id is invalid")
    target = _safe_pending_member(root, pending.get("path"), label="pending target")
    temp = _safe_pending_member(root, pending.get("temp_path"), label="pending temp")
    pending_max_bytes = _relative_file_ceiling(
        str(pending["path"]),
        max_metadata_bytes=int(config["storage"]["max_metadata_bytes"]),
        max_shard_bytes=int(config["storage"]["max_trajectory_shard_bytes"]),
    )
    recoverable: dict[str, str] = {}
    if target.exists() or target.is_symlink():
        if not target.is_file() or target.is_symlink():
            raise V4_4ArtifactError("pending target is not a regular file")
        if not _pending_shard_is_valid(
            target,
            root=root,
            shard_id=shard_id,
            config=config,
            scope=scope,
            identity=identity,
            mission_id=mission_id,
            registered_root=registered_root,
        ):
            raise V4_4ArtifactError(
                "published pending shard failed exhaustive recovery validation"
            )
        recoverable[shard_id] = _bounded_digest(
            target,
            max_bytes=pending_max_bytes,
            label=f"published pending tracking shard {shard_id}",
        )

    temp_digest: str | None = None
    temp_valid = False
    if temp.exists() or temp.is_symlink():
        if not temp.is_file() or temp.is_symlink():
            raise V4_4ArtifactError("pending temp is not a regular file")
        temp_digest = _bounded_digest(
            temp,
            max_bytes=pending_max_bytes,
            label=f"pending tracking temp {shard_id}",
        )
        temp_valid = _pending_shard_is_valid(
            temp,
            root=root,
            shard_id=shard_id,
            config=config,
            scope=scope,
            identity=identity,
            mission_id=mission_id,
            registered_root=registered_root,
        )
        if recoverable and temp_valid and temp_digest != recoverable[shard_id]:
            raise V4_4ArtifactError(
                "published pending shard and complete temp have different bytes"
            )
    return _PendingInspection(
        recoverable,
        temp_digest,
        temp_valid,
        tuple(stale_transactions),
    )


def _adopt_or_reset_pending(
    root: Path,
    *,
    plan: ResumeGenerationPlan,
    inspection: _PendingInspection,
) -> set[str]:
    """Apply a guard-verified recovery before any new generation work."""
    completed = {item.shard_id for item in plan.completed_shards}
    for stale, expected_digest in inspection.stale_transactions:
        if (
            _bounded_digest(
                stale,
                max_bytes=MAX_TRACKING_METADATA_BYTES,
                label="stale tracking writer transaction",
            )
            != expected_digest
        ):
            raise V4_4ArtifactError("stale writer transaction changed after preflight")
        stale.unlink()
    pending = plan.pending_shard
    if pending is None:
        return completed
    recovered = {item.shard_id: item for item in plan.recovered_shards}
    pending_ceiling = _relative_file_ceiling(pending.relative_path)
    if pending.shard_id in recovered:
        if (
            _bounded_digest(
                pending.path,
                max_bytes=pending_ceiling,
                label=f"recovered tracking shard {pending.shard_id}",
            )
            != recovered[pending.shard_id].sha256
        ):
            raise V4_4ArtifactError("recovered shard changed before journal adoption")
        if pending.temp_path.exists():
            if (
                pending.temp_sha256 is None
                or _bounded_digest(
                    pending.temp_path,
                    max_bytes=pending_ceiling,
                    label=f"pending tracking temp {pending.shard_id}",
                )
                != pending.temp_sha256
            ):
                raise V4_4ArtifactError("pending temp changed before duplicate cleanup")
            pending.temp_path.unlink()
        _record_completed(root, pending.shard_id, pending.relative_path)
        completed.add(pending.shard_id)
        return completed
    if pending.temp_path.exists():
        if (
            pending.temp_sha256 is None
            or _bounded_digest(
                pending.temp_path,
                max_bytes=pending_ceiling,
                label=f"pending tracking temp {pending.shard_id}",
            )
            != pending.temp_sha256
        ):
            raise V4_4ArtifactError("pending temp changed before recovery")
        if inspection.pending_temp_valid:
            _publish_atomic(pending.temp_path, pending.path)
            _record_completed(root, pending.shard_id, pending.relative_path)
            completed.add(pending.shard_id)
            return completed
        pending.temp_path.unlink()
    _clear_pending(root, pending.shard_id, pending.relative_path)
    return completed


def generate_velocity_tracking_package(
    *,
    scope: str,
    config_path: Path | None = None,
    resume: bool = False,
    repo_root: Path | None = None,
    on_case_complete: Callable[[str, int], None] | None = None,
) -> dict[str, Any]:
    """Generate or resume one exact tracking package and finalize it once."""
    if scope not in _SCOPES:
        raise ValueError("tracking scope must be smoke or study")
    repo = REPO_ROOT if repo_root is None else Path(repo_root)
    repo = repo.expanduser().resolve(strict=True)
    resolved_config = config_path
    if resolved_config is not None and not resolved_config.is_absolute():
        resolved_config = repo / resolved_config
    config = load_velocity_tracking_experiment(resolved_config, repo_root=repo)
    inputs = tracking_campaign_inputs(config, scope=scope)
    relative_root = _registered_root(scope).as_posix()
    destination = repo / relative_root
    shards = expected_tracking_shards(config, scope=scope)
    ledger_path = destination / RESUME_LEDGER_NAME

    if resume and ledger_path.is_symlink():
        raise V4_4ArtifactError("tracking resume ledger may not be a symlink")
    if resume and not ledger_path.exists():
        initial_relative = (
            _initial_resume_temp_path(destination).relative_to(destination).as_posix()
        )
        initialization = preflight_initialization_recovery(
            repo,
            registered_root=relative_root,
            inputs=inputs,
            initial_temp_relative_path=initial_relative,
            destination=destination,
        )
        if initialization.initial_temp is not None:
            if (
                initialization.initial_temp_sha256 is None
                or _bounded_digest(
                    initialization.initial_temp,
                    max_bytes=int(config["storage"]["max_metadata_bytes"]),
                    label="initial tracking resume transaction",
                )
                != initialization.initial_temp_sha256
            ):
                raise V4_4ArtifactError(
                    "initial resume transaction changed after preflight"
                )
            initialization.initial_temp.unlink()
        identity = initialization.identity
        mission_id = initialization.mission_id
        ledger = _new_resume_payload(
            mission_id=mission_id,
            registered_root=relative_root,
            identity=identity,
            shards=shards,
        )
        _write_json_shard(
            ledger_path,
            ledger,
            temp_path=_initial_resume_temp_path(destination),
            max_bytes=int(config["storage"]["max_metadata_bytes"]),
        )
        completed: set[str] = set()
    elif resume:
        identity = _resume_identity(destination, inputs)
        manifest_path = destination / "manifest.json"
        final_temp = _final_manifest_temp_path(destination)
        if manifest_path.exists() or manifest_path.is_symlink():
            manifest_payload = _read_tracking_json(
                manifest_path,
                max_bytes=int(config["storage"]["max_metadata_bytes"]),
                label="interrupted tracking manifest",
            )
            if (
                not isinstance(manifest_payload, Mapping)
                or manifest_payload.get("source_git_revision")
                != identity.source_revision
            ):
                raise V4_4ArtifactError(
                    "interrupted final manifest source identity is invalid"
                )
            cleanup = preflight_finalized_duplicate_cleanup(
                repo,
                registered_root=relative_root,
                source_revision=identity.source_revision,
                duplicate_relative_path=final_temp.relative_to(destination).as_posix(),
                destination=destination,
            )
            if not os.path.samefile(cleanup.manifest, cleanup.duplicate):
                raise V4_4ArtifactError(
                    "final manifest duplicate changed after cleanup preflight"
                )
            cleanup.duplicate.unlink()
            from inequality_mechanisms.audits.v4_4_tracking_artifact import (
                verify_v4_4_tracking_artifact,
            )

            verified = verify_v4_4_tracking_artifact(destination, deep=True)
            return {
                "package": verified["package"],
                "scope": verified["scope"],
                "output": str(destination),
                "source_git_revision": verified["source_git_revision"],
                "files_digest": verified["files_digest"],
                "n_runs": verified["n_runs"],
                "n_typed_terminal_outcomes": verified["n_typed_terminal_outcomes"],
                "retained_step_records": verified["retained_step_records"],
            }
        inspection = _inspect_pending_recovery(
            root=destination,
            config=config,
            scope=scope,
            identity=identity,
            registered_root=relative_root,
        )
        resume_plan = preflight_resume_generation(
            repo,
            registered_root=relative_root,
            expected_identity=identity,
            expected_shards=shards,
            recoverable_shards=inspection.recoverable_shards,
            pending_temp_sha256=inspection.pending_temp_sha256,
            destination=destination,
        )
        mission_id = resume_plan.mission_id
        completed = _adopt_or_reset_pending(
            destination,
            plan=resume_plan,
            inspection=inspection,
        )
    else:
        fresh_plan = preflight_fresh_generation(
            repo,
            registered_root=relative_root,
            inputs=inputs,
            destination=destination,
        )
        identity = fresh_plan.identity
        mission_id = fresh_plan.mission_id
        destination.mkdir(parents=True, exist_ok=False)
        ledger = _new_resume_payload(
            mission_id=mission_id,
            registered_root=relative_root,
            identity=identity,
            shards=shards,
        )
        _write_json_shard(
            ledger_path,
            ledger,
            temp_path=_initial_resume_temp_path(destination),
        )
        completed = set()

    expected_per_shard = _trajectory_run_count(config, scope=scope)
    case_ids = tuple(str(item) for item in config[scope]["case_ids"])
    mechanism_ids = tuple(str(item) for item in config["common"]["mechanisms"])
    for case_id in case_ids:
        generated_for_case = False
        for mechanism_id in mechanism_ids:
            shard_id = f"case::{case_id}::mechanism::{mechanism_id}"
            if shard_id in completed:
                continue
            relative = shards[shard_id]
            temp = _record_pending(destination, shard_id, relative)
            _write_gzip_records(
                destination / relative,
                _validated_case_records(
                    scope=scope,
                    config_path=resolved_config,
                    case_id=case_id,
                    mechanism_id=mechanism_id,
                ),
                expected_count=expected_per_shard,
                temp_path=temp,
                max_bytes=MAX_TRAJECTORY_SHARD_BYTES,
                max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
            )
            _record_completed(destination, shard_id, relative)
            completed.add(shard_id)
            generated_for_case = True
        if generated_for_case and on_case_complete is not None:
            on_case_complete(
                case_id,
                expected_per_shard * len(mechanism_ids),
            )

    metadata_ids = {
        shard_id for shard_id in shards if shard_id.startswith("metadata::")
    }
    missing_metadata = metadata_ids - completed
    if missing_metadata:
        aggregate, payloads = _metadata_payloads(
            root=destination,
            config=config,
            scope=scope,
            identity=identity,
            mission_id=mission_id,
            registered_root=relative_root,
        )
        payloads["metadata::readme"] = (
            "text",
            _readme_text(scope=scope, aggregate=aggregate, identity=identity),
        )
        payloads["metadata::index"] = (
            "text",
            _index_text(scope=scope, aggregate=aggregate),
        )
        if set(payloads) != metadata_ids:
            raise V4_4ArtifactError("tracking metadata shard bank changed")
        for shard_id in sorted(missing_metadata):
            relative = shards[shard_id]
            kind, payload = payloads[shard_id]
            path = destination / relative
            temp = _record_pending(destination, shard_id, relative)
            if kind == "json":
                _write_json_shard(
                    path,
                    payload,
                    temp_path=temp,
                    max_bytes=int(config["storage"]["max_metadata_bytes"]),
                )
            elif kind == "gzip":
                if not isinstance(payload, Sequence):
                    raise V4_4ArtifactError("tracking gzip metadata is invalid")
                _write_gzip_records(
                    path,
                    payload,
                    temp_path=temp,
                    max_bytes=int(config["storage"]["max_trajectory_shard_bytes"]),
                    max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
                )
            elif kind == "text":
                if not isinstance(payload, str):
                    raise V4_4ArtifactError("tracking text metadata is invalid")
                _write_text_shard(
                    path,
                    payload,
                    temp_path=temp,
                    max_bytes=int(config["storage"]["max_metadata_bytes"]),
                )
            else:
                raise V4_4ArtifactError(f"unknown tracking metadata kind {kind}")
            _record_completed(destination, shard_id, relative)
            completed.add(shard_id)

    final_plan: ResumeGenerationPlan = preflight_resume_generation(
        repo,
        registered_root=relative_root,
        expected_identity=identity,
        expected_shards=shards,
        destination=destination,
    )
    missing_final = {item.shard_id for item in final_plan.missing_shards}
    if missing_final != {_FINAL_SHARD_ID}:
        raise V4_4ArtifactError(
            f"tracking package cannot finalize with missing shards {missing_final}"
        )
    aggregate_payload = _read_tracking_json(
        destination / "aggregate.json",
        max_bytes=int(config["storage"]["max_metadata_bytes"]),
        label="tracking aggregate at finalization",
    )
    if not isinstance(aggregate_payload, Mapping):
        raise V4_4ArtifactError("tracking aggregate is invalid at finalization")
    inventory = _inventory(
        destination,
        shards,
        max_metadata_bytes=int(config["storage"]["max_metadata_bytes"]),
        max_shard_bytes=int(config["storage"]["max_trajectory_shard_bytes"]),
        max_entries=int(config["storage"]["max_package_entries"]),
    )
    files_digest = inventory_digest(inventory)
    manifest = {
        "schema_version": TRACKING_MANIFEST_SCHEMA,
        "package_schema_version": TRACKING_PACKAGE_SCHEMA,
        "package": f"v4_4_velocity_tracking_{scope}",
        "scope": scope,
        "mission_id": mission_id,
        "registered_root": relative_root,
        "source_git_revision": identity.source_revision,
        "source_git_dirty": False,
        "production_identity": _identity_payload(identity),
        "config_digest": identity.config_digest,
        "source_bank_digest": identity.bank_digest,
        "task_bank_digest": identity.task_digest,
        "case_ids": list(case_ids),
        "n_cases": len(case_ids),
        "n_runs": int(aggregate_payload["n_runs"]),
        "n_typed_terminal_outcomes": int(
            aggregate_payload["n_typed_terminal_outcomes"]
        ),
        "retained_step_records": int(aggregate_payload["retained_step_records"]),
        "resume_ledger_status": "superseded_by_atomic_manifest",
        "n_files": len(inventory),
        "files": inventory,
        "files_digest": files_digest,
    }
    _write_json_shard(
        destination / "manifest.json",
        manifest,
        temp_path=_final_manifest_temp_path(destination),
        max_bytes=int(config["storage"]["max_metadata_bytes"]),
    )
    return {
        "package": manifest["package"],
        "scope": scope,
        "output": str(destination),
        "source_git_revision": identity.source_revision,
        "files_digest": files_digest,
        "n_runs": manifest["n_runs"],
        "n_typed_terminal_outcomes": manifest["n_typed_terminal_outcomes"],
        "retained_step_records": manifest["retained_step_records"],
    }


__all__ = [
    "TRACKING_AGGREGATE_SCHEMA",
    "TRACKING_MANIFEST_SCHEMA",
    "TRACKING_PACKAGE_SCHEMA",
    "TRACKING_REFINEMENT_REPORT_SCHEMA",
    "TRACKING_TASK_BANK_SCHEMA",
    "TRACKING_VALIDATION_SCHEMA",
    "expected_tracking_shards",
    "generate_velocity_tracking_package",
    "tracking_campaign_inputs",
    "tracking_task_bank",
]
