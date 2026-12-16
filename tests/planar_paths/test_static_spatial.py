"""Compare the P01 batched spatial adapter with the inherited scalar contracts."""

from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.static_spatial import (
    _cartesian_sheets,
    _elbow_envelope,
    _force_samples,
    _observations,
)
from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.static_wrench import (
    directional_capacity,
    isotropic_radius,
)
from inequality_mechanisms.transmission_geometry import rank_report

ROOT = Path(__file__).resolve().parents[2]


def test_x_sheets_match_scalar_ik_and_tip() -> None:
    fk = Planar2R()
    x = np.array([[1.9, 0.1], [-1.9, 0.1], [2.0, 0.0], [2.1, 0.0], [0.0, 0.0]])
    q, sheets = _cartesian_sheets(fk, x)
    assert sheets[:3].tolist() == [[1, -1], [1, -1], [0, -1]]
    for index, point in enumerate(x[:3]):
        expected = fk.inverse(point)
        for sheet, reference in enumerate(expected):
            np.testing.assert_allclose(fk.forward(q[index, sheet]), point, atol=2e-15)
            np.testing.assert_allclose(
                np.exp(1j * q[index, sheet]), np.exp(1j * reference)
            )
    assert np.isnan(q[2, 1]).all()
    assert np.isnan(q[3:]).all()


def test_batched_regular_and_singular_against_frozen_branch() -> None:
    rng = np.random.default_rng(491601)
    registry = load_frozen_v3_6d_registry(repo_root=ROOT)
    fk = Planar2R()
    directions = np.array([[0.0, 1.0], [1.0, 0.0]])
    effort = np.ones(2)
    for case in realize_mounted_cases(registry):
        arms = arms_for_realized(case, L1=1, L2=1)
        certificate = case.fourbar.certificate
        lo = np.asarray(certificate.output_lower)
        hi = np.asarray(certificate.output_upper)
        q = np.concatenate(([lo, hi, [0.0, 0.0]], rng.uniform(lo, hi, size=(20, 2))))
        maps, status, capacities, det = _force_samples(fk, arms, q, directions, effort)
        for i, row in enumerate(q):
            jf = fk.jacobian(row)
            assert det[i] == pytest.approx(abs(np.linalg.det(jf)), abs=1e-15)
            for j, arm in enumerate(arms.values()):
                reference = jf @ arm.branch.jacobian(arm.branch.inverse(row))
                np.testing.assert_allclose(maps[i, j], reference, rtol=3e-8, atol=3e-10)
                assert status[i, j] == (0 if rank_report(reference).rank == 2 else 2)
                for d, direction in enumerate(directions):
                    assert capacities[i, j, d] == pytest.approx(
                        directional_capacity(reference.T, effort, direction), rel=3e-8
                    )
                assert capacities[i, j, 2] == pytest.approx(
                    isotropic_radius(reference.T, effort), rel=3e-8
                )
        assert np.isposinf(capacities[2, :, 1]).all()


def test_best_elbow_retains_selection_and_missingness() -> None:
    sample_index = np.array([3, 3, 6, 6, 10])
    sheet = np.array([1, -1, 1, -1, 0], dtype=np.int8)
    status = np.array([[0, 0], [0, 0], [2, 0], [3, 0], [0, 3]], dtype=np.uint8)
    capacity = np.array(
        [[[1], [5]], [[2], [4]], [[np.inf], [3]], [[np.nan], [3]], [[2], [np.nan]]]
    )
    found, best, cap = _elbow_envelope(
        sample_index, sheet, status, capacity, regular_only=True
    )
    assert found.tolist() == [3, 6, 10]
    assert best[:, :, 0].tolist() == [[1, 0], [-1, 2], [4, -1]]
    assert np.isnan(cap[1, 0, 0])
    _, best_ideal, ideal = _elbow_envelope(
        sample_index, sheet, status, capacity, regular_only=False
    )
    assert best_ideal[:, :, 0].tolist() == [[1, 0], [2, 2], [4, -1]]
    assert np.isposinf(ideal[1, 0, 0])


def test_counts_for_posture_weighted_and_unique_x() -> None:
    registry = load_frozen_v3_6d_registry(repo_root=ROOT)
    case = realize_mounted_cases(registry)[0]
    arms = arms_for_realized(case, L1=1, L2=1)
    q = np.array([[-0.1, 0.2], [0.1, -0.2]])
    report, arrays = _observations(
        fk=Planar2R(),
        arms=arms,
        q=q,
        sample_index=np.array([1, 1]),
        sheet=np.array([1, -1], dtype=np.int8),
        directions=np.array([[0.0, 1.0]]),
        effort_box=np.ones(2),
        metric_ids=("world_plus_y", "isotropic_radius"),
        weight=0.25,
        n=2,
        spatial_domain=CommonQDomain((-0.5, -0.5), (0.5, 0.5)),
        cartesian=True,
    )
    stats = "paired_fourbar_over_gearbox"
    assert (
        report["uniform_x_multiplicity"]["world_plus_y"][stats]["finite_positive"] == 2
    )
    assert report["unique_x"]["world_plus_y"][stats]["finite_positive"] == 1
    assert report["unique_cartesian_area_estimate"] == 0.25
    assert report["multiplicity_counted_cartesian_area_estimate"] == 0.5
    assert report["postures_per_cell"] == [3, 0, 1]
    # Reconstruct the +Y elbow winner solely from the serialized maps.
    y_caps = 1.0 / np.max(np.abs(arrays["j_xu"][:, :, 1, :]), axis=-1)
    np.testing.assert_array_equal(
        arrays["best_row"][0, :, 0], np.argmax(y_caps, axis=0)
    )
