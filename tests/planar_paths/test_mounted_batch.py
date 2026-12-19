"""Certify the batch travel adapter against the mounted scalar branch APIs."""

from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.mounted_batch import (
    BatchStatus,
    forward_mounted_u,
    lift_mounted_q,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.mechanisms.gearbox import EquivalentGearbox
from inequality_mechanisms.mechanisms.operating_branch import affine_operating_branch

ROOT = Path(__file__).resolve().parents[2]


def test_batch_mounted_arms_against_scalar_certificates() -> None:
    rng = np.random.default_rng(491601)
    registry = load_frozen_v3_6d_registry(repo_root=ROOT)
    for case in realize_mounted_cases(registry):
        for arm in arms_for_realized(case, L1=1.0, L2=1.0).values():
            branch = arm.branch
            lo = np.asarray(branch.certificate.input_lower)
            hi = np.asarray(branch.certificate.input_upper)
            corners = np.array([lo, hi, [lo[0], hi[1]], [hi[0], lo[1]]])
            u = np.concatenate((corners, rng.uniform(lo, hi, size=(12, 2))))
            expected_q = np.stack([branch.forward(row) for row in u])
            expected_g = np.stack([np.diag(branch.jacobian(row)) for row in u])
            forward = forward_mounted_u(branch, u)
            assert np.all(forward.valid)
            np.testing.assert_array_equal(forward.u, u)
            np.testing.assert_allclose(
                forward.q_forward, expected_q, rtol=0, atol=1e-13
            )
            np.testing.assert_allclose(
                forward.diagonal_g, expected_g, rtol=0, atol=1e-12
            )
            inverted = lift_mounted_q(branch, expected_q)
            assert np.all(inverted.valid)
            np.testing.assert_allclose(inverted.u, u, rtol=0, atol=1e-9)
            np.testing.assert_allclose(
                inverted.q_forward, expected_q, rtol=0, atol=1e-9
            )
            np.testing.assert_allclose(
                inverted.diagonal_g, expected_g, rtol=1e-8, atol=1e-9
            )


def test_signed_affine_offsets_and_chord() -> None:
    branch = affine_operating_branch(
        EquivalentGearbox(
            [-2.0, 0.75],
            u_ref=[0.4, 0.1],
            q_ref=[0.3, -0.2],
            matching_rule="span",
            periodic=(False, False),
        ),
        input_lower=[-0.2, -1.0],
        input_upper=[0.9, 1.1],
    )
    endpoints = np.array([[-0.2, 1.1], [0.9, -1.0]])
    chord_u = np.linspace(endpoints[0], endpoints[-1], 33)
    forward = forward_mounted_u(branch, chord_u)
    assert np.all(forward.valid)
    np.testing.assert_allclose(
        forward.q_forward, np.stack([branch.forward(u) for u in chord_u])
    )
    np.testing.assert_array_equal(
        forward.diagonal_g, np.tile([-2.0, 0.75], (len(chord_u), 1))
    )
    q_only = lift_mounted_q(branch, forward.q_forward)
    assert np.all(q_only.valid)
    np.testing.assert_allclose(q_only.u, chord_u, rtol=0, atol=1e-15)


def test_failure_rows_and_boundaries_are_distinct() -> None:
    registry = load_frozen_v3_6d_registry(repo_root=ROOT)
    branch = realize_mounted_cases(registry)[0].fourbar
    cert = branch.certificate
    lo = np.asarray(cert.output_lower)
    upper = np.asarray(cert.output_upper)
    midpoint = (lo + upper) / 2
    q = np.array(
        [
            lo,
            upper,
            [lo[0] - 5e-9, midpoint[1]],
            midpoint + [2 * np.pi, 0.0],
            [np.nan, 0.0],
            [0.0, 0.0],
        ]
    )
    lifted = lift_mounted_q(branch, q)
    assert lifted.status.tolist() == [
        BatchStatus.VALID,
        BatchStatus.VALID,
        BatchStatus.OUTSIDE_CERTIFIED_OUTPUT,
        BatchStatus.OUTSIDE_CERTIFIED_OUTPUT,
        BatchStatus.NONFINITE_COORDINATE,
        BatchStatus.VALID,
    ]
    assert np.all(np.isnan(lifted.u[~lifted.valid]))
    lower_u = np.asarray(cert.input_lower)
    u = np.array([lower_u, lower_u - 5e-9, [np.inf, 0.0]])
    forward = forward_mounted_u(branch, u)
    assert forward.status.tolist() == [
        BatchStatus.VALID,
        BatchStatus.OUTSIDE_CERTIFIED_INPUT,
        BatchStatus.NONFINITE_COORDINATE,
    ]
    assert np.all(np.isnan(forward.diagonal_g[~forward.valid]))
    assert lift_mounted_q(branch, np.empty((0, 2))).status.shape == (0,)
    with pytest.raises(ValueError, match="shape"):
        lift_mounted_q(branch, [0.0, 0.0])
