"""F44-01 adversarial checks for bounded near-singular V4.4 quantities."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_4_artifact as audit
from inequality_mechanisms.audits import v4_4_atlas_artifact as atlas_audit

SMOKE_ROOT = audit.CANONICAL_REPO_ROOT / audit.OUTPUT_REL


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
