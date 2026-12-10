"""Lossless retention of V4.7 planning, tracking, and flow sample records."""

from __future__ import annotations

import hashlib
import zlib
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.experiments.v4.population_trajectory_codec import (
    decode_population_trajectory,
    encode_population_trajectory,
)

_CHUNK_ROWS = 2_048
_SCHEMA_LIMIT = 16 * 1024**2
_STREAMS = {
    "planning": ("planning_path",),
    "tracking": ("tracking_steps",),
    "force": (),
    "flow": ("flow_states", "flow_steps"),
}
_COORDINATES = ("u", "q", "x")


class PopulationCellRecordError(ValueError):
    """A retained cell trajectory cannot be reconstructed exactly."""


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _schema(
    series: Sequence[Any],
    columns: list[Sequence[float]],
    column_indices: dict[bytes, int],
) -> list[Any]:
    first = series[0]
    if type(first) is float and all(type(value) is float for value in series):
        bit_pattern = np.asarray(series, dtype="<f8").tobytes()
        if bit_pattern in column_indices:
            return ["float64_ref", column_indices[bit_pattern]]
        index = len(columns)
        column_indices[bit_pattern] = index
        columns.append(series)
        return ["float64", index]
    if isinstance(first, dict) and all(
        isinstance(value, dict) and value.keys() == first.keys() for value in series
    ):
        return [
            "object",
            {
                key: _schema([value[key] for value in series], columns, column_indices)
                for key in sorted(first)
            },
        ]
    if (
        isinstance(first, list)
        and len(first) <= 16
        and all(
            isinstance(value, list) and len(value) == len(first) for value in series
        )
    ):
        return [
            "array",
            [
                _schema(values, columns, column_indices)
                for values in zip(*series, strict=True)
            ],
        ]
    if type(first) in (str, int, bool, type(None)) and all(
        type(value) is type(first) and value == first for value in series
    ):
        return ["constant", first]
    return ["values", list(series)]


def _samples(
    schema: Any, columns: list[list[float]], *, count: int, used: set[int]
) -> list[Any]:
    if not isinstance(schema, list) or len(schema) != 2:
        raise PopulationCellRecordError("invalid sample schema")
    kind, content = schema
    if kind == "float64":
        if (
            type(content) is not int
            or not 0 <= content < len(columns)
            or content in used
        ):
            raise PopulationCellRecordError("invalid or repeated sample column")
        used.add(content)
        return columns[content]
    if kind == "float64_ref":
        if type(content) is not int or content not in used:
            raise PopulationCellRecordError("sample column reference has no definition")
        return columns[content]
    if kind == "object" and isinstance(content, dict):
        fields = [
            _samples(child, columns, count=count, used=used)
            for child in content.values()
        ]
        return (
            [
                dict(zip(content, line, strict=True))
                for line in zip(*fields, strict=True)
            ]
            if fields
            else [{} for _ in range(count)]
        )
    if kind == "array" and isinstance(content, list):
        items = [_samples(child, columns, count=count, used=used) for child in content]
        return (
            [list(line) for line in zip(*items, strict=True)]
            if items
            else [[] for _ in range(count)]
        )
    if kind == "constant" and type(content) in (str, int, bool, type(None)):
        return [content] * count
    if kind == "values" and isinstance(content, list) and len(content) == count:
        return content
    raise PopulationCellRecordError("invalid sample field representation")


def _column_names(count: int) -> list[str]:
    return [f"scalar_{index:03d}" for index in range(count)]


def _pack_stream(
    rows: Sequence[Any], *, name: str, cell_id: str, blobs: dict[str, bytes]
) -> dict[str, Any]:
    chunks = []
    for offset in range(0, len(rows), _CHUNK_ROWS):
        inputs = rows[offset : offset + _CHUNK_ROWS]
        columns: list[Sequence[float]] = []
        schema = _schema(inputs, columns, {})
        schema_raw = strict_json({"root": schema}, indent=None).encode()
        if len(schema_raw) > _SCHEMA_LIMIT:
            raise PopulationCellRecordError("sample schema exceeded the byte bound")
        schema_blob = zlib.compress(schema_raw)
        stem = f"{name}-{offset:05d}"
        schema_path = f"{stem}.schema"
        blobs[schema_path] = schema_blob
        numeric = None
        if columns:
            numeric_path = f"{stem}.float64"
            metadata, blobs[numeric_path] = encode_population_trajectory(
                np.asarray(columns, dtype=np.float64).T,
                trial_id=cell_id,
                columns=_column_names(len(columns)),
                first_sample_index=offset,
            )
            numeric = {"blob": numeric_path, "inventory": metadata}
        chunks.append(
            {
                "start": offset,
                "count": len(inputs),
                "original_samples_sha256": _digest(
                    strict_json(inputs, indent=None).encode()
                ),
                "schema": {
                    "blob": schema_path,
                    "bytes": len(schema_blob),
                    "sha256": _digest(schema_blob),
                },
                "float64": numeric,
            }
        )
    return {"n_samples": len(rows), "chunks": chunks}


def _unpack_stream(
    stream: Mapping[str, Any],
    *,
    name: str,
    cell_id: str,
    blobs: Mapping[str, bytes],
    used_blobs: set[str],
) -> list[Any]:
    rows: list[Any] = []
    for chunk in stream["chunks"]:
        start, count = chunk["start"], chunk["count"]
        if (
            set(chunk)
            != {"start", "count", "schema", "float64", "original_samples_sha256"}
            or type(start) is not int
            or start != len(rows)
            or start % _CHUNK_ROWS
            or type(count) is not int
            or not 1 <= count <= _CHUNK_ROWS
        ):
            raise PopulationCellRecordError("sample chunks are invalid or unordered")
        stem = f"{name}-{start:05d}"
        schema_blob = f"{stem}.schema"
        compressed = blobs[schema_blob]
        if (
            chunk["schema"]
            != {
                "blob": schema_blob,
                "bytes": len(compressed),
                "sha256": _digest(compressed),
            }
            or schema_blob in used_blobs
        ):
            raise PopulationCellRecordError("sample schema bytes or identity changed")
        inflater = zlib.decompressobj()
        raw = inflater.decompress(compressed, _SCHEMA_LIMIT + 1)
        if len(raw) > _SCHEMA_LIMIT or not inflater.eof or inflater.unused_data:
            raise PopulationCellRecordError("invalid compressed schema framing")
        metadata = read_json_text(raw.decode())
        if not isinstance(metadata, dict) or set(metadata) != {"root"}:
            raise PopulationCellRecordError("invalid compressed sample schema")
        used_blobs.add(schema_blob)
        numeric = chunk["float64"]
        columns: list[list[float]] = []
        if numeric is not None:
            path = f"{stem}.float64"
            if set(numeric) != {"blob", "inventory"} or numeric["blob"] != path:
                raise PopulationCellRecordError("sample blob identity changed")
            inventory = numeric["inventory"]
            data = decode_population_trajectory(
                inventory,
                blobs[path],
                expected_trial_id=cell_id,
                expected_columns=_column_names(len(inventory["columns"])),
                expected_first_sample_index=start,
            )
            if len(data) != count or path in used_blobs:
                raise PopulationCellRecordError("unexpected number of numeric samples")
            used_blobs.add(path)
            columns = data.T.tolist()
        used: set[int] = set()
        decoded = _samples(metadata["root"], columns, count=count, used=used)
        if (
            len(used) != len(columns)
            or _digest(strict_json(decoded, indent=None).encode())
            != chunk["original_samples_sha256"]
        ):
            raise PopulationCellRecordError("reconstructed sample records differ")
        rows.extend(decoded)
    if (
        set(stream) != {"n_samples", "chunks"}
        or type(stream["n_samples"]) is not int
        or len(rows) != stream["n_samples"]
    ):
        raise PopulationCellRecordError("incomplete sample inventory")
    return rows


def pack_population_result(
    result: Mapping[str, Any], *, column: str, cell_id: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, bytes]]:
    """Detach original ordered records into separate verified binary chunks."""
    summary = dict(result)
    rows: dict[str, Sequence[Any]] = {}
    if column == "planning":
        trajectory = result["trajectory"]
        if trajectory is not None:
            summary["trajectory"] = {
                key: value
                for key, value in trajectory.items()
                if key not in _COORDINATES
            }
        rows["planning_path"] = (
            []
            if trajectory is None
            else [
                dict(zip(_COORDINATES, state, strict=True))
                for state in zip(
                    *(trajectory[key] for key in _COORDINATES), strict=True
                )
            ]
        )
    elif column == "tracking":
        tracking = dict(result["tracking"])
        rows["tracking_steps"] = tracking.pop("steps")
        summary["tracking"] = tracking
    elif column == "flow":
        rows = {f"flow_{field}": summary.pop(field) for field in ("states", "steps")}
    elif column != "force":
        raise PopulationCellRecordError("unknown sample column")
    blobs: dict[str, bytes] = {}
    inventory = {
        name: _pack_stream(samples, name=name, cell_id=cell_id, blobs=blobs)
        for name, samples in rows.items()
    }
    return summary, inventory, blobs


def unpack_population_result(
    result: Mapping[str, Any],
    inventory: Mapping[str, Any],
    blobs: Mapping[str, bytes],
    *,
    column: str,
    cell_id: str,
) -> dict[str, Any]:
    """Rehydrate original records and reject absent, edited, or extra content."""
    if column not in _STREAMS or set(inventory) != set(_STREAMS[column]):
        raise PopulationCellRecordError("unexpected trajectory inventory")
    used: set[str] = set()
    streams = {
        name: _unpack_stream(
            stream, name=name, cell_id=cell_id, blobs=blobs, used_blobs=used
        )
        for name, stream in inventory.items()
    }
    if used != blobs.keys():
        raise PopulationCellRecordError("unexpected retained blobs")
    restored = dict(result)
    if column == "planning" and result["trajectory"] is not None:
        restored["trajectory"] = {
            **result["trajectory"],
            **{
                key: [state[key] for state in streams["planning_path"]]
                for key in _COORDINATES
            },
        }
    elif column == "planning" and streams["planning_path"]:
        raise PopulationCellRecordError("failed path has retained trajectory samples")
    elif column == "tracking":
        restored["tracking"] = {
            **result["tracking"],
            "steps": streams["tracking_steps"],
        }
    elif column == "flow":
        restored.update(states=streams["flow_states"], steps=streams["flow_steps"])
    return restored
