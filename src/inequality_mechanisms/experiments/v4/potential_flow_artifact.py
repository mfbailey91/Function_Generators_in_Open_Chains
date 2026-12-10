"""Append-only V4.5 potential-flow evidence writer.

The writer binds the prospective field/trajectory bank to a clean source
revision, emits bounded JSONL records, and finalizes with ``manifest.json``
only after every declared shard is hash-checked.  A trajectory is never one
large nested JSON line: its summary, accepted states, evaluated steps, and
terminal event are separate records in a deterministic shard.
"""

from __future__ import annotations

import gzip
import hashlib
import importlib
import math
import os
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.analysis.v4.potential_flow import (
    assess_stored_flow_refinement_summaries,
    classify_retained_success_stopping_events,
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
    preflight_finalized_duplicate_cleanup,
    preflight_fresh_generation,
    preflight_initialization_recovery,
    preflight_resume_generation,
    sha256_file,
)
from inequality_mechanisms.experiments.v4.potential_flow import (
    AdaptiveFlowRefinementPlan,
    PotentialFlowCaseBank,
    RetainedFlowArm,
    build_adaptive_potential_flow_refinement_plan,
    evaluate_potential_flow_field,
    iter_adaptive_potential_flow_run_specs,
    iter_potential_flow_field_specs,
    iter_potential_flow_run_specs,
    load_configured_potential_flow_case_banks,
    resolve_potential_flow_arms,
    run_retained_potential_flow,
    select_adaptive_potential_flow_predecessors,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    POTENTIAL_FLOW_SMOKE_ROOT,
    POTENTIAL_FLOW_STUDY_ROOT,
    expected_field_rows,
    expected_primary_trajectory_attempts,
    expected_retained_refinement_attempts,
    field_grid_indices,
    flow_case_ids,
    load_potential_flow_contract,
    load_potential_flow_experiment,
    policy_ids,
    potential_flow_contract_digest,
    potential_flow_experiment_digest,
    potential_ids,
    trajectory_start_indices,
)
from inequality_mechanisms.flows.records import FlowResult, FlowRunSpec

REPO_ROOT = Path(__file__).resolve().parents[4]
POTENTIAL_FLOW_PACKAGE_SCHEMA = "v4.5.potential_flow.package.v1"
POTENTIAL_FLOW_MANIFEST_SCHEMA = "v4.5.potential_flow.manifest.v1"
POTENTIAL_FLOW_TASK_BANK_SCHEMA = "v4.5.potential_flow.task_bank.v1"
POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA = "v4.5.potential_flow.trajectory_record.v1"
POTENTIAL_FLOW_AGGREGATE_SCHEMA = "v4.5.potential_flow.aggregate.v1"
POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA = "v4.5.potential_flow.paired_readout.v1"
POTENTIAL_FLOW_REFINEMENT_SCHEMA = "v4.5.potential_flow.refinement.v1"
POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA = (
    "v4.5.potential_flow.adaptive_selection_artifact.v1"
)
POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA = "v4.5.potential_flow.adaptive_refinement.v1"
POTENTIAL_FLOW_VALIDATION_SCHEMA = "v4.5.potential_flow.validation.v1"

MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES = 1_000_000
MAX_POTENTIAL_FLOW_METADATA_BYTES = MAX_PRODUCTION_METADATA_BYTES
MAX_POTENTIAL_FLOW_SHARD_BYTES = MAX_PRODUCTION_SHARD_BYTES
MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES = MAX_PRODUCTION_PACKAGE_ENTRIES

_SCOPES = ("smoke", "study")
_FINAL_SHARD_ID = "final::manifest"
_REFINEMENT_SHARD_ID = "metadata::refinement"
_ADAPTIVE_SELECTION_SHARD_ID = "metadata::adaptive_selection"
_ADAPTIVE_REFINEMENT_SHARD_ID = "metadata::adaptive_refinement"


class V4_5ArtifactError(ValueError):
    """A V4.5 evidence package is incomplete, unsafe, or inconsistent."""

    failure_code = "v4_5_potential_flow_artifact_invalid"


def _sha256_json(payload: Any) -> str:
    return hashlib.sha256(strict_json(payload, indent=None).encode("utf-8")).hexdigest()


def _registered_root(scope: str) -> Path:
    if scope == "smoke":
        return POTENTIAL_FLOW_SMOKE_ROOT
    if scope == "study":
        return POTENTIAL_FLOW_STUDY_ROOT
    raise ValueError("potential-flow scope must be smoke or study")


def _data_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    cases = flow_case_ids(config, scope)
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    shards = {
        f"field::{case_id}": f"cases/{case_id}/fields.jsonl.gz" for case_id in cases
    }
    for case_id in cases:
        for mechanism_id in mechanisms:
            if scope == "study":
                shards[f"calibration::{case_id}::{mechanism_id}"] = (
                    f"cases/{case_id}/mechanisms/{mechanism_id}/calibration.jsonl.gz"
                )
            shards[f"primary::{case_id}::{mechanism_id}"] = (
                f"cases/{case_id}/mechanisms/{mechanism_id}/primary.jsonl.gz"
            )
            if scope == "study":
                for potential_id in potential_ids(config):
                    for policy_id in policy_ids(config):
                        shards[
                            "adaptive::"
                            f"{case_id}::{mechanism_id}::{potential_id}::{policy_id}"
                        ] = (
                            f"cases/{case_id}/mechanisms/{mechanism_id}/adaptive/"
                            f"{potential_id}/{policy_id}.jsonl.gz"
                        )
    return shards


def _view_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    from inequality_mechanisms.visualization.v4.potential_flow import (
        potential_flow_view_shard_paths,
    )

    return potential_flow_view_shard_paths(config, scope=scope)


def expected_potential_flow_shards(
    config: Mapping[str, Any], *, scope: str
) -> dict[str, str]:
    """Return the complete frozen append-only shard topology."""
    if scope not in _SCOPES:
        raise ValueError("potential-flow scope must be smoke or study")
    shards = _data_shards(config, scope=scope)
    shards.update(_view_shards(config, scope=scope))
    shards.update(
        {
            "metadata::aggregate": "aggregate.json",
            "metadata::config": "config.json",
            "metadata::contract": "contract.json",
            "metadata::identity": "production_identity.json",
            "metadata::index": "index.html",
            "metadata::paired": "paired_readout.jsonl.gz",
            "metadata::readme": "README.md",
            "metadata::selection": "selection.json",
            "metadata::source": "source_lock.json",
            "metadata::task_bank": "task_bank.json",
            "metadata::validation": "validation.json",
        }
    )
    if scope == "study":
        shards[_REFINEMENT_SHARD_ID] = "refinement.json"
        shards[_ADAPTIVE_SELECTION_SHARD_ID] = "adaptive_selection.json"
        shards[_ADAPTIVE_REFINEMENT_SHARD_ID] = "adaptive_refinement.jsonl.gz"
    shards[_FINAL_SHARD_ID] = "manifest.json"
    return shards


def potential_flow_task_bank(
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    *,
    scope: str,
) -> dict[str, Any]:
    """Return an outcome-independent identity for one exact experiment scope."""
    if scope not in _SCOPES:
        raise ValueError("potential-flow scope must be smoke or study")
    common = config["common"]
    scoped = config[scope]
    data_shards = _data_shards(config, scope=scope)
    payload: dict[str, Any] = {
        "schema_version": POTENTIAL_FLOW_TASK_BANK_SCHEMA,
        "scope": scope,
        "registered_root": _registered_root(scope).as_posix(),
        "case_ids": list(flow_case_ids(config, scope)),
        "mechanisms": list(common["mechanisms"]),
        "potentials": list(potential_ids(config)),
        "policies": list(policy_ids(config)),
        "field_grid_indices": [list(item) for item in field_grid_indices(config)],
        "trajectory_start_indices": [
            list(item) for item in trajectory_start_indices(config)
        ],
        "target_grid_index": list(common["target_grid_index"]),
        "base_dt": common["base_dt"],
        "horizon": common["horizon"],
        "expected_field_rows": expected_field_rows(config, scope),
        "expected_primary_trajectory_attempts": (
            expected_primary_trajectory_attempts(config, scope)
        ),
        "expected_retained_refinement_attempts": (
            expected_retained_refinement_attempts(config, scope)
        ),
        "scope_selection": dict(scoped),
        "source": dict(config["source"]),
        "contract_digest": potential_flow_contract_digest(contract),
        "selection_statement": config["selection_statement"],
        "storage_policy": dict(config["storage"]),
        "storage_bounds": {
            "max_jsonl_record_bytes": MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES,
            "max_metadata_bytes": MAX_POTENTIAL_FLOW_METADATA_BYTES,
            "max_package_entries": MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES,
            "max_shard_bytes": MAX_POTENTIAL_FLOW_SHARD_BYTES,
            "trajectory_layout": (
                "one bounded attempt summary followed by separate state, step, "
                "and terminal-event records"
            ),
            "adaptive_partition_layout": (
                "one shard per case, mechanism, potential, and policy"
            ),
            "max_adaptive_attempts_per_shard": (
                len(trajectory_start_indices(config))
                * len(config["study"]["refinement"]["dt"])
                if scope == "study"
                else 0
            ),
        },
        "data_shards": [
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(data_shards.items())
        ],
        "view_shards": [
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(_view_shards(config, scope=scope).items())
        ],
    }
    if "refinement" in scoped:
        payload["refinement"] = dict(scoped["refinement"])
    return payload


def potential_flow_campaign_inputs(
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    *,
    scope: str,
) -> CampaignInputs:
    """Bind config, immutable source bank, and task bank before outcomes exist."""
    task_bank = potential_flow_task_bank(config, contract, scope=scope)
    return CampaignInputs(
        config_digest=potential_flow_experiment_digest(config),
        bank_digest=str(config["source"]["files_digest"]),
        task_digest=_sha256_json(task_bank),
        campaign_id=f"v4_5_potential_flow_{scope}_v1",
    )


def _atomic_temp(path: Path) -> Path:
    return path.parent / ".v4_pending" / f"{path.name}.{uuid.uuid4().hex}.partial"


def _prepare_atomic(path: Path, *, temp_path: Path | None = None) -> Path:
    if path.exists() or path.is_symlink():
        raise V4_5ArtifactError(f"refusing to overwrite potential-flow shard {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _atomic_temp(path) if temp_path is None else temp_path
    if temp.exists() or temp.is_symlink():
        raise V4_5ArtifactError(f"potential-flow pending path is occupied: {temp}")
    temp.parent.mkdir(parents=True, exist_ok=True)
    return temp


def _publish_atomic(temp: Path, path: Path) -> None:
    try:
        os.link(temp, path)
    except FileExistsError as exc:
        raise V4_5ArtifactError(
            f"potential-flow shard appeared during write: {path}"
        ) from exc
    temp.unlink()


def _write_json_shard(
    path: Path,
    payload: Any,
    *,
    temp_path: Path | None = None,
    max_bytes: int = MAX_POTENTIAL_FLOW_METADATA_BYTES,
    indent: int | None = 2,
) -> None:
    encoded = (strict_json(payload, indent=indent) + "\n").encode("utf-8")
    if len(encoded) > max_bytes:
        raise V4_5ArtifactError(
            f"potential-flow JSON shard exceeds {max_bytes}-byte ceiling"
        )
    temp = _prepare_atomic(path, temp_path=temp_path)
    try:
        temp.write_bytes(encoded)
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)


def _write_text_shard(
    path: Path,
    text: str,
    *,
    temp_path: Path | None = None,
    max_bytes: int = MAX_POTENTIAL_FLOW_METADATA_BYTES,
) -> None:
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        raise V4_5ArtifactError(
            f"potential-flow text shard exceeds {max_bytes}-byte ceiling"
        )
    temp = _prepare_atomic(path, temp_path=temp_path)
    try:
        temp.write_bytes(encoded)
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
    max_bytes: int = MAX_POTENTIAL_FLOW_SHARD_BYTES,
    max_record_bytes: int = MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES,
) -> int:
    """Write deterministic bounded JSONL without ever replacing a shard."""
    if max_bytes < 1 or max_record_bytes < 1:
        raise ValueError("potential-flow byte ceilings must be positive")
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
                    raise V4_5ArtifactError(
                        "potential-flow JSONL record exceeds frozen "
                        f"{max_record_bytes}-byte ceiling"
                    )
                stream.write(encoded)
                count += 1
        if temp.stat().st_size > max_bytes:
            raise V4_5ArtifactError(
                f"potential-flow shard exceeds frozen {max_bytes}-byte ceiling"
            )
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    _publish_atomic(temp, path)
    return count


def _atomic_replace_json(path: Path, payload: Any) -> None:
    """Replace only the writer-owned incomplete-package journal."""
    temp = path.parent / ".v4_pending" / "resume.json.next"
    if temp.exists() or temp.is_symlink():
        raise V4_5ArtifactError(f"stale potential-flow journal transaction: {temp}")
    encoded = (strict_json(payload) + "\n").encode("utf-8")
    if len(encoded) > MAX_POTENTIAL_FLOW_METADATA_BYTES:
        raise V4_5ArtifactError("potential-flow resume journal exceeds byte ceiling")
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


def _bounded_text(path: Path, *, max_bytes: int, label: str) -> str:
    if not path.is_file() or path.is_symlink():
        raise V4_5ArtifactError(f"{label} must be a regular file")
    size = path.stat().st_size
    if size > max_bytes:
        raise V4_5ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
    data = path.read_bytes()
    if len(data) != size or len(data) > max_bytes:
        raise V4_5ArtifactError(f"{label} changed while it was read")
    try:
        return data.decode("utf-8")
    except UnicodeError as exc:
        raise V4_5ArtifactError(f"{label} is not UTF-8") from exc


def _read_json(path: Path, *, label: str) -> Any:
    return read_json_text(
        _bounded_text(
            path,
            max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
            label=label,
        )
    )


def _load_resume(path: Path) -> dict[str, Any]:
    payload = _read_json(path, label="potential-flow resume journal")
    if not isinstance(payload, dict):
        raise V4_5ArtifactError("potential-flow resume journal must be an object")
    return payload


def _pending_temp_relative(shard_id: str) -> str:
    digest = hashlib.sha256(shard_id.encode("utf-8")).hexdigest()
    return f".v4_pending/{digest}.partial"


def _record_pending(root: Path, shard_id: str, relative_path: str) -> Path:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    if ledger.get("pending_shard") is not None:
        raise V4_5ArtifactError("potential-flow journal already has a pending shard")
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_5ArtifactError("potential-flow completed-shard ledger is invalid")
    if any(row.get("shard_id") == shard_id for row in completed):
        raise V4_5ArtifactError(f"potential-flow shard already completed: {shard_id}")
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
        raise V4_5ArtifactError("potential-flow pending shard identity changed")
    ledger["pending_shard"] = None
    _atomic_replace_json(ledger_path, ledger)


def _relative_ceiling(relative_path: str) -> int:
    return (
        MAX_POTENTIAL_FLOW_SHARD_BYTES
        if relative_path.endswith(".jsonl.gz")
        else MAX_POTENTIAL_FLOW_METADATA_BYTES
    )


def _record_completed(root: Path, shard_id: str, relative_path: str) -> None:
    ledger_path = root / RESUME_LEDGER_NAME
    ledger = _load_resume(ledger_path)
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_5ArtifactError("potential-flow completed-shard ledger is invalid")
    expected_pending = {
        "shard_id": shard_id,
        "path": relative_path,
        "temp_path": _pending_temp_relative(shard_id),
    }
    if ledger.get("pending_shard") != expected_pending:
        raise V4_5ArtifactError("potential-flow completion lacks pending intent")
    path = root / relative_path
    digest = sha256_file(path, max_bytes=_relative_ceiling(relative_path))
    completed.append({"shard_id": shard_id, "path": relative_path, "sha256": digest})
    ledger["completed_shards"] = sorted(completed, key=lambda row: str(row["shard_id"]))
    ledger["pending_shard"] = None
    _atomic_replace_json(ledger_path, ledger)


def _resume_identity(root: Path, inputs: CampaignInputs) -> ProductionIdentity:
    ledger = _load_resume(root / RESUME_LEDGER_NAME)
    raw = ledger.get("identity")
    if not isinstance(raw, Mapping) or not isinstance(raw.get("source_revision"), str):
        raise V4_5ArtifactError("potential-flow resume identity is invalid")
    return ProductionIdentity(
        source_revision=str(raw["source_revision"]),
        config_digest=inputs.config_digest,
        bank_digest=inputs.bank_digest,
        task_digest=inputs.task_digest,
        campaign_id=inputs.campaign_id,
    )


def _safe_pending_member(root: Path, value: Any, *, label: str) -> Path:
    if not isinstance(value, str) or not value:
        raise V4_5ArtifactError(f"{label} must be a nonempty relative path")
    relative = Path(value)
    if relative.is_absolute() or relative.as_posix() != value or ".." in relative.parts:
        raise V4_5ArtifactError(f"{label} is not a canonical relative path")
    path = root / relative
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise V4_5ArtifactError(f"{label} contains a symlink component")
    try:
        path.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise V4_5ArtifactError(f"{label} escapes the package root") from exc
    return path


def _iter_gzip_records(
    path: Path,
    *,
    max_records: int,
    max_record_bytes: int = MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES,
) -> Iterator[dict[str, Any]]:
    if max_records < 0 or max_record_bytes < 1:
        raise ValueError(
            "potential-flow JSONL record count must be nonnegative and byte "
            "bound positive"
        )
    if not path.is_file() or path.is_symlink():
        raise V4_5ArtifactError(f"potential-flow JSONL shard is not regular: {path}")
    count = 0
    try:
        with gzip.open(path, "rb") as stream:
            while True:
                line = stream.readline(max_record_bytes + 1)
                if not line:
                    break
                if len(line) > max_record_bytes or not line.endswith(b"\n"):
                    raise V4_5ArtifactError(
                        "potential-flow JSONL record exceeds its byte ceiling"
                    )
                if not line.strip():
                    raise V4_5ArtifactError("blank potential-flow JSONL record")
                count += 1
                if count > max_records:
                    raise V4_5ArtifactError(
                        "potential-flow JSONL exceeds its record-count ceiling"
                    )
                payload = read_json_text(line.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise V4_5ArtifactError(
                        "potential-flow JSONL records must be objects"
                    )
                yield payload
    except (EOFError, OSError, UnicodeError) as exc:
        raise V4_5ArtifactError(f"invalid potential-flow gzip shard {path}") from exc


def _selected_ids(
    declared: Sequence[str], selected: Sequence[str] | None, *, label: str
) -> tuple[str, ...]:
    if selected is None:
        return tuple(declared)
    result = tuple(str(item) for item in selected)
    if not result or len(set(result)) != len(result):
        raise V4_5ArtifactError(f"{label} selection must be unique and nonempty")
    if not set(result).issubset(declared):
        raise V4_5ArtifactError(f"{label} selection contains an undeclared identity")
    return result


def iter_potential_flow_field_records(
    package_root: Path,
    *,
    scope: str,
    config: Mapping[str, Any],
    case_ids: Sequence[str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Read exact stored field rows in declared order without recomputation."""
    root = Path(package_root)
    declared_cases = flow_case_ids(config, scope)
    selected_cases = _selected_ids(declared_cases, case_ids, label="field case")
    per_case = expected_field_rows(config, scope) // len(declared_cases)
    for case_id in selected_cases:
        path = root / "cases" / case_id / "fields.jsonl.gz"
        seen: set[str] = set()
        for record in _iter_gzip_records(path, max_records=per_case):
            field_id = record.get("field_id")
            if (
                record.get("record_kind") != "field"
                or record.get("case_id") != case_id
                or not isinstance(field_id, str)
                or not field_id
                or field_id in seen
            ):
                raise V4_5ArtifactError("stored potential-flow field identity changed")
            seen.add(field_id)
            yield record
        if len(seen) != per_case:
            raise V4_5ArtifactError(
                f"stored field shard expected {per_case} rows, got {len(seen)}"
            )


def _selected_trajectory_shards(
    config: Mapping[str, Any],
    *,
    scope: str,
    case_ids: Sequence[str] | None,
    mechanism_ids: Sequence[str] | None,
) -> Iterator[tuple[str, str, str]]:
    cases = _selected_ids(
        flow_case_ids(config, scope), case_ids, label="trajectory case"
    )
    declared_mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    mechanisms = _selected_ids(
        declared_mechanisms,
        mechanism_ids,
        label="trajectory mechanism",
    )
    partitions = ("primary",) if scope == "smoke" else ("calibration", "primary")
    for partition in partitions:
        for case_id in cases:
            for mechanism_id in mechanisms:
                yield partition, case_id, mechanism_id


def _stored_adaptive_run_ids(
    root: Path,
    *,
    config: Mapping[str, Any],
) -> dict[str, tuple[str, ...]]:
    payload = _read_json(
        root / "adaptive_selection.json",
        label="potential-flow adaptive selection",
    )
    if (
        not isinstance(payload, Mapping)
        or payload.get("schema_version")
        != POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA
    ):
        raise V4_5ArtifactError("stored adaptive selection schema changed")
    plans = payload.get("plans")
    partition_counts = payload.get("partition_attempt_counts")
    if not isinstance(plans, list) or not isinstance(partition_counts, Mapping):
        raise V4_5ArtifactError("stored adaptive selection is invalid")
    expected_shards = {
        shard_id
        for shard_id in _data_shards(config, scope="study")
        if shard_id.startswith("adaptive::")
    }
    grouped: dict[str, list[str]] = {shard_id: [] for shard_id in expected_shards}
    seen: set[str] = set()
    for row in plans:
        if not isinstance(row, Mapping):
            raise V4_5ArtifactError("stored adaptive plan is invalid")
        try:
            shard_id = _adaptive_shard_id(
                case_id=str(row["case_id"]),
                mechanism_id=str(row["mechanism_id"]),
                potential_id=str(row["potential_id"]),
                policy_id=str(row["policy_id"]),
            )
        except KeyError as exc:
            raise V4_5ArtifactError("stored adaptive plan identity is missing") from exc
        successor_ids = row.get("successor_run_ids")
        if (
            shard_id not in grouped
            or not isinstance(successor_ids, list)
            or len(successor_ids) != 2
            or any(
                not isinstance(run_id, str) or not run_id for run_id in successor_ids
            )
        ):
            raise V4_5ArtifactError("stored adaptive successor identity changed")
        for run_id in successor_ids:
            if run_id in seen:
                raise V4_5ArtifactError("stored adaptive successor is duplicated")
            seen.add(run_id)
            grouped[shard_id].append(run_id)
    observed_counts = {key: len(value) for key, value in grouped.items()}
    try:
        declared_counts = {
            str(key): int(value) for key, value in partition_counts.items()
        }
    except (TypeError, ValueError) as exc:
        raise V4_5ArtifactError("stored adaptive partition counts are invalid") from exc
    if declared_counts != observed_counts:
        raise V4_5ArtifactError("stored adaptive partition counts changed")
    if int(payload.get("expected_adaptive_attempts", -1)) != len(seen):
        raise V4_5ArtifactError("stored adaptive attempt count changed")
    return {key: tuple(value) for key, value in grouped.items()}


def _stored_adaptive_summaries(
    root: Path,
    *,
    config: Mapping[str, Any],
    shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for shard_id, run_ids in sorted(
        _stored_adaptive_run_ids(root, config=config).items()
    ):
        parts = shard_id.split("::")
        if len(parts) != 5:
            raise V4_5ArtifactError("stored adaptive shard identity changed")
        _, case_id, mechanism_id, _potential_id, _policy_id = parts
        summaries.extend(
            _validate_trajectory_shard(
                root / shards[shard_id],
                case_id=case_id,
                mechanism_id=mechanism_id,
                scope="study",
                partition="adaptive",
                config=config,
                expected_run_ids=run_ids,
            )
        )
    return summaries


def iter_potential_flow_trajectory_records(
    package_root: Path,
    *,
    scope: str,
    config: Mapping[str, Any],
    case_ids: Sequence[str] | None = None,
    mechanism_ids: Sequence[str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Read validated flattened trajectory rows without rerunning science."""
    root = Path(package_root)
    for partition, case_id, mechanism_id in _selected_trajectory_shards(
        config,
        scope=scope,
        case_ids=case_ids,
        mechanism_ids=mechanism_ids,
    ):
        path = (
            root
            / "cases"
            / case_id
            / "mechanisms"
            / mechanism_id
            / f"{partition}.jsonl.gz"
        )
        # Complete validation happens before records reach a renderer.
        _validate_trajectory_shard(
            path,
            case_id=case_id,
            mechanism_id=mechanism_id,
            scope=scope,
            partition=partition,
            config=config,
        )
        yield from _iter_gzip_records(
            path,
            max_records=_trajectory_record_ceiling(
                config,
                scope=scope,
                partition=partition,
            ),
        )
    if scope == "study":
        selected_cases = set(
            _selected_ids(
                flow_case_ids(config, scope), case_ids, label="trajectory case"
            )
        )
        selected_mechanisms = set(
            _selected_ids(
                tuple(str(item) for item in config["common"]["mechanisms"]),
                mechanism_ids,
                label="trajectory mechanism",
            )
        )
        for shard_id, run_ids in sorted(
            _stored_adaptive_run_ids(root, config=config).items()
        ):
            _, case_id, mechanism_id, potential_id, policy_id = shard_id.split("::")
            if case_id not in selected_cases or mechanism_id not in selected_mechanisms:
                continue
            path = (
                root
                / "cases"
                / case_id
                / "mechanisms"
                / mechanism_id
                / "adaptive"
                / potential_id
                / f"{policy_id}.jsonl.gz"
            )
            _validate_trajectory_shard(
                path,
                case_id=case_id,
                mechanism_id=mechanism_id,
                scope=scope,
                partition="adaptive",
                config=config,
                expected_run_ids=run_ids,
            )
            yield from _iter_gzip_records(
                path,
                max_records=_trajectory_record_ceiling(
                    config,
                    scope=scope,
                    partition="adaptive",
                    expected_attempts=len(run_ids),
                ),
            )


def iter_potential_flow_trajectory_summaries(
    package_root: Path,
    *,
    scope: str,
    config: Mapping[str, Any],
    case_ids: Sequence[str] | None = None,
    mechanism_ids: Sequence[str] | None = None,
) -> Iterator[dict[str, Any]]:
    """Read only validated small attempt summaries from stored shards."""
    root = Path(package_root)
    for partition, case_id, mechanism_id in _selected_trajectory_shards(
        config,
        scope=scope,
        case_ids=case_ids,
        mechanism_ids=mechanism_ids,
    ):
        path = (
            root
            / "cases"
            / case_id
            / "mechanisms"
            / mechanism_id
            / f"{partition}.jsonl.gz"
        )
        yield from _validate_trajectory_shard(
            path,
            case_id=case_id,
            mechanism_id=mechanism_id,
            scope=scope,
            partition=partition,
            config=config,
        )
    if scope == "study":
        selected_cases = set(
            _selected_ids(
                flow_case_ids(config, scope), case_ids, label="trajectory case"
            )
        )
        selected_mechanisms = set(
            _selected_ids(
                tuple(str(item) for item in config["common"]["mechanisms"]),
                mechanism_ids,
                label="trajectory mechanism",
            )
        )
        for shard_id, run_ids in sorted(
            _stored_adaptive_run_ids(root, config=config).items()
        ):
            _, case_id, mechanism_id, potential_id, policy_id = shard_id.split("::")
            if case_id not in selected_cases or mechanism_id not in selected_mechanisms:
                continue
            yield from _validate_trajectory_shard(
                root
                / "cases"
                / case_id
                / "mechanisms"
                / mechanism_id
                / "adaptive"
                / potential_id
                / f"{policy_id}.jsonl.gz",
                case_id=case_id,
                mechanism_id=mechanism_id,
                scope=scope,
                partition="adaptive",
                config=config,
                expected_run_ids=run_ids,
            )


def _field_records(
    banks: Sequence[PotentialFlowCaseBank],
    *,
    case_id: str,
    scope: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    seen: set[str] = set()
    for arm, spec in iter_potential_flow_field_specs(
        banks,
        scope=scope,
        config=config,
        contract=contract,
    ):
        if spec.case_id != case_id:
            continue
        result = evaluate_potential_flow_field(arm, spec)
        payload = result.to_dict()
        field_id = payload.get("field_id")
        if not isinstance(field_id, str) or not field_id or field_id in seen:
            raise V4_5ArtifactError("potential-flow field shard has duplicate identity")
        if payload.get("case_id") != case_id:
            raise V4_5ArtifactError("potential-flow field shard has foreign case")
        seen.add(field_id)
        yield payload
    expected = expected_field_rows(config, scope) // len(flow_case_ids(config, scope))
    if len(seen) != expected:
        raise V4_5ArtifactError(
            f"potential-flow field shard expected {expected} rows, got {len(seen)}"
        )


def _run_grid(spec: FlowRunSpec) -> tuple[int, int]:
    raw = spec.source_identity.get("sample_grid_index")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or len(raw) != 2:
        raise V4_5ArtifactError("potential-flow run lacks exact start-grid identity")
    return (int(raw[0]), int(raw[1]))


def _run_kind(spec: FlowRunSpec) -> str:
    value = spec.source_identity.get("run_kind")
    if value not in {"primary", "retained_refinement", "adaptive_refinement"}:
        raise V4_5ArtifactError("potential-flow run kind is invalid")
    return str(value)


def _belongs_to_partition(
    spec: FlowRunSpec,
    *,
    scope: str,
    partition: str,
    config: Mapping[str, Any],
) -> bool:
    if scope == "smoke":
        return partition == "primary" and _run_kind(spec) == "primary"
    refinement = config["study"]["refinement"]
    calibration_grid = tuple(int(item) for item in refinement["start_grid_index"])
    is_calibration = _run_grid(spec) == calibration_grid
    if _run_kind(spec) == "retained_refinement" and not is_calibration:
        raise V4_5ArtifactError("refinement escaped its frozen calibration start")
    if partition == "calibration":
        return is_calibration
    if partition == "primary":
        return _run_kind(spec) == "primary" and not is_calibration
    raise ValueError("unknown potential-flow trajectory partition")


def _expected_partition_attempts(
    config: Mapping[str, Any], *, scope: str, partition: str
) -> int:
    n_potentials = len(potential_ids(config))
    n_policies = len(policy_ids(config))
    if scope == "smoke" and partition == "primary":
        return len(trajectory_start_indices(config)) * n_potentials * n_policies
    if scope == "study" and partition == "calibration":
        refinement_dt = config["study"]["refinement"]["dt"]
        return (1 + len(refinement_dt)) * n_potentials * n_policies
    if scope == "study" and partition == "primary":
        return (len(trajectory_start_indices(config)) - 1) * n_potentials * n_policies
    raise ValueError("unknown potential-flow scope/partition")


def _trajectory_envelope(
    result: FlowResult,
    *,
    record_kind: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    spec = result.spec
    return {
        "schema_version": POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA,
        "record_kind": record_kind,
        "run_id": spec.run_id,
        "case_id": spec.case_id,
        "mechanism_id": spec.mechanism_id,
        "potential_id": spec.potential_id,
        "policy_id": spec.policy_id,
        "run_kind": _run_kind(spec),
        "dt": spec.dt,
        "payload": dict(payload),
    }


def trajectory_records(result: FlowResult) -> Iterator[dict[str, Any]]:
    """Flatten one complete result into bounded summary/state/step/event rows."""
    summary = result.to_dict(include_states=False, include_steps=False)
    terminal_event = summary.pop("terminal_event")
    summary["retained_state_records"] = len(result.states)
    summary["retained_step_records"] = len(result.steps)
    yield _trajectory_envelope(
        result,
        record_kind="attempt_summary",
        payload=summary,
    )
    for state in result.states:
        yield _trajectory_envelope(
            result,
            record_kind="state",
            payload=state.to_dict(),
        )
    for step in result.steps:
        yield _trajectory_envelope(
            result,
            record_kind="step",
            payload=step.to_dict(),
        )
    if not isinstance(terminal_event, Mapping):
        raise V4_5ArtifactError("potential-flow terminal event is invalid")
    yield _trajectory_envelope(
        result,
        record_kind="terminal_event",
        payload=terminal_event,
    )


def _trajectory_records(
    banks: Sequence[PotentialFlowCaseBank],
    live_arms: Mapping[str, Mapping[str, Any]],
    *,
    case_id: str,
    mechanism_id: str,
    scope: str,
    partition: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    seen: set[str] = set()
    for retained, spec in iter_potential_flow_run_specs(
        banks,
        scope=scope,
        config=config,
        contract=contract,
        include_refinement=True,
    ):
        if spec.case_id != case_id or spec.mechanism_id != mechanism_id:
            continue
        if not _belongs_to_partition(
            spec,
            scope=scope,
            partition=partition,
            config=config,
        ):
            continue
        if spec.run_id in seen:
            raise V4_5ArtifactError("potential-flow trajectory run id is duplicated")
        seen.add(spec.run_id)
        result = run_retained_potential_flow(
            live_arms[case_id][mechanism_id],
            retained,
            spec,
        )
        if result.spec != spec:
            raise V4_5ArtifactError("potential-flow runner changed its run identity")
        yield from trajectory_records(result)
    expected = _expected_partition_attempts(config, scope=scope, partition=partition)
    if len(seen) != expected:
        raise V4_5ArtifactError(
            f"potential-flow {partition} shard expected {expected} attempts, "
            f"got {len(seen)}"
        )


def _adaptive_trajectory_records(
    plans: Sequence[AdaptiveFlowRefinementPlan],
    retained_by_predecessor: Mapping[str, RetainedFlowArm],
    live_arms: Mapping[str, Mapping[str, Any]],
    *,
    case_id: str,
    mechanism_id: str,
    potential_id: str,
    policy_id: str,
) -> Iterator[dict[str, Any]]:
    expected_ids: list[str] = []
    selected: list[tuple[RetainedFlowArm, FlowRunSpec]] = []
    for plan in plans:
        predecessor = plan.selection.predecessor_run_id
        retained = retained_by_predecessor.get(predecessor)
        if retained is None:
            raise V4_5ArtifactError("adaptive retained predecessor is missing")
        for spec in plan.successor_specs:
            if (
                spec.case_id != case_id
                or spec.mechanism_id != mechanism_id
                or spec.potential_id != potential_id
                or spec.policy_id != policy_id
            ):
                continue
            if _run_kind(spec) != "adaptive_refinement" or (
                spec.source_identity.get("predecessor_run_id") != predecessor
            ):
                raise V4_5ArtifactError("adaptive successor provenance changed")
            expected_ids.append(spec.run_id)
            selected.append((retained, spec))
    if len(expected_ids) != len(set(expected_ids)):
        raise V4_5ArtifactError("adaptive shard has duplicate planned run IDs")
    seen: list[str] = []
    for retained, spec in selected:
        result = run_retained_potential_flow(
            live_arms[case_id][mechanism_id],
            retained,
            spec,
        )
        if result.spec != spec:
            raise V4_5ArtifactError("adaptive runner changed its run identity")
        seen.append(result.spec.run_id)
        yield from trajectory_records(result)
    if seen != expected_ids:
        raise V4_5ArtifactError("adaptive shard execution order changed")


def _trajectory_record_ceiling(
    config: Mapping[str, Any],
    *,
    scope: str,
    partition: str,
    expected_attempts: int | None = None,
) -> int:
    horizon = float(config["common"]["horizon"])
    base_dt = float(config["common"]["base_dt"])
    n_policies = len(policy_ids(config))
    n_potentials = len(potential_ids(config))

    def records_per_attempt(dt: float) -> int:
        steps = int(round(horizon / dt))
        return 2 * steps + 3  # summary + states + steps + terminal event

    if partition == "primary":
        attempts = _expected_partition_attempts(
            config, scope=scope, partition=partition
        )
        return attempts * records_per_attempt(base_dt)
    if partition == "adaptive":
        if scope != "study" or expected_attempts is None or expected_attempts < 0:
            raise ValueError("adaptive record ceiling requires an expected count")
        finest_dt = min(float(item) for item in config["study"]["refinement"]["dt"])
        return expected_attempts * records_per_attempt(finest_dt)
    refinement_dt = tuple(float(item) for item in config["study"]["refinement"]["dt"])
    per_dt = n_policies * n_potentials
    return per_dt * sum(records_per_attempt(dt) for dt in (base_dt, *refinement_dt))


def _validate_trajectory_shard(
    path: Path,
    *,
    case_id: str,
    mechanism_id: str,
    scope: str,
    partition: str,
    config: Mapping[str, Any],
    expected_run_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Validate bounded record ordering and return only small summaries."""
    summaries: list[dict[str, Any]] = []
    seen: set[str] = set()
    current_id: str | None = None
    expected_states = 0
    expected_steps = 0
    observed_states = 0
    observed_steps = 0
    observed_events = 0

    def finish_run() -> None:
        if current_id is None:
            return
        if (
            observed_states != expected_states
            or observed_steps != expected_steps
            or observed_events != 1
        ):
            raise V4_5ArtifactError(
                f"potential-flow run {current_id} has incomplete flattened records"
            )

    for record in _iter_gzip_records(
        path,
        max_records=_trajectory_record_ceiling(
            config,
            scope=scope,
            partition=partition,
            expected_attempts=(
                None if expected_run_ids is None else len(expected_run_ids)
            ),
        ),
    ):
        if record.get("schema_version") != POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA:
            raise V4_5ArtifactError("potential-flow trajectory record schema changed")
        if (
            record.get("case_id") != case_id
            or record.get("mechanism_id") != mechanism_id
        ):
            raise V4_5ArtifactError("potential-flow trajectory shard identity changed")
        run_id = record.get("run_id")
        kind = record.get("record_kind")
        payload = record.get("payload")
        if (
            not isinstance(run_id, str)
            or not run_id
            or not isinstance(payload, Mapping)
        ):
            raise V4_5ArtifactError("potential-flow trajectory envelope is invalid")
        if kind == "attempt_summary":
            finish_run()
            if run_id in seen:
                raise V4_5ArtifactError(
                    "potential-flow trajectory run id is duplicated"
                )
            seen.add(run_id)
            current_id = run_id
            expected_states = int(payload.get("retained_state_records", -1))
            expected_steps = int(payload.get("retained_step_records", -1))
            observed_states = 0
            observed_steps = 0
            observed_events = 0
            if expected_states < 0 or expected_steps < 0:
                raise V4_5ArtifactError(
                    "potential-flow summary record counts are invalid"
                )
            if expected_run_ids is not None:
                index = len(summaries)
                if index >= len(expected_run_ids) or run_id != expected_run_ids[index]:
                    raise V4_5ArtifactError("adaptive trajectory run order changed")
                spec = payload.get("spec")
                source = (
                    spec.get("source_identity") if isinstance(spec, Mapping) else None
                )
                if (
                    record.get("run_kind") != "adaptive_refinement"
                    or not isinstance(source, Mapping)
                    or source.get("run_kind") != "adaptive_refinement"
                ):
                    raise V4_5ArtifactError("adaptive trajectory provenance changed")
            summaries.append(dict(payload))
            continue
        if current_id != run_id:
            raise V4_5ArtifactError("potential-flow child record precedes its summary")
        if kind == "state":
            if observed_steps or observed_events:
                raise V4_5ArtifactError("potential-flow state record is out of order")
            observed_states += 1
        elif kind == "step":
            if observed_events:
                raise V4_5ArtifactError("potential-flow step record is out of order")
            observed_steps += 1
        elif kind == "terminal_event":
            observed_events += 1
            if observed_events > 1:
                raise V4_5ArtifactError("potential-flow terminal event is duplicated")
            if payload.get("code") != summaries[-1].get("terminal_code"):
                raise V4_5ArtifactError("potential-flow terminal event code changed")
        else:
            raise V4_5ArtifactError(f"unknown trajectory record kind {kind!r}")
    finish_run()
    expected = (
        len(expected_run_ids)
        if expected_run_ids is not None
        else _expected_partition_attempts(config, scope=scope, partition=partition)
    )
    if len(summaries) != expected:
        raise V4_5ArtifactError(
            f"potential-flow {partition} shard expected {expected} summaries, "
            f"got {len(summaries)}"
        )
    return summaries


def _field_shard_is_valid(
    path: Path, *, case_id: str, scope: str, config: Mapping[str, Any]
) -> bool:
    expected = expected_field_rows(config, scope) // len(flow_case_ids(config, scope))
    seen: set[str] = set()
    try:
        for record in _iter_gzip_records(path, max_records=expected):
            field_id = record.get("field_id")
            if (
                record.get("record_kind") != "field"
                or record.get("case_id") != case_id
                or not isinstance(field_id, str)
                or not field_id
                or field_id in seen
            ):
                return False
            seen.add(field_id)
    except V4_5ArtifactError:
        return False
    return len(seen) == expected


def _trajectory_shard_identity(shard_id: str) -> tuple[str, str, str] | None:
    parts = shard_id.split("::")
    if len(parts) != 3 or parts[0] not in {"calibration", "primary"}:
        return None
    return (parts[0], parts[1], parts[2])


def _pending_data_is_valid(
    path: Path,
    *,
    shard_id: str,
    root: Path,
    scope: str,
    config: Mapping[str, Any],
) -> bool:
    if shard_id.startswith("field::"):
        return _field_shard_is_valid(
            path,
            case_id=shard_id.removeprefix("field::"),
            scope=scope,
            config=config,
        )
    if shard_id.startswith("adaptive::") and scope == "study":
        parts = shard_id.split("::")
        if len(parts) != 5:
            return False
        _, case_id, mechanism_id, _potential_id, _policy_id = parts
        try:
            run_ids = _stored_adaptive_run_ids(root, config=config)[shard_id]
            _validate_trajectory_shard(
                path,
                case_id=case_id,
                mechanism_id=mechanism_id,
                scope=scope,
                partition="adaptive",
                config=config,
                expected_run_ids=run_ids,
            )
        except (KeyError, V4_5ArtifactError):
            return False
        return True
    identity = _trajectory_shard_identity(shard_id)
    if identity is None:
        return False
    partition, case_id, mechanism_id = identity
    try:
        _validate_trajectory_shard(
            path,
            case_id=case_id,
            mechanism_id=mechanism_id,
            scope=scope,
            partition=partition,
            config=config,
        )
    except V4_5ArtifactError:
        return False
    return True


@dataclass(frozen=True, slots=True)
class _PendingInspection:
    recoverable_shards: Mapping[str, str]
    pending_temp_sha256: str | None
    pending_temp_valid: bool
    stale_transactions: tuple[tuple[Path, str], ...]


def _metadata_matches(path: Path, *, kind: str, payload: Any) -> bool:
    try:
        if not path.is_file() or path.is_symlink():
            return False
        if kind == "gzip":
            if (
                not isinstance(payload, Sequence)
                or isinstance(payload, (str, bytes))
                or path.stat().st_size > MAX_POTENTIAL_FLOW_SHARD_BYTES
            ):
                return False
            with gzip.open(path, "rb") as stream:
                for record in payload:
                    expected_line = (strict_json(record, indent=None) + "\n").encode(
                        "utf-8"
                    )
                    if len(expected_line) > MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES:
                        return False
                    if stream.readline(len(expected_line) + 1) != expected_line:
                        return False
                return stream.read(1) == b""
        if kind == "json":
            expected = (strict_json(payload) + "\n").encode("utf-8")
        elif kind == "compact_json":
            expected = (strict_json(payload, indent=None) + "\n").encode("utf-8")
        elif kind == "text" and isinstance(payload, str):
            expected = payload.encode("utf-8")
        else:
            return False
        if len(expected) > MAX_POTENTIAL_FLOW_METADATA_BYTES:
            return False
        if path.stat().st_size != len(expected):
            return False
        with path.open("rb") as stream:
            return stream.read(len(expected) + 1) == expected
    except (EOFError, OSError, TypeError, ValueError):
        return False


def _expected_metadata_payloads(
    root: Path,
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    scope: str,
    shards: Mapping[str, str],
    identity: ProductionIdentity,
    mission_id: str,
    registered_root: str,
) -> dict[str, tuple[str, Any]]:
    aggregate, payloads = _aggregate_payloads(
        root,
        config=config,
        contract=contract,
        scope=scope,
        shards=shards,
        identity=identity,
        mission_id=mission_id,
        registered_root=registered_root,
    )
    payloads["metadata::readme"] = (
        "text",
        _readme_text(scope=scope, aggregate=aggregate, identity=identity),
    )
    payloads["metadata::index"] = (
        "text",
        _index_text(scope=scope, aggregate=aggregate),
    )
    if scope == "study":
        payloads[_REFINEMENT_SHARD_ID] = (
            "json",
            _refinement_report(
                root,
                config=config,
                contract=contract,
                shards=shards,
            ),
        )
    return payloads


def _pending_metadata_is_valid(
    path: Path,
    *,
    shard_id: str,
    root: Path,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    scope: str,
    shards: Mapping[str, str],
    identity: ProductionIdentity,
    mission_id: str,
    registered_root: str,
) -> bool:
    if shard_id == _REFINEMENT_SHARD_ID and scope == "study":
        payload = _refinement_report(
            root,
            config=config,
            contract=contract,
            shards=shards,
        )
        return _metadata_matches(path, kind="json", payload=payload)
    if (
        shard_id
        in {
            _ADAPTIVE_SELECTION_SHARD_ID,
            _ADAPTIVE_REFINEMENT_SHARD_ID,
        }
        and scope == "study"
    ):
        primary_summaries = _primary_summaries(
            root,
            config=config,
            shards=shards,
        )
        banks = load_configured_potential_flow_case_banks("study", config=config)
        plans, _retained = _adaptive_plans(
            banks,
            primary_summaries,
            config=config,
            contract=contract,
        )
        if shard_id == _ADAPTIVE_SELECTION_SHARD_ID:
            selection_payload = _adaptive_selection_payload(
                root,
                plans,
                config=config,
                contract=contract,
                shards=shards,
                identity=identity,
                mission_id=mission_id,
            )
            return _metadata_matches(
                path,
                kind="compact_json",
                payload=selection_payload,
            )
        report_payload = _adaptive_refinement_records(
            root,
            plans,
            primary_summaries,
            config=config,
            contract=contract,
            shards=shards,
        )
        return _metadata_matches(path, kind="gzip", payload=report_payload)
    payloads = _expected_metadata_payloads(
        root,
        config=config,
        contract=contract,
        scope=scope,
        shards=shards,
        identity=identity,
        mission_id=mission_id,
        registered_root=registered_root,
    )
    if shard_id not in payloads:
        return False
    kind, payload = payloads[shard_id]
    return _metadata_matches(path, kind=kind, payload=payload)


def _pending_view_is_valid(
    path: Path,
    *,
    shard_id: str,
    root: Path,
    config: Mapping[str, Any],
    scope: str,
) -> bool:
    payloads = _view_payloads(root, config=config, scope=scope)
    if shard_id not in payloads:
        return False
    kind, payload = payloads[shard_id]
    return _metadata_matches(path, kind=kind, payload=payload)


def _inspect_pending(
    root: Path,
    *,
    scope: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
    identity: ProductionIdentity,
    registered_root: str,
) -> _PendingInspection:
    ledger = _load_resume(root / RESUME_LEDGER_NAME)
    mission_id = ledger.get("mission_id")
    if not isinstance(mission_id, str) or not mission_id:
        raise V4_5ArtifactError("potential-flow resume mission identity is invalid")
    stale_transactions: list[tuple[Path, str]] = []
    for relative in (
        ".v4_pending/resume.json.next",
        ".v4_pending/resume.json.initial",
        ".v4_pending/manifest.json.partial",
    ):
        transaction = _safe_pending_member(
            root, relative, label="stale writer transaction"
        )
        if transaction.exists() or transaction.is_symlink():
            if not transaction.is_file() or transaction.is_symlink():
                raise V4_5ArtifactError("stale writer transaction is not regular")
            stale_transactions.append(
                (
                    transaction,
                    sha256_file(
                        transaction,
                        max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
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
        raise V4_5ArtifactError("potential-flow pending journal record is invalid")
    shard_id = pending.get("shard_id")
    if not isinstance(shard_id, str) or not shard_id:
        raise V4_5ArtifactError("potential-flow pending shard id is invalid")
    target = _safe_pending_member(root, pending.get("path"), label="pending target")
    temp = _safe_pending_member(root, pending.get("temp_path"), label="pending temp")
    recoverable: dict[str, str] = {}
    if target.exists() or target.is_symlink():
        if not target.is_file() or target.is_symlink():
            raise V4_5ArtifactError("potential-flow pending target is not regular")
        valid = _pending_data_is_valid(
            target,
            shard_id=shard_id,
            root=root,
            scope=scope,
            config=config,
        )
        if not valid and shard_id.startswith("metadata::"):
            valid = _pending_metadata_is_valid(
                target,
                shard_id=shard_id,
                root=root,
                config=config,
                contract=contract,
                scope=scope,
                shards=shards,
                identity=identity,
                mission_id=mission_id,
                registered_root=registered_root,
            )
        if not valid and shard_id.startswith("view::"):
            valid = _pending_view_is_valid(
                target,
                shard_id=shard_id,
                root=root,
                config=config,
                scope=scope,
            )
        if not valid:
            raise V4_5ArtifactError("published pending shard failed validation")
        recoverable[shard_id] = sha256_file(
            target, max_bytes=_relative_ceiling(str(pending["path"]))
        )
    temp_digest: str | None = None
    temp_valid = False
    if temp.exists() or temp.is_symlink():
        if not temp.is_file() or temp.is_symlink():
            raise V4_5ArtifactError("potential-flow pending temp is not regular")
        temp_digest = sha256_file(
            temp, max_bytes=_relative_ceiling(str(pending["path"]))
        )
        temp_valid = _pending_data_is_valid(
            temp,
            shard_id=shard_id,
            root=root,
            scope=scope,
            config=config,
        )
        if not temp_valid and shard_id.startswith("metadata::"):
            temp_valid = _pending_metadata_is_valid(
                temp,
                shard_id=shard_id,
                root=root,
                config=config,
                contract=contract,
                scope=scope,
                shards=shards,
                identity=identity,
                mission_id=mission_id,
                registered_root=registered_root,
            )
        if not temp_valid and shard_id.startswith("view::"):
            temp_valid = _pending_view_is_valid(
                temp,
                shard_id=shard_id,
                root=root,
                config=config,
                scope=scope,
            )
        if recoverable and temp_valid and temp_digest != recoverable[shard_id]:
            raise V4_5ArtifactError("pending target and temp have different bytes")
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
    completed = {item.shard_id for item in plan.completed_shards}
    for path, expected_digest in inspection.stale_transactions:
        if (
            sha256_file(path, max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES)
            != expected_digest
        ):
            raise V4_5ArtifactError("stale writer transaction changed")
        path.unlink()
    pending = plan.pending_shard
    if pending is None:
        return completed
    recovered = {item.shard_id: item for item in plan.recovered_shards}
    if pending.shard_id in recovered:
        if pending.temp_path.exists():
            if pending.temp_sha256 != inspection.pending_temp_sha256:
                raise V4_5ArtifactError("potential-flow pending temp changed")
            pending.temp_path.unlink()
        _record_completed(root, pending.shard_id, pending.relative_path)
        completed.add(pending.shard_id)
        return completed
    if pending.temp_path.exists():
        if pending.temp_sha256 != inspection.pending_temp_sha256:
            raise V4_5ArtifactError("potential-flow pending temp changed")
        if inspection.pending_temp_valid:
            _publish_atomic(pending.temp_path, pending.path)
            _record_completed(root, pending.shard_id, pending.relative_path)
            completed.add(pending.shard_id)
            return completed
        pending.temp_path.unlink()
    _clear_pending(root, pending.shard_id, pending.relative_path)
    return completed


def _completed_inventory(root: Path) -> dict[str, str]:
    ledger = _load_resume(root / RESUME_LEDGER_NAME)
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_5ArtifactError("potential-flow completed-shard ledger is invalid")
    result: dict[str, str] = {}
    for row in completed:
        if not isinstance(row, Mapping):
            raise V4_5ArtifactError("potential-flow completed shard is invalid")
        shard_id = row.get("shard_id")
        digest = row.get("sha256")
        if not isinstance(shard_id, str) or not isinstance(digest, str):
            raise V4_5ArtifactError(
                "potential-flow completed shard identity is invalid"
            )
        result[shard_id] = digest
    return result


def _norm_difference(left: Sequence[Any], right: Sequence[Any]) -> float:
    if len(left) != len(right):
        raise V4_5ArtifactError("potential-flow endpoint dimensions changed")
    return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(left, right)))


def _refinement_key(summary: Mapping[str, Any]) -> tuple[str, ...]:
    spec = summary.get("spec")
    if not isinstance(spec, Mapping):
        raise V4_5ArtifactError("potential-flow refinement summary lacks a spec")
    return (
        str(summary["case_id"]),
        str(summary["mechanism_id"]),
        str(summary["start_id"]),
        str(summary["potential_id"]),
        str(summary["policy_id"]),
    )


def _refinement_report(
    root: Path,
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
) -> dict[str, Any]:
    cases = flow_case_ids(config, "study")
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    grouped: dict[tuple[str, ...], dict[float, Mapping[str, Any]]] = {}
    calibration_inventory: list[dict[str, str]] = []
    completed = _completed_inventory(root)
    for case_id in cases:
        for mechanism_id in mechanisms:
            shard_id = f"calibration::{case_id}::{mechanism_id}"
            if shard_id not in completed:
                raise V4_5ArtifactError(
                    "refinement report requires every frozen calibration shard"
                )
            relative = shards[shard_id]
            calibration_inventory.append(
                {
                    "shard_id": shard_id,
                    "path": relative,
                    "sha256": completed[shard_id],
                }
            )
            summaries = _validate_trajectory_shard(
                root / relative,
                case_id=case_id,
                mechanism_id=mechanism_id,
                scope="study",
                partition="calibration",
                config=config,
            )
            for summary in summaries:
                key = _refinement_key(summary)
                dt = float(summary["spec"]["dt"])
                if dt in grouped.setdefault(key, {}):
                    raise V4_5ArtifactError("duplicate retained refinement timestep")
                grouped[key][dt] = summary

    expected_dt = (
        float(config["common"]["base_dt"]),
        *(float(item) for item in config["study"]["refinement"]["dt"]),
    )
    convergence = contract["convergence"]
    floor = float(convergence["roundoff_floor"])
    q_limit = float(convergence["finest_q_discrepancy_max"])
    x_limit = float(convergence["finest_x_over_L_discrepancy_max"])
    records: list[dict[str, Any]] = []
    for key in sorted(grouped):
        by_dt = grouped[key]
        if set(by_dt) != set(expected_dt):
            raise V4_5ArtifactError("retained refinement timestep bank is incomplete")
        coarse, half, fine = (by_dt[dt] for dt in expected_dt)
        assessment = assess_stored_flow_refinement_summaries(
            coarse,
            half,
            fine,
            roundoff_floor=floor,
            q_tolerance=q_limit,
            x_normalized_tolerance=x_limit,
        )
        records.append(
            {
                "case_id": key[0],
                "mechanism_id": key[1],
                "start_id": key[2],
                "potential_id": key[3],
                "policy_id": key[4],
                **assessment,
            }
        )
    expected_groups = (
        len(cases)
        * len(mechanisms)
        * len(potential_ids(config))
        * len(policy_ids(config))
    )
    if len(records) != expected_groups:
        raise V4_5ArtifactError(
            f"refinement report expected {expected_groups} groups, got {len(records)}"
        )
    calibration_record_limit = _trajectory_record_ceiling(
        config, scope="study", partition="calibration"
    )

    def calibration_records(
        case_id: str, mechanism_id: str
    ) -> Iterator[dict[str, Any]]:
        return _iter_gzip_records(
            root / shards[f"calibration::{case_id}::{mechanism_id}"],
            max_records=calibration_record_limit,
        )

    classify_retained_success_stopping_events(
        records,
        calibration_records=calibration_records,
        roundoff_floor=floor,
        q_tolerance=q_limit,
        x_normalized_tolerance=x_limit,
    )
    counts = Counter(str(item["classification"]) for item in records)
    return {
        "schema_version": POTENTIAL_FLOW_REFINEMENT_SCHEMA,
        "scope": "study",
        "freeze_order": (
            "all retained calibration shards and this report precede remaining "
            "primary trajectory shards"
        ),
        "calibration_inventory": calibration_inventory,
        "expected_groups": expected_groups,
        "observed_groups": len(records),
        "classification_counts": dict(sorted(counts.items())),
        "records": records,
    }


def _assert_retained_refinement_gate(report: Mapping[str, Any]) -> None:
    """Block the primary study bank on an unresolved retained ODE failure."""
    counts = report.get("classification_counts")
    if not isinstance(counts, Mapping):
        raise V4_5ArtifactError(
            "retained refinement report lacks classification counts"
        )
    allowed = {"converged", "event_sensitive", "refinement_diverged"}
    if not set(counts).issubset(allowed):
        raise V4_5ArtifactError(
            "retained refinement report contains an unknown classification"
        )
    try:
        divergent = int(counts.get("refinement_diverged", 0))
        converged = int(counts.get("converged", 0))
        event_sensitive = int(counts.get("event_sensitive", 0))
        expected = int(report["expected_groups"])
        observed = int(report["observed_groups"])
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_5ArtifactError(
            "retained refinement report counts are invalid"
        ) from exc
    if min(divergent, converged, event_sensitive, expected, observed) < 0:
        raise V4_5ArtifactError("retained refinement report counts must be nonnegative")
    if observed != expected or divergent + converged + event_sensitive != expected:
        raise V4_5ArtifactError(
            "retained refinement report classification coverage changed"
        )
    if divergent:
        raise V4_5ArtifactError(
            "retained refinement gate failed for "
            f"{divergent} strata; the primary study bank was not started"
        )


def _all_summaries(
    root: Path,
    *,
    config: Mapping[str, Any],
    scope: str,
    shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    cases = flow_case_ids(config, scope)
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    partitions = ("primary",) if scope == "smoke" else ("calibration", "primary")
    for partition in partitions:
        for case_id in cases:
            for mechanism_id in mechanisms:
                shard_id = f"{partition}::{case_id}::{mechanism_id}"
                summaries.extend(
                    _validate_trajectory_shard(
                        root / shards[shard_id],
                        case_id=case_id,
                        mechanism_id=mechanism_id,
                        scope=scope,
                        partition=partition,
                        config=config,
                    )
                )
    return summaries


def _primary_summaries(
    root: Path,
    *,
    config: Mapping[str, Any],
    shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    summaries = _all_summaries(
        root,
        config=config,
        scope="study",
        shards=shards,
    )
    primary: list[dict[str, Any]] = []
    for summary in summaries:
        spec = summary.get("spec")
        source = spec.get("source_identity") if isinstance(spec, Mapping) else None
        if isinstance(source, Mapping) and source.get("run_kind") == "primary":
            primary.append(summary)
    expected = expected_primary_trajectory_attempts(config, "study")
    if len(primary) != expected:
        raise V4_5ArtifactError(
            "adaptive selection requires the complete primary summary bank"
        )
    return primary


def _adaptive_plans(
    banks: Sequence[PotentialFlowCaseBank],
    primary_summaries: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> tuple[
    tuple[AdaptiveFlowRefinementPlan, ...],
    dict[str, RetainedFlowArm],
]:
    primary_specs: dict[str, FlowRunSpec] = {}
    for _retained, spec in iter_potential_flow_run_specs(
        banks,
        scope="study",
        config=config,
        contract=contract,
        include_refinement=False,
    ):
        if _run_kind(spec) != "primary":
            raise V4_5ArtifactError(
                "adaptive source iterator emitted a non-primary run"
            )
        if spec.run_id in primary_specs:
            raise V4_5ArtifactError("adaptive source iterator duplicated a run ID")
        primary_specs[spec.run_id] = spec
    stored_ids = {str(summary["run_id"]) for summary in primary_summaries}
    if len(stored_ids) != len(primary_summaries) or stored_ids != set(primary_specs):
        raise V4_5ArtifactError(
            "stored primary summaries disagree with the declared adaptive source bank"
        )
    selections = select_adaptive_potential_flow_predecessors(
        primary_summaries,
        config=config,
        contract=contract,
        require_complete_bank=True,
    )
    plans = build_adaptive_potential_flow_refinement_plan(
        selections,
        primary_specs_by_run_id=primary_specs,
        config=config,
        contract=contract,
    )
    selected_ids = {plan.selection.predecessor_run_id for plan in plans}
    if len(selected_ids) != len(plans) or not selected_ids.issubset(primary_specs):
        raise V4_5ArtifactError("adaptive predecessor identity changed")
    retained_by_predecessor: dict[str, RetainedFlowArm] = {}
    successor_ids: set[str] = set()
    for retained, spec in iter_adaptive_potential_flow_run_specs(banks, plans):
        predecessor = spec.source_identity.get("predecessor_run_id")
        if not isinstance(predecessor, str) or predecessor not in selected_ids:
            raise V4_5ArtifactError("adaptive retained resolution changed")
        existing = retained_by_predecessor.setdefault(predecessor, retained)
        if existing != retained or spec.run_id in successor_ids:
            raise V4_5ArtifactError("adaptive retained resolution is duplicated")
        successor_ids.add(spec.run_id)
    expected_successors = {
        spec.run_id for plan in plans for spec in plan.successor_specs
    }
    if successor_ids != expected_successors:
        raise V4_5ArtifactError("adaptive retained resolution is incomplete")
    return plans, retained_by_predecessor


def _adaptive_shard_id(
    *,
    case_id: str,
    mechanism_id: str,
    potential_id: str,
    policy_id: str,
) -> str:
    return f"adaptive::{case_id}::{mechanism_id}::{potential_id}::{policy_id}"


def _primary_inventory(
    root: Path,
    *,
    config: Mapping[str, Any],
    shards: Mapping[str, str],
) -> list[dict[str, str]]:
    completed = _completed_inventory(root)
    records: list[dict[str, str]] = []
    for case_id in flow_case_ids(config, "study"):
        for mechanism_id in tuple(str(item) for item in config["common"]["mechanisms"]):
            for partition in ("calibration", "primary"):
                shard_id = f"{partition}::{case_id}::{mechanism_id}"
                digest = completed.get(shard_id)
                if digest is None:
                    raise V4_5ArtifactError(
                        "adaptive selection precedes a complete primary shard bank"
                    )
                records.append(
                    {
                        "shard_id": shard_id,
                        "path": shards[shard_id],
                        "sha256": digest,
                    }
                )
    return records


def _adaptive_selection_payload(
    root: Path,
    plans: Sequence[AdaptiveFlowRefinementPlan],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
    identity: ProductionIdentity,
    mission_id: str,
) -> dict[str, Any]:
    reason_counts: Counter[str] = Counter()
    partition_attempts: Counter[str] = Counter()
    plan_rows: list[dict[str, Any]] = []
    successor_ids: set[str] = set()
    for plan in plans:
        selection = plan.selection
        if not selection.reason_codes or len(plan.successor_specs) != 2:
            raise V4_5ArtifactError("adaptive refinement plan is incomplete")
        for reason in selection.reason_codes:
            reason_counts[reason] += 1
        for spec in plan.successor_specs:
            if spec.run_id in successor_ids:
                raise V4_5ArtifactError("adaptive successor run ID is duplicated")
            successor_ids.add(spec.run_id)
            partition_attempts[
                _adaptive_shard_id(
                    case_id=spec.case_id,
                    mechanism_id=spec.mechanism_id,
                    potential_id=spec.potential_id,
                    policy_id=spec.policy_id,
                )
            ] += 1
        plan_rows.append(plan.to_dict())
    declared_adaptive = {
        shard_id for shard_id in shards if shard_id.startswith("adaptive::")
    }
    if not set(partition_attempts).issubset(declared_adaptive):
        raise V4_5ArtifactError("adaptive plan escaped the predeclared shard bank")
    partition_counts = {
        shard_id: partition_attempts.get(shard_id, 0)
        for shard_id in sorted(declared_adaptive)
    }
    max_partition_attempts = len(trajectory_start_indices(config)) * len(
        config["study"]["refinement"]["dt"]
    )
    if any(
        count < 0 or count > max_partition_attempts or count % 2
        for count in partition_counts.values()
    ):
        raise V4_5ArtifactError("adaptive partition exceeds its frozen bound")
    return {
        "schema_version": POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA,
        "scope": "study",
        "mission_id": mission_id,
        "production_identity": _identity_payload(identity),
        "experiment_config_digest": potential_flow_experiment_digest(config),
        "contract_digest": potential_flow_contract_digest(contract),
        "selector_contract": dict(config["study"]["refinement"]["adaptive_selection"]),
        "primary_attempt_count": expected_primary_trajectory_attempts(config, "study"),
        "primary_shards": _primary_inventory(
            root,
            config=config,
            shards=shards,
        ),
        "selected_predecessor_count": len(plans),
        "expected_adaptive_attempts": len(successor_ids),
        "reason_counts": dict(sorted(reason_counts.items())),
        "partition_attempt_counts": partition_counts,
        "plans": plan_rows,
    }


def _adaptive_specs_by_shard(
    plans: Sequence[AdaptiveFlowRefinementPlan],
    *,
    shards: Mapping[str, str],
) -> dict[str, tuple[FlowRunSpec, ...]]:
    grouped: dict[str, list[FlowRunSpec]] = {
        shard_id: [] for shard_id in shards if shard_id.startswith("adaptive::")
    }
    seen: set[str] = set()
    for plan in plans:
        for spec in plan.successor_specs:
            shard_id = _adaptive_shard_id(
                case_id=spec.case_id,
                mechanism_id=spec.mechanism_id,
                potential_id=spec.potential_id,
                policy_id=spec.policy_id,
            )
            if shard_id not in grouped:
                raise V4_5ArtifactError("adaptive spec escaped its declared shard")
            if spec.run_id in seen:
                raise V4_5ArtifactError("adaptive spec run ID is duplicated")
            seen.add(spec.run_id)
            grouped[shard_id].append(spec)
    return {key: tuple(value) for key, value in grouped.items()}


def _adaptive_summaries(
    root: Path,
    plans: Sequence[AdaptiveFlowRefinementPlan],
    *,
    config: Mapping[str, Any],
    shards: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    summaries: dict[str, dict[str, Any]] = {}
    by_shard = _adaptive_specs_by_shard(plans, shards=shards)
    for shard_id in sorted(by_shard):
        parts = shard_id.split("::")
        if len(parts) != 5:
            raise V4_5ArtifactError("adaptive shard identity is invalid")
        _, case_id, mechanism_id, _potential_id, _policy_id = parts
        specs = by_shard[shard_id]
        rows = _validate_trajectory_shard(
            root / shards[shard_id],
            case_id=case_id,
            mechanism_id=mechanism_id,
            scope="study",
            partition="adaptive",
            config=config,
            expected_run_ids=tuple(spec.run_id for spec in specs),
        )
        for summary in rows:
            run_id = str(summary["run_id"])
            if run_id in summaries:
                raise V4_5ArtifactError("adaptive summary run ID is duplicated")
            summaries[run_id] = summary
    expected = sum(len(plan.successor_specs) for plan in plans)
    if len(summaries) != expected:
        raise V4_5ArtifactError("adaptive summary count changed")
    return summaries


def _adaptive_refinement_records(
    root: Path,
    plans: Sequence[AdaptiveFlowRefinementPlan],
    primary_summaries: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    primary_by_id = {str(summary["run_id"]): summary for summary in primary_summaries}
    if len(primary_by_id) != len(primary_summaries):
        raise V4_5ArtifactError("adaptive primary summary ID is duplicated")
    adaptive_by_id = _adaptive_summaries(
        root,
        plans,
        config=config,
        shards=shards,
    )
    convergence = contract["convergence"]
    floor = float(convergence["roundoff_floor"])
    q_limit = float(convergence["finest_q_discrepancy_max"])
    x_limit = float(convergence["finest_x_over_L_discrepancy_max"])
    assessments: list[dict[str, Any]] = []
    for plan in plans:
        selection = plan.selection
        coarse = primary_by_id.get(selection.predecessor_run_id)
        if coarse is None or len(plan.successor_specs) != 2:
            raise V4_5ArtifactError("adaptive assessment predecessor is missing")
        coarse_spec = coarse.get("spec")
        if not isinstance(coarse_spec, Mapping) or any(
            coarse.get(name) != getattr(selection, name)
            for name in (
                "case_id",
                "start_id",
                "goal_id",
                "mechanism_id",
                "potential_id",
                "policy_id",
            )
        ):
            raise V4_5ArtifactError("adaptive assessment predecessor changed")
        if (
            coarse.get("terminal_code") != selection.terminal_code
            or float(coarse_spec.get("dt", -1.0)) != selection.primary_dt
        ):
            raise V4_5ArtifactError("adaptive assessment trigger identity changed")
        half = adaptive_by_id.get(plan.successor_specs[0].run_id)
        quarter = adaptive_by_id.get(plan.successor_specs[1].run_id)
        if half is None or quarter is None:
            raise V4_5ArtifactError("adaptive assessment successor is missing")
        assessment = assess_stored_flow_refinement_summaries(
            coarse,
            half,
            quarter,
            roundoff_floor=floor,
            q_tolerance=q_limit,
            x_normalized_tolerance=x_limit,
        )
        assessments.append(
            {
                **assessment,
                "schema_version": POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA,
                "record_kind": "refinement_assessment",
                "case_id": selection.case_id,
                "start_id": selection.start_id,
                "goal_id": selection.goal_id,
                "mechanism_id": selection.mechanism_id,
                "potential_id": selection.potential_id,
                "policy_id": selection.policy_id,
                "predecessor_run_id": selection.predecessor_run_id,
                "reason_codes": list(selection.reason_codes),
                "coordinate_pair_run_ids": list(selection.coordinate_pair_run_ids),
                "trigger_diagnostics": dict(selection.trigger_diagnostics),
            }
        )
    completed = _completed_inventory(root)
    adaptive_inventory: list[dict[str, str]] = []
    for shard_id in sorted(
        shard_id for shard_id in shards if shard_id.startswith("adaptive::")
    ):
        digest = completed.get(shard_id)
        if digest is None:
            raise V4_5ArtifactError(
                "adaptive report requires every declared trajectory shard"
            )
        adaptive_inventory.append(
            {
                "shard_id": shard_id,
                "path": shards[shard_id],
                "sha256": digest,
            }
        )
    selection_digest = completed.get(_ADAPTIVE_SELECTION_SHARD_ID)
    if selection_digest is None:
        raise V4_5ArtifactError("adaptive report lacks its frozen selection")
    classification_counts = Counter(str(row["classification"]) for row in assessments)
    terminal_counts = Counter(
        str(summary["terminal_code"]) for summary in adaptive_by_id.values()
    )
    header = {
        "schema_version": POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA,
        "record_kind": "report_header",
        "scope": "study",
        "selection_shard": {
            "shard_id": _ADAPTIVE_SELECTION_SHARD_ID,
            "path": shards[_ADAPTIVE_SELECTION_SHARD_ID],
            "sha256": selection_digest,
        },
        "adaptive_inventory": adaptive_inventory,
        "primary_attempt_count": len(primary_summaries),
        "selected_predecessor_count": len(plans),
        "expected_adaptive_attempts": 2 * len(plans),
        "observed_adaptive_attempts": len(adaptive_by_id),
        "classification_counts": dict(sorted(classification_counts.items())),
        "terminal_code_counts": dict(sorted(terminal_counts.items())),
        "denominator_statement": (
            "Outcome-selected adaptive refinements are numerical diagnostics and "
            "are not pooled into fixed primary mechanism-effect denominators."
        ),
    }
    return [header, *assessments]


def _summary_role(summary: Mapping[str, Any]) -> str:
    spec = summary.get("spec")
    if not isinstance(spec, Mapping):
        raise V4_5ArtifactError("paired readout summary lacks a run spec")
    source = spec.get("source_identity")
    if not isinstance(source, Mapping):
        raise V4_5ArtifactError("paired readout summary lacks source identity")
    role = source.get("run_kind")
    if role not in {"primary", "retained_refinement"}:
        raise V4_5ArtifactError("paired readout run kind is invalid")
    return str(role)


def _summary_metrics(summary: Mapping[str, Any]) -> dict[str, Any]:
    metrics = summary.get("metrics")
    if not isinstance(metrics, Mapping):
        raise V4_5ArtifactError("paired readout summary lacks metrics")
    return {
        "run_id": str(summary["run_id"]),
        "terminal_code": str(summary["terminal_code"]),
        "final_t": float(summary["final_t"]),
        "terminal_error": float(metrics["terminal_error"]),
        "normalized_terminal_error": float(metrics["normalized_terminal_error"]),
        "path_length_u": float(metrics["path_length_u"]),
        "path_length_q": float(metrics["path_length_q"]),
        "path_length_x": float(metrics["path_length_x"]),
        "peak_rate_utilization": metrics["peak_rate_utilization"],
        "potential_decrease": float(metrics["potential_decrease"]),
        "potential_increase_count": int(metrics["potential_increase_count"]),
        "max_coordinate_realization_residual": float(
            metrics["max_coordinate_realization_residual"]
        ),
    }


def _mechanism_pair_key(summary: Mapping[str, Any]) -> tuple[Any, ...]:
    spec = summary["spec"]
    if not isinstance(spec, Mapping):
        raise V4_5ArtifactError("mechanism pair lacks a run spec")
    return (
        str(summary["case_id"]),
        str(summary["start_id"]),
        str(summary["goal_id"]),
        str(summary["potential_id"]),
        str(summary["policy_id"]),
        float(spec["dt"]),
        _summary_role(summary),
    )


def _coordinate_pair_key(summary: Mapping[str, Any]) -> tuple[Any, ...]:
    spec = summary["spec"]
    if not isinstance(spec, Mapping):
        raise V4_5ArtifactError("coordinate pair lacks a run spec")
    return (
        str(summary["case_id"]),
        str(summary["start_id"]),
        str(summary["goal_id"]),
        str(summary["mechanism_id"]),
        str(summary["potential_id"]),
        float(spec["dt"]),
        _summary_role(summary),
    )


def _paired_readout_records(
    summaries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    mechanism_groups: dict[tuple[Any, ...], dict[str, Mapping[str, Any]]] = {}
    coordinate_groups: dict[tuple[Any, ...], dict[str, Mapping[str, Any]]] = {}
    for summary in summaries:
        mechanism_id = str(summary["mechanism_id"])
        if mechanism_id in {"fourbar", "span_matched_gearbox"}:
            key = _mechanism_pair_key(summary)
            arms = mechanism_groups.setdefault(key, {})
            if mechanism_id in arms:
                raise V4_5ArtifactError("duplicate mechanism-pair outcome")
            arms[mechanism_id] = summary
        policy_id = str(summary["policy_id"])
        if policy_id in {"q_euclidean", "u_covariant_q_control"}:
            key = _coordinate_pair_key(summary)
            policies = coordinate_groups.setdefault(key, {})
            if policy_id in policies:
                raise V4_5ArtifactError("duplicate coordinate-control outcome")
            policies[policy_id] = summary

    records: list[dict[str, Any]] = []
    for key, arms in sorted(mechanism_groups.items(), key=lambda item: str(item[0])):
        if set(arms) != {"fourbar", "span_matched_gearbox"}:
            raise V4_5ArtifactError(f"incomplete mechanism pair for {key}")
        fourbar = arms["fourbar"]
        gearbox = arms["span_matched_gearbox"]
        left = _summary_metrics(fourbar)
        right = _summary_metrics(gearbox)
        common_success = (
            left["terminal_code"] == "success" and right["terminal_code"] == "success"
        )
        differences = None
        if common_success:
            differences = {
                name: float(left[name]) - float(right[name])
                for name in (
                    "final_t",
                    "terminal_error",
                    "normalized_terminal_error",
                    "path_length_u",
                    "path_length_q",
                    "path_length_x",
                    "potential_decrease",
                )
            }
        records.append(
            {
                "schema_version": POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA,
                "record_kind": "mechanism_pair",
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "potential_id": key[3],
                "policy_id": key[4],
                "dt": key[5],
                "run_kind": key[6],
                "pair_status": (
                    "common_success" if common_success else "paired_non_success"
                ),
                "common_success_denominator_eligible": common_success,
                "fourbar": left,
                "span_matched_gearbox": right,
                "fourbar_minus_span_matched_gearbox": differences,
            }
        )

    for key, policies in sorted(
        coordinate_groups.items(), key=lambda item: str(item[0])
    ):
        if set(policies) != {"q_euclidean", "u_covariant_q_control"}:
            raise V4_5ArtifactError(f"incomplete coordinate-control pair for {key}")
        baseline = policies["q_euclidean"]
        covariant = policies["u_covariant_q_control"]
        baseline_metrics = _summary_metrics(baseline)
        covariant_metrics = _summary_metrics(covariant)
        spec = baseline["spec"]
        if not isinstance(spec, Mapping):
            raise V4_5ArtifactError("coordinate-control baseline spec is invalid")
        length_scale = float(spec["length_scale"])
        records.append(
            {
                "schema_version": POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA,
                "record_kind": "coordinate_control_pair",
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "mechanism_id": key[3],
                "potential_id": key[4],
                "dt": key[5],
                "run_kind": key[6],
                "both_success": (
                    baseline_metrics["terminal_code"] == "success"
                    and covariant_metrics["terminal_code"] == "success"
                ),
                "terminal_status_match": (
                    baseline_metrics["terminal_code"]
                    == covariant_metrics["terminal_code"]
                ),
                "q_euclidean": baseline_metrics,
                "u_covariant_q_control": covariant_metrics,
                "endpoint_q_discrepancy": _norm_difference(
                    baseline["final_q"], covariant["final_q"]
                ),
                "endpoint_x_normalized_discrepancy": (
                    _norm_difference(baseline["final_x"], covariant["final_x"])
                    / length_scale
                ),
                "terminal_time_discrepancy": abs(
                    float(baseline["final_t"]) - float(covariant["final_t"])
                ),
                "path_length_q_discrepancy": abs(
                    float(baseline["metrics"]["path_length_q"])
                    - float(covariant["metrics"]["path_length_q"])
                ),
                "path_length_x_discrepancy": abs(
                    float(baseline["metrics"]["path_length_x"])
                    - float(covariant["metrics"]["path_length_x"])
                ),
            }
        )
    return records


def _aggregate_payloads(
    root: Path,
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    scope: str,
    shards: Mapping[str, str],
    identity: ProductionIdentity,
    mission_id: str,
    registered_root: str,
) -> tuple[dict[str, Any], dict[str, tuple[str, Any]]]:
    cases = flow_case_ids(config, scope)
    expected_fields = expected_field_rows(config, scope)
    field_statuses: Counter[str] = Counter()
    field_ids: set[str] = set()
    for case_id in cases:
        path = root / shards[f"field::{case_id}"]
        per_case = expected_fields // len(cases)
        for row in _iter_gzip_records(path, max_records=per_case):
            field_id = row.get("field_id")
            status = row.get("status")
            if (
                row.get("case_id") != case_id
                or not isinstance(field_id, str)
                or field_id in field_ids
                or not isinstance(status, str)
            ):
                raise V4_5ArtifactError("potential-flow field bank identity changed")
            field_ids.add(field_id)
            field_statuses[status] += 1
    if len(field_ids) != expected_fields:
        raise V4_5ArtifactError("potential-flow field bank count changed")

    fixed_summaries = _all_summaries(root, config=config, scope=scope, shards=shards)
    adaptive_summaries = (
        _stored_adaptive_summaries(root, config=config, shards=shards)
        if scope == "study"
        else []
    )
    expected_adaptive = 0
    if scope == "study":
        adaptive_selection = _read_json(
            root / shards[_ADAPTIVE_SELECTION_SHARD_ID],
            label="potential-flow adaptive selection",
        )
        if (
            not isinstance(adaptive_selection, Mapping)
            or adaptive_selection.get("schema_version")
            != POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA
        ):
            raise V4_5ArtifactError("potential-flow adaptive selection changed")
        expected_adaptive = int(
            adaptive_selection.get("expected_adaptive_attempts", -1)
        )
        if expected_adaptive != len(adaptive_summaries):
            raise V4_5ArtifactError("potential-flow adaptive denominator changed")
    summaries = [*fixed_summaries, *adaptive_summaries]
    run_ids = [str(item["run_id"]) for item in summaries]
    if len(set(run_ids)) != len(run_ids):
        raise V4_5ArtifactError("potential-flow package has duplicate run ids")
    terminal_codes = Counter(str(item["terminal_code"]) for item in summaries)
    fixed_run_kinds = Counter(
        str(item["spec"]["source_identity"]["run_kind"]) for item in fixed_summaries
    )
    adaptive_run_kinds = Counter(
        str(item["spec"]["source_identity"]["run_kind"]) for item in adaptive_summaries
    )
    expected_primary = expected_primary_trajectory_attempts(config, scope)
    expected_refinement = expected_retained_refinement_attempts(config, scope)
    if fixed_run_kinds != Counter(
        {"primary": expected_primary, "retained_refinement": expected_refinement}
    ):
        raise V4_5ArtifactError("potential-flow primary/refinement counts changed")
    if adaptive_run_kinds not in (
        Counter(),
        Counter({"adaptive_refinement": len(adaptive_summaries)}),
    ):
        raise V4_5ArtifactError("potential-flow adaptive run kinds changed")
    paired_records = _paired_readout_records(fixed_summaries)
    mechanism_pairs = [
        item for item in paired_records if item["record_kind"] == "mechanism_pair"
    ]
    coordinate_pairs = [
        item
        for item in paired_records
        if item["record_kind"] == "coordinate_control_pair"
    ]
    expected_pair_count = len(fixed_summaries) // 3
    if len(fixed_summaries) % 3 or len(mechanism_pairs) != expected_pair_count:
        raise V4_5ArtifactError("potential-flow mechanism-pair denominator changed")
    if len(coordinate_pairs) != expected_pair_count:
        raise V4_5ArtifactError("potential-flow coordinate-control denominator changed")

    aggregate: dict[str, Any] = {
        "schema_version": POTENTIAL_FLOW_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_field_rows": len(field_ids),
        "field_status_counts": dict(sorted(field_statuses.items())),
        "n_trajectory_attempts": len(summaries),
        "n_fixed_trajectory_attempts": len(fixed_summaries),
        "n_primary_trajectory_attempts": fixed_run_kinds["primary"],
        "n_retained_refinement_attempts": fixed_run_kinds["retained_refinement"],
        "n_adaptive_refinement_attempts": len(adaptive_summaries),
        "terminal_code_counts": dict(sorted(terminal_codes.items())),
        "n_non_success_terminal_outcomes": (
            len(summaries) - terminal_codes.get("success", 0)
        ),
        "paired_readout": {
            "n_mechanism_pairs": len(mechanism_pairs),
            "n_mechanism_common_success": sum(
                bool(item["common_success_denominator_eligible"])
                for item in mechanism_pairs
            ),
            "n_coordinate_control_pairs": len(coordinate_pairs),
            "n_coordinate_terminal_status_match": sum(
                bool(item["terminal_status_match"]) for item in coordinate_pairs
            ),
            "n_coordinate_both_success": sum(
                bool(item["both_success"]) for item in coordinate_pairs
            ),
            "metric_contract": (
                "mechanism differences are reported only on exact common-success "
                "pairs; all paired non-success outcomes remain in the unconditional "
                "denominator; coordinate-control discrepancies remain separate"
            ),
        },
        "retained_state_records": sum(
            int(item["retained_state_records"]) for item in summaries
        ),
        "retained_step_records": sum(
            int(item["retained_step_records"]) for item in summaries
        ),
        "finite_start_measure_statement": (
            "Retained trajectory counts describe the declared nine-start, finite-"
            "horizon bank; they are not a continuous basin volume or global theorem."
        ),
    }
    production = {
        "mission_id": mission_id,
        "registered_root": registered_root,
        "production_identity": _identity_payload(identity),
    }
    selection = {
        "scope": scope,
        "selection_statement": config["selection_statement"],
        "case_ids": list(cases),
        "field_grid_indices": [list(item) for item in field_grid_indices(config)],
        "trajectory_start_indices": [
            list(item) for item in trajectory_start_indices(config)
        ],
        "target_grid_index": list(config["common"]["target_grid_index"]),
        "mechanisms": list(config["common"]["mechanisms"]),
        "potentials": list(potential_ids(config)),
        "policies": list(policy_ids(config)),
        "scope_selection": dict(config[scope]),
    }
    validation = {
        "schema_version": POTENTIAL_FLOW_VALIDATION_SCHEMA,
        "scope": scope,
        "expected_field_rows": expected_fields,
        "observed_field_rows": len(field_ids),
        "unique_field_ids": len(field_ids),
        "expected_primary_trajectory_attempts": expected_primary,
        "observed_primary_trajectory_attempts": fixed_run_kinds["primary"],
        "expected_retained_refinement_attempts": expected_refinement,
        "observed_retained_refinement_attempts": fixed_run_kinds["retained_refinement"],
        "expected_adaptive_refinement_attempts": expected_adaptive,
        "observed_adaptive_refinement_attempts": len(adaptive_summaries),
        "unique_run_ids": len(set(run_ids)),
        "all_terminal_outcomes_typed": len(summaries),
        "n_silent_drops": 0,
        "flattened_trajectory_transport": True,
        "expected_mechanism_pairs": expected_pair_count,
        "observed_mechanism_pairs": len(mechanism_pairs),
        "expected_coordinate_control_pairs": expected_pair_count,
        "observed_coordinate_control_pairs": len(coordinate_pairs),
        **production,
    }
    task_bank = potential_flow_task_bank(config, contract, scope=scope)
    payloads: dict[str, tuple[str, Any]] = {
        "metadata::aggregate": ("json", aggregate),
        "metadata::config": ("json", dict(config)),
        "metadata::contract": ("json", dict(contract)),
        "metadata::identity": ("json", production),
        "metadata::paired": ("gzip", paired_records),
        "metadata::selection": ("json", selection),
        "metadata::source": (
            "json",
            {
                "source": dict(config["source"]),
                "contract": dict(config["contract"]),
                **production,
            },
        ),
        "metadata::task_bank": ("json", task_bank),
        "metadata::validation": ("json", validation),
    }
    return aggregate, payloads


def _stored_refinement_records(
    root: Path, *, scope: str, config: Mapping[str, Any]
) -> tuple[Mapping[str, Any], ...]:
    if scope == "smoke":
        return ()
    report = _read_json(
        root / "refinement.json",
        label="potential-flow refinement report",
    )
    if not isinstance(report, Mapping):
        raise V4_5ArtifactError("potential-flow refinement report is invalid")
    records = report.get("records")
    if not isinstance(records, list) or any(
        not isinstance(item, Mapping) for item in records
    ):
        raise V4_5ArtifactError("potential-flow refinement records are invalid")
    retained = tuple(item for item in records if isinstance(item, Mapping))
    adaptive_rows = list(
        _iter_gzip_records(
            root / "adaptive_refinement.jsonl.gz",
            max_records=1 + expected_primary_trajectory_attempts(config, "study"),
        )
    )
    if not adaptive_rows or adaptive_rows[0].get("record_kind") != "report_header":
        raise V4_5ArtifactError("adaptive refinement report header is missing")
    if any(
        row.get("record_kind") != "refinement_assessment" for row in adaptive_rows[1:]
    ):
        raise V4_5ArtifactError("adaptive refinement report record changed")
    return (*retained, *adaptive_rows[1:])


def _view_payloads(
    root: Path,
    *,
    config: Mapping[str, Any],
    scope: str,
) -> dict[str, tuple[str, Any]]:
    from inequality_mechanisms.visualization.v4.potential_flow import (
        build_case_view_payload,
        build_potential_flow_view_shards,
    )

    refinements = _stored_refinement_records(root, scope=scope, config=config)
    case_payloads: dict[str, Mapping[str, Any]] = {}
    for case_id in flow_case_ids(config, scope):
        case_payloads[case_id] = build_case_view_payload(
            case_id,
            iter_potential_flow_field_records(
                root,
                scope=scope,
                config=config,
                case_ids=(case_id,),
            ),
            iter_potential_flow_trajectory_records(
                root,
                scope=scope,
                config=config,
                case_ids=(case_id,),
            ),
            refinement_records=(
                record for record in refinements if record.get("case_id") == case_id
            ),
        )
    raw = build_potential_flow_view_shards(
        config,
        scope=scope,
        case_payloads=case_payloads,
    )
    payloads: dict[str, tuple[str, Any]] = {}
    for shard_id, (kind, payload) in raw.items():
        payloads[shard_id] = (
            "compact_json"
            if kind == "json" and shard_id.startswith("view::")
            else kind,
            payload,
        )
    if set(payloads) != set(_view_shards(config, scope=scope)):
        raise V4_5ArtifactError("potential-flow view shard bank changed")
    return payloads


def _readme_text(
    *, scope: str, aggregate: Mapping[str, Any], identity: ProductionIdentity
) -> str:
    return (
        f"# V4.5 potential flow {scope}\n\n"
        "Planar-2R potential fields and continuous flow on the retained mounted "
        "U -> Q -> X geometry. Every attempted unavailable, failed, stalled, "
        "timed-out, or boundary-exiting trajectory remains represented. Normalized "
        "unit rates are scientific comparison coordinates, not motor ratings.\n\n"
        f"- field rows: {aggregate['n_field_rows']}\n"
        f"- primary trajectory attempts: "
        f"{aggregate['n_primary_trajectory_attempts']}\n"
        f"- retained refinements: "
        f"{aggregate['n_retained_refinement_attempts']}\n"
        f"- adaptive numerical refinements: "
        f"{aggregate['n_adaptive_refinement_attempts']}\n"
        f"- generation revision: `{identity.source_revision}`\n"
    )


def _index_text(*, scope: str, aggregate: Mapping[str, Any]) -> str:
    statuses = "".join(
        f"<li><code>{key}</code>: {value}</li>"
        for key, value in aggregate["terminal_code_counts"].items()
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>V4.5 potential flow {scope}</title></head><body>"
        f"<h1>V4.5 potential flow {scope}</h1>"
        f"<p>Field rows: {aggregate['n_field_rows']}; trajectory attempts: "
        f"{aggregate['n_trajectory_attempts']}.</p>"
        f"<h2>Terminal outcomes</h2><ul>{statuses}</ul>"
        "<p><a href='aggregate.json'>aggregate</a> · "
        "<a href='validation.json'>validation</a> · "
        "<a href='selection.json'>selection</a> · "
        "<a href='views/index.html'>canonical views</a></p></body></html>\n"
    )


def _bounded_package_files(root: Path, *, max_entries: int) -> set[str]:
    if max_entries < 1:
        raise ValueError("potential-flow package entry ceiling must be positive")
    actual: set[str] = set()
    stack = [root]
    entries = 0
    while stack:
        directory = stack.pop()
        try:
            stream = os.scandir(directory)
        except OSError as exc:
            raise V4_5ArtifactError(
                "unable to inventory potential-flow package"
            ) from exc
        with stream:
            for entry in stream:
                entries += 1
                if entries > max_entries:
                    raise V4_5ArtifactError(
                        "potential-flow package exceeds frozen entry ceiling"
                    )
                path = Path(entry.path)
                if entry.is_symlink():
                    raise V4_5ArtifactError(
                        f"symlink in potential-flow package: {path}"
                    )
                if entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                elif entry.is_file(follow_symlinks=False):
                    if path != root / "manifest.json":
                        actual.add(path.relative_to(root).as_posix())
                else:
                    raise V4_5ArtifactError(
                        f"non-regular potential-flow package member: {path}"
                    )
    return actual


def _inventory(
    root: Path,
    expected_shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    expected = {
        relative
        for shard_id, relative in expected_shards.items()
        if shard_id != _FINAL_SHARD_ID
    } | {RESUME_LEDGER_NAME}
    actual = _bounded_package_files(
        root, max_entries=MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES
    )
    if actual != expected:
        raise V4_5ArtifactError(
            "potential-flow package member mismatch: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )
    records: list[dict[str, Any]] = []
    for relative in sorted(actual):
        path = root / relative
        byte_count = path.stat().st_size
        ceiling = _relative_ceiling(relative)
        if byte_count > ceiling:
            raise V4_5ArtifactError(
                f"potential-flow member exceeds byte ceiling: {relative}"
            )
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
) -> None:
    temp = _record_pending(root, shard_id, relative)
    path = root / relative
    if kind == "json":
        _write_json_shard(path, payload, temp_path=temp)
    elif kind == "compact_json":
        _write_json_shard(path, payload, temp_path=temp, indent=None)
    elif kind == "text":
        if not isinstance(payload, str):
            raise V4_5ArtifactError("potential-flow text payload is invalid")
        _write_text_shard(path, payload, temp_path=temp)
    elif kind == "gzip":
        if not isinstance(payload, Iterable):
            raise V4_5ArtifactError("potential-flow gzip payload is invalid")
        _write_gzip_records(path, payload, temp_path=temp)
    else:
        raise V4_5ArtifactError(f"unknown potential-flow shard kind {kind!r}")
    _record_completed(root, shard_id, relative)


def generate_potential_flow_package(
    *,
    scope: str,
    config_path: Path | None = None,
    resume: bool = False,
    repo_root: Path | None = None,
    on_shard_complete: Callable[[str, int], None] | None = None,
) -> dict[str, Any]:
    """Generate or append-only resume one exact registered V4.5 package."""
    if scope not in _SCOPES:
        raise ValueError("potential-flow scope must be smoke or study")
    repo = REPO_ROOT if repo_root is None else Path(repo_root)
    repo = repo.expanduser().resolve(strict=True)
    resolved_config = config_path
    if resolved_config is not None and not resolved_config.is_absolute():
        resolved_config = repo / resolved_config
    config = load_potential_flow_experiment(resolved_config, repo_root=repo)
    contract = load_potential_flow_contract(repo_root=repo)
    inputs = potential_flow_campaign_inputs(config, contract, scope=scope)
    relative_root = _registered_root(scope).as_posix()
    destination = repo / relative_root
    shards = expected_potential_flow_shards(config, scope=scope)
    ledger_path = destination / RESUME_LEDGER_NAME

    if resume and ledger_path.is_symlink():
        raise V4_5ArtifactError("potential-flow resume ledger may not be a symlink")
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
                    max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
                )
                != initialization.initial_temp_sha256
            ):
                raise V4_5ArtifactError("initial resume transaction changed")
            initialization.initial_temp.unlink()
        identity = initialization.identity
        mission_id = initialization.mission_id
        ledger = _new_resume_payload(
            mission_id=mission_id,
            registered_root=relative_root,
            identity=identity,
            shards=shards,
        )
        _write_json_shard(ledger_path, ledger, temp_path=initial_temp)
        completed: set[str] = set()
    elif resume:
        identity = _resume_identity(destination, inputs)
        manifest_path = destination / "manifest.json"
        final_temp = destination / ".v4_pending" / "manifest.json.partial"
        if manifest_path.exists() or manifest_path.is_symlink():
            manifest = _read_json(
                manifest_path,
                label="interrupted potential-flow manifest",
            )
            if (
                not isinstance(manifest, Mapping)
                or manifest.get("source_git_revision") != identity.source_revision
            ):
                raise V4_5ArtifactError(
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
                raise V4_5ArtifactError(
                    "final manifest duplicate changed after cleanup preflight"
                )
            cleanup.duplicate.unlink()
            verifier = importlib.import_module(
                "inequality_mechanisms.audits.v4_5_potential_flow_artifact"
            )
            verified = verifier.verify_v4_5_potential_flow_artifact(destination)
            if not isinstance(verified, Mapping):
                raise V4_5ArtifactError(
                    "independent potential-flow verifier returned a non-object"
                )
            return {
                "package": verified["package"],
                "scope": verified["scope"],
                "output": str(destination),
                "source_git_revision": verified["source_git_revision"],
                "files_digest": verified["files_digest"],
                "n_field_rows": verified["n_field_rows"],
                "n_primary_trajectory_attempts": verified[
                    "n_primary_trajectory_attempts"
                ],
                "n_retained_refinement_attempts": verified[
                    "n_retained_refinement_attempts"
                ],
                "n_adaptive_refinement_attempts": verified[
                    "n_adaptive_refinement_attempts"
                ],
            }
        inspection = _inspect_pending(
            destination,
            scope=scope,
            config=config,
            contract=contract,
            shards=shards,
            identity=identity,
            registered_root=relative_root,
        )
        plan = preflight_resume_generation(
            repo,
            registered_root=relative_root,
            expected_identity=identity,
            expected_shards=shards,
            recoverable_shards=inspection.recoverable_shards,
            pending_temp_sha256=inspection.pending_temp_sha256,
            destination=destination,
        )
        mission_id = plan.mission_id
        completed = _adopt_or_reset_pending(
            destination, plan=plan, inspection=inspection
        )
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
        ledger = _new_resume_payload(
            mission_id=mission_id,
            registered_root=relative_root,
            identity=identity,
            shards=shards,
        )
        _write_json_shard(
            ledger_path,
            ledger,
            temp_path=destination / ".v4_pending" / "resume.json.initial",
        )
        completed = set()

    banks = load_configured_potential_flow_case_banks(scope, config=config)
    cases = flow_case_ids(config, scope)
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    live_arms: Mapping[str, Mapping[str, Any]] | None = None

    if scope == "study":
        for case_id in cases:
            for mechanism_id in mechanisms:
                shard_id = f"calibration::{case_id}::{mechanism_id}"
                if shard_id in completed:
                    continue
                if live_arms is None:
                    live_arms = resolve_potential_flow_arms(cases)
                relative = shards[shard_id]
                temp = _record_pending(destination, shard_id, relative)
                count = _write_gzip_records(
                    destination / relative,
                    _trajectory_records(
                        banks,
                        live_arms,
                        case_id=case_id,
                        mechanism_id=mechanism_id,
                        scope=scope,
                        partition="calibration",
                        config=config,
                        contract=contract,
                    ),
                    temp_path=temp,
                )
                _record_completed(destination, shard_id, relative)
                completed.add(shard_id)
                if on_shard_complete is not None:
                    on_shard_complete(shard_id, count)
        if _REFINEMENT_SHARD_ID not in completed:
            if any(item.startswith("primary::") for item in completed):
                raise V4_5ArtifactError(
                    "primary trajectories precede the frozen refinement report"
                )
            report = _refinement_report(
                destination,
                config=config,
                contract=contract,
                shards=shards,
            )
            _write_declared_shard(
                destination,
                shard_id=_REFINEMENT_SHARD_ID,
                relative=shards[_REFINEMENT_SHARD_ID],
                kind="json",
                payload=report,
            )
            completed.add(_REFINEMENT_SHARD_ID)
        retained_report = _read_json(
            destination / shards[_REFINEMENT_SHARD_ID],
            label="frozen retained refinement report",
        )
        if not isinstance(retained_report, Mapping):
            raise V4_5ArtifactError("retained refinement report is invalid")
        _assert_retained_refinement_gate(retained_report)

    for case_id in cases:
        shard_id = f"field::{case_id}"
        if shard_id in completed:
            continue
        relative = shards[shard_id]
        temp = _record_pending(destination, shard_id, relative)
        count = _write_gzip_records(
            destination / relative,
            _field_records(
                banks,
                case_id=case_id,
                scope=scope,
                config=config,
                contract=contract,
            ),
            temp_path=temp,
        )
        _record_completed(destination, shard_id, relative)
        completed.add(shard_id)
        if on_shard_complete is not None:
            on_shard_complete(shard_id, count)

    for case_id in cases:
        for mechanism_id in mechanisms:
            shard_id = f"primary::{case_id}::{mechanism_id}"
            if shard_id in completed:
                continue
            if live_arms is None:
                live_arms = resolve_potential_flow_arms(cases)
            relative = shards[shard_id]
            temp = _record_pending(destination, shard_id, relative)
            count = _write_gzip_records(
                destination / relative,
                _trajectory_records(
                    banks,
                    live_arms,
                    case_id=case_id,
                    mechanism_id=mechanism_id,
                    scope=scope,
                    partition="primary",
                    config=config,
                    contract=contract,
                ),
                temp_path=temp,
            )
            _record_completed(destination, shard_id, relative)
            completed.add(shard_id)
            if on_shard_complete is not None:
                on_shard_complete(shard_id, count)

    adaptive_plans: tuple[AdaptiveFlowRefinementPlan, ...] = ()
    if scope == "study":
        primary_summaries = _primary_summaries(
            destination,
            config=config,
            shards=shards,
        )
        adaptive_plans, retained_by_predecessor = _adaptive_plans(
            banks,
            primary_summaries,
            config=config,
            contract=contract,
        )
        adaptive_selection = _adaptive_selection_payload(
            destination,
            adaptive_plans,
            config=config,
            contract=contract,
            shards=shards,
            identity=identity,
            mission_id=mission_id,
        )
        adaptive_ids = {
            shard_id for shard_id in shards if shard_id.startswith("adaptive::")
        }
        if _ADAPTIVE_SELECTION_SHARD_ID not in completed:
            if adaptive_ids & completed:
                raise V4_5ArtifactError(
                    "adaptive trajectories precede the frozen selection"
                )
            _write_declared_shard(
                destination,
                shard_id=_ADAPTIVE_SELECTION_SHARD_ID,
                relative=shards[_ADAPTIVE_SELECTION_SHARD_ID],
                kind="compact_json",
                payload=adaptive_selection,
            )
            completed.add(_ADAPTIVE_SELECTION_SHARD_ID)
        elif not _metadata_matches(
            destination / shards[_ADAPTIVE_SELECTION_SHARD_ID],
            kind="compact_json",
            payload=adaptive_selection,
        ):
            raise V4_5ArtifactError(
                "frozen adaptive selection disagrees with the primary bank"
            )

        for case_id in cases:
            for mechanism_id in mechanisms:
                for potential_id in potential_ids(config):
                    for policy_id in policy_ids(config):
                        shard_id = _adaptive_shard_id(
                            case_id=case_id,
                            mechanism_id=mechanism_id,
                            potential_id=potential_id,
                            policy_id=policy_id,
                        )
                        if shard_id in completed:
                            continue
                        if live_arms is None:
                            live_arms = resolve_potential_flow_arms(cases)
                        relative = shards[shard_id]
                        temp = _record_pending(destination, shard_id, relative)
                        count = _write_gzip_records(
                            destination / relative,
                            _adaptive_trajectory_records(
                                adaptive_plans,
                                retained_by_predecessor,
                                live_arms,
                                case_id=case_id,
                                mechanism_id=mechanism_id,
                                potential_id=potential_id,
                                policy_id=policy_id,
                            ),
                            temp_path=temp,
                        )
                        _record_completed(destination, shard_id, relative)
                        completed.add(shard_id)
                        if on_shard_complete is not None:
                            on_shard_complete(shard_id, count)

        adaptive_report = _adaptive_refinement_records(
            destination,
            adaptive_plans,
            primary_summaries,
            config=config,
            contract=contract,
            shards=shards,
        )
        if _ADAPTIVE_REFINEMENT_SHARD_ID not in completed:
            _write_declared_shard(
                destination,
                shard_id=_ADAPTIVE_REFINEMENT_SHARD_ID,
                relative=shards[_ADAPTIVE_REFINEMENT_SHARD_ID],
                kind="gzip",
                payload=adaptive_report,
            )
            completed.add(_ADAPTIVE_REFINEMENT_SHARD_ID)
        elif not _metadata_matches(
            destination / shards[_ADAPTIVE_REFINEMENT_SHARD_ID],
            kind="gzip",
            payload=adaptive_report,
        ):
            raise V4_5ArtifactError(
                "frozen adaptive refinement report disagrees with trajectories"
            )

    view_ids = set(_view_shards(config, scope=scope))
    missing_views = view_ids - completed
    if missing_views:
        view_payloads = _view_payloads(
            destination,
            config=config,
            scope=scope,
        )
        if set(view_payloads) != view_ids:
            raise V4_5ArtifactError("potential-flow view shard bank changed")
        for shard_id in sorted(missing_views):
            kind, payload = view_payloads[shard_id]
            _write_declared_shard(
                destination,
                shard_id=shard_id,
                relative=shards[shard_id],
                kind=kind,
                payload=payload,
            )
            completed.add(shard_id)

    metadata_ids = {
        shard_id
        for shard_id in shards
        if shard_id.startswith("metadata::")
        and shard_id
        not in {
            _REFINEMENT_SHARD_ID,
            _ADAPTIVE_SELECTION_SHARD_ID,
            _ADAPTIVE_REFINEMENT_SHARD_ID,
        }
    }
    missing_metadata = metadata_ids - completed
    if missing_metadata:
        aggregate, payloads = _aggregate_payloads(
            destination,
            config=config,
            contract=contract,
            scope=scope,
            shards=shards,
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
            raise V4_5ArtifactError("potential-flow metadata shard bank changed")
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
        raise V4_5ArtifactError(
            f"potential-flow package cannot finalize with missing {missing_final}"
        )
    aggregate = _read_json(
        destination / "aggregate.json", label="potential-flow aggregate"
    )
    if not isinstance(aggregate, Mapping):
        raise V4_5ArtifactError("potential-flow aggregate is invalid")
    inventory = _inventory(destination, shards)
    files_digest = inventory_digest(inventory)
    manifest = {
        "schema_version": POTENTIAL_FLOW_MANIFEST_SCHEMA,
        "package_schema_version": POTENTIAL_FLOW_PACKAGE_SCHEMA,
        "package": f"v4_5_potential_flow_{scope}",
        "scope": scope,
        "mission_id": mission_id,
        "registered_root": relative_root,
        "source_git_revision": identity.source_revision,
        "source_git_dirty": False,
        "production_identity": _identity_payload(identity),
        "config_digest": identity.config_digest,
        "source_bank_digest": identity.bank_digest,
        "task_bank_digest": identity.task_digest,
        "n_field_rows": int(aggregate["n_field_rows"]),
        "n_primary_trajectory_attempts": int(
            aggregate["n_primary_trajectory_attempts"]
        ),
        "n_retained_refinement_attempts": int(
            aggregate["n_retained_refinement_attempts"]
        ),
        "n_adaptive_refinement_attempts": int(
            aggregate["n_adaptive_refinement_attempts"]
        ),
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
        "n_field_rows": manifest["n_field_rows"],
        "n_primary_trajectory_attempts": manifest["n_primary_trajectory_attempts"],
        "n_retained_refinement_attempts": manifest["n_retained_refinement_attempts"],
        "n_adaptive_refinement_attempts": manifest["n_adaptive_refinement_attempts"],
    }


__all__ = [
    "MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES",
    "MAX_POTENTIAL_FLOW_METADATA_BYTES",
    "MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES",
    "MAX_POTENTIAL_FLOW_SHARD_BYTES",
    "POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA",
    "POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA",
    "POTENTIAL_FLOW_AGGREGATE_SCHEMA",
    "POTENTIAL_FLOW_MANIFEST_SCHEMA",
    "POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA",
    "POTENTIAL_FLOW_PACKAGE_SCHEMA",
    "POTENTIAL_FLOW_REFINEMENT_SCHEMA",
    "POTENTIAL_FLOW_TASK_BANK_SCHEMA",
    "POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA",
    "POTENTIAL_FLOW_VALIDATION_SCHEMA",
    "REPO_ROOT",
    "V4_5ArtifactError",
    "expected_potential_flow_shards",
    "generate_potential_flow_package",
    "iter_potential_flow_field_records",
    "iter_potential_flow_trajectory_records",
    "iter_potential_flow_trajectory_summaries",
    "potential_flow_campaign_inputs",
    "potential_flow_task_bank",
    "trajectory_records",
]
