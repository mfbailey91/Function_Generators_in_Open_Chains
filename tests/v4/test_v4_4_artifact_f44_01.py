"""F44-01 and V4.8 review controls for V4.4 ray and inverse verification."""

from __future__ import annotations

import copy
import json
import math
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
from inequality_mechanisms.metrics import velocity
from inequality_mechanisms.transmission_geometry.differential import rank_report
from inequality_mechanisms.transmission_geometry.snapshot import (
    METRIC_STATUS_AVAILABLE,
    METRIC_STATUS_RANK_DEFICIENT,
    KinematicGeometrySnapshot,
)

SMOKE_ROOT = audit.CANONICAL_REPO_ROOT / audit.OUTPUT_REL


def _analytic_row(
    jacobian: np.ndarray, *, point: tuple[float, float] = (1.0, 1.0)
) -> dict[str, Any]:
    """Build the reviewed synthetic velocity fixture with an analytic Jacobian."""
    identity = np.eye(2)
    rank = rank_report(jacobian)
    inverse = np.linalg.inv(jacobian) if rank.full_rank else None

    def rows(matrix: np.ndarray) -> tuple[tuple[float, ...], ...]:
        return tuple(tuple(float(value) for value in row) for row in matrix)

    snapshot = KinematicGeometrySnapshot(
        u=(0.0, 0.0),
        q=(0.0, 0.0),
        x=point,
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


@pytest.mark.parametrize("factor", [1.00001, 1.00003, 1.0001, 0.99997])
def test_review_f1_never_certifies_cancellation_slack(factor: float) -> None:
    row = _analytic_row(np.array([[0.75, 0.5], [0.75, 0.5 + 2.0**-40]]))
    audit.verify_velocity_record(row)
    row["capability"]["directional_ray_speed"]["positive_y"] *= factor
    with pytest.raises(audit.V4_4VerificationUnresolved, match="boundary utilization"):
        audit.verify_velocity_record(row)


def test_review_f1_near_singular_label_does_not_hide_resolvable_violation() -> None:
    row = _analytic_row(np.diag([1.0, 1e-12]))
    row["capability"]["directional_ray_speed"]["positive_y"] *= 1.0 + 1e-10
    with pytest.raises(audit.V4_4ArtifactError, match="exceeds.*rate box"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize(
    ("jacobian", "expected_radius"),
    [
        (np.diag([1.0, 1e-12]), 1e-12),
        (np.array([[0.0, 1e-12], [-1.0, 0.0]]), 1e-12),
        (np.diag([-1.0, 1e-12]) * 2.0**-20, 1e-12 * 2.0**-20),
        (np.diag([1.0, 1e-12]) * 2.0**20, 1e-12 * 2.0**20),
        (np.array([[1.0, 1.0], [0.0, 1.0]]), 1.0 / math.sqrt(2.0)),
        (np.array([[0.75, 0.5], [0.75, 0.5 + 2.0**-40]]), 2.0**-40 / math.sqrt(2.0)),
    ],
)
def test_isotropic_containment_and_maximality(
    jacobian: np.ndarray, expected_radius: float
) -> None:
    row = _analytic_row(jacobian)
    cap = row["capability"]
    assert cap["isotropic_speed"] == pytest.approx(expected_radius, abs=0.0, rel=2e-15)
    audit.verify_velocity_record(row)
    for factor, message in ((1.73, "exceeds.*rate box"), (0.5, "below the maximum")):
        cap["isotropic_speed"] = factor * expected_radius
        with pytest.raises(audit.V4_4ArtifactError, match=message) as exc:
            audit.verify_velocity_record(row)
        assert not isinstance(exc.value, audit.V4_4VerificationUnresolved)


@pytest.mark.parametrize(
    ("field", "row_index", "column", "bad_value", "diagnostic"),
    [
        ("j_xu", 1, 1, 0.0, "j_xu"),
        ("ray_jacobian", 1, 1, 0.0, "raw ray Jacobian"),
        ("velocity_corners", 0, 1, 0.0, "velocity corners"),
        ("ray_velocity_corners", 2, 1, 0.0, "ray corners"),
        ("actuator_corners", 2, 1, math.nextafter(1.0, 0.0), "actuator corners"),
    ],
)
def test_raw_box_geometry_preserves_tiny_coordinates(
    field: str, row_index: int, column: int, bad_value: float, diagnostic: str
) -> None:
    row = _analytic_row(np.diag([1.0, 1e-12]))
    audit.verify_velocity_record(row)
    row["capability"][field][row_index][column] = bad_value
    with pytest.raises(audit.V4_4ArtifactError, match=diagnostic) as exc:
        audit.verify_velocity_record(row)
    assert not isinstance(exc.value, audit.V4_4VerificationUnresolved)


@pytest.mark.parametrize("tilt", [False, True])
def test_named_cardinal_ray_cannot_change_with_coordinated_inverse_claims(
    monkeypatch: pytest.MonkeyPatch, tilt: bool
) -> None:
    eps = np.finfo(float).eps
    jacobian = np.array([[1.0, 0.0], [7 * eps if tilt else 0.0, 3 * eps]])
    authentic = _analytic_row(jacobian)
    audit.verify_velocity_record(authentic)
    assert authentic["capability"]["directional_ray_speed"][
        "positive_x"
    ] == pytest.approx(3 / 7 if tilt else 1.0)

    # Generate every ray and all 24 IK records coherently, changing only the
    # definition of the named target at the producer boundary.
    named_directions = velocity.named_task_directions
    monkeypatch.setattr(
        velocity,
        "named_task_directions",
        lambda point: {**named_directions(point), "positive_x": (1.0, 7 * eps)},
    )
    altered = _analytic_row(jacobian)
    assert altered["capability"]["directional_ray_speed"][
        "positive_x"
    ] == pytest.approx(1.0 if tilt else 3 / 7)
    with pytest.raises(audit.V4_4ArtifactError, match="positive_x direction"):
        audit.verify_velocity_record(altered)


def test_named_radial_ray_cannot_change_with_coordinated_inverse_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eps = np.finfo(float).eps
    jacobian = np.array([[1.0, 0.0], [1.0 + 8 * eps, 5 * eps]])
    authentic = _analytic_row(jacobian)
    audit.verify_velocity_record(authentic)
    named_directions = velocity.named_task_directions
    monkeypatch.setattr(
        velocity,
        "named_task_directions",
        lambda point: {**named_directions(point), "radial": (1.0, 1.0 + 8 * eps)},
    )
    altered = _analytic_row(jacobian)
    actual = authentic["capability"]["directional_ray_speed"]["radial"]
    fabricated = altered["capability"]["directional_ray_speed"]["radial"]
    assert fabricated > 1.5 * actual
    with pytest.raises(audit.V4_4ArtifactError, match="radial direction"):
        audit.verify_velocity_record(altered)


@pytest.mark.parametrize(("name", "component"), [("radial", 1), ("tangential", 0)])
def test_named_relative_direction_preserves_exact_zeros(
    name: str, component: int
) -> None:
    row = _analytic_row(np.diag([1.0, 1e-12]), point=(1.0, 0.0))
    audit.verify_velocity_record(row)
    row["capability"]["directions"][name][component] = 7 * np.finfo(float).eps
    with pytest.raises(audit.V4_4ArtifactError, match=name + " direction"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("invalid", [0.0, -1e-14, math.nan, math.inf, -math.inf])
def test_full_rank_inradius_requires_positive_finite_value(invalid: float) -> None:
    row = _analytic_row(np.diag([1.0, 1e-12]))
    row["capability"]["isotropic_speed"] = invalid
    with pytest.raises(audit.V4_4ArtifactError, match="isotropic speed|finite JSON"):
        audit.verify_velocity_record(row)


def test_ambient_inradius_obeys_inherited_rank_cutoff() -> None:
    cutoff = rank_report(np.eye(2)).tolerance
    for singular, expected_rank in ((cutoff, 1), (np.nextafter(cutoff, math.inf), 2)):
        row = _analytic_row(np.diag([1.0, singular]))
        audit.verify_velocity_record(row)
        cap = row["capability"]
        assert cap["rank"] == expected_rank
        assert cap["isotropic_speed"] == (singular if expected_rank == 2 else 0.0)
        cap["isotropic_speed"] = 0.0 if expected_rank == 2 else singular
        with pytest.raises(audit.V4_4ArtifactError, match="isotropic speed"):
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


@pytest.mark.parametrize(("singular_value", "rank"), [(1e-12, 2), (1e-18, 1)])
def test_tiny_raw_support_requires_the_maximum_projection(
    singular_value: float, rank: int
) -> None:
    row = _analytic_row(np.diag([1.0, singular_value]))
    cap = row["capability"]
    assert cap["rank"] == rank
    assert cap["directional_support"]["positive_y"] == singular_value
    audit.verify_velocity_record(row)

    for factor, reason in ((0.0, "below"), (0.5, "below"), (1.73, "exceeds")):
        cap["directional_support"]["positive_y"] = factor * singular_value
        with pytest.raises(
            audit.V4_4ArtifactError, match=f"positive_y support.*{reason}"
        ):
            audit.verify_velocity_record(row)


def test_exact_support_preserves_a_tiny_projection_after_cancellation() -> None:
    weak_step = 2.0**-40
    row = _analytic_row(np.array([[1.3, 0.71], [1.3, 0.71 + weak_step]]))
    cap = row["capability"]
    # The identical first column contributes zero. The distinct terms of
    # the second column differ by just weak_step.
    support = weak_step / math.sqrt(2.0)
    assert cap["directional_support"]["tangential"] == pytest.approx(
        support, abs=0.0, rel=1e-15
    )
    audit.verify_velocity_record(row)

    # A plausible cancellation error in an old floating projection remains
    # unresolved when it exceeds the relative certificate.
    cap["directional_support"]["tangential"] = support * (1.0 + 1e-6)
    with pytest.raises(audit.V4_4VerificationUnresolved, match="tangential support"):
        audit.verify_velocity_record(row)


def test_rank_one_nonzero_ray_requires_its_projection_and_recorded_model() -> None:
    singular_value = 1e-13
    row = _analytic_row(np.diag([singular_value, 0.0]))
    cap = row["capability"]
    assert cap["rank"] == 1
    assert cap["directional_ray_speed"]["positive_x"] == singular_value
    audit.verify_velocity_record(row)

    for factor, reason in ((0.0, "below"), (0.5, "below"), (1.73, "exceeds")):
        cap["directional_ray_speed"]["positive_x"] = factor * singular_value
        with pytest.raises(
            audit.V4_4ArtifactError, match=f"positive_x ray speed.*{reason}"
        ):
            audit.verify_velocity_record(row)
    cap["directional_ray_speed"]["positive_x"] = singular_value

    model = copy.deepcopy(cap["ray_jacobian"])
    cap["ray_jacobian"] = [[0.0, 0.0], [0.0, 0.0]]
    with pytest.raises(audit.V4_4ArtifactError, match="inherited ray model"):
        audit.verify_velocity_record(row)
    cap["ray_jacobian"] = model

    cap["ray_velocity_corners"] = [[0.0, 0.0]] * 4
    with pytest.raises(audit.V4_4ArtifactError, match="ray corners"):
        audit.verify_velocity_record(row)


def test_rank_one_model_and_speed_cannot_be_inflated_together() -> None:
    row = _analytic_row(np.diag([1.0, 0.0]))
    cap = row["capability"]
    audit.verify_velocity_record(row)

    # This fits the model's componentwise comparison but exceeds the
    # positive speed allowance of the independently reconstructed map.
    altered = 1.0 + 48.0 * np.finfo(float).eps
    cap["ray_jacobian"][0][0] = float(altered)
    cap["ray_velocity_corners"] = [
        [float(sign * altered), 0.0] for sign in (-1, 1, 1, -1)
    ]
    cap["directional_ray_speed"]["positive_x"] = float(altered)
    with pytest.raises(audit.V4_4VerificationUnresolved, match="positive_x ray speed"):
        audit.verify_velocity_record(row)


def test_exactly_zero_support_cannot_carry_a_positive_magnitude() -> None:
    row = _analytic_row(np.diag([1.0, 0.0]))
    cap = row["capability"]
    assert cap["directional_support"]["positive_y"] == 0.0
    audit.verify_velocity_record(row)

    cap["directional_support"]["positive_y"] = math.ulp(0.0)
    with pytest.raises(audit.V4_4ArtifactError, match="positive_y support.*exceeds"):
        audit.verify_velocity_record(row)


@pytest.mark.parametrize("rank", [0, 1])
def test_ray_with_no_inherited_range_is_exactly_zero(rank: int) -> None:
    row = _analytic_row(np.diag([float(rank), 0.0]))
    audit.verify_velocity_record(row)
    cap = row["capability"]
    assert cap["direction_status"]["positive_y"] == (
        "outside_inherited_range" if rank else "zero_inherited_range"
    )
    cap["directional_ray_speed"]["positive_y"] = math.ulp(0.0)
    with pytest.raises(audit.V4_4ArtifactError, match="inherited-range ray speed"):
        audit.verify_velocity_record(row)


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
            and row["grid_index"] == [16, 16]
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


def test_frozen_smoke_rows_have_explicit_certification_outcomes() -> None:
    rows = _authentic_rows()
    assert {row["capability"]["status"] for row in rows} >= {
        "regular",
        "near_singular",
    }
    unresolved = {}
    for row in rows:
        try:
            audit.verify_velocity_record(row)
        except audit.V4_4VerificationUnresolved as error:
            key = row["case_id"], row["mechanism_id"], tuple(row["grid_index"])
            unresolved[key] = str(error)
    assert len(rows) == 60
    # This smallest SVD component can depend on the numerical backend.
    drift = unresolved.pop(
        ("span_j1_175_j2_145", "span_matched_gearbox", (16, 16)), None
    )
    if drift is not None:
        assert drift.startswith("inherited ray model")
    expected = {
        (case, mechanism, (0, 16)): (
            "isotropic speed" if mechanism == "fourbar" else "radial support"
        )
        for case in audit.CASE_IDS
        for mechanism in ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
    }
    assert set(unresolved) == set(expected)
    for key, label in expected.items():
        assert unresolved[key].startswith(label)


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


def test_extreme_frozen_near_singular_row_exposes_uncertified_transport() -> None:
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
    with pytest.raises(audit.V4_4VerificationUnresolved, match="isotropic speed"):
        audit.verify_velocity_record(row)
    # Isolate the old ray value in memory after correcting the radius; the
    # frozen evidence bytes stay untouched.
    snapshot = KinematicGeometrySnapshot.from_dict(row["source_snapshot"])
    fresh = velocity.velocity_capability_from_snapshot(snapshot).to_dict()
    row["capability"]["isotropic_speed"] = fresh["isotropic_speed"]
    with pytest.raises(audit.V4_4VerificationUnresolved, match="ray speed"):
        audit.verify_velocity_record(row)
    row["capability"]["directional_ray_speed"]["positive_x"] += 0.001
    with pytest.raises(audit.V4_4ArtifactError, match="positive_x ray speed") as exc:
        audit.verify_velocity_record(row)
    assert not isinstance(exc.value, audit.V4_4VerificationUnresolved)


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
    row = rows[0]  # Certifiable row before the frozen transport exceptions.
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
