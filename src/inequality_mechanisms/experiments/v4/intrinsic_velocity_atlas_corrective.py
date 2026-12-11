"""Fresh derived V4.4 velocity-atlas corrective package writer.

The historical atlas stays immutable.  This writer consumes the identical
55,539 retained V4.2B rows and writes only the mission-registered corrective
root after the shared mission-wide production guard passes twice.
"""

from __future__ import annotations

import copy
import gzip
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import (
    DIRECTIONS,
    POLICIES,
    RATE_POLICIES,
    V4_4ArtifactError,
    VelocityAggregateAccumulator,
    inventory_digest,
    sha256,
    strict_json,
)
from inequality_mechanisms.audits.v4_4_atlas_artifact import (
    ATLAS_CASE_IDS,
    ATLAS_MAX_JSONL_RECORD_BYTES,
    ATLAS_ROW_SCHEMA,
    CORRECTIVE_ATLAS_CONFIG_SCHEMA,
    CORRECTIVE_ATLAS_MANIFEST_SCHEMA,
    CORRECTIVE_ATLAS_OUTPUT_REL,
    CORRECTIVE_ATLAS_PACKAGE,
    _read_bounded_json,
    default_velocity_atlas_config,
    inventory_atlas_files,
    primary_eligible,
    schema_documentation,
)
from inequality_mechanisms.audits.v4_production_guard import (
    CampaignInputs,
    FreshGenerationPlan,
    preflight_fresh_generation,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    ConsumedSourceRow,
    assert_v4_2b_source_lock,
    evaluate_restored_row,
    iter_retained_atlas_rows,
    pair_physical_samples,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
    FROZEN_V4_2B_N_GEOMETRY_ROWS,
    SourceLock,
)
from inequality_mechanisms.experiments.v4.intrinsic_velocity import (
    velocity_smoke_record,
)
from inequality_mechanisms.visualization.v4 import intrinsic_velocity_atlas as viz

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CORRECTIVE_CONFIG_REL = Path(
    "configs/v4/intrinsic_velocity_atlas_corrective_v1.json"
)
CORRECTIVE_CAMPAIGN_ID = "v4_4_velocity_atlas_corrective_v1"
CORRECTIVE_TASK_BANK_SCHEMA = "v4.4.velocity_atlas.corrective.task_bank.v1"
CORRECTIVE_SOURCE_LOCK_SCHEMA = "v4.4.velocity_atlas.corrective.source_lock.v1"
CORRECTIVE_PREDECESSOR = {
    "package": "v4_4_intrinsic_velocity_atlas",
    "root": "results/v4_review/v4_4_intrinsic_velocity_atlas",
    "baseline_git_tree": "14b8ef3c6a1e8cc4a3b8602ebbfdd6d308de914b",
}
CORRECTIVE_FINDINGS = ("F44-01", "F44-02", "F44-03", "F44-04", "F44-05")
CORRECTIVE_NO_INFERENCE = (
    "Derived corrective intrinsic-velocity and differential-IK atlas on the "
    "unchanged frozen V4.2B snapshots. The package corrects verification, "
    "source identity, inspector projection, and grid presentation without "
    "selecting or changing scientific rows. Unit actuator rates remain a "
    "comparison convention, not motor ratings. No trajectory, tracking, "
    "dynamics, or application claims."
)


def default_corrective_velocity_atlas_config() -> dict[str, Any]:
    """Return the exact prospective corrective configuration."""
    config = copy.deepcopy(default_velocity_atlas_config())
    config.update(
        {
            "schema_version": CORRECTIVE_ATLAS_CONFIG_SCHEMA,
            "package": CORRECTIVE_ATLAS_PACKAGE,
            "output_dir": CORRECTIVE_ATLAS_OUTPUT_REL.as_posix(),
            "no_inference_statement": CORRECTIVE_NO_INFERENCE,
            "correction_profile": {
                "findings": list(CORRECTIVE_FINDINGS),
                "grid_coordinate_contract": "grid[i,j]_maps_to_plot_x_i_y_j",
                "inspector_schema_version": viz.INSPECTOR_SHARD_SCHEMA_VERSION,
                "inspector_projection_profile": (
                    viz.INSPECTOR_SHARDED_PROJECTION_PROFILE
                ),
                "inspector_transport": viz.inspector_transport_contract(),
                "predecessor": dict(CORRECTIVE_PREDECESSOR),
            },
        }
    )
    config["selection"]["mode"] = "full_corpus_no_reselection"
    return config


def load_corrective_velocity_atlas_config(
    path: Path | None = None,
) -> dict[str, Any]:
    """Load an exact config match before any production preflight or write."""
    source = REPO_ROOT / DEFAULT_CORRECTIVE_CONFIG_REL if path is None else Path(path)
    payload = _read_bounded_json(source, label="V4.4 corrective atlas config")
    expected = default_corrective_velocity_atlas_config()
    if strict_json(payload) != strict_json(expected):
        raise V4_4ArtifactError(
            "V4.4 corrective atlas config must match the prospective contract"
        )
    canonical = _read_bounded_json(
        REPO_ROOT / DEFAULT_CORRECTIVE_CONFIG_REL,
        label="canonical V4.4 corrective atlas config",
    )
    if strict_json(canonical) != strict_json(expected):
        raise V4_4ArtifactError(
            "canonical corrective atlas config differs from its source contract"
        )
    return expected


def corrective_task_bank() -> dict[str, Any]:
    """Identity-only task bank; it contains no observed comparative outcome."""
    return {
        "schema_version": CORRECTIVE_TASK_BANK_SCHEMA,
        "selection_mode": "full_corpus_no_reselection",
        "case_ids": list(ATLAS_CASE_IDS),
        "grid": [33, 33],
        "mechanisms": list(FROZEN_MECHANISM_IDS),
        "directions": list(DIRECTIONS),
        "ik_policies": list(POLICIES),
        "rate_policies": list(RATE_POLICIES),
        "n_source_rows": FROZEN_V4_2B_N_GEOMETRY_ROWS,
        "n_physical_triplets": FROZEN_V4_2B_N_GEOMETRY_ROWS // 3,
        "inspector_transport": viz.inspector_transport_contract(),
    }


def corrective_campaign_inputs(config: Mapping[str, Any]) -> CampaignInputs:
    """Bind config, retained bank, and prospective task identities."""
    task_bank = corrective_task_bank()
    return CampaignInputs(
        config_digest=sha256(strict_json(config, indent=None).encode("utf-8")),
        bank_digest=str(config["source"]["files_digest"]),
        task_digest=sha256(strict_json(task_bank, indent=None).encode("utf-8")),
        campaign_id=CORRECTIVE_CAMPAIGN_ID,
    )


def _fresh_plan(config: Mapping[str, Any]) -> FreshGenerationPlan:
    return preflight_fresh_generation(
        REPO_ROOT,
        registered_root=CORRECTIVE_ATLAS_OUTPUT_REL.as_posix(),
        inputs=corrective_campaign_inputs(config),
        destination=REPO_ROOT / CORRECTIVE_ATLAS_OUTPUT_REL,
    )


def consume_corrective_velocity_atlas() -> Iterator[
    tuple[str, list[ConsumedSourceRow]]
]:
    """Yield one paired frozen case at a time without computing static wrench."""
    total = 0
    for case_id in ATLAS_CASE_IDS:
        consumed: list[ConsumedSourceRow] = []
        for identity, row in iter_retained_atlas_rows(case_id):
            consumed.append(evaluate_restored_row(identity, row, evaluate_wrench=False))
        pairs = pair_physical_samples(consumed)
        if any(item.source_failure_code is not None for item in consumed):
            raise V4_4ArtifactError("frozen V4.2B corpus contains a source failure")
        ordered = [pair.arms[arm] for pair in pairs for arm in FROZEN_MECHANISM_IDS]
        if len(ordered) != 33 * 33 * len(FROZEN_MECHANISM_IDS):
            raise V4_4ArtifactError(
                f"corrective atlas case {case_id} has incomplete grid/arm coverage"
            )
        total += len(ordered)
        yield case_id, ordered
    if total != FROZEN_V4_2B_N_GEOMETRY_ROWS:
        raise V4_4ArtifactError(
            f"Corrective atlas requires {FROZEN_V4_2B_N_GEOMETRY_ROWS} rows, "
            f"got {total}"
        )


def corrective_velocity_atlas_record(
    item: ConsumedSourceRow, config: Mapping[str, Any]
) -> dict[str, Any]:
    """Recompute one unchanged scientific row under corrected verification."""
    record = velocity_smoke_record(item, config, verify=False)
    record["schema_version"] = ATLAS_ROW_SCHEMA
    record["primary_eligible"] = primary_eligible(record["capability"])
    return record


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(strict_json(payload) + "\n", encoding="utf-8")


def _write_rows(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with (
        path.open("wb") as raw_stream,
        gzip.GzipFile(filename="", fileobj=raw_stream, mode="wb", mtime=0) as stream,
    ):
        for row in rows:
            encoded = (strict_json(row, indent=None) + "\n").encode("utf-8")
            if len(encoded) > ATLAS_MAX_JSONL_RECORD_BYTES:
                raise V4_4ArtifactError(
                    "corrective atlas JSONL record exceeds decompressed byte ceiling"
                )
            stream.write(encoded)


def _identity_payload(plan: FreshGenerationPlan) -> dict[str, Any]:
    return {
        "mission_id": plan.mission_id,
        "registered_root": plan.registered_root,
        "production_identity": asdict(plan.identity),
        "verified_mission_locks": [asdict(lock) for lock in plan.verified_locks],
    }


def _iter_corrective_case_rows(
    consumed: Sequence[ConsumedSourceRow],
    config: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    for item in consumed:
        row = corrective_velocity_atlas_record(item, config)
        if row.get("source_failure_code") is not None:
            raise V4_4ArtifactError("typed source failure in corrective atlas rows")
        yield row


def _reduce_corrective_corpus(
    config: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, int], dict[str, int]]:
    """Precompute exact totals while retaining no more than one source case."""
    accumulator = VelocityAggregateAccumulator()
    per_arm: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    seen_cases: set[str] = set()
    for case_id, consumed in consume_corrective_velocity_atlas():
        if case_id in seen_cases or case_id not in ATLAS_CASE_IDS:
            raise V4_4ArtifactError("corrective atlas case stream identity changed")
        seen_cases.add(case_id)
        case_count = 0
        for row in _iter_corrective_case_rows(consumed, config):
            if row.get("case_id") != case_id:
                raise V4_4ArtifactError("corrective atlas row crossed case boundary")
            accumulator.add(row)
            per_arm[str(row["mechanism_id"])] += 1
            statuses[str(row["capability"]["status"])] += 1
            case_count += 1
        if case_count != 33 * 33 * len(FROZEN_MECHANISM_IDS):
            raise V4_4ArtifactError(
                f"corrective atlas case {case_id} row count changed"
            )
    if seen_cases != set(ATLAS_CASE_IDS):
        raise V4_4ArtifactError("corrective atlas case coverage is incomplete")
    aggregate = accumulator.result()
    if aggregate["n_rows"] != FROZEN_V4_2B_N_GEOMETRY_ROWS:
        raise V4_4ArtifactError("corrective atlas full row denominator changed")
    if aggregate["n_pairs"] != FROZEN_V4_2B_N_GEOMETRY_ROWS // 3:
        raise V4_4ArtifactError("corrective atlas physical pairing is incomplete")
    if set(per_arm) != set(FROZEN_MECHANISM_IDS):
        raise V4_4ArtifactError("corrective atlas mechanism coverage is incomplete")
    return aggregate, dict(sorted(per_arm.items())), dict(sorted(statuses.items()))


def generate_corrective_velocity_atlas(
    *, config_path: Path | None = None
) -> dict[str, Any]:
    """Generate the complete derived atlas into its exact fresh root."""
    config = load_corrective_velocity_atlas_config(config_path)
    first_plan = _fresh_plan(config)
    source = {
        key: value
        for key, value in assert_v4_2b_source_lock(
            SourceLock(**config["source"])
        ).items()
        if key != "root"
    }
    aggregate, rows_per_arm, status_counts = _reduce_corrective_corpus(config)

    second_plan = _fresh_plan(config)
    if second_plan != first_plan:
        raise V4_4ArtifactError(
            "corrective atlas source, locks, inputs, or destination changed mid-run"
        )
    target = first_plan.destination
    target.mkdir(parents=True, exist_ok=False)
    viz.write_local_assets(target)

    case_summaries: list[dict[str, Any]] = []
    written_accumulator = VelocityAggregateAccumulator()
    written_per_arm: Counter[str] = Counter()
    written_statuses: Counter[str] = Counter()
    written_cases: set[str] = set()
    for case_id, consumed in consume_corrective_velocity_atlas():
        if case_id in written_cases or case_id not in ATLAS_CASE_IDS:
            raise V4_4ArtifactError("corrective atlas write case identity changed")
        written_cases.add(case_id)
        case_rows = list(_iter_corrective_case_rows(consumed, config))
        case_rows.sort(
            key=lambda row: (
                int(row["grid_index"][0]),
                int(row["grid_index"][1]),
                FROZEN_MECHANISM_IDS.index(str(row["mechanism_id"])),
            )
        )
        del consumed
        for row in case_rows:
            if row.get("case_id") != case_id:
                raise V4_4ArtifactError("corrective atlas write crossed case boundary")
            written_accumulator.add(row)
            written_per_arm[str(row["mechanism_id"])] += 1
            written_statuses[str(row["capability"]["status"])] += 1
        case_dir = target / "cases" / case_id
        _write_rows(case_dir / "velocity_samples.jsonl.gz", case_rows)
        summary = viz.write_case_package(
            case_dir,
            case_id=case_id,
            rows=case_rows,
            inspector_transport=config["correction_profile"]["inspector_transport"],
        )
        case_summaries.append(
            {
                "case_id": case_id,
                "n_records": len(case_rows),
                "href": f"cases/{case_id}/index.html",
                **summary,
            }
        )
        del case_rows
    if written_cases != set(ATLAS_CASE_IDS):
        raise V4_4ArtifactError("corrective atlas write case coverage is incomplete")
    if strict_json(written_accumulator.result()) != strict_json(aggregate):
        raise V4_4ArtifactError(
            "corrective atlas write aggregate changed between passes"
        )
    if dict(sorted(written_per_arm.items())) != rows_per_arm:
        raise V4_4ArtifactError("corrective atlas write mechanism counts changed")
    if dict(sorted(written_statuses.items())) != status_counts:
        raise V4_4ArtifactError("corrective atlas write status counts changed")
    identity = _identity_payload(first_plan)
    task_bank = corrective_task_bank()
    _write_json(target / "config.json", config)
    _write_json(target / "task_bank.json", task_bank)
    _write_json(target / "production_identity.json", identity)
    _write_json(
        target / "source_lock.json",
        {
            "schema_version": CORRECTIVE_SOURCE_LOCK_SCHEMA,
            "generation_git_revision": first_plan.identity.source_revision,
            "frozen_source": config["source"],
            "verified_source": source,
            "predecessor": dict(CORRECTIVE_PREDECESSOR),
            **identity,
        },
    )
    _write_json(target / "schema.json", schema_documentation(sharded_inspector=True))
    _write_json(target / "aggregate.json", aggregate)
    _write_json(target / "cases.json", case_summaries)
    _write_json(
        target / "coverage.json",
        {
            "mode": "canonical_corrective_no_reselection",
            "n_rows": aggregate["n_rows"],
            "n_cases": len(ATLAS_CASE_IDS),
            "n_pairs": aggregate["n_pairs"],
            "n_ik_requests": aggregate["n_ik_requests"],
            "n_typed_failures": 0,
            "n_silent_drops": 0,
            "n_rows_per_arm": rows_per_arm,
            "mechanisms": list(FROZEN_MECHANISM_IDS),
            "status_counts": status_counts,
            "correction_findings": list(CORRECTIVE_FINDINGS),
        },
    )
    _write_json(
        target / "validation.json",
        {
            "source_lock": source,
            "no_inference_statement": config["no_inference_statement"],
            "n_typed_failures": 0,
            "n_silent_drops": 0,
            "status_counts": status_counts,
            "require_full_corpus": True,
            "n_ik_requests": aggregate["n_ik_requests"],
            "correction_findings": list(CORRECTIVE_FINDINGS),
            "inspector_schema_version": viz.INSPECTOR_SHARD_SCHEMA_VERSION,
            "inspector_projection_profile": (viz.INSPECTOR_SHARDED_PROJECTION_PROFILE),
            "inspector_transport": config["correction_profile"]["inspector_transport"],
            "grid_coordinate_contract": "grid[i,j]_maps_to_plot_x_i_y_j",
            "predecessor": dict(CORRECTIVE_PREDECESSOR),
            **identity,
        },
    )
    (target / "README.md").write_text(
        (
            f"# {CORRECTIVE_ATLAS_PACKAGE}\n\n"
            f"{config['no_inference_statement']}\n\n"
            f"- predecessor: `{CORRECTIVE_PREDECESSOR['root']}`\n"
            f"- rows: {aggregate['n_rows']}\n"
            f"- physical triplets: {aggregate['n_pairs']}\n"
            f"- IK requests: {aggregate['n_ik_requests']}\n"
            f"- generation revision: `{first_plan.identity.source_revision}`\n"
            f"- inspector: `{viz.INSPECTOR_SHARD_SCHEMA_VERSION}` / "
            f"`{viz.INSPECTOR_SHARDED_PROJECTION_PROFILE}`\n"
        ),
        encoding="utf-8",
    )
    viz.write_index_html(
        target, cases=case_summaries, aggregate=aggregate, config=config
    )

    inventory = inventory_atlas_files(target, ATLAS_CASE_IDS, sharded_inspector=True)
    max_package_bytes = int(
        config["correction_profile"]["inspector_transport"]["max_package_file_bytes"]
    )
    if any(int(item["byte_count"]) > max_package_bytes for item in inventory):
        raise V4_4ArtifactError(
            "corrective atlas file exceeds frozen package byte ceiling"
        )
    digest = inventory_digest(inventory)
    manifest = {
        "schema_version": CORRECTIVE_ATLAS_MANIFEST_SCHEMA,
        "package": CORRECTIVE_ATLAS_PACKAGE,
        "mission_id": first_plan.mission_id,
        "registered_root": first_plan.registered_root,
        "source_git_revision": first_plan.identity.source_revision,
        "source_git_dirty": False,
        "production_identity": asdict(first_plan.identity),
        "predecessor": dict(CORRECTIVE_PREDECESSOR),
        "correction_findings": list(CORRECTIVE_FINDINGS),
        "inspector_transport": config["correction_profile"]["inspector_transport"],
        "config_digest": first_plan.identity.config_digest,
        "task_bank_digest": first_plan.identity.task_digest,
        "case_ids": list(ATLAS_CASE_IDS),
        "n_rows": aggregate["n_rows"],
        "n_pairs": aggregate["n_pairs"],
        "n_ik_requests": aggregate["n_ik_requests"],
        "n_cases": len(ATLAS_CASE_IDS),
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "n_files": len(inventory),
        "files": inventory,
        "files_digest": digest,
    }
    _write_json(target / "manifest.json", manifest)
    return {
        "package": CORRECTIVE_ATLAS_PACKAGE,
        "output": str(target),
        "files_digest": digest,
        "source_git_revision": first_plan.identity.source_revision,
        **aggregate,
    }


__all__ = [
    "CORRECTIVE_CAMPAIGN_ID",
    "CORRECTIVE_PREDECESSOR",
    "CORRECTIVE_TASK_BANK_SCHEMA",
    "DEFAULT_CORRECTIVE_CONFIG_REL",
    "consume_corrective_velocity_atlas",
    "corrective_campaign_inputs",
    "corrective_task_bank",
    "corrective_velocity_atlas_record",
    "default_corrective_velocity_atlas_config",
    "generate_corrective_velocity_atlas",
    "load_corrective_velocity_atlas_config",
]
