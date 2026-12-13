"""Adversarial regressions for V4.4 findings F44-02 and F44-03."""

from __future__ import annotations

import copy
import json
from collections import Counter
from collections.abc import Callable
from itertools import islice
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_4_artifact as smoke_audit
from inequality_mechanisms.audits import v4_4_atlas_artifact as atlas
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    iter_retained_atlas_rows,
)


@pytest.fixture(scope="module")
def canonical_rows_and_sources() -> tuple[
    str,
    list[dict[str, Any]],
    dict[tuple[str, str], tuple[Any, Any]],
]:
    """Load two real three-arm samples without copying the large atlas package."""
    case_id = atlas.ATLAS_CASE_IDS[0]
    rows = list(
        islice(
            atlas.iter_case_rows(
                atlas.canonical_v4_4_atlas_root() / atlas.case_velocity_rel(case_id)
            ),
            6,
        )
    )
    wanted = {(row["q_sample_id"], row["mechanism_id"]) for row in rows}
    sources: dict[tuple[str, str], tuple[Any, Any]] = {}
    for identity, source_row in iter_retained_atlas_rows(case_id):
        key = (identity.q_sample_id, identity.mechanism_id)
        if key in wanted:
            sources[key] = (identity, source_row)
        if len(sources) == len(wanted):
            break
    assert len(rows) == len(sources) == 6
    return case_id, rows, sources


def test_join_is_transport_order_independent(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    _, rows, sources = canonical_rows_and_sources
    remaining = dict(sources)
    identities = [
        atlas._pop_joined_source_row(row, remaining) for row in reversed(rows)
    ]
    assert len(identities) == 6
    assert not remaining


def test_coordinated_grid_permutation_is_rejected(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    _, canonical, sources = canonical_rows_and_sources
    rows = copy.deepcopy(canonical)
    mechanism = rows[0]["mechanism_id"]
    paired = [row for row in rows if row["mechanism_id"] == mechanism]
    assert len(paired) == 2 and paired[0]["grid_index"] != paired[1]["grid_index"]
    paired[0]["grid_index"], paired[1]["grid_index"] = (
        paired[1]["grid_index"],
        paired[0]["grid_index"],
    )
    with pytest.raises(smoke_audit.V4_4ArtifactError, match="grid_index mismatch"):
        atlas._pop_joined_source_row(paired[0], dict(sources))


@pytest.mark.parametrize(
    "bad_grid",
    ([True, 0], [0.0, 0], [33, 0], [-1, 0], [0], "0,0"),
    ids=("boolean", "float", "upper_bound", "negative", "short", "not_array"),
)
def test_grid_identity_requires_bounded_non_bool_integers(bad_grid: Any) -> None:
    with pytest.raises(smoke_audit.V4_4ArtifactError, match="integer|outside|array"):
        atlas._strict_grid_index(bad_grid, label="test grid_index")


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    (
        ("source_relpath", "cases/not-the-source.jsonl", "source_relpath"),
        ("mechanism_pair_id", "wrong-pair", "mechanism_pair_id"),
        ("source_config_digest", "0" * 64, "source_config_digest"),
        ("source_revision", "f" * 40, "source_revision"),
    ),
)
def test_joined_source_identity_fields_are_exact(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
    field: str,
    replacement: str,
    message: str,
) -> None:
    _, rows, sources = canonical_rows_and_sources
    row = copy.deepcopy(rows[0])
    row[field] = replacement
    with pytest.raises(smoke_audit.V4_4ArtifactError, match=message):
        atlas._pop_joined_source_row(row, dict(sources))


def test_joined_source_snapshot_is_exact(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    _, rows, sources = canonical_rows_and_sources
    row = copy.deepcopy(rows[0])
    row["source_snapshot"]["q"][0] += 1.0e-8
    with pytest.raises(smoke_audit.V4_4ArtifactError, match="snapshot"):
        atlas._pop_joined_source_row(row, dict(sources))


def test_duplicate_and_orphan_source_identities_are_rejected(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    _, rows, sources = canonical_rows_and_sources
    remaining = dict(sources)
    atlas._pop_joined_source_row(rows[0], remaining)
    with pytest.raises(smoke_audit.V4_4ArtifactError, match="duplicate or unknown"):
        atlas._pop_joined_source_row(rows[0], remaining)

    orphan = copy.deepcopy(rows[1])
    orphan["q_sample_id"] = "orphan-q-sample"
    with pytest.raises(smoke_audit.V4_4ArtifactError, match="duplicate or unknown"):
        atlas._pop_joined_source_row(orphan, dict(sources))


def _write_case_inspectors(
    root: Path,
    *,
    case_id: str,
    external: dict[str, Any],
    inline: dict[str, Any],
) -> None:
    case_dir = root / "cases" / case_id
    case_dir.mkdir(parents=True)
    (case_dir / "inspector.json").write_text(
        smoke_audit.strict_json(external) + "\n", encoding="utf-8"
    )
    (case_dir / "index.html").write_text(
        '<!doctype html><script id="atlas-data" type="application/json">'
        + smoke_audit.strict_json(inline, indent=None)
        + "</script>",
        encoding="utf-8",
    )


def _empty(payload: dict[str, Any]) -> None:
    payload["rows"] = []


def _remove_row(payload: dict[str, Any]) -> None:
    payload["rows"].pop()


def _mutate_numeric(payload: dict[str, Any]) -> None:
    for row in payload["rows"]:
        value = row["capability"]["isotropic_speed"]
        if type(value) in (int, float):
            row["capability"]["isotropic_speed"] = float(value) + 1.0e-7
            return
    raise AssertionError("fixture has no finite inspector speed")


def _mutate_direction(payload: dict[str, Any]) -> None:
    payload["rows"][0]["ik_requests"][0]["direction"] = "mutated_direction"


def test_full_inspector_projection_accepts_only_identity_order_permutations(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    case_id, rows, _ = canonical_rows_and_sources
    expected = atlas._inspector_projection_v2(case_id, rows)
    reordered = copy.deepcopy(expected)
    reordered["rows"].reverse()
    for row in reordered["rows"]:
        row["ik_requests"].reverse()
        row["ik_positive_x"].reverse()
    atlas._verify_inspector_payload(
        reordered, expected, label="reordered", legacy=False
    )


@pytest.mark.parametrize(
    "mutator",
    (_empty, _remove_row, _mutate_numeric, _mutate_direction),
    ids=("empty", "removed_row", "numeric_value", "direction_identity"),
)
def test_inspector_coverage_and_values_are_derived_from_canonical_rows(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
    mutator: Callable[[dict[str, Any]], None],
) -> None:
    case_id, rows, _ = canonical_rows_and_sources
    expected = atlas._inspector_projection_v2(case_id, rows)
    damaged = copy.deepcopy(expected)
    mutator(damaged)
    with pytest.raises(smoke_audit.V4_4ArtifactError):
        atlas._verify_inspector_payload(
            damaged, expected, label="damaged", legacy=False
        )


@pytest.mark.parametrize("damaged_side", ("external", "inline"))
def test_external_and_parsed_inline_inspectors_are_both_verified(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
    tmp_path: Path,
    damaged_side: str,
) -> None:
    case_id, rows, _ = canonical_rows_and_sources
    expected = atlas._inspector_projection_v2(case_id, rows)
    external = copy.deepcopy(expected)
    inline = copy.deepcopy(expected)
    _mutate_numeric(external if damaged_side == "external" else inline)
    _write_case_inspectors(
        tmp_path,
        case_id=case_id,
        external=external,
        inline=inline,
    )
    with pytest.raises(
        smoke_audit.V4_4ArtifactError, match=f"{damaged_side} inspector"
    ):
        atlas._verify_case_inspectors(
            tmp_path, case_id=case_id, rows=rows, legacy=False
        )


def test_markerless_payload_is_not_a_general_legacy_escape(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    case_id, rows, _ = canonical_rows_and_sources
    expected = atlas._inspector_projection_v2(case_id, rows)
    markerless = copy.deepcopy(expected)
    markerless.pop("schema_version")
    markerless.pop("projection_profile")
    with pytest.raises(smoke_audit.V4_4ArtifactError, match="root fields"):
        atlas._verify_inspector_payload(
            markerless, expected, label="markerless", legacy=False
        )


def test_pinned_historical_projection_remains_exactly_compatible(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    case_id, rows, _ = canonical_rows_and_sources
    manifest = json.loads(
        (atlas.canonical_v4_4_atlas_root() / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["source_git_revision"] == atlas.FROZEN_HISTORICAL_ATLAS_REVISION
    assert manifest["files_digest"] == atlas.FROZEN_HISTORICAL_ATLAS_FILES_DIGEST

    stored = json.loads(
        (
            atlas.canonical_v4_4_atlas_root() / "cases" / case_id / "inspector.json"
        ).read_text(encoding="utf-8")
    )
    wanted = {(row["q_sample_id"], row["mechanism_id"]) for row in rows}
    stored["rows"] = [
        row
        for row in stored["rows"]
        if (row["q_sample_id"], row["mechanism_id"]) in wanted
    ]
    expected = atlas._legacy_inspector_projection(case_id, rows)
    atlas._verify_inspector_payload(stored, expected, label="historical", legacy=True)


def _materialized_aggregate_reference(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Reproduce the pre-streaming aggregate for an equivalence control."""
    physical = Counter(str(row["capability"]["status"]) for row in rows)
    requests = [request for row in rows for request in row["ik_requests"]]
    availability = Counter(str(request["status"]) for request in requests)
    solver = Counter(
        str(request["result"]["solver_status"])
        for request in requests
        if request["result"] is not None
    )
    policy_rows: list[dict[str, Any]] = []
    for policy in smoke_audit.POLICIES:
        for rate_policy in smoke_audit.RATE_POLICIES:
            selected = [
                request
                for request in requests
                if request["policy"] == policy and request["rate_policy"] == rate_policy
            ]
            available = [
                request["result"]
                for request in selected
                if request["result"] is not None
            ]
            policy_rows.append(
                {
                    "policy": policy,
                    "rate_policy": rate_policy,
                    "n_requests": len(selected),
                    "n_available": len(available),
                    "n_unavailable": len(selected) - len(available),
                    "requested_exceeding_budget": sum(
                        not result["requested_feasible"] for result in available
                    ),
                    "commanded_exceeding_budget": sum(
                        not result["commanded_feasible"] for result in available
                    ),
                    "scaled_commands": sum(
                        result["applied_scale"] < 1.0 for result in available
                    ),
                    "max_residual_norm": max(
                        (result["residual_norm"] for result in available),
                        default=0.0,
                    ),
                }
            )
    return {
        "n_rows": len(rows),
        "n_pairs": len({(row["case_id"], row["q_sample_id"]) for row in rows}),
        "n_source_failures": sum(
            row["source_failure_code"] is not None for row in rows
        ),
        "n_silent_drops": 0,
        "n_ik_requests": len(requests),
        "physical_status_counts": dict(sorted(physical.items())),
        "ik_availability_counts": dict(sorted(availability.items())),
        "solver_status_counts": dict(sorted(solver.items())),
        "policy_summary": policy_rows,
    }


def test_streaming_aggregate_is_exact_and_accepts_one_pass_rows(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    _, rows, _ = canonical_rows_and_sources
    expected = _materialized_aggregate_reference(rows)
    assert smoke_audit.aggregate_velocity_rows(iter(rows)) == expected

    accumulator = smoke_audit.VelocityAggregateAccumulator()
    for row in rows:
        accumulator.add(row)
    assert accumulator.result() == expected
    assert not hasattr(accumulator, "rows")
    assert not hasattr(accumulator, "requests")


def test_inspector_projection_consumes_one_pass_case_rows(
    canonical_rows_and_sources: tuple[
        str, list[dict[str, Any]], dict[tuple[str, str], tuple[Any, Any]]
    ],
) -> None:
    case_id, rows, _ = canonical_rows_and_sources
    expected = atlas._inspector_projection_v2(case_id, rows)
    assert atlas._inspector_projection_v2(case_id, iter(rows)) == expected
