"""F44-01 and V4.8 review controls for V4.4 ray and inverse verification."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.audits import v4_4_artifact as audit
from inequality_mechanisms.audits import v4_4_atlas_artifact as atlas_audit
from inequality_mechanisms.experiments.v4.intrinsic_velocity import (
    velocity_smoke_record,
)
from inequality_mechanisms.transmission_geometry.differential import rank_report
from inequality_mechanisms.transmission_geometry.snapshot import (
    METRIC_STATUS_AVAILABLE,
    METRIC_STATUS_RANK_DEFICIENT,
    KinematicGeometrySnapshot,
)

SMOKE_ROOT = audit.CANONICAL_REPO_ROOT / audit.OUTPUT_REL


def _analytic_row(jacobian: np.ndarray) -> dict[str, Any]:
    """Build the reviewed synthetic velocity fixture with an analytic Jacobian."""
    identity = np.eye(2)
    rank = rank_report(jacobian)
    inverse = np.linalg.inv(jacobian) if rank.full_rank else None

    def rows(matrix: np.ndarray) -> tuple[tuple[float, ...], ...]:
        return tuple(tuple(float(value) for value in row) for row in matrix)

    snapshot = KinematicGeometrySnapshot(
        u=(0.0, 0.0),
        q=(0.0, 0.0),
        x=(1.0, 1.0),
        j_u_to_q=rows(jacobian),
        j_q_to_x=rows(identity),
        j_u_to_x=rows(jacobian),
        rank_u_to_q=rank,
        rank_q_to_x=rank_report(identity),
        rank_u_to_x=rank,
        actuator_weight=rows(identity),
        actuator_metric_on_q=None if inverse is None else rows(inverse.T @ inverse),
        mobility_on_q=rows(jacobian @ jacobian.T),
        mobility_on_x=rows(jacobian @ jacobian.T),
        metric_status=(
            METRIC_STATUS_AVAILABLE if rank.full_rank else METRIC_STATUS_RANK_DEFICIENT
        ),
        provenance={"fixture": "analytic_review_control"},
    )
    item = SimpleNamespace(
        row=SimpleNamespace(snapshot=snapshot),
        source_failure_code=None,
        identity=SimpleNamespace(
            case_id="synthetic",
            q_sample_id="synthetic",
            mechanism_id="fourbar",
            mechanism_pair_id="synthetic",
            grid_index=(0, 0),
            source_relpath="synthetic",
            config_digest="0" * 64,
            source_revision="0" * 40,
        ),
    )
    return velocity_smoke_record(item, audit.default_velocity_config(), verify=False)


def _request(
    row: dict[str, Any], direction: str, policy: str, rate_policy: str = "report_only"
) -> dict[str, Any]:
    return next(
        request
        for request in row["ik_requests"]
        if (request["direction"], request["policy"], request["rate_policy"])
        == (direction, policy, rate_policy)
    )


@pytest.mark.parametrize(
    ("jacobian", "direction", "expected_speed"),
    [
        (np.diag([1.0, 1e-12]), "positive_y", 1e-12),
        (np.array([[0.0, 1e-12], [-1.0, 0.0]]), "positive_x", 1e-12),
        (np.diag([1.0, 1e-12]) * 2.0**-20, "positive_y", 1e-12 * 2.0**-20),
        (np.diag([1.0, 1e-12]) * 2.0**20, "positive_y", 1e-12 * 2.0**20),
        (np.diag([1e-18, 3e-18]), "positive_x", 1e-18),
        (np.array([[1.0, 1.0], [1.0, 1.0 + 2.0**-30]]), "positive_y", 2.0**-30),
    ],
)
def test_review_f1_certifies_dimensionless_rate_box_and_maximum(
    jacobian: np.ndarray, direction: str, expected_speed: float
) -> None:
    row = _analytic_row(jacobian)
    cap = row["capability"]
    assert cap["rank"] == 2
    assert cap["directional_ray_speed"][direction] == pytest.approx(
        expected_speed, abs=0.0, rel=2e-9
    )
    atlas_audit.verify_velocity_record(row)

    for factor, reason in ((1.73, "exceeds.*rate box"), (0.5, "below the maximum")):
        cap["directional_ray_speed"][direction] = expected_speed * factor
        with pytest.raises(audit.V4_4ArtifactError, match=reason) as exc:
            atlas_audit.verify_velocity_record(row)
        assert not isinstance(exc.value, audit.V4_4VerificationUnresolved)


def test_review_f1_leaves_excessive_cancellation_uncertainty_unresolved() -> None:
    row = _analytic_row(np.array([[0.75, 0.5], [0.75, 0.5 + 2.0**-40]]))
    audit.verify_velocity_record(row)
    row["capability"]["directional_ray_speed"]["positive_y"] *= 1.0001
    with pytest.raises(audit.V4_4VerificationUnresolved, match="boundary utilization"):
        audit.verify_velocity_record(row)


def test_review_f1_near_singular_label_does_not_hide_resolvable_violation() -> None:
    row = _analytic_row(np.diag([1.0, 1e-12]))
    row["capability"]["directional_ray_speed"]["positive_y"] *= 1.0 + 1e-10
    with pytest.raises(audit.V4_4ArtifactError, match="exceeds.*rate box"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("policy", ["exact", "minimum_norm"])
def test_review_f2_exact_requested_solve_cannot_validate_false_bookkeeping(
    policy: str,
) -> None:
    row = _analytic_row(np.diag([1.0, 1e-14]))
    audit.verify_velocity_record(row)
    result = _request(row, "positive_x", policy)["result"]
    assert result["requested_rates"] == [1.0, 0.0]
    for prefix in ("requested", "commanded"):
        result[prefix + "_rates"] = [0.0, 0.0]
        result["utilization_" + prefix] = [0.0, 0.0]
        result[prefix + "_weighted_rate_norm"] = 0.0
        result[prefix + "_peak_utilization"] = 0.0
        result[prefix + "_feasible"] = True
        result[prefix + "_saturated_channels"] = []
        result[prefix + "_exceeding_channels"] = []
    result.update(
        requested_achieved_velocity=[0.0, 0.0],
        achieved_velocity=[0.0, 0.0],
        requested_residual=[1.0, 0.0],
        residual=[1.0, 0.0],
        requested_residual_norm=1.0,
        residual_norm=1.0,
        command_status="within_rate_box",
    )
    with pytest.raises(audit.V4_4ArtifactError, match=r"backward error 1\)"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("policy", ["exact", "minimum_norm"])
def test_review_f2_exactness_applies_before_rate_scaling(policy: str) -> None:
    row = _analytic_row(np.diag([1.0, 1e-14]))
    audit.verify_velocity_record(row)
    raw = _request(row, "positive_y", policy)["result"]
    assert raw["command_status"] == "outside_rate_box"
    assert not raw["requested_feasible"]
    assert raw["requested_achieved_velocity"] == [0.0, 1.0]
    scaled = _request(row, "positive_y", policy, "uniform_scale")["result"]
    assert scaled["requested_rates"] == raw["requested_rates"]
    assert scaled["command_status"] == "uniformly_scaled_to_rate_box"
    assert scaled["commanded_feasible"]
    assert scaled["achieved_velocity"] == [0.0, 1e-14]
    damped = _request(row, "positive_x", "damped_least_squares")["result"]
    assert damped["requested_residual_norm"] > 0.0


def test_review_f2_checks_each_equation_and_distinguishes_lu_uncertainty() -> None:
    # Near-singular matrix whose second equation isolates the first rate.
    jacobian = np.array([[1.0, 1.0], [1e-12, 0.0]])
    row = _analytic_row(jacobian)
    audit.verify_velocity_record(row)
    result = _request(row, "positive_x", "exact")["result"]
    assert result["requested_rates"] == [0.0, 1.0]
    result["requested_rates"] = [2.0**-53, 1.0]
    with pytest.raises(audit.V4_4VerificationUnresolved, match="componentwise"):
        audit.verify_velocity_record(row)
    result["requested_rates"] = [1e-7, 1.0 - 1e-7]
    with pytest.raises(audit.V4_4ArtifactError, match=r"backward error 1\)"):
        audit.verify_velocity_record(row)


def test_review_f2_backward_error_handles_overflow_cancellation_and_zero() -> None:
    jacobian = np.array([[1e308, -1e308], [0.5, 0.0]])
    exact = (audit._exact_vector(jacobian[0]), audit._exact_vector(jacobian[1]))
    audit._verify_requested_solve(exact, np.array([0.0, 1.0]), np.array([2.0, 2.0]))
    audit._verify_requested_solve(exact, np.zeros(2), np.zeros(2))
    with pytest.raises(audit.V4_4ArtifactError, match="backward error"):
        audit._verify_requested_solve(exact, np.array([0.0, 1.0]), np.array([2.0, 1.0]))


@pytest.mark.parametrize("value", [float("inf"), float("nan")])
def test_review_f2_rejects_nonfinite_requested_rates(value: float) -> None:
    row = _analytic_row(np.eye(2))
    _request(row, "positive_x", "exact")["result"]["requested_rates"][0] = value
    with pytest.raises(audit.V4_4ArtifactError, match="finite JSON"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("rank", [0, 1])
def test_review_f1_f2_preserve_rank_loss_contract(rank: int) -> None:
    row = _analytic_row(np.diag([float(rank), 0.0]))
    audit.verify_velocity_record(row)
    cap = row["capability"]
    assert cap["rank"] == rank
    assert cap["directional_ray_speed"]["positive_y"] == 0.0
    assert cap["directional_ray_speed"]["positive_x"] == float(rank)
    assert _request(row, "positive_y", "exact")["status"] == "unavailable"
    projected = _request(row, "positive_y", "minimum_norm")["result"]
    assert projected["solver_status"] == "projected"
    assert projected["requested_residual_norm"] == 1.0


def _authentic_rows() -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in (SMOKE_ROOT / "velocity_samples.jsonl").read_text().splitlines()
        if line.strip()
    ]


def _near_singular_row() -> dict[str, Any]:
    return copy.deepcopy(
        next(
            row
            for row in _authentic_rows()
            if row["capability"]["status"] == "near_singular"
        )
    )


def _rank_deficient_row() -> dict[str, Any]:
    return copy.deepcopy(
        next(
            row
            for row in _authentic_rows()
            if row["capability"]["status"] == "bounded_rank_deficient"
        )
    )


def _uniform_result(row: dict[str, Any]) -> dict[str, Any]:
    return next(
        request["result"]
        for request in row["ik_requests"]
        if request["result"] is not None
        and request["rate_policy"] == "uniform_scale"
        and request["policy"] == "exact"
    )


def _rewrite_package_integrity(root: Path, rows: list[dict[str, Any]]) -> None:
    (root / "velocity_samples.jsonl").write_text(
        "".join(audit.strict_json(row, indent=None) + "\n" for row in rows)
    )
    (root / "aggregate.json").write_text(
        audit.strict_json(audit.aggregate_velocity_rows(rows)) + "\n"
    )
    manifest = json.loads((root / "manifest.json").read_text())
    files = [
        {"path": name, "sha256": audit.sha256((root / name).read_bytes())}
        for name in sorted(audit.PACKAGE_FILES)
    ]
    manifest["files"] = files
    manifest["files_digest"] = audit.inventory_digest(files)
    (root / "manifest.json").write_text(audit.strict_json(manifest) + "\n")


def test_authentic_regular_and_near_singular_rows_still_verify() -> None:
    rows = _authentic_rows()
    assert {row["capability"]["status"] for row in rows} >= {
        "regular",
        "near_singular",
    }
    for row in rows:
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("fabricated", [-0.001, 0.001])
def test_near_singular_ray_rejects_invalid_sign_or_magnitude(
    fabricated: float,
) -> None:
    row = _near_singular_row()
    speeds = row["capability"]["directional_ray_speed"]
    direction = min(speeds, key=lambda name: abs(float(speeds[name])))
    assert 0.0 < speeds[direction] < 1e-9
    speeds[direction] = fabricated
    with pytest.raises(audit.V4_4ArtifactError, match="ray speed"):
        audit.verify_velocity_record(row)


def test_near_singular_verifier_does_not_blanket_tolerate_other_rays() -> None:
    row = _near_singular_row()
    speed = row["capability"]["directional_ray_speed"]["tangential"]
    assert speed is not None and speed > 0.0
    row["capability"]["directional_ray_speed"]["tangential"] = speed + 0.01
    with pytest.raises(audit.V4_4ArtifactError, match="ray speed"):
        audit.verify_velocity_record(row)


def test_extreme_frozen_near_singular_ray_uses_only_bounded_transport_slack() -> None:
    root = atlas_audit.CANONICAL_REPO_ROOT / atlas_audit.ATLAS_OUTPUT_REL
    rows = atlas_audit.iter_case_rows(
        root / atlas_audit.case_velocity_rel("span_j1_145_j2_095")
    )
    row = copy.deepcopy(
        next(
            item
            for item in rows
            if item["grid_index"] == [3, 16] and item["mechanism_id"] == "fourbar"
        )
    )
    assert row["capability"]["status"] == "near_singular"
    audit.verify_velocity_record(row)
    row["capability"]["directional_ray_speed"]["tangential"] += 0.001
    with pytest.raises(audit.V4_4ArtifactError, match="ray speed"):
        audit.verify_velocity_record(row)


def test_rank_deficient_bounded_values_require_nonnegative_domain() -> None:
    row = _rank_deficient_row()
    row["capability"]["isotropic_speed"] = -1e-13
    with pytest.raises(audit.V4_4ArtifactError, match="nonnegative"):
        audit.verify_velocity_record(row)

    row = _rank_deficient_row()
    supports = row["capability"]["directional_support"]
    direction = min(supports, key=lambda name: abs(float(supports[name])))
    supports[direction] = -1e-13
    with pytest.raises(audit.V4_4ArtifactError, match="nonnegative"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("fabricated", [-0.01, 1.01])
def test_uniform_scale_has_an_exact_closed_domain(fabricated: float) -> None:
    row = _near_singular_row()
    _uniform_result(row)["applied_scale"] = fabricated
    with pytest.raises(audit.V4_4ArtifactError, match=r"\[0, 1\]"):
        audit.verify_velocity_record(row)


def test_uniform_command_is_checked_from_the_stored_command() -> None:
    row = _near_singular_row()
    result = _uniform_result(row)
    assert result["commanded_feasible"] is True
    result["commanded_rates"] = [1000.0, 1000.0]
    # Leave the fabricated utilization, exceedance, and residual reports at
    # their authentic bounded values.  The previous verifier checked those
    # against a locally reconstructed command and never inspected this stored
    # command consistently.
    with pytest.raises(audit.V4_4ArtifactError, match="commanded IK rates"):
        audit.verify_velocity_record(row)


def test_rehashed_package_rejects_coordinated_command_and_aggregate_falsification(
    tmp_path: Path,
) -> None:
    damaged = tmp_path / "coordinated_falsification"
    shutil.copytree(SMOKE_ROOT, damaged)
    rows = _authentic_rows()
    row = next(item for item in rows if item["capability"]["status"] == "near_singular")
    result = _uniform_result(row)
    result["commanded_rates"] = [1000.0, 1000.0]
    # Rebuild both the aggregate and every package hash while preserving the
    # false zero-exceedance/bounded-utilization story.
    _rewrite_package_integrity(damaged, rows)

    with pytest.raises(audit.V4_4ArtifactError, match="commanded IK rates"):
        audit.verify_v4_4_artifact(damaged)


def test_raw_jacobian_achieved_velocity_and_residual_are_recomputed() -> None:
    for field in ("achieved_velocity", "residual"):
        row = _near_singular_row()
        result = _uniform_result(row)
        result[field][0] += 0.1
        with pytest.raises(audit.V4_4ArtifactError, match=field):
            audit.verify_velocity_record(row)
