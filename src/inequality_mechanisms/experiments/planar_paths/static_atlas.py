"""Read back the frozen V4.3B atlas on the P01 scientific contract."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.protocol import HISTORICAL_DOMAIN_ID
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)

GRID = tuple((i, j) for i in range(33) for j in range(33))
ROW_SCHEMA = "v4.3.intrinsic_static_wrench.row.v2"
DIRECTIONS = ("positive_x", "positive_y", "radial", "tangential")
METRICS = (*DIRECTIONS, "isotropic_radius")
ARITHMETIC_TOLERANCE = 1e-12


class StaticAtlasError(ValueError):
    """A frozen atlas identity, force calculation, or denominator changed."""


def _checked_file(path: Path) -> Path:
    if path.resolve() != path or not path.is_file():
        raise StaticAtlasError(f"missing or aliased atlas file {path}")
    return path


def _atlas_rows(
    archive: Path, case_id: str, member: Mapping[str, Any]
) -> dict[tuple[int, int], dict[str, dict[str, Any]]]:
    archive = _checked_file(archive)
    if (
        archive.stat().st_size != member["byte_count"]
        or sha256_file(archive) != member["sha256"]
        or member["row_count"] != len(GRID) * len(FROZEN_MECHANISM_IDS)
        or member["schema_version"] != ROW_SCHEMA
        or member["compression"] != "gzip"
    ):
        raise StaticAtlasError(f"atlas archive identity differs for {case_id}")
    samples: dict[tuple[int, int], dict[str, dict[str, Any]]] = defaultdict(dict)
    # The exact compressed bytes are authenticated before reading their rows.
    with gzip.open(archive, "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            i, j = row["grid_index"]
            arm_id = row["mechanism_id"]
            if (
                type(i) is not int
                or type(j) is not int
                or not (0 <= i < 33 and 0 <= j < 33)
                or row["schema_version"] != ROW_SCHEMA
                or row["case_id"] != case_id
                or row["mechanism_pair_id"] != case_id
                or row["q_sample_id"] != f"{case_id}__q_{i:04d}_{j:04d}"
                or arm_id not in FROZEN_MECHANISM_IDS
                or arm_id in samples[i, j]
            ):
                raise StaticAtlasError(
                    f"invalid sample identity in {case_id} at {(i, j)}"
                )
            samples[i, j][arm_id] = row
    if set(samples) != set(GRID) or any(
        len(rows) != len(FROZEN_MECHANISM_IDS) for rows in samples.values()
    ):
        raise StaticAtlasError(f"incomplete atlas grid for {case_id}")
    return samples


def _pair(value: Sequence[float]) -> tuple[float, float]:
    if len(value) != 2 or any(
        type(item) not in (int, float) or not math.isfinite(item) for item in value
    ):
        raise StaticAtlasError("atlas coordinate is not a finite two-vector")
    return float(value[0]), float(value[1])


def _regular_metrics(
    row: Mapping[str, Any], links: tuple[float, float]
) -> tuple[dict[str, float], dict[str, float]]:
    q1, q2 = _pair(row["q"])
    l1, l2 = links
    x2, y2 = l2 * math.cos(q1 + q2), l2 * math.sin(q1 + q2)
    x, y = l1 * math.cos(q1) + x2, l1 * math.sin(q1) + y2
    g1, g2 = (_pair(g) for g in row["j_g"])
    # Recompose from mounted q and the archived differential of the transmission.
    a1 = (-y * g1[0] - y2 * g2[0], x * g1[0] + x2 * g2[0])
    a2 = (-y * g1[1] - y2 * g2[1], x * g1[1] + x2 * g2[1])
    radius = math.hypot(x, y)
    directions = {
        "positive_x": (1.0, 0.0),
        "positive_y": (0.0, 1.0),
        "radial": (x / radius, y / radius),
        "tangential": (-y / radius, x / radius),
    }
    computed = {
        name: 1.0 / max(abs(a1[0] * dx + a1[1] * dy), abs(a2[0] * dx + a2[1] * dy))
        for name, (dx, dy) in directions.items()
    }
    computed["isotropic_radius"] = 1.0 / max(math.hypot(*a1), math.hypot(*a2))
    errors = {
        "tip_position_absolute": math.dist((x, y), _pair(row["x"])),
        "jacobian_q_to_x_absolute": max(
            math.dist(actual, _pair(stored))
            for actual, stored in zip(((-y, -y2), (x, x2)), row["j_f"], strict=True)
        ),
        "composite_jacobian_absolute": max(
            math.dist(actual, _pair(stored))
            for actual, stored in zip(
                zip(a1, a2, strict=True), row["j_xu"], strict=True
            )
        ),
        "named_direction_absolute": max(
            math.dist(vector, _pair(row["direction_vectors"][name]))
            for name, vector in directions.items()
        ),
    }
    for name, actual in computed.items():
        if name == "isotropic_radius":
            value = row[name]
            field = row["isotropic_radius_field"]
        else:
            value = row["directional_capacity"][name]
            field = row["directional_fields"][name]
        if (
            type(value) not in (int, float)
            or not math.isfinite(value)
            or value <= 0
            or field["status"] != "finite"
            or field["value"] != value
        ):
            raise StaticAtlasError(
                f"invalid regular {name} field for {row['q_sample_id']}"
            )
        errors[f"{name}_relative"] = abs(actual / value - 1.0)
    if not all(error <= ARITHMETIC_TOLERANCE for error in errors.values()):
        raise StaticAtlasError(
            f"force arithmetic differs for {row['q_sample_id']}/{row['mechanism_id']}"
        )
    return computed, errors


def _summary(
    ratios: Mapping[str, Sequence[float]],
    attempted: int,
    threshold: float,
) -> dict[str, dict[str, float | int | None]]:
    result: dict[str, dict[str, float | int | None]] = {}
    for metric in METRICS:
        finite = ratios.get(metric, ())
        higher = sum(ratio > threshold for ratio in finite)
        lower = sum(ratio < 2.0 - threshold for ratio in finite)
        result[metric] = {
            "attempted": attempted,
            "regular": len(finite),
            "excluded": attempted - len(finite),
            "fourbar_higher": higher,
            "gearbox_higher": lower,
            "ties": len(finite) - higher - lower,
            "geometric_mean": (
                math.exp(math.fsum(map(math.log, finite)) / len(finite))
                if finite
                else None
            ),
        }
    return result


def run_static_atlas(repo: Path, config: Mapping[str, Any]) -> dict[str, Any]:
    """Recompute regular rays and reproduce the accepted paired atlas counts."""
    repo = repo.resolve(strict=True)
    atlas_config = config["upstream"]["archived_atlas"]
    manifest_relative = atlas_config["manifest"]
    manifest_path = _checked_file(repo / manifest_relative)
    raw = manifest_path.read_bytes()
    manifest_sha = hashlib.sha256(raw).hexdigest()
    if manifest_sha != config["upstream"]["file_sha256"][manifest_relative]:
        raise StaticAtlasError("frozen atlas manifest SHA-256 differs")
    manifest = read_json_text(raw.decode("utf-8"))
    cases = manifest["case_ids"]
    if (
        manifest["files_digest"] != atlas_config["files_digest"]
        or manifest["config_digest"] != atlas_config["config_digest"]
        or manifest["source_git_revision"] != atlas_config["source_revision"]
        or manifest["source_git_dirty"] is not False
        or cases != config["matrix"]["case_ids"]
        or len(cases) != manifest["n_cases"]
        or len(cases) != len(set(cases))
    ):
        raise StaticAtlasError("frozen atlas source or roster identity differs")
    members = {member["path"]: member for member in manifest["files"]}
    if len(members) != len(manifest["files"]):
        raise StaticAtlasError("duplicate manifest member")
    files_by_case = {case: f"cases/{case}/wrench_samples.jsonl.gz" for case in cases}
    gzip_members = {
        name for name in members if name.endswith("/wrench_samples.jsonl.gz")
    }
    if gzip_members != set(files_by_case.values()):
        raise StaticAtlasError("frozen atlas gzip inventory differs")

    domain = config["domains"][HISTORICAL_DOMAIN_ID]
    lower, upper = _pair(domain["lower"]), _pair(domain["upper"])
    links = _pair(config["robot"]["links"])
    expected = config["p01_force_atlas"]["historical_readback"]
    tolerance = float(config["numerics"]["state_tolerance_rad"])
    threshold = float(expected["higher_ratio_threshold"])

    def region(q: tuple[float, float]) -> str:
        inside = all(a <= v <= b for v, a, b in zip(q, lower, upper, strict=True))
        return "inside_B" if inside else "outside_B"

    zones = ("all", "inside_B", "outside_B")
    ratios: dict[str, dict[str, list[float]]] = {
        zone: defaultdict(list) for zone in zones
    }
    zone_counts: Counter[str] = Counter()
    row_counts: Counter[str] = Counter()
    states: Counter[tuple[str, ...]] = Counter()
    by_case: dict[str, Any] = {}
    excluded: list[dict[str, Any]] = []
    maxima: dict[str, float] = defaultdict(float)
    recalculated = 0
    for case_id, relative in files_by_case.items():
        member = members[relative]
        samples = _atlas_rows(manifest_path.parent / relative, case_id, member)
        case_ratios: dict[str, dict[str, list[float]]] = {
            zone: defaultdict(list) for zone in zones
        }
        case_counts: Counter[str] = Counter()
        case_states: Counter[tuple[str, ...]] = Counter()
        for grid in GRID:
            rows = samples[grid]
            reference = rows["fourbar"]
            q = _pair(reference["q"])
            x = _pair(reference["x"])
            zone = region(q)
            eligible: set[str] = set()
            statuses = tuple(rows[arm]["status"] for arm in FROZEN_MECHANISM_IDS)
            case_states[statuses] += 1
            for arm_id, row in rows.items():
                arm_q, arm_x = _pair(row["q"]), _pair(row["x"])
                regular = row["status"] == "regular"
                row_counts[row["status"]] += 1
                errors = {
                    "paired_q_absolute": max(abs(a - b) for a, b in zip(q, arm_q)),
                    "paired_x_absolute": max(abs(a - b) for a, b in zip(x, arm_x)),
                }
                if (
                    row["primary_eligible"] is not regular
                    or row["torque_limits"] != [1.0, 1.0]
                    or region(arm_q) != zone
                    or max(errors.values()) > tolerance
                ):
                    raise StaticAtlasError(
                        f"unmatched physical atlas cell {case_id}/{grid}"
                    )
                if regular:
                    _, numerical = _regular_metrics(row, links)
                    eligible.add(arm_id)
                    errors.update(numerical)
                    recalculated += len(METRICS)
                for name, error in errors.items():
                    maxima[name] = max(maxima[name], error)
            pair = "fourbar" in eligible and "span_matched_gearbox" in eligible
            if not pair:
                excluded.append(
                    {
                        "case_id": case_id,
                        "grid_index": list(grid),
                        "q_sample_id": reference["q_sample_id"],
                        "q": list(q),
                        "x": list(x),
                        "domain": zone,
                        "arms": {
                            arm_id: {
                                "status": row["status"],
                                "rank_attribution": row["rank_attribution"],
                                "directional_fields": row["directional_fields"],
                                "isotropic_radius_field": row["isotropic_radius_field"],
                                "source_failure_code": row["source_failure_code"],
                            }
                            for arm_id, row in rows.items()
                        },
                    }
                )
            for area in ("all", zone):
                case_counts[area] += 1
            if pair:
                for metric in METRICS:
                    # Compare exact stored values after verifying each independent ray.
                    ratio = _stored_value(rows["fourbar"], metric) / _stored_value(
                        rows["span_matched_gearbox"], metric
                    )
                    if not math.isfinite(ratio) or ratio <= 0.0:
                        raise StaticAtlasError(
                            f"invalid {metric} ratio for {case_id}/{grid}"
                        )
                    case_ratios["all"][metric].append(ratio)
                    case_ratios[zone][metric].append(ratio)
        states.update(case_states)
        zone_counts.update(case_counts)
        for zone in zones:
            for metric, values in case_ratios[zone].items():
                ratios[zone][metric].extend(values)
        by_case[case_id] = {
            "file": f"{manifest_path.parent.relative_to(repo)}/{relative}",
            "sha256": member["sha256"],
            "byte_count": member["byte_count"],
            "paired_status_combinations": _status_rows(case_states),
            "zones": {
                zone: _summary(case_ratios[zone], case_counts[zone], threshold)
                for zone in zones
            },
        }

    summary = {
        zone: _summary(ratios[zone], zone_counts[zone], threshold) for zone in zones
    }
    all_y = summary["all"]["positive_y"]
    inside_y = summary["inside_B"]["positive_y"]
    outside_y = summary["outside_B"]["positive_y"]
    rows_per_arm = dict.fromkeys(FROZEN_MECHANISM_IDS, zone_counts["all"])
    if (
        dict(row_counts) != manifest["status_counts"]
        or rows_per_arm != manifest["n_rows_per_arm"]
        or row_counts.total() != manifest["n_rows"]
        or zone_counts["all"] != manifest["n_pairs"]
        or zone_counts["all"] != expected["paired_cells"]
        or all_y["regular"] != expected["regular"]
        or len(excluded) != expected["outside_regular_comparison"]
        or {
            "all_higher": all_y["fourbar_higher"],
            "inside_b_higher": inside_y["fourbar_higher"],
            "inside_b_regular": inside_y["regular"],
            "outside_b_higher": outside_y["fourbar_higher"],
            "outside_b_regular": outside_y["regular"],
        }
        != expected["plus_y"]
    ):
        raise StaticAtlasError("archived atlas denominator or +Y witness differs")
    return {
        "gate": "pass",
        "manifest": {
            "path": manifest_relative,
            "sha256": manifest_sha,
            "inventory_digest": manifest["files_digest"],
            "generating_source_revision": manifest["source_git_revision"],
            "pinned_artifact_revision": config["upstream"]["plan_reference_revision"],
            "gzip_members_verified": len(files_by_case),
        },
        "coverage": {
            "cases": len(cases),
            "paired_cells": zone_counts["all"],
            "regular_pairs": all_y["regular"],
            "excluded_pairs": len(excluded),
            "canonical_rows": row_counts.total(),
            "rows_per_arm": rows_per_arm,
            "row_statuses": dict(row_counts),
            "arm_order": list(FROZEN_MECHANISM_IDS),
            "paired_status_combinations": _status_rows(states),
            "force_metrics_recomputed": recalculated,
            "source_typed_failures": manifest["n_typed_failures"],
            "silent_drops": manifest["n_silent_drops"],
        },
        "domain_bounds": {"lower": list(lower), "upper": list(upper)},
        "higher_ratio_threshold": threshold,
        "max_arithmetic_errors": dict(maxima),
        "summary": {
            metric: {zone: summary[zone][metric] for zone in zones}
            for metric in METRICS
        },
        "cases": by_case,
        "excluded_cells": excluded,
    }


def _stored_value(row: Mapping[str, Any], metric: str) -> float:
    if metric == "isotropic_radius":
        return float(row[metric])
    return float(row["directional_capacity"][metric])


def _status_rows(statuses: Counter[tuple[str, ...]]) -> list[dict[str, Any]]:
    return [
        {"statuses": list(combination), "pairs": count}
        for combination, count in sorted(statuses.items())
    ]
