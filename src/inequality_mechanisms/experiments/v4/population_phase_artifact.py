"""Durable pair-shard execution for one frozen V4.7 population phase.

This module owns persistence, not scientific evaluation. It stores the exact
ordered cell matrix once, retains both infrastructure attempts, consolidates
bounded binary blobs by task, and atomically publishes one deterministic ZIP
per mechanism pair. The caller supplies evaluation and scientific validation
callbacks after an outer production guard authorizes the phase root.
"""

from __future__ import annotations

import gzip
import hashlib
import itertools
import math
import os
import re
import resource
import sys
import time
import uuid
import zipfile
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from io import BufferedReader
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_measurement import (
    StageObserver,
    measure_stage,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudgetError,
    open_phase_archive_file,
    publish_phase_archive_file,
)

PHASE_IDENTITY_SCHEMA = "v4.7.population_phase_identity.v1"
PHASE_LEDGER_SCHEMA = "v4.7.population_phase_ledger.v1"
PHASE_MATRIX_SCHEMA = "v4.7.population_phase_matrix_cell.v1"
PHASE_EVENT_SCHEMA = "v4.7.population_phase_event.v1"
PHASE_PAIR_SCHEMA = "v4.7.population_pair_shard.v1"
PHASE_MANIFEST_SCHEMA = "v4.7.population_phase_manifest.v1"
PHASE_REMAINING_SCHEMA = "v4.7.population_remaining_cell.v1"
_PHASE_REMAINING_HEADER_SCHEMA = "v4.7.population_remaining_inventory.v1"
CELL_OUTCOME_SCHEMA = "v4.7.population_cell_outcome.v1"

_IDENTITY_NAME = "phase_identity.json"
_LEDGER_NAME = "phase_ledger.json"
_MATRIX_NAME = "matrix.jsonl.gz"
_MANIFEST_NAME = "phase_manifest.json"
_PHASE_IDENTITY_KEYS = {
    "schema_version",
    "identity",
    "identity_digest",
    "limits",
    "limits_digest",
    "matrix_path",
    "matrix_sha256",
    "cell_bank_digest",
    "n_cells",
    "pairs",
}
_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
_HEX_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}")
_MAX_JSON_BYTES = 5_000_000
_MAX_EVENT_BYTES = 16_000_000
_MAX_MATRIX_RECORD_BYTES = 64_000
_MAX_PHASE_ENTRIES = 2_000
_MAX_ARCHIVE_MEMBERS = 100_000
_RESOURCE_REASONS = {
    "cell_storage_limit",
    "pair_storage_limit",
    "phase_storage_limit",
    "cpu_limit",
    "rss_limit",
}
_STOP_REASONS = _RESOURCE_REASONS | {
    "controlled_shutdown",
    "infrastructure_retry_exhausted",
}


class PopulationPhaseError(ValueError):
    """The phase identity, ordering, journal, or pair shard is invalid."""


class _PopulationPhaseResourceLimit(PopulationPhaseError):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class PopulationPhaseIdentity:
    """Committed inputs that must remain identical across phase resumes."""

    source_revision: str
    config_digest: str
    task_bank_digest: str
    population_bank_digest: str
    environment_digest: str
    campaign_id: str
    phase_id: str
    cohort: str
    resolution_id: str

    def __post_init__(self) -> None:
        if _HEX_REVISION.fullmatch(self.source_revision) is None:
            raise PopulationPhaseError("phase source revision is invalid")
        for value in (
            self.config_digest,
            self.task_bank_digest,
            self.population_bank_digest,
            self.environment_digest,
        ):
            if _HEX_DIGEST.fullmatch(value) is None:
                raise PopulationPhaseError("phase input digest is invalid")
        for value in (
            self.campaign_id,
            self.phase_id,
            self.cohort,
            self.resolution_id,
        ):
            if _SAFE_ID.fullmatch(value) is None:
                raise PopulationPhaseError("phase textual identity is invalid")

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @property
    def digest(self) -> str:
        return _sha256_json(self.to_dict())


@dataclass(frozen=True, slots=True)
class PopulationPhaseLimits:
    """Prospectively selected resource ceilings for one phase."""

    max_phase_bytes: int
    max_pair_bytes: int
    max_blob_bytes: int
    max_cell_blob_bytes: int
    max_cpu_seconds: float
    max_rss_bytes: int
    progress_interval_seconds: float = 900.0

    def __post_init__(self) -> None:
        integers = (
            self.max_phase_bytes,
            self.max_pair_bytes,
            self.max_blob_bytes,
            self.max_cell_blob_bytes,
            self.max_rss_bytes,
        )
        if any(type(value) is not int or value <= 0 for value in integers):
            raise PopulationPhaseError("phase byte and RSS limits must be positive")
        if (
            not 0.0 < self.max_cpu_seconds
            or not 0.0 < self.progress_interval_seconds <= 900.0
            or self.max_blob_bytes > self.max_cell_blob_bytes
            or self.max_cell_blob_bytes > self.max_pair_bytes
            or self.max_pair_bytes > self.max_phase_bytes
            or self.max_pair_bytes * 4 > self.max_rss_bytes
        ):
            raise PopulationPhaseError("phase resource limits are inconsistent")

    def to_dict(self) -> dict[str, float | int]:
        return asdict(self)

    @property
    def digest(self) -> str:
        return _sha256_json(self.to_dict())


@dataclass(frozen=True, slots=True)
class PopulationCellEmission:
    """One typed outcome and optional lossless binary payloads."""

    outcome: Mapping[str, Any]
    blobs: Mapping[str, bytes] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PopulationPhaseProgress:
    phase_id: str
    n_cells: int
    n_attempts: int
    n_verified: int
    n_completed_pairs: int
    n_remaining: int
    cpu_seconds: float
    peak_rss_bytes: int
    artifact_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class _PairDescriptor:
    pair_id: str
    first_cell_index: int
    n_cells: int
    cell_ids_digest: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class _ZipMemberDescriptor:
    """Bounded metadata needed to reopen one already-inspected ZIP member."""

    name: str
    date_time: tuple[int, int, int, int, int, int]
    compress_type: int
    create_system: int
    external_attr: int
    flag_bits: int
    file_size: int
    compress_size: int
    crc: int
    header_offset: int
    extra: bytes
    comment: bytes


@dataclass(frozen=True, slots=True)
class _SafeZipInventory:
    path: Path
    fingerprint: tuple[int, int, int, int, int]
    sha256: str
    members: tuple[_ZipMemberDescriptor, ...]


@dataclass(frozen=True, slots=True)
class _ZipMemberSource:
    target_name: str
    inventory: _SafeZipInventory
    member: _ZipMemberDescriptor


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(strict_json(value, indent=None).encode("utf-8")).hexdigest()


def _bounded_json(path: Path, *, limit: int = _MAX_JSON_BYTES) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise PopulationPhaseError(f"phase member is not a regular file: {path}")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise PopulationPhaseError(f"phase JSON member exceeds its ceiling: {path}")
    value = read_json_text(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise PopulationPhaseError("phase JSON member must contain one object")
    return value


def _atomic_path(path: Path) -> Path:
    return path.parent / ".phase_pending" / f"{path.name}.{uuid.uuid4().hex}.partial"


def _publish_bytes(path: Path, payload: bytes, *, limit: int) -> None:
    if len(payload) > limit:
        raise PopulationPhaseError(f"phase member exceeds its ceiling: {path.name}")
    if path.exists() or path.is_symlink():
        raise PopulationPhaseError(f"refusing to overwrite phase member {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _atomic_path(path)
    temp.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open_phase_archive_file(temp) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        publish_phase_archive_file(temp, path)
    finally:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        try:
            temp.parent.rmdir()
        except OSError:
            pass


def _publish_json(path: Path, payload: Any, *, limit: int = _MAX_JSON_BYTES) -> None:
    _publish_bytes(path, (strict_json(payload) + "\n").encode(), limit=limit)


def _replace_ledger(path: Path, payload: Mapping[str, Any]) -> None:
    encoded = (strict_json(payload) + "\n").encode()
    if len(encoded) > _MAX_JSON_BYTES:
        raise PopulationPhaseError("phase ledger exceeds its byte ceiling")
    temp = path.parent / ".phase_pending" / "phase_ledger.json.next"
    if temp.exists() or temp.is_symlink():
        raise PopulationPhaseError("stale phase ledger transaction")
    temp.parent.mkdir(parents=True, exist_ok=True)
    with open_phase_archive_file(temp) as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    publish_phase_archive_file(temp, path, replace=True)
    try:
        temp.parent.rmdir()
    except OSError:
        pass


def _zip_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def _write_deterministic_zip(
    path: Path,
    members: Iterable[tuple[str, bytes]],
    *,
    limit: int,
    resource_reason: str,
) -> None:
    if path.exists() or path.is_symlink():
        raise PopulationPhaseError(f"refusing to overwrite phase archive {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _atomic_path(path)
    temp.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    names: set[str] = set()
    previous_name: str | None = None
    try:
        with (
            open_phase_archive_file(temp) as raw,
            zipfile.ZipFile(raw, "x", allowZip64=True) as archive,
        ):
            for name, payload in members:
                if (
                    not name
                    or name.startswith("/")
                    or ".." in Path(name).parts
                    or "\\" in name
                    or name in names
                    or (previous_name is not None and name <= previous_name)
                ):
                    raise PopulationPhaseError("phase archive member name is unsafe")
                total += len(payload)
                if total > limit:
                    raise _PopulationPhaseResourceLimit(
                        resource_reason,
                        "phase archive raw bytes exceed ceiling",
                    )
                names.add(name)
                archive.writestr(_zip_info(name), payload)
                previous_name = name
        if temp.stat().st_size > limit:
            raise _PopulationPhaseResourceLimit(
                resource_reason,
                "phase archive exceeds its byte ceiling",
            )
        publish_phase_archive_file(temp, path)
    finally:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        try:
            temp.parent.rmdir()
        except OSError:
            pass


def _zip_fingerprint(stat: os.stat_result) -> tuple[int, int, int, int, int]:
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _zip_sha256(stream: BufferedReader) -> str:
    offset = stream.tell()
    stream.seek(0)
    try:
        return hashlib.file_digest(stream, "sha256").hexdigest()
    finally:
        stream.seek(offset)


def _check_zip_fingerprint(
    stream: BufferedReader,
    expected: tuple[int, int, int, int, int],
    sha256: str,
    *,
    detail: str,
) -> None:
    actual = _zip_fingerprint(os.fstat(stream.fileno()))
    if actual == expected:
        return
    # A filesystem may change ctime for metadata updates without changing data.
    if (
        actual[:-1] != expected[:-1]
        or _zip_sha256(stream) != sha256
        or _zip_fingerprint(os.fstat(stream.fileno())) != actual
    ):
        raise PopulationPhaseError(detail)


def _zip_member_descriptor(info: zipfile.ZipInfo) -> _ZipMemberDescriptor:
    return _ZipMemberDescriptor(
        name=info.filename,
        date_time=info.date_time,
        compress_type=info.compress_type,
        create_system=info.create_system,
        external_attr=info.external_attr,
        flag_bits=info.flag_bits,
        file_size=info.file_size,
        compress_size=info.compress_size,
        crc=info.CRC,
        header_offset=info.header_offset,
        extra=info.extra,
        comment=info.comment,
    )


def _safe_zip_inventory(path: Path, *, limit: int) -> _SafeZipInventory:
    """Authenticate ZIP framing while retaining metadata, never member payloads."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise PopulationPhaseError("phase archive is missing or oversized")
    members: list[_ZipMemberDescriptor] = []
    total = 0
    previous_name: str | None = None
    try:
        with path.open("rb") as stream:
            fingerprint = _zip_fingerprint(os.fstat(stream.fileno()))
            if fingerprint[2] > limit:
                raise PopulationPhaseError("phase archive is missing or oversized")
            sha256 = _zip_sha256(stream)
            with zipfile.ZipFile(stream, "r") as archive:
                for info in archive.infolist():
                    name = info.filename
                    if (
                        len(members) >= _MAX_ARCHIVE_MEMBERS
                        or name.startswith("/")
                        or ".." in Path(name).parts
                        or "\\" in name
                        or info.is_dir()
                        or info.file_size < 0
                        or (previous_name is not None and name <= previous_name)
                        or info.date_time != (1980, 1, 1, 0, 0, 0)
                        or info.compress_type != zipfile.ZIP_STORED
                        or info.create_system != 3
                        or info.external_attr != 0o100644 << 16
                        or info.flag_bits != 0
                    ):
                        raise PopulationPhaseError("phase archive inventory is unsafe")
                    total += info.file_size
                    if total > limit:
                        raise PopulationPhaseError(
                            "phase archive raw bytes exceed ceiling"
                        )
                    members.append(_zip_member_descriptor(info))
                    previous_name = name
            _check_zip_fingerprint(
                stream,
                fingerprint,
                sha256,
                detail="phase archive changed while inspected",
            )
    except (OSError, zipfile.BadZipFile) as exc:
        raise PopulationPhaseError("phase archive is invalid") from exc
    return _SafeZipInventory(path, fingerprint, sha256, tuple(members))


def _iter_zip_source_payloads(
    sources: Iterable[_ZipMemberSource],
) -> Iterator[tuple[str, bytes]]:
    """Read at most one member payload while replaying authenticated sources."""
    active: _SafeZipInventory | None = None
    stream: Any | None = None
    archive: zipfile.ZipFile | None = None

    def close_active() -> None:
        nonlocal active, stream, archive
        try:
            if archive is not None:
                archive.close()
            if stream is not None and active is not None:
                _check_zip_fingerprint(
                    stream,
                    active.fingerprint,
                    active.sha256,
                    detail="phase archive changed while read",
                )
        finally:
            if stream is not None:
                stream.close()
            archive = None
            stream = None
            active = None

    try:
        for source in sources:
            if source.inventory is not active:
                close_active()
                path = source.inventory.path
                if path.is_symlink() or not path.is_file():
                    raise PopulationPhaseError("phase archive is missing or aliased")
                stream = path.open("rb")
                _check_zip_fingerprint(
                    stream,
                    source.inventory.fingerprint,
                    source.inventory.sha256,
                    detail="phase archive changed after inventory",
                )
                archive = zipfile.ZipFile(stream, "r")
                active = source.inventory
            if archive is None:
                raise PopulationPhaseError("phase archive reader was not initialized")
            try:
                info = archive.getinfo(source.member.name)
                if _zip_member_descriptor(info) != source.member:
                    raise PopulationPhaseError(
                        "phase archive member changed after inventory"
                    )
                payload = archive.read(info)
            except (KeyError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
                if isinstance(exc, PopulationPhaseError):
                    raise
                raise PopulationPhaseError("phase archive member is invalid") from exc
            if len(payload) != source.member.file_size:
                raise PopulationPhaseError("phase archive member size changed")
            yield source.target_name, payload
    finally:
        close_active()


def _sources_for_inventory(
    inventory: _SafeZipInventory,
    *,
    rename: Callable[[str], str] | None = None,
) -> tuple[_ZipMemberSource, ...]:
    return tuple(
        _ZipMemberSource(
            member.name if rename is None else rename(member.name), inventory, member
        )
        for member in inventory.members
    )


def _assert_zip_sources_equal(
    inventory: _SafeZipInventory,
    sources: tuple[_ZipMemberSource, ...],
    *,
    detail: str,
) -> None:
    actual_sources = _sources_for_inventory(inventory)
    if [source.target_name for source in actual_sources] != [
        source.target_name for source in sources
    ]:
        raise PopulationPhaseError(detail)
    for actual, expected in zip(
        _iter_zip_source_payloads(actual_sources),
        _iter_zip_source_payloads(sources),
        strict=True,
    ):
        if actual != expected:
            raise PopulationPhaseError(detail)


def _safe_zip_members(path: Path, *, limit: int) -> dict[str, bytes]:
    """Materialize one already-bounded cell archive; pair readers stream instead."""
    inventory = _safe_zip_inventory(path, limit=limit)
    return dict(_iter_zip_source_payloads(_sources_for_inventory(inventory)))


def _cell_from_dict(value: Mapping[str, Any]) -> PopulationCell:
    level = value.get("level")
    if not isinstance(level, Mapping):
        raise PopulationPhaseError("population cell level is invalid")
    try:
        return PopulationCell(
            campaign_id=str(value["campaign_id"]),
            cohort=str(value["cohort"]),
            pair_id=str(value["pair_id"]),
            stratum=int(value["stratum"]),
            task_id=str(value["task_id"]),
            arm_id=str(value["arm_id"]),
            column_id=str(value["column_id"]),
            policy_id=str(value["policy_id"]),
            seed=int(value["seed"]),
            resolution_id=str(value["resolution_id"]),
            level=PopulationLevel(
                planning_n=int(level["planning_n"]),
                edge_n_samples=int(level["edge_n_samples"]),
                tracking_dt=float(level["tracking_dt"]),
                flow_dt=float(level["flow_dt"]),
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PopulationPhaseError("population cell record is invalid") from exc


def _validate_cell(cell: PopulationCell, identity: PopulationPhaseIdentity) -> None:
    if (
        cell.campaign_id != identity.campaign_id
        or cell.cohort != identity.cohort
        or cell.resolution_id != identity.resolution_id
        or _SAFE_ID.fullmatch(cell.pair_id) is None
        or _SAFE_ID.fullmatch(cell.task_id) is None
        or _HEX_DIGEST.fullmatch(cell.cell_id) is None
    ):
        raise PopulationPhaseError("population cell differs from phase identity")
    strict_json(cell.to_dict(), indent=None)


def _write_matrix_temp(
    temp: Path,
    *,
    cells: Iterable[PopulationCell],
    identity: PopulationPhaseIdentity,
) -> tuple[int, str, tuple[_PairDescriptor, ...]]:
    semantic = hashlib.sha256()
    cell_ids: set[str] = set()
    pairs: list[_PairDescriptor] = []
    active_pair: str | None = None
    active_ids: list[str] = []
    first_index = 0
    closed_pairs: set[str] = set()
    active_task: str | None = None
    closed_tasks: set[str] = set()
    count = 0
    try:
        with (
            open_phase_archive_file(temp) as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
        ):
            for count, cell in enumerate(cells, start=1):
                if not isinstance(cell, PopulationCell):
                    raise PopulationPhaseError(
                        "phase matrix item is not a PopulationCell"
                    )
                _validate_cell(cell, identity)
                if cell.cell_id in cell_ids:
                    raise PopulationPhaseError("phase matrix contains a duplicate cell")
                if active_pair is None:
                    active_pair = cell.pair_id
                    first_index = count - 1
                    active_task = cell.task_id
                elif cell.pair_id != active_pair:
                    pairs.append(
                        _PairDescriptor(
                            active_pair,
                            first_index,
                            len(active_ids),
                            _sha256_json(active_ids),
                        )
                    )
                    closed_pairs.add(active_pair)
                    if cell.pair_id in closed_pairs:
                        raise PopulationPhaseError(
                            "phase matrix pair groups are not contiguous"
                        )
                    active_pair = cell.pair_id
                    active_ids = []
                    first_index = count - 1
                    active_task = cell.task_id
                    closed_tasks = set()
                elif cell.task_id != active_task:
                    if active_task is not None:
                        closed_tasks.add(active_task)
                    if cell.task_id in closed_tasks:
                        raise PopulationPhaseError(
                            "phase matrix task groups are not contiguous within a pair"
                        )
                    active_task = cell.task_id
                cell_ids.add(cell.cell_id)
                active_ids.append(cell.cell_id)
                record = {
                    "schema_version": PHASE_MATRIX_SCHEMA,
                    "cell_id": cell.cell_id,
                    "cell": cell.to_dict(),
                }
                encoded = (strict_json(record, indent=None) + "\n").encode()
                if len(encoded) > _MAX_MATRIX_RECORD_BYTES:
                    raise PopulationPhaseError(
                        "phase matrix record exceeds its ceiling"
                    )
                semantic.update(encoded)
                stream.write(encoded)
        if active_pair is not None:
            pairs.append(
                _PairDescriptor(
                    active_pair,
                    first_index,
                    len(active_ids),
                    _sha256_json(active_ids),
                )
            )
    except BaseException:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise
    if count == 0 or not pairs:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        raise PopulationPhaseError("phase matrix cannot be empty")
    return count, semantic.hexdigest(), tuple(pairs)


def _iter_matrix(path: Path) -> Iterator[PopulationCell]:
    if path.is_symlink() or not path.is_file():
        raise PopulationPhaseError("phase matrix is not a regular file")
    try:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
            for line in stream:
                if len(line.encode()) > _MAX_MATRIX_RECORD_BYTES:
                    raise PopulationPhaseError(
                        "phase matrix record exceeds its ceiling"
                    )
                record = read_json_text(line)
                if (
                    not isinstance(record, Mapping)
                    or set(record) != {"schema_version", "cell_id", "cell"}
                    or record.get("schema_version") != PHASE_MATRIX_SCHEMA
                    or not isinstance(record.get("cell"), Mapping)
                ):
                    raise PopulationPhaseError("phase matrix record schema changed")
                cell = _cell_from_dict(record["cell"])
                if record.get("cell_id") != cell.cell_id:
                    raise PopulationPhaseError("phase matrix cell identity changed")
                yield cell
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, PopulationPhaseError):
            raise
        raise PopulationPhaseError("phase matrix is unreadable") from exc


def _identity_payload(
    identity: PopulationPhaseIdentity,
    *,
    limits: PopulationPhaseLimits,
    matrix_sha256: str,
    cell_bank_digest: str,
    n_cells: int,
    pairs: tuple[_PairDescriptor, ...],
) -> dict[str, Any]:
    return {
        "schema_version": PHASE_IDENTITY_SCHEMA,
        "identity": identity.to_dict(),
        "identity_digest": identity.digest,
        "limits": limits.to_dict(),
        "limits_digest": limits.digest,
        "matrix_path": _MATRIX_NAME,
        "matrix_sha256": matrix_sha256,
        "cell_bank_digest": cell_bank_digest,
        "n_cells": n_cells,
        "pairs": [pair.to_dict() for pair in pairs],
    }


def _new_ledger(identity_payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": PHASE_LEDGER_SCHEMA,
        "package_status": "incomplete",
        "identity_digest": identity_payload["identity_digest"],
        "matrix_sha256": identity_payload["matrix_sha256"],
        "cell_bank_digest": identity_payload["cell_bank_digest"],
        "n_cells": identity_payload["n_cells"],
        "next_cell_index": 0,
        "current_attempts": 0,
        "n_attempts": 0,
        "n_verified": 0,
        "cpu_seconds": 0.0,
        "peak_rss_bytes": 0,
        "completed_pairs": [],
        "remaining_checkpoints": [],
    }


def _bootstrap_transaction_fingerprint(path: Path) -> tuple[int, int, int, int, int]:
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _inspect_phase_bootstrap_transactions(
    root: Path,
    *,
    identity_payload: Mapping[str, Any],
    ledger_payload: Mapping[str, Any],
    matrix_sha256: str,
    max_matrix_bytes: int,
    active_matrix_temp: Path | None = None,
) -> tuple[
    frozenset[str],
    tuple[tuple[Path, tuple[int, int, int, int, int]], ...],
]:
    """Authenticate every bootstrap transaction without mutating the package."""
    recovered: set[str] = set()
    transactions: list[tuple[Path, tuple[int, int, int, int, int]]] = []
    matrix_pattern = re.compile(
        rf"\.{re.escape(root.name)}\.matrix\.[0-9a-f]{{32}}\.partial"
    )
    if root.parent.is_dir():
        for member in tuple(root.parent.iterdir()):
            if matrix_pattern.fullmatch(member.name) is None:
                continue
            if member == active_matrix_temp:
                continue
            if member.is_symlink() or not member.is_file():
                raise PopulationPhaseError("phase bootstrap transaction is unsafe")
            if (
                member.stat().st_size > max_matrix_bytes
                or sha256_file(member) != matrix_sha256
            ):
                raise PopulationPhaseError("phase bootstrap matrix transaction changed")
            recovered.add(_MATRIX_NAME)
            transactions.append((member, _bootstrap_transaction_fingerprint(member)))
    if not root.exists() and not root.is_symlink():
        return frozenset(recovered), tuple(transactions)
    if root.is_symlink() or not root.is_dir():
        raise PopulationPhaseError("phase bootstrap root is not a directory")
    pending = root / ".phase_pending"
    if not pending.exists() and not pending.is_symlink():
        return frozenset(recovered), tuple(transactions)
    if pending.is_symlink() or not pending.is_dir():
        raise PopulationPhaseError("phase bootstrap transaction is unsafe")
    bootstrap_pattern = re.compile(
        rf"(?P<target>{re.escape(_IDENTITY_NAME)}|{re.escape(_LEDGER_NAME)})\."
        r"[0-9a-f]{32}\.partial"
    )
    for member in tuple(pending.iterdir()):
        match = bootstrap_pattern.fullmatch(member.name)
        if match is None or member.is_symlink() or not member.is_file():
            raise PopulationPhaseError("phase bootstrap transaction is unsafe")
        target_name = match.group("target")
        expected_payload = (
            identity_payload if target_name == _IDENTITY_NAME else ledger_payload
        )
        if _bounded_json(member) != expected_payload:
            raise PopulationPhaseError("phase bootstrap JSON transaction changed")
        recovered.add(target_name)
        transactions.append((member, _bootstrap_transaction_fingerprint(member)))
    return frozenset(recovered), tuple(transactions)


def _remove_phase_bootstrap_transactions(
    root: Path,
    transactions: tuple[tuple[Path, tuple[int, int, int, int, int]], ...],
) -> None:
    """Unlink a fully authenticated transaction set without partial cleanup."""
    for member, fingerprint in transactions:
        if (
            member.is_symlink()
            or not member.is_file()
            or _bootstrap_transaction_fingerprint(member) != fingerprint
        ):
            raise PopulationPhaseError("phase bootstrap transaction changed")
    for member, _ in transactions:
        member.unlink()
    pending = root / ".phase_pending"
    if not pending.exists() and not pending.is_symlink():
        return
    if pending.is_symlink() or not pending.is_dir():
        raise PopulationPhaseError("phase bootstrap transaction is unsafe")
    try:
        pending.rmdir()
    except OSError:
        pass


def _phase_bootstrap_incomplete(root: Path) -> bool:
    required = (_IDENTITY_NAME, _MATRIX_NAME, _LEDGER_NAME)
    return (
        root.is_dir()
        and not root.is_symlink()
        and not all(
            (root / name).is_file() and not (root / name).is_symlink()
            for name in required
        )
    )


def _initialize_phase(
    root: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: Iterable[PopulationCell],
    limits: PopulationPhaseLimits,
    recover: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    root.parent.mkdir(parents=True, exist_ok=True)
    occupied = root.exists() or root.is_symlink()
    if occupied and not recover:
        raise PopulationPhaseError("fresh phase root is already occupied")
    if recover and not occupied:
        raise PopulationPhaseError("phase bootstrap recovery requires its directory")
    matrix_temp = root.parent / f".{root.name}.matrix.{uuid.uuid4().hex}.partial"
    try:
        n_cells, cell_bank_digest, pairs = _write_matrix_temp(
            matrix_temp, cells=cells, identity=identity
        )
        matrix_sha256 = sha256_file(matrix_temp)
        identity_payload = _identity_payload(
            identity,
            limits=limits,
            matrix_sha256=matrix_sha256,
            cell_bank_digest=cell_bank_digest,
            n_cells=n_cells,
            pairs=pairs,
        )
        ledger = _new_ledger(identity_payload)
        recovered, transactions = _inspect_phase_bootstrap_transactions(
            root,
            identity_payload=identity_payload,
            ledger_payload=ledger,
            matrix_sha256=matrix_sha256,
            max_matrix_bytes=limits.max_phase_bytes,
            active_matrix_temp=matrix_temp,
        )
        if occupied:
            if root.is_symlink() or not root.is_dir():
                raise PopulationPhaseError("phase bootstrap root is not a directory")
            actual: set[str] = set()
            for member in root.iterdir():
                if member.name == ".phase_pending":
                    continue
                if member.is_symlink() or not member.is_file():
                    raise PopulationPhaseError("phase bootstrap inventory is unsafe")
                actual.add(member.name)
            prefixes: tuple[set[str], ...] = (
                set(),
                {_IDENTITY_NAME},
                {_IDENTITY_NAME, _MATRIX_NAME},
            )
            if actual not in prefixes or (
                not actual and _IDENTITY_NAME not in recovered
            ):
                raise PopulationPhaseError("phase bootstrap prefix is not recoverable")
        identity_path = root / _IDENTITY_NAME
        if identity_path.exists() or identity_path.is_symlink():
            if _bounded_json(identity_path) != identity_payload:
                raise PopulationPhaseError("phase bootstrap identity changed")
        matrix_path = root / _MATRIX_NAME
        if matrix_path.exists() or matrix_path.is_symlink():
            if (
                matrix_path.is_symlink()
                or not matrix_path.is_file()
                or sha256_file(matrix_path) != matrix_sha256
            ):
                raise PopulationPhaseError("phase bootstrap matrix changed")
        if not occupied:
            root.mkdir(parents=False, exist_ok=False)
        if not identity_path.exists() and not identity_path.is_symlink():
            _publish_json(identity_path, identity_payload)
        if not matrix_path.exists() and not matrix_path.is_symlink():
            publish_phase_archive_file(matrix_temp, matrix_path)
        _publish_json(root / _LEDGER_NAME, ledger)
        _remove_phase_bootstrap_transactions(root, transactions)
    finally:
        if matrix_temp.exists() and not matrix_temp.is_symlink():
            matrix_temp.unlink()
    return identity_payload, ledger


def _pairs(identity_payload: Mapping[str, Any]) -> tuple[_PairDescriptor, ...]:
    raw = identity_payload.get("pairs")
    if not isinstance(raw, list) or not raw:
        raise PopulationPhaseError("phase pair descriptor bank is missing")
    result: list[_PairDescriptor] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise PopulationPhaseError("phase pair descriptor is invalid")
        result.append(
            _PairDescriptor(
                pair_id=str(item["pair_id"]),
                first_cell_index=int(item["first_cell_index"]),
                n_cells=int(item["n_cells"]),
                cell_ids_digest=str(item["cell_ids_digest"]),
            )
        )
    if [pair.first_cell_index for pair in result] != [
        sum(previous.n_cells for previous in result[:index])
        for index in range(len(result))
    ]:
        raise PopulationPhaseError("phase pair offsets changed")
    return tuple(result)


def _recover_pending_ledger(
    root: Path,
    identity_payload: Mapping[str, Any],
) -> None:
    ledger_path = root / _LEDGER_NAME
    pending_path = root / ".phase_pending" / "phase_ledger.json.next"
    if not pending_path.exists() and not pending_path.is_symlink():
        return
    if pending_path.is_symlink() or not pending_path.is_file():
        raise PopulationPhaseError("pending phase ledger is not a regular file")
    if not ledger_path.is_file() or ledger_path.is_symlink():
        raise PopulationPhaseError("pending phase ledger lacks its predecessor")
    current = _bounded_json(ledger_path)
    pending = _bounded_json(pending_path)
    _validate_ledger(current, identity_payload)
    _validate_ledger(pending, identity_payload)
    immutable = {
        "schema_version",
        "package_status",
        "identity_digest",
        "matrix_sha256",
        "cell_bank_digest",
        "n_cells",
    }
    if any(current[key] != pending[key] for key in immutable):
        raise PopulationPhaseError("pending phase ledger provenance changed")
    current_pairs = _completed_pair_records(current)
    pending_pairs = _completed_pair_records(pending)
    current_checkpoints = current["remaining_checkpoints"]
    pending_checkpoints = pending["remaining_checkpoints"]
    if (
        pending_pairs[: len(current_pairs)] != current_pairs
        or len(pending_pairs) - len(current_pairs) not in (0, 1)
        or pending_checkpoints[: len(current_checkpoints)] != current_checkpoints
        or len(pending_checkpoints) - len(current_checkpoints) not in (0, 1)
        or float(pending["cpu_seconds"]) < float(current["cpu_seconds"])
        or int(pending["peak_rss_bytes"]) < int(current["peak_rss_bytes"])
    ):
        raise PopulationPhaseError("pending phase ledger is not monotonic")
    cursor_delta = int(pending["next_cell_index"]) - int(current["next_cell_index"])
    attempt_delta = int(pending["n_attempts"]) - int(current["n_attempts"])
    pair_delta = len(pending_pairs) - len(current_pairs)
    checkpoint_delta = len(pending_checkpoints) - len(current_checkpoints)
    current_attempts = int(current["current_attempts"])
    pending_attempts = int(pending["current_attempts"])
    peak_only = (
        cursor_delta == 0
        and attempt_delta == 0
        and pending_attempts == current_attempts
        and pair_delta == 0
        and checkpoint_delta == 0
        and pending["cpu_seconds"] == current["cpu_seconds"]
        and int(pending["peak_rss_bytes"]) > int(current["peak_rss_bytes"])
    )
    attempt_failure = (
        cursor_delta == 0
        and attempt_delta == 1
        and pending_attempts == current_attempts + 1
        and pair_delta == 0
        and checkpoint_delta == 0
    )
    attempt_success = (
        cursor_delta == 1
        and attempt_delta == 1
        and pending_attempts == 0
        and pair_delta == 0
        and checkpoint_delta == 0
    )
    pair_completion = (
        cursor_delta == 0
        and attempt_delta == 0
        and pending_attempts == current_attempts
        and pair_delta == 1
        and checkpoint_delta == 0
        and pending["cpu_seconds"] == current["cpu_seconds"]
    )
    checkpoint = (
        cursor_delta == 0
        and attempt_delta == 0
        and pending_attempts == current_attempts
        and pair_delta == 0
        and checkpoint_delta == 1
        and pending["cpu_seconds"] == current["cpu_seconds"]
    )
    identical = pending == current
    if (
        sum(
            int(value)
            for value in (
                peak_only,
                attempt_failure,
                attempt_success,
                pair_completion,
                checkpoint,
                identical,
            )
        )
        != 1
    ):
        raise PopulationPhaseError("pending phase ledger transition is invalid")
    publish_phase_archive_file(pending_path, ledger_path, replace=True)
    try:
        pending_path.parent.rmdir()
    except OSError:
        pass


def _load_phase(
    root: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: Iterable[PopulationCell],
    limits: PopulationPhaseLimits,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if root.is_symlink() or not root.is_dir():
        raise PopulationPhaseError("resume requires the exact phase directory")
    if (root / _MANIFEST_NAME).exists() or (root / _MANIFEST_NAME).is_symlink():
        raise PopulationPhaseError("a completed phase may not be resumed")
    identity_payload = _bounded_json(root / _IDENTITY_NAME)
    if (
        set(identity_payload) != _PHASE_IDENTITY_KEYS
        or identity_payload.get("schema_version") != PHASE_IDENTITY_SCHEMA
        or identity_payload.get("identity") != identity.to_dict()
        or identity_payload.get("identity_digest") != identity.digest
        or identity_payload.get("limits") != limits.to_dict()
        or identity_payload.get("limits_digest") != limits.digest
    ):
        raise PopulationPhaseError("phase resume provenance changed")
    matrix = root / _MATRIX_NAME
    if sha256_file(matrix) != identity_payload.get("matrix_sha256"):
        raise PopulationPhaseError("phase matrix bytes changed")
    stored = _iter_matrix(matrix)
    semantic = hashlib.sha256()
    count = 0
    for count, (expected, actual) in enumerate(
        itertools.zip_longest(cells, stored), start=1
    ):
        if (
            expected is None
            or actual is None
            or not isinstance(expected, PopulationCell)
        ):
            raise PopulationPhaseError("resume matrix length changed")
        _validate_cell(expected, identity)
        if expected != actual:
            raise PopulationPhaseError("resume matrix cell ordering changed")
        record = {
            "schema_version": PHASE_MATRIX_SCHEMA,
            "cell_id": actual.cell_id,
            "cell": actual.to_dict(),
        }
        semantic.update((strict_json(record, indent=None) + "\n").encode())
    if count != identity_payload.get(
        "n_cells"
    ) or semantic.hexdigest() != identity_payload.get("cell_bank_digest"):
        raise PopulationPhaseError("resume cell-bank digest changed")
    ledger_path = root / _LEDGER_NAME
    if not ledger_path.exists() or ledger_path.is_symlink():
        raise PopulationPhaseError("phase resume ledger is missing")
    _recover_pending_ledger(root, identity_payload)
    ledger = _bounded_json(ledger_path)
    _validate_ledger(ledger, identity_payload)
    _recover_orphan_remaining_checkpoint(root, ledger)
    _validate_ledger(ledger, identity_payload)
    return identity_payload, ledger


def _validate_ledger(
    ledger: Mapping[str, Any], identity_payload: Mapping[str, Any]
) -> None:
    required = {
        "schema_version",
        "package_status",
        "identity_digest",
        "matrix_sha256",
        "cell_bank_digest",
        "n_cells",
        "next_cell_index",
        "current_attempts",
        "n_attempts",
        "n_verified",
        "cpu_seconds",
        "peak_rss_bytes",
        "completed_pairs",
        "remaining_checkpoints",
    }
    if set(ledger) != required or ledger.get("schema_version") != PHASE_LEDGER_SCHEMA:
        raise PopulationPhaseError("phase ledger schema changed")
    for key in ("identity_digest", "matrix_sha256", "cell_bank_digest", "n_cells"):
        if ledger.get(key) != identity_payload.get(key):
            raise PopulationPhaseError("phase ledger provenance changed")
    n_cells = identity_payload["n_cells"]
    cursor = ledger.get("next_cell_index")
    attempts = ledger.get("current_attempts")
    n_attempts = ledger.get("n_attempts")
    cpu_seconds = ledger.get("cpu_seconds")
    if (
        ledger.get("package_status") != "incomplete"
        or type(n_cells) is not int
        or n_cells <= 0
        or type(cursor) is not int
        or not 0 <= cursor <= n_cells
        or type(attempts) is not int
        or not 0 <= attempts <= 2
        or ledger.get("n_verified") != cursor
        or type(n_attempts) is not int
        or not cursor + attempts <= n_attempts <= 2 * cursor + attempts
        or isinstance(cpu_seconds, bool)
        or not isinstance(cpu_seconds, (int, float))
        or not math.isfinite(float(cpu_seconds))
        or float(cpu_seconds) < 0.0
        or type(ledger.get("peak_rss_bytes")) is not int
        or int(ledger["peak_rss_bytes"]) < 0
        or not isinstance(ledger.get("completed_pairs"), list)
        or not isinstance(ledger.get("remaining_checkpoints"), list)
    ):
        raise PopulationPhaseError("phase ledger cursor is invalid")


def _runtime_pair(root: Path, pair_id: str) -> Path:
    if _SAFE_ID.fullmatch(pair_id) is None:
        raise PopulationPhaseError("unsafe runtime pair identity")
    return root / ".phase_runtime" / pair_id


def _active_task(root: Path, cell: PopulationCell) -> Path:
    if _SAFE_ID.fullmatch(cell.task_id) is None:
        raise PopulationPhaseError("unsafe runtime task identity")
    return _runtime_pair(root, cell.pair_id) / "active" / cell.task_id


def _event_path(
    root: Path,
    cell: PopulationCell,
    *,
    cell_index: int,
    attempt: int,
    kind: str,
) -> Path:
    if kind not in {"start", "result"} or attempt not in (0, 1):
        raise PopulationPhaseError("invalid phase event identity")
    name = f"{cell_index:09d}.{cell.cell_id}.{attempt}.{kind}.json"
    return _active_task(root, cell) / "events" / name


def _event(payload: Mapping[str, Any]) -> dict[str, Any]:
    body = {"schema_version": PHASE_EVENT_SCHEMA, **payload}
    return {**body, "event_id": _sha256_json(body)}


def _read_event(path: Path) -> dict[str, Any]:
    event = _bounded_json(path, limit=_MAX_EVENT_BYTES)
    event_id = event.pop("event_id", None)
    if event.get("schema_version") != PHASE_EVENT_SCHEMA or event_id != _sha256_json(
        event
    ):
        raise PopulationPhaseError("phase event identity changed")
    return {**event, "event_id": event_id}


def _attempt_start(
    root: Path, cell: PopulationCell, *, cell_index: int, attempt: int
) -> None:
    path = _event_path(root, cell, cell_index=cell_index, attempt=attempt, kind="start")
    _publish_json(
        path,
        _event(
            {
                "event_kind": "attempt_started",
                "cell_index": cell_index,
                "attempt": attempt,
                "cell_id": cell.cell_id,
                "cell_sha256": _sha256_json(cell.to_dict()),
            }
        ),
        limit=_MAX_EVENT_BYTES,
    )


def _validate_blob_bank(
    blobs: Mapping[str, bytes], *, limits: PopulationPhaseLimits
) -> tuple[tuple[str, bytes], ...]:
    output: list[tuple[str, bytes]] = []
    total = 0
    for name, payload in sorted(blobs.items()):
        if _SAFE_NAME.fullmatch(name) is None or not isinstance(payload, bytes):
            raise PopulationPhaseError("cell blob name or payload is invalid")
        if len(payload) > limits.max_blob_bytes:
            raise _PopulationPhaseResourceLimit(
                "cell_storage_limit",
                "individual cell blob exceeds its ceiling",
            )
        total += len(payload)
        if total > limits.max_cell_blob_bytes:
            raise _PopulationPhaseResourceLimit(
                "cell_storage_limit",
                "cell blob bank exceeds its ceiling",
            )
        output.append((name, payload))
    return tuple(output)


def _cell_blob_path(
    root: Path, cell: PopulationCell, *, cell_index: int, attempt: int
) -> Path:
    return (
        _active_task(root, cell)
        / "blobs"
        / f"{cell_index:09d}.{cell.cell_id}.{attempt}.zip"
    )


def _write_cell_blobs(
    root: Path,
    cell: PopulationCell,
    *,
    cell_index: int,
    attempt: int,
    blobs: Mapping[str, bytes],
    limits: PopulationPhaseLimits,
) -> list[dict[str, Any]]:
    bank = _validate_blob_bank(blobs, limits=limits)
    if not bank:
        return []
    path = _cell_blob_path(root, cell, cell_index=cell_index, attempt=attempt)
    _write_deterministic_zip(
        path,
        bank,
        limit=limits.max_cell_blob_bytes,
        resource_reason="cell_storage_limit",
    )
    return [
        {
            "name": name,
            "path": f"blobs/{cell.cell_id}/attempt-{attempt}/{name}",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "byte_count": len(payload),
        }
        for name, payload in bank
    ]


def _stored_cell_blob_refs(
    root: Path,
    cell: PopulationCell,
    *,
    cell_index: int,
    attempt: int,
    limits: PopulationPhaseLimits,
) -> list[dict[str, Any]]:
    path = _cell_blob_path(root, cell, cell_index=cell_index, attempt=attempt)
    if not path.exists() and not path.is_symlink():
        return []
    members = _safe_zip_members(path, limit=limits.max_cell_blob_bytes)
    return [
        {
            "name": name,
            "path": f"blobs/{cell.cell_id}/attempt-{attempt}/{name}",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "byte_count": len(payload),
        }
        for name, payload in sorted(members.items())
    ]


def _attempt_result(
    root: Path,
    cell: PopulationCell,
    *,
    cell_index: int,
    attempt: int,
    disposition: str,
    outcome: Mapping[str, Any] | None,
    blob_refs: list[dict[str, Any]],
    cpu_seconds: float,
    detail: str | None,
) -> None:
    if disposition not in {
        "verified_outcome",
        "infrastructure_failure",
        "verification_failure",
        "controlled_interruption",
        "resource_limit",
    }:
        raise PopulationPhaseError("unknown population attempt disposition")
    if disposition == "resource_limit" and detail not in _RESOURCE_REASONS:
        raise PopulationPhaseError("population resource disposition is invalid")
    if not math.isfinite(cpu_seconds) or cpu_seconds < 0.0:
        raise PopulationPhaseError("population attempt CPU time is invalid")
    path = _event_path(
        root, cell, cell_index=cell_index, attempt=attempt, kind="result"
    )
    _publish_json(
        path,
        _event(
            {
                "event_kind": "attempt_result",
                "cell_index": cell_index,
                "attempt": attempt,
                "cell_id": cell.cell_id,
                "cell_sha256": _sha256_json(cell.to_dict()),
                "disposition": disposition,
                "outcome": None if outcome is None else dict(outcome),
                "blob_refs": blob_refs,
                "cpu_seconds": cpu_seconds,
                "blob_byte_count": sum(int(ref["byte_count"]) for ref in blob_refs),
                "detail": detail,
            }
        ),
        limit=_MAX_EVENT_BYTES,
    )


def _validate_outcome(cell: PopulationCell, outcome: Mapping[str, Any]) -> None:
    if (
        set(outcome) != {"schema_version", "cell_id", "cell", "status", "result"}
        or outcome.get("schema_version") != CELL_OUTCOME_SCHEMA
        or outcome.get("cell_id") != cell.cell_id
        or outcome.get("cell") != cell.to_dict()
        or not isinstance(outcome.get("status"), str)
        or not outcome["status"]
    ):
        raise PopulationPhaseError("population outcome identity or schema changed")
    strict_json(outcome, indent=None)


def _attempt_cpu_seconds(result: Mapping[str, Any]) -> float:
    value = result.get("cpu_seconds")
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) < 0.0
    ):
        raise PopulationPhaseError("population attempt CPU time changed")
    return float(value)


def _attempt_records(
    root: Path, cell: PopulationCell, *, cell_index: int
) -> tuple[tuple[dict[str, Any], dict[str, Any] | None], ...]:
    output: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for attempt in (0, 1):
        start_path = _event_path(
            root, cell, cell_index=cell_index, attempt=attempt, kind="start"
        )
        result_path = _event_path(
            root, cell, cell_index=cell_index, attempt=attempt, kind="result"
        )
        if not start_path.exists() and not start_path.is_symlink():
            if result_path.exists() or result_path.is_symlink():
                raise PopulationPhaseError("phase result exists without a start")
            break
        start = _read_event(start_path)
        expected = {
            "event_kind": "attempt_started",
            "cell_index": cell_index,
            "attempt": attempt,
            "cell_id": cell.cell_id,
            "cell_sha256": _sha256_json(cell.to_dict()),
        }
        if any(start.get(key) != value for key, value in expected.items()):
            raise PopulationPhaseError("phase attempt start changed")
        result: dict[str, Any] | None = None
        if result_path.exists() or result_path.is_symlink():
            result = _read_event(result_path)
            identity_changed = any(
                result.get(key) != value
                for key, value in expected.items()
                if key != "event_kind"
            )
            if identity_changed or result.get("event_kind") != "attempt_result":
                raise PopulationPhaseError("phase attempt result changed")
        output.append((start, result))
        if result is None:
            break
    return tuple(output)


def _task_archive_paths(root: Path, cell: PopulationCell) -> tuple[Path, Path]:
    base = _runtime_pair(root, cell.pair_id) / "tasks"
    return base / f"{cell.task_id}.events.zip", base / f"{cell.task_id}.blobs.zip"


def _remove_empty_tree(path: Path, *, stop: Path) -> None:
    current = path
    while current != stop and current.exists():
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def _consolidate_task(
    root: Path, cell: PopulationCell, *, limits: PopulationPhaseLimits
) -> None:
    active = _active_task(root, cell)
    events_dir = active / "events"
    blobs_dir = active / "blobs"
    events_archive, blobs_archive = _task_archive_paths(root, cell)
    event_files = sorted(events_dir.glob("*.json")) if events_dir.is_dir() else []
    if event_files and not events_archive.exists():
        _write_deterministic_zip(
            events_archive,
            ((f"events/{path.name}", path.read_bytes()) for path in event_files),
            limit=limits.max_pair_bytes,
            resource_reason="pair_storage_limit",
        )
    if events_archive.exists():
        archived = _safe_zip_inventory(events_archive, limit=limits.max_pair_bytes)
        if event_files:
            expected_names = [f"events/{path.name}" for path in event_files]
            if [member.name for member in archived.members] != expected_names:
                raise PopulationPhaseError(
                    "task event archive differs from source events"
                )
            archived_sources = _sources_for_inventory(archived)
            for (name, payload), source in zip(
                _iter_zip_source_payloads(archived_sources),
                event_files,
                strict=True,
            ):
                if name != f"events/{source.name}" or payload != source.read_bytes():
                    raise PopulationPhaseError(
                        "task event archive differs from source events"
                    )
    blob_files = sorted(blobs_dir.glob("*.zip")) if blobs_dir.is_dir() else []
    blob_sources: dict[str, _ZipMemberSource] = {}
    for path in blob_files:
        parts = path.stem.split(".")
        if len(parts) != 3 or _HEX_DIGEST.fullmatch(parts[1]) is None:
            raise PopulationPhaseError("cell blob archive name changed")
        attempt = int(parts[2])
        inventory = _safe_zip_inventory(path, limit=limits.max_cell_blob_bytes)
        for member in inventory.members:
            logical = f"blobs/{parts[1]}/attempt-{attempt}/{member.name}"
            if logical in blob_sources:
                raise PopulationPhaseError("duplicate logical task blob")
            blob_sources[logical] = _ZipMemberSource(logical, inventory, member)
    ordered_blob_sources = tuple(blob_sources[name] for name in sorted(blob_sources))
    if ordered_blob_sources and not blobs_archive.exists():
        _write_deterministic_zip(
            blobs_archive,
            _iter_zip_source_payloads(ordered_blob_sources),
            limit=limits.max_pair_bytes,
            resource_reason="pair_storage_limit",
        )
    if blobs_archive.exists():
        archived_blobs = _safe_zip_inventory(blobs_archive, limit=limits.max_pair_bytes)
        if ordered_blob_sources:
            _assert_zip_sources_equal(
                archived_blobs,
                ordered_blob_sources,
                detail="task blob archive differs from cell blobs",
            )
    for path in (*event_files, *blob_files):
        path.unlink()
    _remove_empty_tree(events_dir, stop=_runtime_pair(root, cell.pair_id))
    _remove_empty_tree(blobs_dir, stop=_runtime_pair(root, cell.pair_id))
    _remove_empty_tree(active, stop=_runtime_pair(root, cell.pair_id))


def _iter_pair_cell_blocks(
    matrix: Path,
    descriptors: Iterable[_PairDescriptor],
) -> Iterator[tuple[_PairDescriptor, tuple[PopulationCell, ...]]]:
    cell_iterator = iter(_iter_matrix(matrix))
    expected_index = 0
    for descriptor in descriptors:
        if descriptor.first_cell_index != expected_index:
            raise PopulationPhaseError("pair matrix offsets changed")
        cells = tuple(itertools.islice(cell_iterator, descriptor.n_cells))
        if (
            len(cells) != descriptor.n_cells
            or any(cell.pair_id != descriptor.pair_id for cell in cells)
            or _sha256_json([cell.cell_id for cell in cells])
            != descriptor.cell_ids_digest
        ):
            raise PopulationPhaseError("pair matrix slice changed")
        expected_index += descriptor.n_cells
        yield descriptor, cells
    if next(cell_iterator, None) is not None:
        raise PopulationPhaseError("pair descriptors do not exhaust the matrix")


def _pair_metadata(
    descriptor: _PairDescriptor,
    *,
    identity_digest: str,
    cells: tuple[PopulationCell, ...],
) -> dict[str, Any]:
    return {
        "schema_version": PHASE_PAIR_SCHEMA,
        "identity_digest": identity_digest,
        "pair_id": descriptor.pair_id,
        "first_cell_index": descriptor.first_cell_index,
        "n_cells": descriptor.n_cells,
        "cell_ids_digest": descriptor.cell_ids_digest,
        "cell_ids": [cell.cell_id for cell in cells],
    }


def _finalize_pair(
    root: Path,
    descriptor: _PairDescriptor,
    *,
    identity_digest: str,
    cells: tuple[PopulationCell, ...],
    limits: PopulationPhaseLimits,
) -> Path:
    runtime = _runtime_pair(root, descriptor.pair_id)
    tasks = tuple(dict.fromkeys(cell.task_id for cell in cells))
    metadata = (
        strict_json(
            _pair_metadata(descriptor, identity_digest=identity_digest, cells=cells)
        )
        + "\n"
    ).encode()
    sources: dict[str, _ZipMemberSource] = {}
    for task_id in tasks:
        events = runtime / "tasks" / f"{task_id}.events.zip"
        if not events.is_file() or events.is_symlink():
            raise PopulationPhaseError("complete pair lacks a task event archive")
        event_inventory = _safe_zip_inventory(events, limit=limits.max_pair_bytes)
        for member in event_inventory.members:
            member_name = f"events/{task_id}/{Path(member.name).name}"
            if member_name in sources:
                raise PopulationPhaseError("duplicate pair event member")
            sources[member_name] = _ZipMemberSource(
                member_name, event_inventory, member
            )
        blobs = runtime / "tasks" / f"{task_id}.blobs.zip"
        if blobs.exists() or blobs.is_symlink():
            blob_inventory = _safe_zip_inventory(blobs, limit=limits.max_pair_bytes)
            for member in blob_inventory.members:
                if member.name in sources:
                    raise PopulationPhaseError("duplicate pair blob member")
                sources[member.name] = _ZipMemberSource(
                    member.name, blob_inventory, member
                )
    ordered_sources = tuple(sources[name] for name in sorted(sources))

    def members() -> Iterator[tuple[str, bytes]]:
        yield from _iter_zip_source_payloads(ordered_sources)
        yield "metadata.json", metadata

    target = root / "pairs" / f"{descriptor.pair_id}.zip"
    _write_deterministic_zip(
        target,
        members(),
        limit=limits.max_pair_bytes,
        resource_reason="pair_storage_limit",
    )
    return target


def _cleanup_published_pair_transaction(path: Path) -> None:
    pending = path.parent / ".phase_pending"
    if not pending.exists():
        return
    if pending.is_symlink() or not pending.is_dir() or not path.is_file():
        raise PopulationPhaseError("pair publication transaction changed")
    pattern = re.compile(rf"{re.escape(path.name)}\.[0-9a-f]{{32}}\.partial")
    for member in tuple(pending.iterdir()):
        if (
            member.is_symlink()
            or not member.is_file()
            or pattern.fullmatch(member.name) is None
        ):
            raise PopulationPhaseError("pair publication transaction changed")
        member.unlink()
    pending.rmdir()


def _iter_validated_pair_shard(
    path: Path,
    descriptor: _PairDescriptor,
    *,
    identity_digest: str,
    cells: tuple[PopulationCell, ...],
    limits: PopulationPhaseLimits,
    validate: Callable[[PopulationCell, Mapping[str, Any], Mapping[str, bytes]], None],
    progress_tick: Callable[[], None] | None = None,
    prior_attempt_cpu_seconds: float = 0.0,
) -> Generator[
    tuple[PopulationCell, Mapping[str, Any], Mapping[str, bytes]],
    None,
    dict[str, Any],
]:
    """Validate one pair with bounded payload retention and yield cells in order."""
    inventory = _safe_zip_inventory(path, limit=limits.max_pair_bytes)
    member_by_name = {member.name: member for member in inventory.members}
    metadata_member = member_by_name.get("metadata.json")
    if metadata_member is None:
        raise PopulationPhaseError("pair shard metadata is absent")
    event_members = {
        name: member
        for name, member in member_by_name.items()
        if name.startswith("events/")
    }
    blob_members = {
        name: member
        for name, member in member_by_name.items()
        if name.startswith("blobs/")
    }
    if set(member_by_name) != {"metadata.json", *event_members, *blob_members}:
        raise PopulationPhaseError("pair shard contains an unknown member")

    result_event_keys = {
        "schema_version",
        "event_kind",
        "cell_index",
        "attempt",
        "cell_id",
        "cell_sha256",
        "disposition",
        "outcome",
        "blob_refs",
        "cpu_seconds",
        "blob_byte_count",
        "detail",
    }
    start_event_keys = {
        "schema_version",
        "event_kind",
        "cell_index",
        "attempt",
        "cell_id",
        "cell_sha256",
    }
    referenced_blobs: set[str] = set()
    consumed_events: set[str] = set()
    scientific = hashlib.sha256()
    resources_by_column: dict[str, dict[str, float | int]] = {}
    n_attempts = 0
    ledger_cpu_seconds = prior_attempt_cpu_seconds

    stream = path.open("rb")
    if _zip_fingerprint(os.fstat(stream.fileno())) != inventory.fingerprint:
        stream.close()
        raise PopulationPhaseError("pair shard changed after inventory")
    try:
        archive = zipfile.ZipFile(stream, "r")
    except (OSError, zipfile.BadZipFile) as exc:
        stream.close()
        raise PopulationPhaseError("pair shard is invalid") from exc

    def read_member(member: _ZipMemberDescriptor) -> bytes:
        try:
            info = archive.getinfo(member.name)
            if _zip_member_descriptor(info) != member:
                raise PopulationPhaseError("pair shard member changed after inventory")
            payload = archive.read(info)
        except (KeyError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
            if isinstance(exc, PopulationPhaseError):
                raise
            raise PopulationPhaseError("pair shard member is invalid") from exc
        if len(payload) != member.file_size:
            raise PopulationPhaseError("pair shard member size changed")
        return payload

    def read_event(member: _ZipMemberDescriptor) -> tuple[dict[str, Any], str]:
        event = read_json_text(read_member(member).decode())
        if not isinstance(event, dict):
            raise PopulationPhaseError("pair event is not an object")
        event_id = event.pop("event_id", None)
        if (
            event.get("schema_version") != PHASE_EVENT_SCHEMA
            or not isinstance(event_id, str)
            or event_id != _sha256_json(event)
        ):
            raise PopulationPhaseError("pair event identity changed")
        return event, event_id

    try:
        metadata = read_json_text(read_member(metadata_member).decode())
        if metadata != _pair_metadata(
            descriptor, identity_digest=identity_digest, cells=cells
        ):
            raise PopulationPhaseError("pair shard metadata changed")

        for offset, cell in enumerate(cells):
            cell_index = descriptor.first_cell_index + offset
            results: dict[int, dict[str, Any]] = {}
            cell_sha256 = _sha256_json(cell.to_dict())
            for attempt in (0, 1):
                stem = f"{cell_index:09d}.{cell.cell_id}.{attempt}"
                start_name = f"events/{cell.task_id}/{stem}.start.json"
                result_name = f"events/{cell.task_id}/{stem}.result.json"
                start_member = event_members.get(start_name)
                result_member = event_members.get(result_name)
                if start_member is None:
                    if result_member is not None:
                        raise PopulationPhaseError("pair result exists without a start")
                    break
                if result_member is None:
                    raise PopulationPhaseError("pair attempt inventory is incomplete")
                start, _ = read_event(start_member)
                result, event_id = read_event(result_member)
                consumed_events.update((start_name, result_name))
                expected = {
                    "cell_index": cell_index,
                    "attempt": attempt,
                    "cell_id": cell.cell_id,
                    "cell_sha256": cell_sha256,
                }
                if (
                    set(start) != start_event_keys
                    or start.get("event_kind") != "attempt_started"
                    or any(start.get(key) != value for key, value in expected.items())
                ):
                    raise PopulationPhaseError("pair attempt start changed")
                if (
                    set(result) != result_event_keys
                    or result.get("event_kind") != "attempt_result"
                    or any(result.get(key) != value for key, value in expected.items())
                ):
                    raise PopulationPhaseError("pair attempt result changed")
                ledger_cpu_seconds += _attempt_cpu_seconds(result)
                results[attempt] = {**result, "event_id": event_id}
                n_attempts += 1
            if not 1 <= len(results) <= 2 or set(results) != set(range(len(results))):
                raise PopulationPhaseError("pair attempt inventory is incomplete")
            verified = [
                row
                for row in results.values()
                if row.get("disposition") == "verified_outcome"
            ]
            if (
                len(verified) != 1
                or results[max(results)].get("disposition") != "verified_outcome"
            ):
                raise PopulationPhaseError("pair cell lacks one final verified outcome")
            final = verified[0]
            outcome = final.get("outcome")
            if not isinstance(outcome, Mapping):
                raise PopulationPhaseError("verified pair outcome is missing")
            _validate_outcome(cell, outcome)
            blobs: dict[str, bytes] = {}
            column = resources_by_column.setdefault(
                cell.column_id,
                {
                    "n_cells": 0,
                    "n_attempts": 0,
                    "attempt_cpu_seconds": 0.0,
                    "blob_byte_count": 0,
                    "scientific_validation_cpu_seconds": 0.0,
                },
            )
            column["n_cells"] = int(column["n_cells"]) + 1
            for result in results.values():
                refs = result.get("blob_refs")
                if not isinstance(refs, list):
                    raise PopulationPhaseError("pair blob reference bank is invalid")
                declared_blob_bytes = result.get("blob_byte_count")
                if (
                    type(declared_blob_bytes) is not int
                    or declared_blob_bytes < 0
                    or declared_blob_bytes
                    != sum(
                        int(ref.get("byte_count", -1))
                        for ref in refs
                        if isinstance(ref, Mapping)
                    )
                ):
                    raise PopulationPhaseError("pair attempt blob byte count changed")
                column["n_attempts"] = int(column["n_attempts"]) + 1
                column["attempt_cpu_seconds"] = float(
                    column["attempt_cpu_seconds"]
                ) + _attempt_cpu_seconds(result)
                column["blob_byte_count"] = int(column["blob_byte_count"]) + int(
                    declared_blob_bytes
                )
                for ref in refs:
                    if not isinstance(ref, Mapping) or set(ref) != {
                        "name",
                        "path",
                        "sha256",
                        "byte_count",
                    }:
                        raise PopulationPhaseError("pair blob reference is invalid")
                    blob_name = ref.get("name")
                    if (
                        not isinstance(blob_name, str)
                        or _SAFE_NAME.fullmatch(blob_name) is None
                        or _HEX_DIGEST.fullmatch(str(ref.get("sha256"))) is None
                        or type(ref.get("byte_count")) is not int
                        or int(ref["byte_count"]) < 0
                    ):
                        raise PopulationPhaseError("pair blob reference is invalid")
                    blob_path = str(ref.get("path"))
                    expected_blob_path = (
                        f"blobs/{cell.cell_id}/attempt-{result['attempt']}/{blob_name}"
                    )
                    blob_member = blob_members.get(blob_path)
                    if (
                        blob_path != expected_blob_path
                        or blob_member is None
                        or blob_path in referenced_blobs
                    ):
                        raise PopulationPhaseError(
                            "pair blob bytes or identity changed"
                        )
                    blob_payload = read_member(blob_member)
                    if hashlib.sha256(blob_payload).hexdigest() != ref.get(
                        "sha256"
                    ) or len(blob_payload) != ref.get("byte_count"):
                        raise PopulationPhaseError(
                            "pair blob bytes or identity changed"
                        )
                    referenced_blobs.add(blob_path)
                    if result is final:
                        if blob_name in blobs:
                            raise PopulationPhaseError(
                                "verified pair blob is duplicated"
                            )
                        blobs[blob_name] = blob_payload
            validation_start = time.process_time()
            validate(cell, outcome, blobs)
            validation_cpu = time.process_time() - validation_start
            if progress_tick is not None:
                progress_tick()
            column["scientific_validation_cpu_seconds"] = (
                float(column["scientific_validation_cpu_seconds"]) + validation_cpu
            )
            blob_inventory = [
                {
                    "name": name,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "byte_count": len(payload),
                }
                for name, payload in sorted(blobs.items())
            ]
            scientific.update(
                (
                    strict_json(
                        {
                            "cell_id": cell.cell_id,
                            "outcome": outcome,
                            "blobs": blob_inventory,
                        },
                        indent=None,
                    )
                    + "\n"
                ).encode()
            )
            yield cell, dict(outcome), blobs
        if set(event_members) != consumed_events:
            raise PopulationPhaseError("pair shard contains unreferenced event bytes")
        if set(blob_members) != referenced_blobs:
            raise PopulationPhaseError("pair shard contains unreferenced blob bytes")
        return {
            "n_cells": len(cells),
            "n_attempts": n_attempts,
            "ledger_cpu_seconds": ledger_cpu_seconds,
            "scientific_digest": scientific.hexdigest(),
            "resources_by_column": resources_by_column,
        }
    finally:
        archive.close()
        changed = _zip_fingerprint(os.fstat(stream.fileno())) != inventory.fingerprint
        stream.close()
        if changed:
            raise PopulationPhaseError("pair shard changed while read")


def _validate_pair_shard(
    path: Path,
    descriptor: _PairDescriptor,
    *,
    identity_digest: str,
    cells: tuple[PopulationCell, ...],
    limits: PopulationPhaseLimits,
    validate: Callable[[PopulationCell, Mapping[str, Any], Mapping[str, bytes]], None],
    progress_tick: Callable[[], None] | None = None,
) -> dict[str, Any]:
    reader = _iter_validated_pair_shard(
        path,
        descriptor,
        identity_digest=identity_digest,
        cells=cells,
        limits=limits,
        validate=validate,
        progress_tick=progress_tick,
    )
    while True:
        try:
            next(reader)
        except StopIteration as complete:
            stats = complete.value
            if not isinstance(stats, dict):
                raise PopulationPhaseError("pair shard validation did not finish")
            return stats


def _peak_rss_bytes() -> int:
    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return value if sys.platform == "darwin" else value * 1024


def _scan_tree_usage(
    root: Path, *, pair_root: Path | None = None
) -> tuple[int, int, int]:
    """Measure current phase and active pair bytes in one bounded traversal."""
    total = pair_total = entries = 0
    active_path = os.fspath(pair_root.absolute()) if pair_root is not None else None
    stack = [(os.fspath(root.absolute()), False)]
    while stack:
        directory, in_pair = stack.pop()
        with os.scandir(directory) as stream:
            for entry in stream:
                entries += 1
                if entries > _MAX_PHASE_ENTRIES:
                    raise PopulationPhaseError("phase tree exceeds its entry ceiling")
                if entry.is_symlink():
                    raise PopulationPhaseError("phase tree contains a symlink")
                if entry.is_dir(follow_symlinks=False):
                    if entry.path == active_path:
                        # Measure the currently growing subtree after its siblings.
                        stack.insert(0, (entry.path, True))
                    else:
                        stack.append((entry.path, in_pair))
                elif entry.is_file(follow_symlinks=False):
                    size = entry.stat(follow_symlinks=False).st_size
                    total += size
                    if in_pair:
                        pair_total += size
                else:
                    raise PopulationPhaseError("phase tree contains a special member")
    return total, entries, pair_total


def _tree_usage(root: Path) -> tuple[int, int]:
    total, entries, _ = _scan_tree_usage(root)
    return total, entries


def _progress(
    root: Path,
    *,
    identity: PopulationPhaseIdentity,
    ledger: Mapping[str, Any],
) -> PopulationPhaseProgress:
    artifact_bytes, _ = _tree_usage(root)
    completed = ledger.get("completed_pairs")
    if not isinstance(completed, list):
        raise PopulationPhaseError("completed pair ledger is invalid")
    return PopulationPhaseProgress(
        phase_id=identity.phase_id,
        n_cells=int(ledger["n_cells"]),
        n_attempts=int(ledger["n_attempts"]),
        n_verified=int(ledger["n_verified"]),
        n_completed_pairs=len(completed),
        n_remaining=int(ledger["n_cells"]) - int(ledger["next_cell_index"]),
        cpu_seconds=float(ledger["cpu_seconds"]),
        peak_rss_bytes=max(int(ledger["peak_rss_bytes"]), _peak_rss_bytes()),
        artifact_bytes=artifact_bytes,
    )


def _write_remaining_inventory(
    root: Path,
    *,
    ledger: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    checkpoints = ledger.get("remaining_checkpoints")
    if not isinstance(checkpoints, list):
        raise PopulationPhaseError("remaining checkpoint ledger is invalid")
    if any(not isinstance(record, Mapping) for record in checkpoints):
        raise PopulationPhaseError("remaining checkpoint ledger is invalid")
    sequence = len(checkpoints)
    relative = f"remaining/checkpoint-{sequence:04d}.jsonl.gz"
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = _atomic_path(target)
    temp.parent.mkdir(parents=True, exist_ok=True)
    cursor = int(ledger["next_cell_index"])
    declared_remaining = int(ledger["n_cells"]) - cursor
    count = 0
    try:
        with (
            open_phase_archive_file(temp) as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
        ):
            header = {
                "schema_version": _PHASE_REMAINING_HEADER_SCHEMA,
                "reason": reason,
                "next_cell_index": cursor,
                "n_remaining": declared_remaining,
            }
            stream.write((strict_json(header, indent=None) + "\n").encode())
            for index, cell in enumerate(
                itertools.islice(_iter_matrix(root / _MATRIX_NAME), cursor, None),
                start=cursor,
            ):
                record = {
                    "schema_version": PHASE_REMAINING_SCHEMA,
                    "cell_index": index,
                    "cell_id": cell.cell_id,
                }
                stream.write((strict_json(record, indent=None) + "\n").encode())
                count += 1
        if count != declared_remaining:
            raise PopulationPhaseError("remaining checkpoint count changed")
        if target.exists() or target.is_symlink():
            if (
                target.is_symlink()
                or not target.is_file()
                or sha256_file(target) != sha256_file(temp)
            ):
                raise PopulationPhaseError(
                    "unregistered remaining checkpoint bytes changed"
                )
        else:
            publish_phase_archive_file(temp, target)
    finally:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
        try:
            temp.parent.rmdir()
        except OSError:
            pass
    record = {
        "reason": reason,
        "path": relative,
        "sha256": sha256_file(target),
        "n_remaining": count,
        "next_cell_index": cursor,
    }
    checkpoints.append(record)
    ledger["remaining_checkpoints"] = checkpoints
    _replace_ledger(root / _LEDGER_NAME, ledger)
    return record


def iter_remaining_population_cell_ids(
    phase_root: Path,
) -> Iterator[str]:
    """Stream the exact remaining matrix identities from the durable cursor."""
    root = Path(phase_root)
    if root.is_symlink() or not root.is_dir():
        raise PopulationPhaseError("phase root is not a directory")
    identity_payload = _bounded_json(root / _IDENTITY_NAME)
    if set(identity_payload) != _PHASE_IDENTITY_KEYS:
        raise PopulationPhaseError("phase identity schema changed")
    ledger = _bounded_json(root / _LEDGER_NAME)
    _validate_ledger(ledger, identity_payload)
    _validate_checkpoints(root, ledger)
    matrix = root / _MATRIX_NAME
    if sha256_file(matrix) != identity_payload.get("matrix_sha256"):
        raise PopulationPhaseError("phase matrix bytes changed")
    cursor = ledger.get("next_cell_index")
    if type(cursor) is not int or cursor < 0:
        raise PopulationPhaseError("phase remaining cursor is invalid")
    for cell in itertools.islice(_iter_matrix(matrix), cursor, None):
        yield cell.cell_id


def _verify_completed_phase_inventory(
    phase_root: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: Iterable[PopulationCell],
    limits: PopulationPhaseLimits,
) -> tuple[
    Path,
    dict[str, Any],
    Path,
    dict[str, Any],
    tuple[_PairDescriptor, ...],
    list[Mapping[str, Any]],
]:
    root = Path(phase_root)
    if root.is_symlink() or not root.is_dir():
        raise PopulationPhaseError("completed phase root is not a directory")
    identity_payload = _bounded_json(root / _IDENTITY_NAME)
    if (
        set(identity_payload) != _PHASE_IDENTITY_KEYS
        or identity_payload.get("schema_version") != PHASE_IDENTITY_SCHEMA
        or identity_payload.get("identity") != identity.to_dict()
        or identity_payload.get("identity_digest") != identity.digest
        or identity_payload.get("limits") != limits.to_dict()
        or identity_payload.get("limits_digest") != limits.digest
    ):
        raise PopulationPhaseError("completed phase provenance changed")
    matrix = root / _MATRIX_NAME
    if sha256_file(matrix) != identity_payload.get("matrix_sha256"):
        raise PopulationPhaseError("completed phase matrix bytes changed")
    semantic = hashlib.sha256()
    column_order: dict[str, None] = {}
    count = 0
    for count, (expected, stored) in enumerate(
        itertools.zip_longest(cells, _iter_matrix(matrix)), start=1
    ):
        if (
            expected is None
            or stored is None
            or not isinstance(expected, PopulationCell)
        ):
            raise PopulationPhaseError("completed phase matrix length changed")
        _validate_cell(expected, identity)
        if expected != stored:
            raise PopulationPhaseError("completed phase cell ordering changed")
        column_order.setdefault(stored.column_id, None)
        record = {
            "schema_version": PHASE_MATRIX_SCHEMA,
            "cell_id": stored.cell_id,
            "cell": stored.to_dict(),
        }
        semantic.update((strict_json(record, indent=None) + "\n").encode())
    if count != identity_payload.get(
        "n_cells"
    ) or semantic.hexdigest() != identity_payload.get("cell_bank_digest"):
        raise PopulationPhaseError("completed phase cell bank changed")

    manifest = _bounded_json(root / _MANIFEST_NAME)
    manifest_keys = {
        "schema_version",
        "package_status",
        "identity",
        "identity_digest",
        "limits",
        "limits_digest",
        "matrix_sha256",
        "cell_bank_digest",
        "n_cells",
        "n_attempts",
        "n_verified",
        "n_pairs",
        "completed_pairs",
        "remaining_checkpoints",
        "resume_ledger_status",
        "pair_inventory_digest",
        "scientific_digest",
        "resources_by_column",
        "resource_totals",
    }
    if (
        set(manifest) != manifest_keys
        or manifest.get("schema_version") != PHASE_MANIFEST_SCHEMA
        or manifest.get("package_status") != "complete"
        or manifest.get("identity") != identity.to_dict()
        or manifest.get("identity_digest") != identity.digest
        or manifest.get("limits") != limits.to_dict()
        or manifest.get("limits_digest") != limits.digest
        or manifest.get("matrix_sha256") != identity_payload.get("matrix_sha256")
        or manifest.get("cell_bank_digest") != identity_payload.get("cell_bank_digest")
        or manifest.get("n_cells") != count
        or manifest.get("n_verified") != count
    ):
        raise PopulationPhaseError("completed phase manifest changed")
    raw_completed = manifest.get("completed_pairs")
    descriptors = _pairs(identity_payload)
    if not isinstance(raw_completed, list) or any(
        not isinstance(record, Mapping) for record in raw_completed
    ):
        raise PopulationPhaseError("completed phase pair inventory changed")
    completed: list[Mapping[str, Any]] = list(raw_completed)
    resources = _phase_resource_summary(completed)
    scientific_pairs: list[dict[str, str]] = []
    total_attempts = 0
    if (
        len(completed) != len(descriptors)
        or manifest.get("n_pairs") != len(descriptors)
        or manifest.get("pair_inventory_digest") != _sha256_json(completed)
        or manifest.get("resources_by_column") != resources
    ):
        raise PopulationPhaseError("completed phase pair inventory changed")
    pair_record_keys = {
        "pair_id",
        "path",
        "sha256",
        "byte_count",
        "n_cells",
        "n_attempts",
        "scientific_digest",
        "resources_by_column",
    }
    for descriptor, completion in zip(descriptors, completed, strict=True):
        target = root / "pairs" / f"{descriptor.pair_id}.zip"
        if (
            set(completion) != pair_record_keys
            or completion.get("pair_id") != descriptor.pair_id
            or completion.get("path") != f"pairs/{descriptor.pair_id}.zip"
            or completion.get("n_cells") != descriptor.n_cells
            or sha256_file(target, max_bytes=limits.max_pair_bytes)
            != completion.get("sha256")
            or target.stat().st_size != completion.get("byte_count")
        ):
            raise PopulationPhaseError("completed pair shard bytes changed")
        n_attempts = completion.get("n_attempts")
        digest = completion.get("scientific_digest")
        if (
            type(n_attempts) is not int
            or n_attempts < descriptor.n_cells
            or n_attempts > 2 * descriptor.n_cells
            or not isinstance(digest, str)
            or _HEX_DIGEST.fullmatch(digest) is None
        ):
            raise PopulationPhaseError("completed pair counts changed")
        total_attempts += n_attempts
        scientific_pairs.append(
            {"pair_id": descriptor.pair_id, "scientific_digest": digest}
        )
    if manifest.get("n_attempts") != total_attempts or manifest.get(
        "scientific_digest"
    ) != _sha256_json(scientific_pairs):
        raise PopulationPhaseError("completed phase totals changed")
    ledger = _bounded_json(root / _LEDGER_NAME)
    _validate_ledger(ledger, identity_payload)
    if (
        ledger["next_cell_index"] != count
        or ledger["current_attempts"] != 0
        or ledger["n_attempts"] != total_attempts
        or ledger["completed_pairs"] != completed
        or ledger["remaining_checkpoints"] != manifest.get("remaining_checkpoints")
        or manifest.get("resume_ledger_status") != "superseded_by_atomic_phase_manifest"
    ):
        raise PopulationPhaseError("completed phase ledger changed")
    if set(resources) != set(column_order):
        raise PopulationPhaseError("completed phase resource columns changed")
    totals = manifest.get("resource_totals")
    total_fields = {
        "attempt_cpu_seconds",
        "scientific_validation_cpu_seconds",
        "blob_byte_count",
        "artifact_bytes_before_manifest",
        "full_phase_ledger_cpu_seconds",
        "peak_rss_bytes",
        "max_pair_archive_bytes",
        "max_cpu_seconds",
        "remaining_cpu_seconds",
    }
    # Resource columns were added in matrix order before JSON sorted their keys.
    attempt_cpu = sum(
        float(resources[column]["attempt_cpu_seconds"]) for column in column_order
    )
    validation_cpu = sum(
        float(resources[column]["scientific_validation_cpu_seconds"])
        for column in column_order
    )
    blob_bytes = sum(int(row["blob_byte_count"]) for row in resources.values())
    ledger_cpu = float(ledger["cpu_seconds"])
    # The ledger adds nonnegative durations in attempt order. Each accumulation
    # has at most total_attempts additions, each within half an ULP of the
    # larger sum. The streaming reader also replays the ledger order exactly.
    grouping_roundoff = total_attempts * math.ulp(max(attempt_cpu, ledger_cpu))
    if (
        not isinstance(totals, Mapping)
        or set(totals) != total_fields
        or totals.get("attempt_cpu_seconds") != attempt_cpu
        or totals.get("scientific_validation_cpu_seconds") != validation_cpu
        or totals.get("blob_byte_count") != blob_bytes
        or totals.get("full_phase_ledger_cpu_seconds") != ledger_cpu
        or abs(attempt_cpu - ledger_cpu) > grouping_roundoff
        or totals.get("max_cpu_seconds") != limits.max_cpu_seconds
        or totals.get("remaining_cpu_seconds")
        != max(0.0, limits.max_cpu_seconds - ledger_cpu - validation_cpu)
        or type(totals.get("peak_rss_bytes")) is not int
        or int(totals["peak_rss_bytes"]) <= 0
        or int(totals["peak_rss_bytes"]) < int(ledger["peak_rss_bytes"])
        or int(totals["peak_rss_bytes"]) > limits.max_rss_bytes
        or type(totals.get("artifact_bytes_before_manifest")) is not int
        or int(totals["artifact_bytes_before_manifest"]) < 0
        or totals.get("max_pair_archive_bytes")
        != max(int(record["byte_count"]) for record in completed)
    ):
        raise PopulationPhaseError("completed phase resource totals changed")
    manifest_size = (root / _MANIFEST_NAME).stat().st_size
    artifact_bytes, _ = _tree_usage(root)
    if totals.get("artifact_bytes_before_manifest") != artifact_bytes - manifest_size:
        raise PopulationPhaseError("completed phase artifact byte count changed")
    _validate_checkpoints(root, manifest)
    return root, identity_payload, matrix, manifest, descriptors, completed


def verify_population_phase_inventory(
    phase_root: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: Iterable[PopulationCell],
    limits: PopulationPhaseLimits,
) -> dict[str, Any]:
    """Verify frozen identities and file digests without decoding pair payloads."""
    _, _, _, manifest, _, _ = _verify_completed_phase_inventory(
        phase_root,
        identity=identity,
        cells=cells,
        limits=limits,
    )
    return dict(manifest)


def iter_population_phase_outcomes(
    phase_root: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: Iterable[PopulationCell],
    validate: Callable[[PopulationCell, Mapping[str, Any], Mapping[str, bytes]], None],
    limits: PopulationPhaseLimits,
) -> Generator[
    tuple[PopulationCell, Mapping[str, Any], Mapping[str, bytes]], None, None
]:
    """Verify and stream a completed phase in its exact frozen cell order.

    Each cell is scientifically validated before it is yielded. Exhaust the
    iterator to authenticate the final pair and phase totals.
    """
    root, _, matrix, manifest, descriptors, completed = (
        _verify_completed_phase_inventory(
            phase_root,
            identity=identity,
            cells=cells,
            limits=limits,
        )
    )

    total_attempts = 0
    ledger_cpu_seconds = 0.0
    scientific_pairs: list[dict[str, str]] = []
    blocks = _iter_pair_cell_blocks(matrix, descriptors)
    for (descriptor, pair_cells), completion in zip(blocks, completed, strict=True):
        if not isinstance(completion, Mapping):
            raise PopulationPhaseError("completed pair record is invalid")
        target = root / "pairs" / f"{descriptor.pair_id}.zip"
        if (
            completion.get("pair_id") != descriptor.pair_id
            or completion.get("path") != f"pairs/{descriptor.pair_id}.zip"
            or sha256_file(target, max_bytes=limits.max_pair_bytes)
            != completion.get("sha256")
            or target.stat().st_size != completion.get("byte_count")
        ):
            raise PopulationPhaseError("completed pair shard bytes changed")
        reader = _iter_validated_pair_shard(
            target,
            descriptor,
            identity_digest=identity.digest,
            cells=pair_cells,
            limits=limits,
            validate=validate,
            prior_attempt_cpu_seconds=ledger_cpu_seconds,
        )
        while True:
            try:
                yield next(reader)
            except StopIteration as complete:
                stats = complete.value
                if not isinstance(stats, dict):
                    raise PopulationPhaseError("pair shard validation did not finish")
                break
        if (
            stats["n_cells"] != completion.get("n_cells")
            or stats["n_attempts"] != completion.get("n_attempts")
            or stats["scientific_digest"] != completion.get("scientific_digest")
        ):
            raise PopulationPhaseError("completed pair scientific record changed")
        declared_resources = completion.get("resources_by_column")
        if not isinstance(declared_resources, Mapping):
            raise PopulationPhaseError("completed pair resources are missing")
        for column_id, actual in stats["resources_by_column"].items():
            declared = declared_resources.get(column_id)
            if not isinstance(declared, Mapping) or any(
                declared.get(name) != actual.get(name)
                for name in (
                    "n_cells",
                    "n_attempts",
                    "attempt_cpu_seconds",
                    "blob_byte_count",
                )
            ):
                raise PopulationPhaseError("completed pair resources changed")
        total_attempts += int(stats["n_attempts"])
        ledger_cpu_seconds = float(stats["ledger_cpu_seconds"])
        scientific_pairs.append(
            {
                "pair_id": descriptor.pair_id,
                "scientific_digest": str(stats["scientific_digest"]),
            }
        )
    if (
        manifest.get("n_attempts") != total_attempts
        or manifest.get("scientific_digest") != _sha256_json(scientific_pairs)
        or manifest["resource_totals"]["full_phase_ledger_cpu_seconds"]
        != ledger_cpu_seconds
    ):
        raise PopulationPhaseError("completed phase totals changed")


def _load_result_blobs(
    root: Path,
    cell: PopulationCell,
    *,
    cell_index: int,
    result: Mapping[str, Any],
    limits: PopulationPhaseLimits,
) -> dict[str, bytes]:
    attempt = int(result["attempt"])
    path = _cell_blob_path(root, cell, cell_index=cell_index, attempt=attempt)
    members = (
        _safe_zip_members(path, limit=limits.max_cell_blob_bytes)
        if path.exists() or path.is_symlink()
        else {}
    )
    refs = result.get("blob_refs")
    if not isinstance(refs, list):
        raise PopulationPhaseError("active cell blob references are invalid")
    blobs: dict[str, bytes] = {}
    for ref in refs:
        if not isinstance(ref, Mapping):
            raise PopulationPhaseError("active cell blob reference is invalid")
        name = str(ref.get("name"))
        payload = members.get(name)
        if (
            payload is None
            or hashlib.sha256(payload).hexdigest() != ref.get("sha256")
            or len(payload) != ref.get("byte_count")
            or name in blobs
        ):
            raise PopulationPhaseError("active cell blob bytes changed")
        blobs[name] = payload
    if set(members) != set(blobs):
        raise PopulationPhaseError("active cell contains unreferenced blobs")
    return blobs


def _cleanup_runtime_pair(root: Path, pair_id: str) -> None:
    runtime = _runtime_pair(root, pair_id)
    if not runtime.exists():
        return
    if runtime.is_symlink() or not runtime.is_dir():
        raise PopulationPhaseError("pair runtime is not a directory")
    paths = sorted(runtime.rglob("*"), key=lambda path: len(path.parts), reverse=True)
    for path in paths:
        if path.is_symlink():
            raise PopulationPhaseError("pair runtime contains a symlink")
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
        else:
            raise PopulationPhaseError("pair runtime contains a special member")
    runtime.rmdir()
    _remove_empty_tree(runtime.parent, stop=root)


def _remaining_checkpoint_record(
    root: Path,
    path: Path,
    *,
    ledger: Mapping[str, Any],
) -> dict[str, Any]:
    cursor = int(ledger["next_cell_index"])
    declared_remaining = int(ledger["n_cells"]) - cursor
    expected_cells = itertools.islice(_iter_matrix(root / _MATRIX_NAME), cursor, None)
    try:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
            header_line = stream.readline(_MAX_MATRIX_RECORD_BYTES + 1)
            if len(header_line.encode()) > _MAX_MATRIX_RECORD_BYTES:
                raise PopulationPhaseError("remaining checkpoint header is oversized")
            header = read_json_text(header_line)
            if (
                not isinstance(header, Mapping)
                or set(header)
                != {
                    "schema_version",
                    "reason",
                    "next_cell_index",
                    "n_remaining",
                }
                or header.get("schema_version") != _PHASE_REMAINING_HEADER_SCHEMA
                or header.get("reason") not in _STOP_REASONS
                or header.get("next_cell_index") != cursor
                or header.get("n_remaining") != declared_remaining
            ):
                raise PopulationPhaseError("remaining checkpoint header changed")
            count = 0
            for count, (line, cell) in enumerate(
                itertools.zip_longest(stream, expected_cells), start=1
            ):
                if line is None or cell is None:
                    raise PopulationPhaseError("remaining checkpoint length changed")
                if len(line.encode()) > _MAX_MATRIX_RECORD_BYTES:
                    raise PopulationPhaseError(
                        "remaining checkpoint record is oversized"
                    )
                record = read_json_text(line)
                expected_index = cursor + count - 1
                if (
                    not isinstance(record, Mapping)
                    or set(record) != {"schema_version", "cell_index", "cell_id"}
                    or record.get("schema_version") != PHASE_REMAINING_SCHEMA
                    or record.get("cell_index") != expected_index
                    or record.get("cell_id") != cell.cell_id
                ):
                    raise PopulationPhaseError("remaining checkpoint cell changed")
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, PopulationPhaseError):
            raise
        raise PopulationPhaseError("remaining checkpoint is unreadable") from exc
    if count != declared_remaining:
        raise PopulationPhaseError("remaining checkpoint count changed")
    return {
        "reason": header["reason"],
        "path": str(path.relative_to(root)),
        "sha256": sha256_file(path),
        "n_remaining": declared_remaining,
        "next_cell_index": cursor,
    }


def _remaining_checkpoint_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    if directory.is_symlink() or not directory.is_dir():
        raise PopulationPhaseError("remaining checkpoint directory changed")
    files: list[Path] = []
    for member in sorted(directory.iterdir()):
        if member.name == ".phase_pending":
            if member.is_symlink() or not member.is_dir() or any(member.iterdir()):
                raise PopulationPhaseError("remaining checkpoint transaction changed")
            continue
        if (
            member.is_symlink()
            or not member.is_file()
            or re.fullmatch(r"checkpoint-[0-9]{4}\.jsonl\.gz", member.name) is None
        ):
            raise PopulationPhaseError("remaining checkpoint member changed")
        files.append(member)
    return files


def _cleanup_incomplete_remaining_transactions(directory: Path) -> None:
    pending = directory / ".phase_pending"
    if not pending.exists():
        return
    if pending.is_symlink() or not pending.is_dir():
        raise PopulationPhaseError("remaining checkpoint transaction changed")
    pattern = re.compile(r"checkpoint-[0-9]{4}\.jsonl\.gz\.[0-9a-f]{32}\.partial")
    for member in tuple(pending.iterdir()):
        if (
            member.is_symlink()
            or not member.is_file()
            or pattern.fullmatch(member.name) is None
        ):
            raise PopulationPhaseError("remaining checkpoint transaction changed")
        member.unlink()
    pending.rmdir()


def _recover_orphan_remaining_checkpoint(
    root: Path,
    ledger: dict[str, Any],
) -> None:
    checkpoints = ledger.get("remaining_checkpoints")
    if not isinstance(checkpoints, list):
        raise PopulationPhaseError("remaining checkpoint ledger is invalid")
    if any(not isinstance(record, Mapping) for record in checkpoints):
        raise PopulationPhaseError("remaining checkpoint ledger is invalid")
    directory = root / "remaining"
    _cleanup_incomplete_remaining_transactions(directory)
    actual = _remaining_checkpoint_files(directory)
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise PopulationPhaseError("remaining checkpoint directory changed")
    registered = {root / str(record.get("path")) for record in checkpoints}
    extras = [path for path in actual if path not in registered]
    if not extras:
        return
    expected = directory / f"checkpoint-{len(checkpoints):04d}.jsonl.gz"
    if extras != [expected]:
        raise PopulationPhaseError("unregistered remaining checkpoints changed")
    record = _remaining_checkpoint_record(root, expected, ledger=ledger)
    checkpoints.append(record)
    ledger["remaining_checkpoints"] = checkpoints
    _replace_ledger(root / _LEDGER_NAME, ledger)


def _validate_checkpoints(root: Path, ledger: Mapping[str, Any]) -> None:
    checkpoints = ledger.get("remaining_checkpoints")
    if not isinstance(checkpoints, list):
        raise PopulationPhaseError("remaining checkpoint ledger is invalid")
    for index, record in enumerate(checkpoints):
        if not isinstance(record, Mapping) or set(record) != {
            "reason",
            "path",
            "sha256",
            "n_remaining",
            "next_cell_index",
        }:
            raise PopulationPhaseError("remaining checkpoint record changed")
        relative = record["path"]
        if relative != f"remaining/checkpoint-{index:04d}.jsonl.gz":
            raise PopulationPhaseError("remaining checkpoint ordering changed")
        if (
            record.get("reason") not in _STOP_REASONS
            or type(record.get("n_remaining")) is not int
            or int(record["n_remaining"]) < 0
            or type(record.get("next_cell_index")) is not int
            or int(record["next_cell_index"]) < 0
        ):
            raise PopulationPhaseError("remaining checkpoint metadata changed")
        path = root / relative
        if sha256_file(path) != record["sha256"]:
            raise PopulationPhaseError("remaining checkpoint bytes changed")
    directory = root / "remaining"
    actual = set(_remaining_checkpoint_files(directory))
    expected = {root / str(record["path"]) for record in checkpoints}
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise PopulationPhaseError("remaining checkpoint directory changed")
    if actual != expected:
        raise PopulationPhaseError("remaining checkpoint inventory changed")


def _completed_pair_records(ledger: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    records = ledger.get("completed_pairs")
    if not isinstance(records, list) or any(
        not isinstance(record, Mapping) for record in records
    ):
        raise PopulationPhaseError("completed pair ledger is invalid")
    return records


def _pair_completion_record(
    root: Path,
    descriptor: _PairDescriptor,
    *,
    path: Path,
    stats: Mapping[str, Any],
    limits: PopulationPhaseLimits,
) -> dict[str, Any]:
    relative = f"pairs/{descriptor.pair_id}.zip"
    if path != root / relative or path.stat().st_size > limits.max_pair_bytes:
        raise PopulationPhaseError("pair shard path or size changed")
    return {
        "pair_id": descriptor.pair_id,
        "path": relative,
        "sha256": sha256_file(path, max_bytes=limits.max_pair_bytes),
        "byte_count": path.stat().st_size,
        "n_cells": stats["n_cells"],
        "n_attempts": stats["n_attempts"],
        "scientific_digest": stats["scientific_digest"],
        "resources_by_column": stats["resources_by_column"],
    }


def _phase_resource_summary(
    records: Iterable[Mapping[str, Any]],
) -> dict[str, dict[str, float | int]]:
    summary: dict[str, dict[str, float | int]] = {}
    fields = {
        "n_cells",
        "n_attempts",
        "attempt_cpu_seconds",
        "blob_byte_count",
        "scientific_validation_cpu_seconds",
    }
    for record in records:
        resources = record.get("resources_by_column")
        if not isinstance(resources, Mapping):
            raise PopulationPhaseError("pair resource summary is missing")
        for column_id, raw in resources.items():
            if not isinstance(column_id, str) or not isinstance(raw, Mapping):
                raise PopulationPhaseError("pair resource summary is invalid")
            if set(raw) != fields:
                raise PopulationPhaseError("pair resource fields changed")
            target = summary.setdefault(
                column_id,
                {
                    "n_cells": 0,
                    "n_attempts": 0,
                    "attempt_cpu_seconds": 0.0,
                    "blob_byte_count": 0,
                    "scientific_validation_cpu_seconds": 0.0,
                },
            )
            for name in ("n_cells", "n_attempts", "blob_byte_count"):
                value = raw.get(name)
                if type(value) is not int or value < 0:
                    raise PopulationPhaseError("pair integer resource changed")
                target[name] = int(target[name]) + value
            for name in (
                "attempt_cpu_seconds",
                "scientific_validation_cpu_seconds",
            ):
                value = raw.get(name)
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(float(value))
                    or float(value) < 0.0
                ):
                    raise PopulationPhaseError("pair CPU resource changed")
                target[name] = float(target[name]) + float(value)
    return summary


def _stop_result(
    root: Path,
    *,
    identity: PopulationPhaseIdentity,
    ledger: dict[str, Any],
    limits: PopulationPhaseLimits,
    reason: str,
) -> dict[str, Any]:
    observed_peak = max(int(ledger["peak_rss_bytes"]), _peak_rss_bytes())
    if observed_peak != int(ledger["peak_rss_bytes"]):
        ledger["peak_rss_bytes"] = observed_peak
        _replace_ledger(root / _LEDGER_NAME, ledger)
    remaining = _write_remaining_inventory(root, ledger=ledger, reason=reason)
    progress = _progress(root, identity=identity, ledger=ledger)
    completed = _completed_pair_records(ledger)
    resources = _phase_resource_summary(completed)
    validation_cpu = sum(
        float(row["scientific_validation_cpu_seconds"]) for row in resources.values()
    )
    return {
        "schema_version": "v4.7.population_phase_run.v1",
        "status": "incomplete_execution",
        "reason": reason,
        "phase_root": str(root),
        "progress": progress.to_dict(),
        "remaining_inventory": remaining,
        "resource_totals": {
            "full_phase_ledger_cpu_seconds": progress.cpu_seconds,
            "completed_pair_validation_cpu_seconds": validation_cpu,
            "remaining_cpu_seconds": max(
                0.0,
                limits.max_cpu_seconds - progress.cpu_seconds - validation_cpu,
            ),
            "peak_rss_bytes": progress.peak_rss_bytes,
            "artifact_bytes": progress.artifact_bytes,
            "max_pair_archive_bytes": max(
                (int(record["byte_count"]) for record in completed),
                default=0,
            ),
        },
    }


def _call_progress(
    callback: Callable[[PopulationPhaseProgress], None] | None,
    root: Path,
    *,
    identity: PopulationPhaseIdentity,
    ledger: Mapping[str, Any],
) -> None:
    if callback is not None:
        callback(_progress(root, identity=identity, ledger=ledger))


def _resource_blocker(
    root: Path,
    *,
    ledger: Mapping[str, Any],
    limits: PopulationPhaseLimits,
    pair_id: str,
) -> str | None:
    phase_bytes, _, pair_bytes = _scan_tree_usage(
        root, pair_root=_runtime_pair(root, pair_id)
    )
    if float(ledger["cpu_seconds"]) >= limits.max_cpu_seconds:
        return "cpu_limit"
    if max(int(ledger["peak_rss_bytes"]), _peak_rss_bytes()) > limits.max_rss_bytes:
        return "rss_limit"
    if phase_bytes >= limits.max_phase_bytes:
        return "phase_storage_limit"
    if pair_bytes >= limits.max_pair_bytes:
        return "pair_storage_limit"
    return None


def _update_attempt_ledger(
    root: Path,
    ledger: dict[str, Any],
    *,
    cpu_seconds: float,
    attempts: int,
    verified: bool,
) -> None:
    ledger["n_attempts"] = int(ledger["n_attempts"]) + 1
    ledger["cpu_seconds"] = float(ledger["cpu_seconds"]) + max(0.0, cpu_seconds)
    ledger["peak_rss_bytes"] = max(int(ledger["peak_rss_bytes"]), _peak_rss_bytes())
    if verified:
        ledger["next_cell_index"] = int(ledger["next_cell_index"]) + 1
        ledger["n_verified"] = int(ledger["n_verified"]) + 1
        ledger["current_attempts"] = 0
    else:
        ledger["current_attempts"] = attempts
    _replace_ledger(root / _LEDGER_NAME, ledger)


def _run_cell(
    root: Path,
    *,
    cell: PopulationCell,
    cell_index: int,
    ledger: dict[str, Any],
    limits: PopulationPhaseLimits,
    evaluate: Callable[[PopulationCell], PopulationCellEmission],
    validate: Callable[[PopulationCell, Mapping[str, Any], Mapping[str, bytes]], None],
    observer: StageObserver | None = None,
) -> tuple[str, bool]:
    """Run/recover one cell; return (disposition, controlled interruption)."""
    records = _attempt_records(root, cell, cell_index=cell_index)
    if records and records[-1][1] is None:
        attempt = len(records) - 1
        recovered_refs = _stored_cell_blob_refs(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            limits=limits,
        )
        _attempt_result(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            disposition="controlled_interruption",
            outcome=None,
            blob_refs=recovered_refs,
            cpu_seconds=0.0,
            detail="prior process ended after attempt start and before result commit",
        )
        _update_attempt_ledger(
            root,
            ledger,
            cpu_seconds=0.0,
            attempts=attempt + 1,
            verified=False,
        )
        records = _attempt_records(root, cell, cell_index=cell_index)
    completed_results = [result for _, result in records if result is not None]
    if (
        completed_results
        and completed_results[-1].get("disposition") == "resource_limit"
    ):
        attempts = len(completed_results)
        recorded_attempts = int(ledger["current_attempts"])
        if recorded_attempts != attempts:
            if attempts - recorded_attempts != 1:
                raise PopulationPhaseError("resource attempt ledger diverged")
            ledger["n_attempts"] = int(ledger["n_attempts"]) + 1
            ledger["cpu_seconds"] = float(ledger["cpu_seconds"]) + (
                _attempt_cpu_seconds(completed_results[-1])
            )
            ledger["current_attempts"] = attempts
            _replace_ledger(root / _LEDGER_NAME, ledger)
        reason = completed_results[-1].get("detail")
        if reason not in _RESOURCE_REASONS:
            raise PopulationPhaseError("stored resource limit reason changed")
        return f"resource:{reason}", False
    if (
        completed_results
        and completed_results[-1].get("disposition") == "verified_outcome"
    ):
        result = completed_results[-1]
        outcome = result.get("outcome")
        if not isinstance(outcome, Mapping):
            raise PopulationPhaseError("recovered verified outcome is missing")
        blobs = _load_result_blobs(
            root,
            cell,
            cell_index=cell_index,
            result=result,
            limits=limits,
        )
        _validate_outcome(cell, outcome)
        validate(cell, outcome, blobs)
        if int(ledger["next_cell_index"]) == cell_index:
            _update_attempt_ledger(
                root,
                ledger,
                cpu_seconds=_attempt_cpu_seconds(result),
                attempts=0,
                verified=True,
            )
        return "verified_outcome", False
    attempts = len(completed_results)
    if attempts != int(ledger["current_attempts"]):
        delta = attempts - int(ledger["current_attempts"])
        if delta < 0 or delta > 1:
            raise PopulationPhaseError("active attempt ledger diverged")
        if delta:
            ledger["n_attempts"] = int(ledger["n_attempts"]) + delta
            ledger["cpu_seconds"] = float(ledger["cpu_seconds"]) + sum(
                _attempt_cpu_seconds(result) for result in completed_results[-delta:]
            )
            ledger["current_attempts"] = attempts
            _replace_ledger(root / _LEDGER_NAME, ledger)
    if attempts >= 2:
        return "infrastructure_exhausted", False

    attempt = attempts
    _attempt_start(root, cell, cell_index=cell_index, attempt=attempt)
    cpu_start = time.process_time()
    emission: PopulationCellEmission | None = None
    try:
        emission = evaluate(cell)
    except _PopulationPhaseResourceLimit as exc:
        elapsed = time.process_time() - cpu_start
        _attempt_result(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            disposition="resource_limit",
            outcome=None,
            blob_refs=[],
            cpu_seconds=elapsed,
            detail=exc.reason,
        )
        _update_attempt_ledger(
            root,
            ledger,
            cpu_seconds=elapsed,
            attempts=attempt + 1,
            verified=False,
        )
        return f"resource:{exc.reason}", False
    except KeyboardInterrupt:
        elapsed = time.process_time() - cpu_start
        _attempt_result(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            disposition="controlled_interruption",
            outcome=None,
            blob_refs=[],
            cpu_seconds=elapsed,
            detail="controlled shutdown during cell evaluation",
        )
        _update_attempt_ledger(
            root,
            ledger,
            cpu_seconds=elapsed,
            attempts=attempt + 1,
            verified=False,
        )
        return "controlled_interruption", True
    except PhaseBBudgetError:
        # The diagnostic supervisor settles this censored attempt.
        raise
    except Exception as exc:
        elapsed = time.process_time() - cpu_start
        _attempt_result(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            disposition="infrastructure_failure",
            outcome=None,
            blob_refs=[],
            cpu_seconds=elapsed,
            detail=f"{type(exc).__name__}: {str(exc)[:4000]}",
        )
        _update_attempt_ledger(
            root,
            ledger,
            cpu_seconds=elapsed,
            attempts=attempt + 1,
            verified=False,
        )
        return "retry" if attempt == 0 else "infrastructure_exhausted", False

    candidate: Mapping[str, Any] | None = None
    refs: list[dict[str, Any]] = []
    try:
        if not isinstance(emission, PopulationCellEmission):
            raise PopulationPhaseError(
                "evaluator did not return PopulationCellEmission"
            )
        candidate = emission.outcome
        _validate_outcome(cell, candidate)
        validate(cell, candidate, emission.blobs)
        with measure_stage(observer, "write_cell_archive", cell_id=cell.cell_id):
            refs = _write_cell_blobs(
                root,
                cell,
                cell_index=cell_index,
                attempt=attempt,
                blobs=emission.blobs,
                limits=limits,
            )
    except _PopulationPhaseResourceLimit as exc:
        elapsed = time.process_time() - cpu_start
        _attempt_result(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            disposition="resource_limit",
            outcome=candidate,
            blob_refs=[],
            cpu_seconds=elapsed,
            detail=exc.reason,
        )
        _update_attempt_ledger(
            root,
            ledger,
            cpu_seconds=elapsed,
            attempts=attempt + 1,
            verified=False,
        )
        return f"resource:{exc.reason}", False
    except PhaseBBudgetError:
        # The diagnostic supervisor settles this censored attempt.
        raise
    except Exception as exc:
        if emission is not None:
            try:
                refs = _write_cell_blobs(
                    root,
                    cell,
                    cell_index=cell_index,
                    attempt=attempt,
                    blobs=emission.blobs,
                    limits=limits,
                )
            except PhaseBBudgetError:
                raise
            except Exception:
                refs = []
        elapsed = time.process_time() - cpu_start
        safe_candidate: Mapping[str, Any] | None = None
        if candidate is not None:
            try:
                strict_json(candidate, indent=None)
                safe_candidate = candidate
            except (TypeError, ValueError):
                safe_candidate = None
        _attempt_result(
            root,
            cell,
            cell_index=cell_index,
            attempt=attempt,
            disposition="verification_failure",
            outcome=safe_candidate,
            blob_refs=refs,
            cpu_seconds=elapsed,
            detail=f"{type(exc).__name__}: {str(exc)[:4000]}",
        )
        _update_attempt_ledger(
            root,
            ledger,
            cpu_seconds=elapsed,
            attempts=attempt + 1,
            verified=False,
        )
        return "retry" if attempt == 0 else "infrastructure_exhausted", False

    elapsed = time.process_time() - cpu_start
    _attempt_result(
        root,
        cell,
        cell_index=cell_index,
        attempt=attempt,
        disposition="verified_outcome",
        outcome=candidate,
        blob_refs=refs,
        cpu_seconds=elapsed,
        detail=None,
    )
    _update_attempt_ledger(
        root,
        ledger,
        cpu_seconds=elapsed,
        attempts=attempt + 1,
        verified=True,
    )
    return "verified_outcome", False


def run_population_phase(
    phase_root: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: Iterable[PopulationCell],
    evaluate: Callable[[PopulationCell], PopulationCellEmission],
    validate: Callable[[PopulationCell, Mapping[str, Any], Mapping[str, bytes]], None],
    limits: PopulationPhaseLimits,
    resume: bool = False,
    on_progress: Callable[[PopulationPhaseProgress], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
    observer: StageObserver | None = None,
) -> dict[str, Any]:
    """Execute or resume exact ordered cells and finalize immutable pair shards."""
    root = Path(phase_root)
    identity_payload: dict[str, Any]
    ledger: dict[str, Any]
    if resume:
        if _phase_bootstrap_incomplete(root):
            identity_payload, ledger = _initialize_phase(
                root,
                identity=identity,
                cells=cells,
                limits=limits,
                recover=True,
            )
        else:
            identity_payload, ledger = _load_phase(
                root,
                identity=identity,
                cells=cells,
                limits=limits,
            )
            _, transactions = _inspect_phase_bootstrap_transactions(
                root,
                identity_payload=identity_payload,
                ledger_payload=ledger,
                matrix_sha256=str(identity_payload["matrix_sha256"]),
                max_matrix_bytes=limits.max_phase_bytes,
            )
            _remove_phase_bootstrap_transactions(root, transactions)
    else:
        with measure_stage(observer, "initialize_phase_archive"):
            identity_payload, ledger = _initialize_phase(
                root,
                identity=identity,
                cells=cells,
                limits=limits,
            )
    _validate_checkpoints(root, ledger)
    descriptors = _pairs(identity_payload)
    completed_records = _completed_pair_records(ledger)
    if [record.get("pair_id") for record in completed_records] != [
        descriptor.pair_id for descriptor in descriptors[: len(completed_records)]
    ]:
        raise PopulationPhaseError("completed pairs are not an ordered prefix")

    matrix = root / _MATRIX_NAME
    last_progress = time.monotonic()

    def progress_tick() -> None:
        nonlocal last_progress
        now = time.monotonic()
        if now - last_progress >= limits.progress_interval_seconds:
            _call_progress(on_progress, root, identity=identity, ledger=ledger)
            last_progress = now

    def rss_stop() -> dict[str, Any] | None:
        observed = max(int(ledger["peak_rss_bytes"]), _peak_rss_bytes())
        if observed <= limits.max_rss_bytes:
            ledger["peak_rss_bytes"] = observed
            return None
        return _stop_result(
            root,
            identity=identity,
            ledger=ledger,
            limits=limits,
            reason="rss_limit",
        )

    pair_blocks = _iter_pair_cell_blocks(matrix, descriptors)
    for pair_index, (descriptor, pair_cells) in enumerate(pair_blocks):
        stopped = rss_stop()
        if stopped is not None:
            return stopped
        target = root / "pairs" / f"{descriptor.pair_id}.zip"
        if pair_index < len(completed_records):
            record = completed_records[pair_index]
            if (
                record.get("path") != f"pairs/{descriptor.pair_id}.zip"
                or sha256_file(target, max_bytes=limits.max_pair_bytes)
                != record.get("sha256")
                or target.stat().st_size != record.get("byte_count")
            ):
                raise PopulationPhaseError("completed pair shard digest changed")
            stats = _validate_pair_shard(
                target,
                descriptor,
                identity_digest=identity.digest,
                cells=pair_cells,
                limits=limits,
                validate=validate,
                progress_tick=progress_tick,
            )
            _cleanup_published_pair_transaction(target)
            if (
                stats["n_cells"] != record.get("n_cells")
                or stats["n_attempts"] != record.get("n_attempts")
                or stats["scientific_digest"] != record.get("scientific_digest")
            ):
                raise PopulationPhaseError("completed pair shard counts changed")
            stopped = rss_stop()
            if stopped is not None:
                return stopped
            _cleanup_runtime_pair(root, descriptor.pair_id)
            continue

        pair_end = descriptor.first_cell_index + descriptor.n_cells
        cursor = int(ledger["next_cell_index"])
        if not descriptor.first_cell_index <= cursor <= pair_end:
            raise PopulationPhaseError("phase cursor escaped the active pair")
        if target.exists() or target.is_symlink():
            if cursor != pair_end:
                raise PopulationPhaseError("unverified pair shard appeared early")
            stats = _validate_pair_shard(
                target,
                descriptor,
                identity_digest=identity.digest,
                cells=pair_cells,
                limits=limits,
                validate=validate,
                progress_tick=progress_tick,
            )
            _cleanup_published_pair_transaction(target)
            stopped = rss_stop()
            if stopped is not None:
                return stopped
            completion = _pair_completion_record(
                root,
                descriptor,
                path=target,
                stats=stats,
                limits=limits,
            )
            completed_records.append(completion)
            ledger["completed_pairs"] = completed_records
            _replace_ledger(root / _LEDGER_NAME, ledger)
            _cleanup_runtime_pair(root, descriptor.pair_id)
            _call_progress(on_progress, root, identity=identity, ledger=ledger)
            continue

        # Consolidate all fully verified tasks before the current cursor. This is
        # idempotent and bounds transient entry count during long pair execution.
        tasks: dict[str, list[tuple[int, PopulationCell]]] = {}
        for offset, cell in enumerate(pair_cells):
            tasks.setdefault(cell.task_id, []).append(
                (descriptor.first_cell_index + offset, cell)
            )
        for rows in tasks.values():
            if rows[-1][0] < cursor:
                try:
                    _consolidate_task(root, rows[0][1], limits=limits)
                except _PopulationPhaseResourceLimit as exc:
                    return _stop_result(
                        root,
                        identity=identity,
                        ledger=ledger,
                        limits=limits,
                        reason=exc.reason,
                    )

        offset = cursor - descriptor.first_cell_index
        while offset < len(pair_cells):
            cell = pair_cells[offset]
            cell_index = descriptor.first_cell_index + offset
            blocker = _resource_blocker(
                root,
                ledger=ledger,
                limits=limits,
                pair_id=descriptor.pair_id,
            )
            if blocker is not None:
                return _stop_result(
                    root,
                    identity=identity,
                    ledger=ledger,
                    limits=limits,
                    reason=blocker,
                )
            while True:
                with measure_stage(
                    observer,
                    "native_cell",
                    cell_id=cell.cell_id,
                    attempt=int(ledger["current_attempts"]),
                ):
                    disposition, interrupted = _run_cell(
                        root,
                        cell=cell,
                        cell_index=cell_index,
                        ledger=ledger,
                        limits=limits,
                        evaluate=evaluate,
                        validate=validate,
                        observer=observer,
                    )
                if disposition == "verified_outcome":
                    with measure_stage(observer, "retained_cell", cell_id=cell.cell_id):
                        pass
                stopped = rss_stop()
                if stopped is not None:
                    return stopped
                if interrupted:
                    return _stop_result(
                        root,
                        identity=identity,
                        ledger=ledger,
                        limits=limits,
                        reason="controlled_shutdown",
                    )
                if disposition == "retry":
                    continue
                if disposition == "infrastructure_exhausted":
                    return _stop_result(
                        root,
                        identity=identity,
                        ledger=ledger,
                        limits=limits,
                        reason="infrastructure_retry_exhausted",
                    )
                if disposition.startswith("resource:"):
                    reason = disposition.removeprefix("resource:")
                    if reason not in _RESOURCE_REASONS:
                        raise PopulationPhaseError("unknown cell resource disposition")
                    return _stop_result(
                        root,
                        identity=identity,
                        ledger=ledger,
                        limits=limits,
                        reason=reason,
                    )
                if disposition != "verified_outcome":
                    raise PopulationPhaseError("unknown cell execution disposition")
                break
            offset += 1
            next_task = pair_cells[offset].task_id if offset < len(pair_cells) else None
            if next_task != cell.task_id:
                try:
                    with measure_stage(observer, "consolidate_task_archive"):
                        _consolidate_task(root, cell, limits=limits)
                except _PopulationPhaseResourceLimit as exc:
                    return _stop_result(
                        root,
                        identity=identity,
                        ledger=ledger,
                        limits=limits,
                        reason=exc.reason,
                    )
            now = time.monotonic()
            if now - last_progress >= limits.progress_interval_seconds:
                _call_progress(on_progress, root, identity=identity, ledger=ledger)
                last_progress = now
            if stop_requested is not None and stop_requested():
                return _stop_result(
                    root,
                    identity=identity,
                    ledger=ledger,
                    limits=limits,
                    reason="controlled_shutdown",
                )

        if int(ledger["next_cell_index"]) != pair_end:
            raise PopulationPhaseError("pair cursor did not reach its declared end")
        try:
            with measure_stage(observer, "publish_pair_archive"):
                target = _finalize_pair(
                    root,
                    descriptor,
                    identity_digest=identity.digest,
                    cells=pair_cells,
                    limits=limits,
                )
        except _PopulationPhaseResourceLimit as exc:
            return _stop_result(
                root,
                identity=identity,
                ledger=ledger,
                limits=limits,
                reason=exc.reason,
            )
        with measure_stage(observer, "read_back_published_pair"):
            stats = _validate_pair_shard(
                target,
                descriptor,
                identity_digest=identity.digest,
                cells=pair_cells,
                limits=limits,
                validate=validate,
                progress_tick=progress_tick,
            )
            _cleanup_published_pair_transaction(target)
        stopped = rss_stop()
        if stopped is not None:
            return stopped
        completion = _pair_completion_record(
            root,
            descriptor,
            path=target,
            stats=stats,
            limits=limits,
        )
        completed_records.append(completion)
        ledger["completed_pairs"] = completed_records
        _replace_ledger(root / _LEDGER_NAME, ledger)
        _cleanup_runtime_pair(root, descriptor.pair_id)
        _call_progress(on_progress, root, identity=identity, ledger=ledger)
        last_progress = time.monotonic()

    if int(ledger["next_cell_index"]) != int(ledger["n_cells"]) or len(
        completed_records
    ) != len(descriptors):
        raise PopulationPhaseError("phase ended without the complete matrix")
    scientific_pairs = [
        {
            "pair_id": record["pair_id"],
            "scientific_digest": record["scientific_digest"],
        }
        for record in completed_records
    ]
    resources_by_column = _phase_resource_summary(completed_records)
    artifact_bytes_before_manifest, _ = _tree_usage(root)
    manifest = {
        "schema_version": PHASE_MANIFEST_SCHEMA,
        "package_status": "complete",
        "identity": identity.to_dict(),
        "identity_digest": identity.digest,
        "limits": limits.to_dict(),
        "limits_digest": limits.digest,
        "matrix_sha256": identity_payload["matrix_sha256"],
        "cell_bank_digest": identity_payload["cell_bank_digest"],
        "n_cells": ledger["n_cells"],
        "n_attempts": ledger["n_attempts"],
        "n_verified": ledger["n_verified"],
        "n_pairs": len(completed_records),
        "completed_pairs": completed_records,
        "remaining_checkpoints": ledger["remaining_checkpoints"],
        "resume_ledger_status": "superseded_by_atomic_phase_manifest",
        "pair_inventory_digest": _sha256_json(completed_records),
        "scientific_digest": _sha256_json(scientific_pairs),
        "resources_by_column": resources_by_column,
        "resource_totals": {
            "attempt_cpu_seconds": sum(
                float(row["attempt_cpu_seconds"])
                for row in resources_by_column.values()
            ),
            "scientific_validation_cpu_seconds": sum(
                float(row["scientific_validation_cpu_seconds"])
                for row in resources_by_column.values()
            ),
            "blob_byte_count": sum(
                int(row["blob_byte_count"]) for row in resources_by_column.values()
            ),
            "artifact_bytes_before_manifest": artifact_bytes_before_manifest,
            "full_phase_ledger_cpu_seconds": float(ledger["cpu_seconds"]),
            "peak_rss_bytes": int(ledger["peak_rss_bytes"]),
            "max_pair_archive_bytes": max(
                int(record["byte_count"]) for record in completed_records
            ),
            "max_cpu_seconds": limits.max_cpu_seconds,
            "remaining_cpu_seconds": max(
                0.0,
                limits.max_cpu_seconds
                - float(ledger["cpu_seconds"])
                - sum(
                    float(row["scientific_validation_cpu_seconds"])
                    for row in resources_by_column.values()
                ),
            ),
        },
    }
    stopped = rss_stop()
    if stopped is not None:
        return stopped
    manifest["resource_totals"]["peak_rss_bytes"] = int(ledger["peak_rss_bytes"])
    with measure_stage(observer, "publish_phase_manifest"):
        _publish_json(root / _MANIFEST_NAME, manifest)
    return {
        "schema_version": "v4.7.population_phase_run.v1",
        "status": "complete",
        "phase_root": str(root),
        "manifest_sha256": sha256_file(root / _MANIFEST_NAME),
        "progress": _progress(root, identity=identity, ledger=ledger).to_dict(),
    }


__all__ = [
    "CELL_OUTCOME_SCHEMA",
    "PHASE_EVENT_SCHEMA",
    "PHASE_IDENTITY_SCHEMA",
    "PHASE_LEDGER_SCHEMA",
    "PHASE_MANIFEST_SCHEMA",
    "PHASE_MATRIX_SCHEMA",
    "PHASE_PAIR_SCHEMA",
    "PHASE_REMAINING_SCHEMA",
    "PopulationCellEmission",
    "PopulationPhaseError",
    "PopulationPhaseIdentity",
    "PopulationPhaseLimits",
    "PopulationPhaseProgress",
    "iter_population_phase_outcomes",
    "iter_remaining_population_cell_ids",
    "run_population_phase",
    "verify_population_phase_inventory",
]
