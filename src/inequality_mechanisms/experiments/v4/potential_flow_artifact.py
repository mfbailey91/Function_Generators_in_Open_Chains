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
    PotentialFlowCaseBank,
    evaluate_potential_flow_field,
    iter_potential_flow_field_specs,
    iter_potential_flow_run_specs,
    load_configured_potential_flow_case_banks,
    resolve_potential_flow_arms,
    run_retained_potential_flow,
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
POTENTIAL_FLOW_REFINEMENT_SCHEMA = "v4.5.potential_flow.refinement.v1"
POTENTIAL_FLOW_VALIDATION_SCHEMA = "v4.5.potential_flow.validation.v1"

MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES = 1_000_000
MAX_POTENTIAL_FLOW_METADATA_BYTES = MAX_PRODUCTION_METADATA_BYTES
MAX_POTENTIAL_FLOW_SHARD_BYTES = MAX_PRODUCTION_SHARD_BYTES
MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES = MAX_PRODUCTION_PACKAGE_ENTRIES

_SCOPES = ("smoke", "study")
_FINAL_SHARD_ID = "final::manifest"
_REFINEMENT_SHARD_ID = "metadata::refinement"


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
            "metadata::readme": "README.md",
            "metadata::selection": "selection.json",
            "metadata::source": "source_lock.json",
            "metadata::task_bank": "task_bank.json",
            "metadata::validation": "validation.json",
        }
    )
    if scope == "study":
        shards[_REFINEMENT_SHARD_ID] = "refinement.json"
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
    if max_records < 1 or max_record_bytes < 1:
        raise ValueError("potential-flow JSONL bounds must be positive")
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
    if value not in {"primary", "retained_refinement"}:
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


def _trajectory_record_ceiling(
    config: Mapping[str, Any], *, scope: str, partition: str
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
            config, scope=scope, partition=partition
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
    expected = _expected_partition_attempts(config, scope=scope, partition=partition)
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
    except (OSError, TypeError, ValueError):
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
            target, shard_id=shard_id, scope=scope, config=config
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
            temp, shard_id=shard_id, scope=scope, config=config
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


def _refinement_contract(summary: Mapping[str, Any]) -> dict[str, Any]:
    raw = summary.get("spec")
    if not isinstance(raw, Mapping):
        raise V4_5ArtifactError("potential-flow refinement summary lacks a spec")
    spec = dict(raw)
    spec.pop("run_id", None)
    spec.pop("dt", None)
    source = spec.get("source_identity")
    if not isinstance(source, Mapping):
        raise V4_5ArtifactError("potential-flow refinement source identity is invalid")
    normalized_source = dict(source)
    normalized_source.pop("run_kind", None)
    spec["source_identity"] = normalized_source
    return spec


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
        if not (
            _refinement_contract(coarse)
            == _refinement_contract(half)
            == _refinement_contract(fine)
        ):
            raise V4_5ArtifactError("retained refinement scientific contract changed")
        spec = coarse["spec"]
        if not isinstance(spec, Mapping):
            raise V4_5ArtifactError("retained refinement spec is invalid")
        length_scale = float(spec["length_scale"])
        q_coarse = _norm_difference(coarse["final_q"], half["final_q"])
        q_fine = _norm_difference(half["final_q"], fine["final_q"])
        x_coarse = _norm_difference(coarse["final_x"], half["final_x"]) / length_scale
        x_fine = _norm_difference(half["final_x"], fine["final_x"]) / length_scale
        terminal_codes = [str(item["terminal_code"]) for item in (coarse, half, fine)]
        event_sensitive = len(set(terminal_codes)) != 1
        q_decreased = q_fine <= q_coarse + floor
        x_decreased = x_fine <= x_coarse + floor
        q_within = q_fine <= q_limit
        x_within = x_fine <= x_limit
        valid = (
            not event_sensitive
            and q_decreased
            and x_decreased
            and q_within
            and x_within
        )
        classification = (
            "event_sensitive"
            if event_sensitive
            else "converged"
            if valid
            else "refinement_diverged"
        )
        coarse_metrics = coarse["metrics"]
        half_metrics = half["metrics"]
        fine_metrics = fine["metrics"]
        if not all(
            isinstance(item, Mapping)
            for item in (coarse_metrics, half_metrics, fine_metrics)
        ):
            raise V4_5ArtifactError("retained refinement metrics are invalid")
        assert isinstance(coarse_metrics, Mapping)
        assert isinstance(half_metrics, Mapping)
        assert isinstance(fine_metrics, Mapping)
        records.append(
            {
                "case_id": key[0],
                "mechanism_id": key[1],
                "start_id": key[2],
                "potential_id": key[3],
                "policy_id": key[4],
                "schema_version": POTENTIAL_FLOW_REFINEMENT_SCHEMA,
                "run_ids": [
                    str(coarse["run_id"]),
                    str(half["run_id"]),
                    str(fine["run_id"]),
                ],
                "dt": list(expected_dt),
                "terminal_codes": terminal_codes,
                "terminal_status_stable": not event_sensitive,
                "event_sensitive": event_sensitive,
                "endpoint_q_coarse_half": q_coarse,
                "endpoint_q_half_quarter": q_fine,
                "endpoint_x_normalized_coarse_half": x_coarse,
                "endpoint_x_normalized_half_quarter": x_fine,
                "q_successive_error_ratio": (
                    None if q_fine <= floor else q_coarse / q_fine
                ),
                "x_successive_error_ratio": (
                    None if x_fine <= floor else x_coarse / x_fine
                ),
                "terminal_time_coarse_half": abs(
                    float(coarse["final_t"]) - float(half["final_t"])
                ),
                "terminal_time_half_quarter": abs(
                    float(half["final_t"]) - float(fine["final_t"])
                ),
                "path_differences_coarse_half": [
                    abs(float(coarse_metrics[name]) - float(half_metrics[name]))
                    for name in ("path_length_u", "path_length_q", "path_length_x")
                ],
                "path_differences_half_quarter": [
                    abs(float(half_metrics[name]) - float(fine_metrics[name]))
                    for name in ("path_length_u", "path_length_q", "path_length_x")
                ],
                "potential_increase_counts": [
                    int(item["metrics"]["potential_increase_count"])
                    for item in (coarse, half, fine)
                ],
                "max_realization_residuals": [
                    float(item["metrics"]["max_coordinate_realization_residual"])
                    for item in (coarse, half, fine)
                ],
                "successive_q_discrepancy_decreased": q_decreased,
                "successive_x_discrepancy_decreased": x_decreased,
                "finest_q_within_tolerance": q_within,
                "finest_x_within_tolerance": x_within,
                "expected_first_order": False,
                "first_order_pass": True,
                "retained_convergence_pass": None if event_sensitive else valid,
                "classification": classification,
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

    summaries = _all_summaries(root, config=config, scope=scope, shards=shards)
    run_ids = [str(item["run_id"]) for item in summaries]
    if len(set(run_ids)) != len(run_ids):
        raise V4_5ArtifactError("potential-flow package has duplicate run ids")
    terminal_codes = Counter(str(item["terminal_code"]) for item in summaries)
    run_kinds = Counter(
        str(item["spec"]["source_identity"]["run_kind"]) for item in summaries
    )
    expected_primary = expected_primary_trajectory_attempts(config, scope)
    expected_refinement = expected_retained_refinement_attempts(config, scope)
    if run_kinds != Counter(
        {"primary": expected_primary, "retained_refinement": expected_refinement}
    ):
        raise V4_5ArtifactError("potential-flow primary/refinement counts changed")

    aggregate: dict[str, Any] = {
        "schema_version": POTENTIAL_FLOW_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_field_rows": len(field_ids),
        "field_status_counts": dict(sorted(field_statuses.items())),
        "n_trajectory_attempts": len(summaries),
        "n_primary_trajectory_attempts": run_kinds["primary"],
        "n_retained_refinement_attempts": run_kinds["retained_refinement"],
        "terminal_code_counts": dict(sorted(terminal_codes.items())),
        "n_non_success_terminal_outcomes": (
            len(summaries) - terminal_codes.get("success", 0)
        ),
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
        "observed_primary_trajectory_attempts": run_kinds["primary"],
        "expected_retained_refinement_attempts": expected_refinement,
        "observed_retained_refinement_attempts": run_kinds["retained_refinement"],
        "unique_run_ids": len(set(run_ids)),
        "all_terminal_outcomes_typed": len(summaries),
        "n_silent_drops": 0,
        "flattened_trajectory_transport": True,
        **production,
    }
    task_bank = potential_flow_task_bank(config, contract, scope=scope)
    payloads: dict[str, tuple[str, Any]] = {
        "metadata::aggregate": ("json", aggregate),
        "metadata::config": ("json", dict(config)),
        "metadata::contract": ("json", dict(contract)),
        "metadata::identity": ("json", production),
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
    root: Path, *, scope: str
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
    return tuple(item for item in records if isinstance(item, Mapping))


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

    refinements = _stored_refinement_records(root, scope=scope)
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
        if shard_id.startswith("metadata::") and shard_id != _REFINEMENT_SHARD_ID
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
    }


__all__ = [
    "MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES",
    "MAX_POTENTIAL_FLOW_METADATA_BYTES",
    "MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES",
    "MAX_POTENTIAL_FLOW_SHARD_BYTES",
    "POTENTIAL_FLOW_AGGREGATE_SCHEMA",
    "POTENTIAL_FLOW_MANIFEST_SCHEMA",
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
