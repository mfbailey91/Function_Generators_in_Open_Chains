"""Bounded exact floating-point round trips for population trajectory chunks."""

from __future__ import annotations

import hashlib
import lzma
import zlib

import numpy as np
import pytest

from inequality_mechanisms.experiments.v4.population_cell_records import (
    pack_population_result,
    unpack_population_result,
)
from inequality_mechanisms.experiments.v4.population_trajectory_codec import (
    PopulationTrajectoryCodecError,
    decode_population_trajectory,
    encode_population_trajectory,
)

_ARGS = {"trial_id": "trial-a", "columns": ("u0", "q0", "x0"), "first_sample_index": 42}
_READ = {
    "expected_trial_id": _ARGS["trial_id"],
    "expected_columns": _ARGS["columns"],
    "expected_first_sample_index": _ARGS["first_sample_index"],
}


def test_exact_float64_round_trip_preserves_sign_zero_and_subnormals():
    values = np.array(
        [
            [0.0, -0.0, 0.01],
            [np.nextafter(0.0, 1.0), -0.0025, 1.2e-290],
            [1.7, -2.9, 0.01],
        ]
    )
    metadata, chunk = encode_population_trajectory(values, **_ARGS)
    restored = decode_population_trajectory(metadata, chunk, **_READ)
    np.testing.assert_array_equal(restored.view(np.uint64), values.view(np.uint64))
    assert encode_population_trajectory(values, **_ARGS) == (metadata, chunk)


@pytest.mark.parametrize("rows", [1, 7, 8, 255, 256, 257, 263, 8192])
def test_exact_finite_word_patterns_at_layout_boundaries(rows):
    random = np.random.default_rng(seed=47)
    words = random.integers(0, 2**64, size=(rows, 3), dtype=np.uint64)
    values = words.view(np.float64)
    values[~np.isfinite(values)] = np.finfo(np.float64).max
    values[-1] = [-0.0, -np.nextafter(0.0, 1.0), -np.finfo(np.float64).max]
    metadata, blob = encode_population_trajectory(values, **_ARGS)
    expected = (
        "little_endian_uint64_delta6_time_bitplanes_xz"
        if rows >= 256
        else "little_endian_uint64_delta2_shuffled_columns_xz"
    )
    assert metadata["encoding"] == expected
    assert encode_population_trajectory(values, **_ARGS) == (metadata, blob)
    restored = decode_population_trajectory(metadata, blob, **_READ)
    np.testing.assert_array_equal(restored.view(np.uint64), words)


def test_rehashed_nonzero_padding_and_wrong_decompressed_size_fail():
    rows = 257
    metadata, blob = encode_population_trajectory(np.ones((rows, 3)), **_ARGS)
    raw = bytearray(lzma.decompress(blob))
    padding_byte = (rows + 7) // 8 - 1
    assert raw[padding_byte] & 1 == 0
    raw[padding_byte] |= 1
    for changed, error in (
        (raw, "bitplane padding"),
        (raw[:-1], "decompressed shape"),
        (raw + b"\x00", "decompressed shape"),
    ):
        compressed = lzma.compress(changed, preset=0)
        changed_metadata = {
            **metadata,
            "compressed_bytes": len(compressed),
            "compressed_sha256": hashlib.sha256(compressed).hexdigest(),
        }
        with pytest.raises(PopulationTrajectoryCodecError, match=error):
            decode_population_trajectory(changed_metadata, compressed, **_READ)


def test_legacy_delta_stream_still_decodes_exactly():
    values = np.asarray([[0.0, -0.0, 0.25], [1.0, -0.5, 0.125]], dtype="<f8")
    metadata, _ = encode_population_trajectory(values, **_ARGS)
    first_column = np.zeros((3, 1), dtype="<u8")
    words = np.ascontiguousarray(values.T).view("<u8")
    first = np.diff(words, axis=1, prepend=first_column)
    legacy = zlib.compress(np.diff(first, axis=1, prepend=first_column).tobytes())
    metadata.update(
        encoding="little_endian_uint64_delta2_column_major_zlib",
        compressed_bytes=len(legacy),
        compressed_sha256=hashlib.sha256(legacy).hexdigest(),
    )
    restored = decode_population_trajectory(metadata, legacy, **_READ)
    np.testing.assert_array_equal(restored.view(np.uint64), values.view(np.uint64))


def test_repeated_fields_share_lossless_columns_without_merging_signed_zero():
    positive = [[0.0, 0.25], [0.125, 0.375]]
    negative = [[-0.0, 0.25], [0.125, 0.375]]
    source = {"trajectory": {"u": positive, "q": negative, "x": positive}}
    summary, streams, blobs = pack_population_result(
        source, column="planning", cell_id="shared-fields"
    )
    chunk = streams["planning_path"]["chunks"][0]["float64"]["inventory"]
    assert chunk["shape"] == [2, 3]
    restored = unpack_population_result(
        summary, streams, blobs, column="planning", cell_id="shared-fields"
    )
    trajectory = restored["trajectory"]
    assert trajectory["u"][0][0].hex() == "0x0.0p+0"
    assert trajectory["q"][0][0].hex() == "-0x0.0p+0"
    assert trajectory["x"] == positive


def test_rehashed_trailing_compressed_data_and_digest_forgery_fail():
    metadata, chunk = encode_population_trajectory(np.ones((4, 3)), **_ARGS)
    appended = chunk + zlib.compress(b"unexpected")
    mutated = {
        **metadata,
        "compressed_bytes": len(appended),
        "compressed_sha256": hashlib.sha256(appended).hexdigest(),
    }
    with pytest.raises(PopulationTrajectoryCodecError, match="stream boundary"):
        decode_population_trajectory(mutated, appended, **_READ)
    with pytest.raises(
        PopulationTrajectoryCodecError, match="float64 trajectory digest"
    ):
        decode_population_trajectory(
            {**metadata, "float64_sha256": "a" * 64}, chunk, **_READ
        )
    with pytest.raises(PopulationTrajectoryCodecError, match="identity"):
        decode_population_trajectory(
            metadata, chunk, **{**_READ, "expected_first_sample_index": 43}
        )


def test_empty_shapes_and_unbounded_or_nonfinite_records():
    metadata, blob = encode_population_trajectory(np.empty((0, 3)), **_ARGS)
    assert decode_population_trajectory(metadata, blob, **_READ).shape == (0, 3)
    with pytest.raises(PopulationTrajectoryCodecError, match="shape"):
        encode_population_trajectory(np.zeros((8193, 3)), **_ARGS)
    with pytest.raises(PopulationTrajectoryCodecError, match="finite numeric payload"):
        encode_population_trajectory(np.array([[0.0, np.inf, 1.0]]), **_ARGS)
