"""Lossless bounded float64 trajectory chunks for the V4.7 resource envelope."""

from __future__ import annotations

import hashlib
import lzma
import re
import zlib
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

_SCHEMA = "v4.7.population_trajectory_chunk.v1"
_LEGACY_ENCODING = "little_endian_uint64_delta2_column_major_zlib"
_BYTE_SHUFFLE_ENCODING = "little_endian_uint64_delta2_shuffled_columns_xz"
_BITPLANE_ENCODING = "little_endian_uint64_delta6_time_bitplanes_xz"
_MIN_BITPLANE_ROWS = 256
_MAX_ROWS = 8192
_MAX_COLUMNS = 128
_MAX_COMPRESSED_BYTES = 12_000_000
_XZ_MEMORY_LIMIT = 16 * 1024**2


class PopulationTrajectoryCodecError(ValueError):
    """A lossless trajectory chunk is oversized, corrupted, or mislabeled."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _names(columns: Sequence[str], count: int) -> list[str]:
    if (
        count != len(columns)
        or len(set(columns)) != count
        or any(re.fullmatch(r"[a-z0-9_.-]{1,48}", name) is None for name in columns)
    ):
        raise PopulationTrajectoryCodecError("trajectory column identities are invalid")
    return list(columns)


def _require_shape(rows: Any, columns: Any) -> None:
    if (
        type(rows) is not int
        or type(columns) is not int
        or not 0 <= rows <= _MAX_ROWS
        or not 1 <= columns <= _MAX_COLUMNS
    ):
        raise PopulationTrajectoryCodecError(
            "trajectory chunk shape exceeds the format bounds"
        )


def _pack_time_bitplanes(byte_rows: NDArray[np.uint8]) -> bytes:
    # Begin with (column, sample, byte lane). Separate the 64 bits in each
    # word, then pack each bit plane along the sample axis, MSB first.
    bits = np.unpackbits(byte_rows, axis=2)
    return np.packbits(bits.transpose(0, 2, 1), axis=2).tobytes()


def _unpack_time_bitplanes(raw: bytes, *, rows: int, cols: int) -> NDArray[np.uint8]:
    planes = np.frombuffer(raw, dtype=np.uint8).reshape(cols, 64, (rows + 7) // 8)
    trailing_bits = (-rows) % 8
    if trailing_bits and np.any(planes[:, :, -1] & ((1 << trailing_bits) - 1)):
        raise PopulationTrajectoryCodecError("trajectory bitplane padding is nonzero")
    bits = np.unpackbits(planes, count=rows, axis=2).transpose(0, 2, 1)
    return np.packbits(bits, axis=2)


def encode_population_trajectory(
    values: ArrayLike,
    *,
    trial_id: str,
    columns: Sequence[str],
    first_sample_index: int,
) -> tuple[dict[str, Any], bytes]:
    """Encode original ordered rows without rounding or trajectory decimation."""
    data = np.asarray(values, dtype="<f8")
    if data.ndim != 2:
        raise PopulationTrajectoryCodecError(
            "trajectory chunk must be a 2-D numeric array"
        )
    rows, cols = data.shape
    _require_shape(rows, cols)
    names = _names(columns, cols)
    if (
        not isinstance(trial_id, str)
        or not trial_id
        or type(first_sample_index) is not int
        or first_sample_index < 0
        or not np.isfinite(data).all()
    ):
        raise PopulationTrajectoryCodecError(
            "trajectory identity or finite numeric payload is invalid"
        )

    canonical = np.ascontiguousarray(data, dtype="<f8")
    # Long smooth streams benefit from additional modular differences. Short
    # streams keep the smaller byte layout and its lower processing overhead.
    bitplanes = rows >= _MIN_BITPLANE_ROWS
    encoding = _BITPLANE_ENCODING if bitplanes else _BYTE_SHUFFLE_ENCODING
    order = 6 if bitplanes else 2
    words = canonical.T.copy(order="C").view("<u8")
    for _ in range(order):
        # The first sample subtracts a leading zero. Unsigned arithmetic is
        # modular, so all binary64 bit patterns survive the inverse sums.
        np.subtract(words[:, 1:], words[:, :-1], out=words[:, 1:])
    byte_rows = words.view(np.uint8).reshape(cols, rows, 8)
    packed = (
        _pack_time_bitplanes(byte_rows)
        if bitplanes
        else byte_rows.transpose(0, 2, 1).tobytes()
    )
    payload = lzma.compress(
        packed,
        format=lzma.FORMAT_XZ,
        check=lzma.CHECK_CRC64,
        preset=0,
    )
    if len(payload) > _MAX_COMPRESSED_BYTES:
        raise PopulationTrajectoryCodecError(
            "compressed trajectory chunk exceeds ceiling"
        )
    return (
        {
            "schema_version": _SCHEMA,
            "encoding": encoding,
            "dtype": "<f8",
            "shape": [rows, cols],
            "trial_id": trial_id,
            "columns": names,
            "first_sample_index": first_sample_index,
            "sample_order": "consecutive_ascending",
            "float64_sha256": _sha256(canonical.tobytes(order="C")),
            "compressed_sha256": _sha256(payload),
            "compressed_bytes": len(payload),
        },
        payload,
    )


def decode_population_trajectory(
    metadata: Mapping[str, Any],
    compressed: bytes,
    *,
    expected_trial_id: str,
    expected_columns: Sequence[str],
    expected_first_sample_index: int,
) -> NDArray[np.float64]:
    """Verify schema, scope, byte bounds and exact contents before decoding."""
    if set(metadata) != {
        "schema_version",
        "encoding",
        "dtype",
        "shape",
        "trial_id",
        "columns",
        "first_sample_index",
        "sample_order",
        "float64_sha256",
        "compressed_sha256",
        "compressed_bytes",
    } or (
        metadata["schema_version"] != _SCHEMA
        or metadata["encoding"]
        not in (_BITPLANE_ENCODING, _BYTE_SHUFFLE_ENCODING, _LEGACY_ENCODING)
        or metadata["dtype"] != "<f8"
        or metadata["sample_order"] != "consecutive_ascending"
        or metadata["trial_id"] != expected_trial_id
        or metadata["first_sample_index"] != expected_first_sample_index
        or type(metadata["first_sample_index"]) is not int
        or metadata["first_sample_index"] < 0
    ):
        raise PopulationTrajectoryCodecError(
            "trajectory chunk layout or identity mismatch"
        )
    shape = metadata["shape"]
    if not isinstance(shape, list) or len(shape) != 2:
        raise PopulationTrajectoryCodecError(
            "trajectory chunk shape must declare both dimensions"
        )
    rows, cols = shape
    _require_shape(rows, cols)
    if metadata["columns"] != _names(expected_columns, cols):
        raise PopulationTrajectoryCodecError(
            "trajectory column identity differs from schema"
        )
    if (
        type(metadata["compressed_bytes"]) is not int
        or len(compressed) != metadata["compressed_bytes"]
        or len(compressed) > _MAX_COMPRESSED_BYTES
        or _sha256(compressed) != metadata["compressed_sha256"]
    ):
        raise PopulationTrajectoryCodecError(
            "compressed trajectory size or digest changed"
        )
    legacy = metadata["encoding"] == _LEGACY_ENCODING
    bitplanes = metadata["encoding"] == _BITPLANE_ENCODING
    byte_count = cols * (64 * ((rows + 7) // 8) if bitplanes else 8 * rows)
    try:
        if legacy:
            zlib_reader = zlib.decompressobj()
            raw = zlib_reader.decompress(compressed, byte_count + 1)
            complete = zlib_reader.eof and not (
                zlib_reader.unconsumed_tail or zlib_reader.unused_data
            )
        else:
            xz_reader = lzma.LZMADecompressor(
                format=lzma.FORMAT_XZ, memlimit=_XZ_MEMORY_LIMIT
            )
            raw = xz_reader.decompress(compressed, max_length=byte_count + 1)
            complete = xz_reader.eof and not xz_reader.unused_data
    except (zlib.error, lzma.LZMAError) as exc:
        raise PopulationTrajectoryCodecError("invalid compressed trajectory") from exc
    if len(raw) != byte_count or not complete:
        raise PopulationTrajectoryCodecError(
            "decompressed shape or stream boundary changed"
        )
    if legacy:
        deltas = np.frombuffer(raw, dtype="<u8").reshape(cols, rows)
    else:
        byte_rows = (
            _unpack_time_bitplanes(raw, rows=rows, cols=cols)
            if bitplanes
            else np.frombuffer(raw, dtype=np.uint8)
            .reshape(cols, 8, rows)
            .transpose(0, 2, 1)
        )
        deltas = np.ascontiguousarray(byte_rows).view("<u8").reshape(cols, rows)
    words = np.cumsum(deltas, axis=1, dtype=np.uint64)
    for _ in range(5 if bitplanes else 1):
        np.cumsum(words, axis=1, dtype=np.uint64, out=words)
    canonical = np.ascontiguousarray(words.T, dtype="<u8").view("<f8")
    if _sha256(canonical.tobytes(order="C")) != metadata["float64_sha256"]:
        raise PopulationTrajectoryCodecError("exact float64 trajectory digest changed")
    if not np.isfinite(canonical).all():
        raise PopulationTrajectoryCodecError(
            "decoded trajectory has nonfinite numeric states"
        )
    return np.asarray(canonical, dtype=np.float64)
