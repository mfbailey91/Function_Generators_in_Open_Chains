"""Bounded exact floating-point round trips for population trajectory chunks."""

from __future__ import annotations

import hashlib
import zlib

import numpy as np
import pytest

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
