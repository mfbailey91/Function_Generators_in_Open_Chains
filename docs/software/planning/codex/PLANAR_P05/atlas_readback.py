"""Reconcile the frozen V4.3B force atlas and optional offline projection."""

from __future__ import annotations

import gzip
import hashlib
import itertools
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ATLAS_ROOT = Path("results/v4_review/v4_3_intrinsic_static_wrench_followup")
MANIFEST_SHA256 = "930a5cc0cdf8ae7c48ff481512b1a172168b2eefb0f324340c6f7ed1bb2a5e3a"
PINNED_ARTIFACT_REVISION = "b7e2f1259d74073430f704b3cba37dbe85c5448b"
ARMS = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
METRICS = ("positive_y", "positive_x", "radial", "tangential", "isotropic_radius")
GRID = tuple(itertools.product(range(33), repeat=2))
TIE_TOLERANCE = 1e-10
ROW_SCHEMA = "v4.3.intrinsic_static_wrench.row.v2"


def _require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "Duplicate JSON field")
    return obj


def _projection(path: Path | None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if path is None:
        return {}, None
    raw = path.read_bytes()
    source = raw.decode("utf-8")
    marker = "const db="
    _require(source.count(marker) == 1, "Expected exactly one atlas data declaration")
    start = source.index(marker) + len(marker)
    data, offset = json.JSONDecoder(object_pairs_hook=_read_unique_object).raw_decode(
        source, start
    )
    _require(
        isinstance(data, dict) and source[offset:].lstrip().startswith(";"),
        "Atlas projection is not a single JSON object",
    )
    return data, {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "byte_count": len(raw),
        "projected_cells_verified": 0,
        "javascript_executed": False,
    }


def _archive(
    root: Path, case: str, entry: dict[str, Any]
) -> dict[tuple[int, int], dict[str, dict[str, Any]]]:
    path = root / entry["path"]
    _require(
        path.is_file()
        and path.resolve() == path
        and path.stat().st_size == entry["byte_count"]
        and _sha256_file(path) == entry["sha256"]
        and entry["row_count"] == 3267
        and entry["schema_version"] == ROW_SCHEMA,
        f"Frozen gzip archive identity changed for {case}",
    )
    samples: dict[tuple[int, int], dict[str, dict[str, Any]]] = defaultdict(dict)
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line, object_pairs_hook=_read_unique_object)
            i, j = row["grid_index"]
            arm = row["mechanism_id"]
            grid = (i, j)
            _require(
                type(i) is int
                and type(j) is int
                and arm in ARMS
                and row["schema_version"] == ROW_SCHEMA
                and row["case_id"] == row["mechanism_pair_id"] == case
                and row["q_sample_id"] == f"{case}__q_{i:04d}_{j:04d}"
                and arm not in samples[grid],
                f"Invalid or duplicate cell identity in {case} at {grid}",
            )
            samples[grid][arm] = row
    _require(sorted(samples) == list(GRID), f"Missing or excess grid cells in {case}")
    _require(
        all(set(arms) == set(ARMS) for arms in samples.values()),
        f"Incomplete three-arm samples in {case}",
    )
    return samples


def _numerical_errors(row: dict[str, Any]) -> dict[str, float]:
    q1, q2 = row["q"]
    x = (math.cos(q1) + math.cos(q1 + q2), math.sin(q1) + math.sin(q1 + q2))
    jacobian = ((-x[1], -math.sin(q1 + q2)), (x[0], math.cos(q1 + q2)))
    composite = [
        [
            math.fsum(jacobian[j][k] * row["j_g"][k][i] for k in range(2))
            for i in range(2)
        ]
        for j in range(2)
    ]
    errors = {
        "tip_position_absolute": math.dist(x, row["x"]),
        "composite_jacobian_absolute": max(
            abs(composite[i][j] - row["j_xu"][i][j])
            for i, j in itertools.product(range(2), repeat=2)
        ),
    }
    radius_from_base = math.hypot(*x)
    radial = (x[0] / radius_from_base, x[1] / radius_from_base)
    directions = {
        "positive_x": (1.0, 0.0),
        "positive_y": (0.0, 1.0),
        "radial": radial,
        "tangential": (-radial[1], radial[0]),
    }
    errors["named_direction_absolute"] = max(
        math.dist(direction, row["direction_vectors"][name])
        for name, direction in directions.items()
    )
    for name, direction in directions.items():
        maximum_demand = max(
            abs(math.fsum(composite[j][i] * direction[j] for j in range(2)))
            for i in range(2)
        )
        capacity = 1.0 / maximum_demand
        field = row["directional_fields"][name]
        _require(
            field["status"] == "finite"
            and field["value"] == row["directional_capacity"][name],
            f"Invalid finite capacity field for {row['q_sample_id']}, {name}",
        )
        errors[f"{name}_relative"] = abs(capacity / field["value"] - 1.0)
    radius = 1.0 / max(math.hypot(composite[0][i], composite[1][i]) for i in range(2))
    field = row["isotropic_radius_field"]
    _require(
        field["status"] == "finite" and field["value"] == row["isotropic_radius"],
        f"Invalid finite isotropic radius for {row['q_sample_id']}",
    )
    errors["isotropic_radius_relative"] = abs(radius / field["value"] - 1.0)
    _require(
        all(error <= 1e-12 for error in errors.values()),
        f"Force arithmetic differs for {row['q_sample_id']}, {row['mechanism_id']}",
    )
    return errors


def _stat(values: list[float | None]) -> dict[str, int | float | None]:
    regular = [ratio for ratio in values if ratio is not None]
    fourbar = sum(ratio > 1.0 + TIE_TOLERANCE for ratio in regular)
    gearbox = sum(ratio < 1.0 - TIE_TOLERANCE for ratio in regular)
    return {
        "attempted": len(values),
        "regular": len(regular),
        "fourbar_higher": fourbar,
        "gearbox_higher": gearbox,
        "ties": len(regular) - fourbar - gearbox,
        "excluded": len(values) - len(regular),
        "geometric_mean": (
            math.exp(math.fsum(math.log(ratio) for ratio in regular) / len(regular))
            if regular
            else None
        ),
    }


def audit_atlas(
    repo: Path, bounds: dict[str, Any], atlas_html: Path | None = None
) -> dict[str, Any]:
    """Audit frozen grid coverage, force arithmetic, and optional HTML data."""
    repo = repo.resolve(strict=True)
    root = repo / ATLAS_ROOT
    _require(root.resolve() == root, "Frozen atlas directory is aliased")
    path = root / "manifest.json"
    raw = path.read_bytes()
    _require(
        not path.is_symlink() and hashlib.sha256(raw).hexdigest() == MANIFEST_SHA256,
        "Frozen V4.3B atlas manifest differs from pinned revision",
    )
    manifest = json.loads(raw, object_pairs_hook=_read_unique_object)
    case_ids = manifest["case_ids"]
    lower, upper = bounds["lower"], bounds["upper"]
    _require(
        len(lower) == len(upper) == 2
        and all(
            type(a) in {int, float}
            and type(b) in {int, float}
            and math.isfinite(a)
            and math.isfinite(b)
            and a < b
            for a, b in zip(lower, upper, strict=True)
        ),
        "Invalid integrated task domain B",
    )

    def inside(q: list[float]) -> bool:
        return all(a <= value <= b for a, value, b in zip(lower, q, upper, strict=True))

    entries = {entry["path"]: entry for entry in manifest["files"]}
    inline, html = _projection(atlas_html)
    if html is not None:
        _require(set(case_ids) == set(inline), "Atlas HTML case inventory differs")
    row_statuses: Counter[str] = Counter()
    arm_counts: Counter[str] = Counter()
    status_combinations: Counter[tuple[str, ...]] = Counter()
    maxima: defaultdict[str, float] = defaultdict(float)
    measured: defaultdict[str, defaultdict[str, list[float | None]]] = defaultdict(
        lambda: defaultdict(list)
    )
    case_summaries = {}
    checked_arm_rows = 0
    for case in case_ids:
        relative = f"cases/{case}/wrench_samples.jsonl.gz"
        samples = _archive(root, case, entries[relative])
        if html is not None:
            _require(
                len(inline[case]) == len(GRID),
                f"Atlas HTML omits grid cells for {case}",
            )
        per_case: defaultdict[str, defaultdict[str, list[float | None]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for index, grid in enumerate(GRID):
            arms = samples[grid]
            fourbar, gearbox, identity = (arms[name] for name in ARMS)
            in_box = inside(fourbar["q"])
            zone = "inside_B" if in_box else "outside_B"
            statuses = tuple(row["status"] for row in (fourbar, gearbox, identity))
            status_combinations[statuses] += 1
            for name, row in arms.items():
                arm_counts[name] += 1
                row_statuses[row["status"]] += 1
                _require(
                    row["primary_eligible"] is (row["status"] == "regular")
                    and row["torque_limits"] == [1.0, 1.0]
                    and inside(row["q"]) == in_box,
                    f"Status, effort budget, or domain changed in {case} at {grid}",
                )
                for field in ("q", "x"):
                    error = max(
                        abs(a - b)
                        for a, b in zip(fourbar[field], row[field], strict=True)
                    )
                    key = f"paired_{field}_absolute"
                    maxima[key] = max(maxima[key], error)
                    _require(
                        error <= 1e-9, f"Unmatched physical posture in {case} at {grid}"
                    )
                if row["status"] == "regular":
                    checked_arm_rows += 1
                    for key, error in _numerical_errors(row).items():
                        maxima[key] = max(maxima[key], error)
            ratios: list[float | None] = [None] * len(METRICS)
            if fourbar["primary_eligible"] and gearbox["primary_eligible"]:
                ratios = [
                    fourbar["directional_capacity"][metric]
                    / gearbox["directional_capacity"][metric]
                    for metric in METRICS[:-1]
                ]
                ratios.append(fourbar["isotropic_radius"] / gearbox["isotropic_radius"])
                _require(
                    all(math.isfinite(ratio) and ratio > 0 for ratio in ratios),
                    f"Invalid primary ratio in {case} at {grid}",
                )
            for metric, ratio in zip(METRICS, ratios, strict=True):
                for domain in ("all", zone):
                    per_case[metric][domain].append(ratio)
                    measured[metric][domain].append(ratio)
            if html is not None:
                expected = [*fourbar["q"], *fourbar["x"], int(in_box), *ratios]
                projection = inline[case][index]
                _require(
                    isinstance(projection, list)
                    and projection == expected
                    and not any(type(value) is bool for value in projection),
                    f"Atlas HTML differs from archived cells in {case} at {grid}",
                )
                html["projected_cells_verified"] += 1
        case_summaries[case] = {
            metric: {domain: _stat(values) for domain, values in domains.items()}
            for metric, domains in per_case.items()
        }

    _require(
        row_statuses == manifest["status_counts"]
        and arm_counts == manifest["n_rows_per_arm"]
        and sum(arm_counts.values()) == manifest["n_rows"]
        and sum(status_combinations.values()) == manifest["n_pairs"],
        "Frozen atlas coverage does not reconcile",
    )
    summary = {
        metric: {domain: _stat(values) for domain, values in domains.items()}
        for metric, domains in measured.items()
    }
    return {
        "manifest": {
            "path": str(ATLAS_ROOT / "manifest.json"),
            "sha256": MANIFEST_SHA256,
            "schema_version": manifest["schema_version"],
            "pinned_artifact_revision": PINNED_ARTIFACT_REVISION,
            "generating_source_revision": manifest["source_git_revision"],
            "inventory_digest": manifest["files_digest"],
            "inventory_files": len(entries),
            "gzip_members_verified": len(case_ids),
        },
        "coverage": {
            "cases": len(case_ids),
            "paired_cells": manifest["n_pairs"],
            "regular_pairs": summary["positive_y"]["all"]["regular"],
            "excluded_pairs": summary["positive_y"]["all"]["excluded"],
            "canonical_rows": manifest["n_rows"],
            "rows_per_arm": dict(arm_counts),
            "row_statuses": dict(row_statuses),
            "arm_order": list(ARMS),
            "paired_status_combinations": [
                {"statuses": list(combination), "pairs": count}
                for combination, count in status_combinations.items()
            ],
            "force_metrics_recomputed": checked_arm_rows * len(METRICS),
            "source_typed_failures": manifest["n_typed_failures"],
            "silent_drops": manifest["n_silent_drops"],
        },
        "domain_bounds": {"lower": list(lower), "upper": list(upper)},
        "tie_tolerance": TIE_TOLERANCE,
        "max_arithmetic_errors": dict(maxima),
        "summary": summary,
        "cases": case_summaries,
        "html": html,
    }
