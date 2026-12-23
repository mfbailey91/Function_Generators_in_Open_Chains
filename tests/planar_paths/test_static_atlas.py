from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.experiments.planar_paths.static_atlas import (
    GRID,
    ROW_SCHEMA,
    StaticAtlasError,
    _atlas_rows,
    _regular_metrics,
)

CASE = "fixture"


def test_atlas_force_metric_uses_directional_ray_on_regular_state() -> None:
    root_two = math.sqrt(2.0)
    tip = [1.0, 1.0]
    directions = {
        "positive_x": [1.0, 0.0],
        "positive_y": [0.0, 1.0],
        "radial": [1.0 / root_two, 1.0 / root_two],
        "tangential": [-1.0 / root_two, 1.0 / root_two],
    }
    capacities = {
        "positive_x": 1.0,
        "positive_y": 1.0,
        "radial": root_two,
        "tangential": 1.0 / root_two,
    }
    row: dict[str, Any] = {
        "q_sample_id": "fixture__q_0000_0000",
        "mechanism_id": "identity_on_shared_q",
        "q": [math.pi / 2.0, -math.pi / 2.0],
        "x": tip,
        "j_g": [[1.0, 0.0], [0.0, 1.0]],
        "j_f": [[-1.0, 0.0], [1.0, 1.0]],
        "j_xu": [[-1.0, 0.0], [1.0, 1.0]],
        "direction_vectors": directions,
        "directional_capacity": capacities,
        "directional_fields": {
            key: {"value": value, "status": "finite"}
            for key, value in capacities.items()
        },
        "isotropic_radius": 1.0 / root_two,
        "isotropic_radius_field": {"value": 1.0 / root_two, "status": "finite"},
    }
    computed, errors = _regular_metrics(row, (1.0, 1.0))
    assert computed == pytest.approx({**capacities, "isotropic_radius": 1.0 / root_two})
    assert max(errors.values()) < 1e-14
    # The force support along +X is 2 on this parallelogram. Along the +X ray it is 1.
    row["directional_capacity"]["positive_x"] = 2.0
    row["directional_fields"]["positive_x"]["value"] = 2.0
    with pytest.raises(StaticAtlasError, match="force arithmetic differs"):
        _regular_metrics(row, (1.0, 1.0))


def _member(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    return {
        "byte_count": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "schema_version": ROW_SCHEMA,
        "compression": "gzip",
        "row_count": 3 * len(GRID),
    }


def test_atlas_rejects_alias_and_wrong_archive_hash(tmp_path: Path) -> None:
    path = tmp_path / "wrench_samples.jsonl.gz"
    path.write_bytes(gzip.compress(b""))
    alias = tmp_path / "alias.jsonl.gz"
    alias.symlink_to(path)
    with pytest.raises(StaticAtlasError, match="missing or aliased"):
        _atlas_rows(alias, CASE, _member(path))
    with pytest.raises(StaticAtlasError, match="archive identity differs"):
        _atlas_rows(path, CASE, {**_member(path), "sha256": "0" * 64})


@pytest.mark.parametrize("alteration", ["duplicate", "missing", "bad_sample_id"])
def test_atlas_joins_only_complete_physical_identities(
    tmp_path: Path, alteration: str
) -> None:
    row = {
        "schema_version": ROW_SCHEMA,
        "case_id": CASE,
        "mechanism_pair_id": CASE,
        "grid_index": [0, 0],
        "mechanism_id": "fourbar",
        "q_sample_id": f"{CASE}__q_0000_0000",
    }
    archive = tmp_path / "wrench_samples.jsonl.gz"
    if alteration == "bad_sample_id":
        row["q_sample_id"] = f"{CASE}__q_0001_0000"
    records = [row, row] if alteration == "duplicate" else [row]
    archive.write_bytes(
        gzip.compress("".join(json.dumps(r) + "\n" for r in records).encode())
    )
    reason = (
        "incomplete atlas grid"
        if alteration == "missing"
        else "invalid sample identity"
    )
    with pytest.raises(StaticAtlasError, match=reason):
        _atlas_rows(archive, CASE, _member(archive))
